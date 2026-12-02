"""Driver FCM HTTP v1 (RF-NOT-02) com um transporte HTTP falso (sem rede).

Projeto Firebase e parecer do DPO: a confirmar. Sem TC na secção 14.
"""

import json
from collections.abc import Iterator
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from kixi.config import get_settings
from kixi.modules.notificacoes import canais
from kixi.modules.notificacoes.canais import (
    FCM_ESCOPO,
    FCM_OAUTH_URL,
    CanalIndisponivel,
    ContaServicoFcm,
    ErroFcm,
    MensagemPush,
    PushFcm,
    PushNenhum,
    TokenPushInvalido,
)

PROJETO = "kixi-capital-teste"
URL_ENVIO = f"https://fcm.googleapis.com/v1/projects/{PROJETO}/messages:send"


@pytest.fixture(scope="module")
def chave() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _json_conta(chave: rsa.RSAPrivateKey, **alteracoes: Any) -> str:
    pem = chave.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    dados = {
        "type": "service_account",
        "project_id": PROJETO,
        "private_key_id": "kid-1",
        "private_key": pem,
        "client_email": f"push@{PROJETO}.iam.gserviceaccount.com",
        "token_uri": FCM_OAUTH_URL,
    }
    dados.update(alteracoes)
    return json.dumps(dados)


class Fcm:
    """Transporte falso: o endpoint OAuth2 e o de envio do FCM."""

    def __init__(self, chave: rsa.RSAPrivateKey) -> None:
        self.publica = chave.public_key()
        self.pedidos: list[httpx.Request] = []
        self.tokens_emitidos = 0
        self.respostas_envio: list[httpx.Response] = []
        self.resposta_token: httpx.Response | None = None

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        if str(pedido.url) == FCM_OAUTH_URL:
            if self.resposta_token is not None:
                return self.resposta_token
            formulario = dict(httpx.QueryParams(pedido.content.decode()))
            assert formulario["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
            afirmacao = jwt.decode(
                formulario["assertion"],
                self.publica,
                algorithms=["RS256"],
                audience=FCM_OAUTH_URL,
                leeway=7200,  # o teste do relógio avança 1 h
            )
            assert afirmacao["scope"] == FCM_ESCOPO
            assert afirmacao["iss"].endswith(".iam.gserviceaccount.com")
            assert jwt.get_unverified_header(formulario["assertion"])["kid"] == "kid-1"
            self.tokens_emitidos += 1
            return httpx.Response(
                200, json={"access_token": f"ya29.t{self.tokens_emitidos}", "expires_in": 3599}
            )
        assert str(pedido.url) == URL_ENVIO
        if self.respostas_envio:
            return self.respostas_envio.pop(0)
        return httpx.Response(200, json={"name": f"projects/{PROJETO}/messages/1"})

    def envios(self) -> list[httpx.Request]:
        return [p for p in self.pedidos if str(p.url) == URL_ENVIO]


def _erro_fcm(estado: int, status: str, codigo: str | None = None) -> httpx.Response:
    detalhes = (
        [{"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": codigo}]
        if codigo
        else []
    )
    return httpx.Response(
        estado, json={"error": {"code": estado, "status": status, "details": detalhes}}
    )


def _mensagem() -> MensagemPush:
    return MensagemPush(
        token="token-do-telemovel",  # noqa: S106 - token falso de dispositivo
        titulo="Kixikila cancelada",
        corpo="Abre a app para ver os detalhes.",
        dados={"evento": "kixikila_cancelada", "kixikila_id": "0193-abc"},
    )


@pytest.fixture
def fcm(chave: rsa.RSAPrivateKey) -> Fcm:
    return Fcm(chave)


@pytest.fixture
def push(chave: rsa.RSAPrivateKey, fcm: Fcm) -> PushFcm:
    conta = ContaServicoFcm.de_json(_json_conta(chave))
    return PushFcm(conta, transporte=httpx.MockTransport(fcm))


async def test_envia_pela_api_v1_com_token_oauth2(push: PushFcm, fcm: Fcm) -> None:
    await push.enviar(_mensagem())
    [envio] = fcm.envios()
    assert envio.headers["authorization"] == "Bearer ya29.t1"
    corpo = json.loads(envio.content)["message"]
    assert corpo == {
        "token": "token-do-telemovel",
        "notification": {"title": "Kixikila cancelada", "body": "Abre a app para ver os detalhes."},
        "data": {"evento": "kixikila_cancelada", "kixikila_id": "0193-abc"},
    }


async def test_token_de_acesso_reutilizado_ate_expirar(chave: rsa.RSAPrivateKey, fcm: Fcm) -> None:
    import time

    agora = [time.time()]
    push = PushFcm(
        ContaServicoFcm.de_json(_json_conta(chave)),
        transporte=httpx.MockTransport(fcm),
        relogio=lambda: agora[0],
    )
    await push.enviar(_mensagem())
    await push.enviar(_mensagem())
    assert fcm.tokens_emitidos == 1
    agora[0] += 3599 - 30  # a menos de 1 min do fim: renova
    await push.enviar(_mensagem())
    assert fcm.tokens_emitidos == 2


async def test_unregistered_e_token_invalido(push: PushFcm, fcm: Fcm) -> None:
    fcm.respostas_envio.append(_erro_fcm(404, "NOT_FOUND", "UNREGISTERED"))
    with pytest.raises(TokenPushInvalido):
        await push.enviar(_mensagem())


async def test_404_sem_unregistered_nao_apaga_dispositivos(push: PushFcm, fcm: Fcm) -> None:
    # Ex.: id do projeto errado. Não se apagam os telemóveis todos por engano.
    fcm.respostas_envio.append(_erro_fcm(404, "NOT_FOUND"))
    with pytest.raises(ErroFcm):
        await push.enviar(_mensagem())


@pytest.mark.parametrize("estado", [429, 500, 503])
async def test_falhas_transitorias_voltam_a_tentar(push: PushFcm, fcm: Fcm, estado: int) -> None:
    fcm.respostas_envio.append(_erro_fcm(estado, "UNAVAILABLE"))
    with pytest.raises(ErroFcm):
        await push.enviar(_mensagem())


async def test_401_renova_o_token_uma_vez(push: PushFcm, fcm: Fcm) -> None:
    fcm.respostas_envio.append(_erro_fcm(401, "UNAUTHENTICATED"))
    await push.enviar(_mensagem())
    assert fcm.tokens_emitidos == 2
    assert [e.headers["authorization"] for e in fcm.envios()] == [
        "Bearer ya29.t1",
        "Bearer ya29.t2",
    ]


async def test_credenciais_recusadas_deixam_o_canal_indisponivel(push: PushFcm, fcm: Fcm) -> None:
    fcm.resposta_token = httpx.Response(400, json={"error": "invalid_grant"})
    with pytest.raises(CanalIndisponivel):
        await push.enviar(_mensagem())


async def test_sem_permissao_no_projeto_deixa_o_canal_indisponivel(push: PushFcm, fcm: Fcm) -> None:
    fcm.respostas_envio.append(_erro_fcm(403, "PERMISSION_DENIED"))
    with pytest.raises(CanalIndisponivel):
        await push.enviar(_mensagem())


def test_nao_regista_o_token_nem_o_texto(
    push: PushFcm, fcm: Fcm, caplog: pytest.LogCaptureFixture
) -> None:
    import asyncio

    fcm.respostas_envio.append(_erro_fcm(500, "INTERNAL"))
    with pytest.raises(ErroFcm):
        asyncio.run(push.enviar(_mensagem()))
    texto = caplog.text + "".join(str(r.__dict__) for r in caplog.records)
    assert "token-do-telemovel" not in texto
    assert "Kixikila cancelada" not in texto


# --- conta de serviço --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "alteracao",
    [
        {"type": "authorized_user"},
        {"token_uri": "https://atacante.example/token"},
        {"project_id": "Projeto Inválido!"},
        {"client_email": ""},
    ],
)
def test_conta_de_servico_invalida(chave: rsa.RSAPrivateKey, alteracao: dict[str, str]) -> None:
    with pytest.raises(ValueError, match=r"FCM|Firebase|token_uri"):
        ContaServicoFcm.de_json(_json_conta(chave, **alteracao))


def test_chave_privada_fora_do_repr(chave: rsa.RSAPrivateKey) -> None:
    conta = ContaServicoFcm.de_json(_json_conta(chave), projeto_id="outro-projeto-1")
    assert conta.projeto_id == "outro-projeto-1"
    assert "PRIVATE KEY" not in repr(conta)


# --- escolha do driver ------------------------------------------------------------------------


@pytest.fixture
def ambiente_limpo(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    for nome in (
        "KIXI_PUSH_DRIVER",
        "KIXI_FCM_PROJETO_ID",
        "KIXI_FCM_CONTA_SERVICO",
        "KIXI_FCM_CONTA_SERVICO_FICHEIRO",
    ):
        monkeypatch.delenv(nome, raising=False)
    get_settings.cache_clear()
    canais._push_fcm.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()
    canais._push_fcm.cache_clear()


def test_sem_driver_fcm_fica_como_antes(ambiente_limpo: pytest.MonkeyPatch) -> None:
    assert isinstance(canais.emissor_push(), PushNenhum)


def test_fcm_sem_credenciais_fica_indisponivel(ambiente_limpo: pytest.MonkeyPatch) -> None:
    ambiente_limpo.setenv("KIXI_PUSH_DRIVER", "fcm")
    assert isinstance(canais.emissor_push(), PushNenhum)


def test_fcm_com_credenciais(
    ambiente_limpo: pytest.MonkeyPatch, chave: rsa.RSAPrivateKey, tmp_path: Any
) -> None:
    ficheiro = tmp_path / "conta.json"
    ficheiro.write_text(_json_conta(chave), encoding="utf-8")
    ambiente_limpo.setenv("KIXI_PUSH_DRIVER", "fcm")
    ambiente_limpo.setenv("KIXI_FCM_CONTA_SERVICO_FICHEIRO", str(ficheiro))
    emissor = canais.emissor_push()
    assert isinstance(emissor, PushFcm)
    assert canais.emissor_push() is emissor  # um por processo (guarda o token de acesso)
