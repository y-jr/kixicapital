"""Operadores e bancos com quatro olhos no backoffice (RF-BKO-07, RF-BKO-03): propostas,
aprovação com TOTP, convite por e-mail, desativação com sessões terminadas e bancos.

Criar, promover ou reativar uma conta da Kixi aprova-o o Compliance (revisão A2).

TC-19 (2FA de operadores) continua em `test_login_api.py`; aqui o operador convidado só entra
depois de configurar a aplicação autenticadora. Cada teste tem a sua BD.
"""

import re
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import httpx
import pyotp
import pytest
from apoio import PALAVRA_PASSE, cab, criar_banco, operador, sessoes
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.security import Papel
from kixi.modules.identidade import service as identidade
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration

PROPOSTAS = "/api/v1/admin/propostas"
NOVA_PALAVRA_PASSE = "palavra-passe-do-convite-2026"


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado


@pytest.fixture
async def ana(engine: AsyncEngine) -> dict[str, str]:
    return await operador(engine, Papel.KIXI_OPERADOR)


@pytest.fixture
async def bruno(engine: AsyncEngine) -> dict[str, str]:
    return await operador(engine, Papel.KIXI_OPERADOR)


@pytest.fixture
async def clara(engine: AsyncEngine) -> dict[str, str]:
    """Compliance: aprova criar, promover ou reativar contas da Kixi (revisão A2)."""
    return await operador(engine, Papel.KIXI_COMPLIANCE)


async def _propor(
    api: httpx.AsyncClient,
    quem: dict[str, str],
    tipo: str,
    alvo_id: str | None = None,
    dados: dict[str, Any] | None = None,
) -> httpx.Response:
    return await api.post(
        PROPOSTAS,
        headers=cab(quem),
        json={
            "tipo": tipo,
            "alvo_id": alvo_id,
            "dados": dados or {},
            "motivo": "Pedido da equipa.",
        },
    )


@pytest.fixture(autouse=True)
def _relogio(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cada código TOTP só serve uma vez: o relógio do serviço avança um passo (30 s) a cada
    aprovação, como entre duas aprovações reais."""
    from datetime import UTC, datetime

    agora = [datetime.now(UTC)]
    monkeypatch.setattr(identidade, "_agora", lambda: agora[0])
    _RELOGIO.clear()
    _RELOGIO.append(agora)


_RELOGIO: list[list[Any]] = []


def _codigo(segredo: str) -> str:
    """Um código do passo seguinte, que nenhum pedido anterior usou."""
    agora = _RELOGIO[0]
    agora[0] += timedelta(seconds=31)
    return pyotp.TOTP(segredo).at(agora[0])


async def _aprovar(api: httpx.AsyncClient, quem: dict[str, str], ident: str) -> httpx.Response:
    return await api.post(
        f"{PROPOSTAS}/{ident}/aprovar",
        headers=cab(quem),
        json={"codigo_totp": _codigo(quem["totp"])},
    )


def _token_do_convite(mensageiro: MensageiroMemoria, email: str) -> str:
    [mensagem] = [m for m in mensageiro.enviadas if m.canal == "email" and m.destino == email][-1:]
    encontrado = re.search(r"/convite#token=([\w-]+)", mensagem.texto)
    assert encontrado, mensagem.texto
    return encontrado.group(1)


async def _operadores(api: httpx.AsyncClient, quem: dict[str, str]) -> dict[str, dict[str, Any]]:
    r = await api.get("/api/v1/admin/operadores", headers=cab(quem))
    assert r.status_code == 200, r.text
    return {o["email"]: o for o in r.json()}


async def _login(
    api: httpx.AsyncClient, email: str, palavra_passe: str, codigo: str
) -> httpx.Response:
    return await api.post(
        "/api/v1/auth/operador/login",
        json={"email": email, "palavra_passe": palavra_passe, "codigo_totp": codigo},
    )


async def test_rf_bko_07_criar_operador_com_quatro_olhos_e_convite(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    ana: dict[str, str],
    bruno: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    banco = await criar_banco(engine)
    dados = {
        "nome_operador": "  Carlos   Mendes ",
        "email": "Carlos.Mendes@Banco.ao",
        "papel": "banco_analista",
        "banco_id": str(banco["id"]),
    }
    r = await _propor(api, ana, "criar_operador", dados=dados)
    assert r.status_code == 201, r.text
    ident = r.json()["id"]
    assert (await _propor(api, bruno, "criar_operador", dados=dados)).status_code == 409

    r = await _aprovar(api, ana, ident)
    assert (r.status_code, r.json()["code"]) == (403, "quatro_olhos")
    r = await _aprovar(api, bruno, ident)
    assert r.status_code == 204, r.text

    email = "carlos.mendes@banco.ao"
    carlos = (await _operadores(api, ana))[email]
    assert carlos["nome"] == "Carlos Mendes"
    assert (carlos["estado"], carlos["banco"]) == ("convidado", banco["codigo"])
    assert carlos["convite_expira_em"] is not None

    token = _token_do_convite(mensageiro, email)
    convite = await api.post("/api/v1/auth/convite/abrir", json={"token": token})
    assert convite.status_code == 200, convite.text
    assert convite.json()["email"] == email
    segredo = pyotp.parse_uri(convite.json()["otpauth_uri"]).secret
    # Até aceitar, não entra (nenhuma palavra-passe serve).
    r = await _login(api, email, NOVA_PALAVRA_PASSE, _codigo(segredo))
    assert r.status_code == 401

    aceitar = {"token": token, "palavra_passe": NOVA_PALAVRA_PASSE}
    r = await api.post("/api/v1/auth/convite/aceitar", json={**aceitar, "codigo_totp": "000000"})
    assert (r.status_code, r.json()["code"]) == (400, "codigo_invalido")
    r = await api.post(
        "/api/v1/auth/convite/aceitar",
        json={**aceitar, "palavra_passe": "curta", "codigo_totp": _codigo(segredo)},
    )
    assert (r.status_code, r.json()["code"]) == (422, "palavra_passe_fraca")
    r = await api.post(
        "/api/v1/auth/convite/aceitar", json={**aceitar, "codigo_totp": _codigo(segredo)}
    )
    assert r.status_code == 204, r.text
    # O convite só serve uma vez.
    assert (await api.post("/api/v1/auth/convite/abrir", json={"token": token})).status_code == 400

    # Entra no passo TOTP seguinte (o do convite não serve outra vez).
    r = await _login(api, email, NOVA_PALAVRA_PASSE, _codigo(segredo))
    assert r.status_code == 200, r.text
    assert (await _operadores(api, ana))[email]["estado"] == "ativo"


async def test_rf_bko_07_ninguem_altera_a_propria_conta(
    api: httpx.AsyncClient, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    r = await _propor(api, ana, "mudar_papel_operador", ana["id"], {"papel": "kixi_financeiro"})
    assert (r.status_code, r.json()["code"]) == (403, "propria_conta")
    # Bruno propõe uma alteração a Ana: Ana não a pode aprovar (nem é quatro olhos).
    ident = (
        await _propor(api, bruno, "mudar_papel_operador", ana["id"], {"papel": "kixi_financeiro"})
    ).json()["id"]
    r = await _aprovar(api, ana, ident)
    assert (r.status_code, r.json()["code"]) == (403, "propria_conta")


async def test_rf_bko_07_desativar_termina_as_sessoes(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    ana: dict[str, str],
    bruno: dict[str, str],
    clara: dict[str, str],
) -> None:
    carla = await operador(engine, Papel.KIXI_FINANCEIRO)
    r = await _login(api, carla["email"], PALAVRA_PASSE, _codigo(carla["totp"]))
    assert r.status_code == 200, r.text
    sessao_carla = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await api.get("/api/v1/admin/painel", headers=sessao_carla)).status_code == 200

    ident = (await _propor(api, ana, "desativar_operador", carla["id"])).json()["id"]
    assert (await _aprovar(api, bruno, ident)).status_code == 204

    assert (await api.get("/api/v1/admin/painel", headers=sessao_carla)).status_code == 401
    assert (await _operadores(api, ana))[carla["email"]]["estado"] == "inativo"
    r = await _propor(api, ana, "desativar_operador", carla["id"])
    assert (r.status_code, r.json()["code"]) == (409, "ja_inativo")

    # Revisão M1: volta com credenciais novas e um convite; as antigas já não entram.
    ident = (await _propor(api, ana, "reativar_operador", carla["id"])).json()["id"]
    assert (await _aprovar(api, clara, ident)).status_code == 204
    assert (await _operadores(api, ana))[carla["email"]]["estado"] == "convidado"
    assert _token_do_convite(mensageiro, carla["email"])
    r = await _login(api, carla["email"], PALAVRA_PASSE, _codigo(carla["totp"]))
    assert r.status_code == 401


async def test_rf_bko_07_mudar_papel_e_repor_acesso(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    ana: dict[str, str],
    bruno: dict[str, str],
    clara: dict[str, str],
) -> None:
    carla = await operador(engine, Papel.KIXI_FINANCEIRO)
    r = await _propor(api, ana, "mudar_papel_operador", carla["id"], {"papel": "banco_analista"})
    assert (r.status_code, r.json()["code"]) == (422, "banco_obrigatorio")
    ident = (
        await _propor(api, ana, "mudar_papel_operador", carla["id"], {"papel": "kixi_compliance"})
    ).json()["id"]
    assert (await _aprovar(api, clara, ident)).status_code == 204
    assert (await _operadores(api, ana))[carla["email"]]["papel"] == "kixi_compliance"

    ident = (await _propor(api, ana, "repor_acesso_operador", carla["id"])).json()["id"]
    assert (await _aprovar(api, bruno, ident)).status_code == 204
    assert (await _operadores(api, ana))[carla["email"]]["estado"] == "convidado"
    assert _token_do_convite(mensageiro, carla["email"])
    # A palavra-passe e o TOTP antigos deixam de servir.
    r = await _login(api, carla["email"], PALAVRA_PASSE, _codigo(carla["totp"]))
    assert r.status_code == 401


async def test_rf_bko_07_rejeitar_cancelar_e_decisao_imutavel(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    carla = await operador(engine, Papel.KIXI_FINANCEIRO)
    ident = (await _propor(api, ana, "desativar_operador", carla["id"])).json()["id"]
    r = await api.post(f"{PROPOSTAS}/{ident}/rejeitar", headers=cab(bruno), json={"nota": "Não."})
    assert r.status_code == 204
    ident2 = (await _propor(api, ana, "desativar_operador", carla["id"])).json()["id"]
    r = await api.post(f"{PROPOSTAS}/{ident2}/rejeitar", headers=cab(ana), json={"nota": "Engano"})
    assert r.status_code == 204

    propostas = (await api.get(PROPOSTAS, headers=cab(ana))).json()
    estados = {p["id"]: p["estado"] for p in propostas}
    assert (estados[ident], estados[ident2]) == ("rejeitada", "cancelada")
    assert (await _aprovar(api, bruno, ident)).json()["code"] == "ja_decidida"
    assert (await _operadores(api, ana))[carla["email"]]["estado"] == "ativo"

    async with sessoes(engine)() as s:
        with pytest.raises(Exception, match="imutável"):
            await s.execute(
                text("UPDATE proposta_admin SET estado = 'aprovada' WHERE id = :id"), {"id": ident}
            )
    async with sessoes(engine)() as s:
        with pytest.raises(Exception, match="não se apagam"):
            await s.execute(text("DELETE FROM proposta_admin WHERE id = :id"), {"id": ident})


async def test_rf_bko_07_so_o_operador_propoe(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str]
) -> None:
    compliance = await operador(engine, Papel.KIXI_COMPLIANCE)
    assert (await api.get(PROPOSTAS, headers=cab(compliance))).status_code == 200
    r = await _propor(api, compliance, "desativar_operador", ana["id"])
    assert r.status_code == 403
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    assert (await api.get(PROPOSTAS, headers=cab(financeiro))).status_code == 403


async def test_rf_bko_07_convite_anulado_depois_de_codigos_errados(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    ana: dict[str, str],
    clara: dict[str, str],
) -> None:
    dados = {
        "nome_operador": "Dora",
        "email": "dora@kixicapital.ao",
        "papel": "kixi_compliance",
        "banco_id": None,
    }
    ident = (await _propor(api, ana, "criar_operador", dados=dados)).json()["id"]
    assert (await _aprovar(api, clara, ident)).status_code == 204
    token = _token_do_convite(mensageiro, "dora@kixicapital.ao")
    assert "localhost:8082/convite#token=" in mensageiro.enviadas[-1].texto  # backoffice
    pedido = {"token": token, "palavra_passe": NOVA_PALAVRA_PASSE, "codigo_totp": "000000"}
    for _ in range(identidade.parametros_autenticacao().convite_max_tentativas):
        r = await api.post("/api/v1/auth/convite/aceitar", json=pedido)
        assert r.status_code == 400
    r = await api.post("/api/v1/auth/convite/abrir", json={"token": token})
    assert (r.status_code, r.json()["code"]) == (400, "ligacao_invalida")


async def test_rf_bko_03_bancos_com_quatro_olhos(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    custodia = await criar_banco(engine, custodia=True)
    novo = {
        "codigo": "bfa",
        "nome": "Banco de Fomento Angola",
        "dia_processamento_salarios": 25,
        "custodia_flg": False,
        "ativo": True,
    }
    r = await _propor(api, ana, "criar_banco", dados=novo)
    assert r.status_code == 201, r.text
    assert (await _aprovar(api, bruno, r.json()["id"])).status_code == 204
    bancos = {
        b["codigo"]: b for b in (await api.get("/api/v1/admin/bancos", headers=cab(ana))).json()
    }
    assert bancos["BFA"]["nome"] == "Banco de Fomento Angola"

    bfa = bancos["BFA"]["id"]
    r = await _propor(api, ana, "alterar_banco", bfa, {**novo, "codigo": "XYZ"})
    assert (r.status_code, r.json()["code"]) == (422, "codigo_imutavel")
    r = await _propor(api, ana, "alterar_banco", bfa, {**novo, "custodia_flg": True})
    assert (r.status_code, r.json()["code"]) == (409, "custodia_ocupada")
    assert custodia["codigo"] in r.json()["detail"]
    r = await _propor(api, ana, "criar_banco", dados={**novo, "nome": "Outro"})
    assert (r.status_code, r.json()["code"]) == (409, "codigo_em_uso")
    r = await _propor(
        api, ana, "criar_banco", dados={**novo, "codigo": "NOVO", "dia_processamento_salarios": 40}
    )
    assert (r.status_code, r.json()["code"]) == (422, "dia_invalido")

    ident = (
        await _propor(api, ana, "alterar_banco", bfa, {**novo, "dia_processamento_salarios": 20})
    ).json()["id"]
    assert (await _aprovar(api, bruno, ident)).status_code == 204
    bancos = {
        b["codigo"]: b for b in (await api.get("/api/v1/admin/bancos", headers=cab(ana))).json()
    }
    assert bancos["BFA"]["dia_processamento_salarios"] == 20


async def test_rf_bko_07_auditoria_sem_nome_nem_email_do_operador_proposto(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str]
) -> None:
    dados = {
        "nome_operador": "Eva Secreta",
        "email": "eva.secreta@kixicapital.ao",
        "papel": "kixi_compliance",
        "banco_id": None,
    }
    assert (await _propor(api, ana, "criar_operador", dados=dados)).status_code == 201
    async with sessoes(engine)() as s:
        registos = (
            (
                await s.execute(
                    text("SELECT depois::text FROM auditoria WHERE entidade = 'proposta_admin'")
                )
            )
            .scalars()
            .all()
        )
    assert registos
    assert not any("Eva" in r or "eva.secreta" in r for r in registos)


async def test_rf_bko_07_o_alvo_nao_veta_a_propria_desativacao(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    """Revisão A1: o alvo não rejeita uma proposta sobre si (nem a BD o aceita)."""
    ident = (await _propor(api, ana, "desativar_operador", bruno["id"])).json()["id"]
    r = await api.post(f"{PROPOSTAS}/{ident}/rejeitar", headers=cab(bruno), json={"nota": "Não"})
    assert (r.status_code, r.json()["code"]) == (403, "propria_conta")
    async with sessoes(engine)() as s:
        with pytest.raises(Exception, match="alvo_nao_decide"):
            await s.execute(
                text(
                    "UPDATE proposta_admin SET estado = 'rejeitada', decidido_por = alvo_id,"
                    " decidido_em = now() WHERE id = :id"
                ),
                {"id": ident},
            )


async def test_rf_bko_07_quem_propos_ja_nao_e_operador(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    """Revisão B2: a proposta de um operador entretanto desativado não se aprova."""
    carla = await operador(engine, Papel.KIXI_FINANCEIRO)
    ident = (await _propor(api, ana, "desativar_operador", carla["id"])).json()["id"]
    async with sessoes(engine)() as s:
        await s.execute(text("UPDATE operador SET ativo = false WHERE id = :id"), {"id": ana["id"]})
        await s.commit()
    r = await _aprovar(api, bruno, ident)
    assert (r.status_code, r.json()["code"]) == (409, "proponente_inativo")


async def test_rf_bko_03_banco_desativado_corta_os_seus_operadores(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    """Revisão M2: desativar um banco termina as sessões dos seus operadores e o login
    deixa de servir."""
    banco = await criar_banco(engine)
    analista = await operador(engine, Papel.BANCO_ANALISTA, banco["id"])
    r = await _login(api, analista["email"], PALAVRA_PASSE, _codigo(analista["totp"]))
    assert r.status_code == 200, r.text
    sessao = {"Authorization": f"Bearer {r.json()['access_token']}"}
    refresh = r.json()["refresh_token"]
    assert (await api.get("/api/v1/banco/validacoes", headers=sessao)).status_code == 200

    dados = {
        "codigo": banco["codigo"],
        "nome": "Banco Teste",
        "dia_processamento_salarios": 25,
        "custodia_flg": False,
        "ativo": False,
    }
    ident = (await _propor(api, ana, "alterar_banco", str(banco["id"]), dados)).json()["id"]
    assert (await _aprovar(api, bruno, ident)).status_code == 204

    assert (await api.get("/api/v1/banco/validacoes", headers=sessao)).status_code == 401
    r = await api.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 401
    r = await _login(api, analista["email"], PALAVRA_PASSE, _codigo(analista["totp"]))
    assert r.status_code == 401


async def test_rf_bko_07_cada_abertura_do_convite_gera_outro_segredo(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    ana: dict[str, str],
    clara: dict[str, str],
) -> None:
    """Revisão B1: um segredo visto antes (ligação reencaminhada) deixa de servir."""
    dados = {
        "nome_operador": "Filipa",
        "email": "filipa@kixicapital.ao",
        "papel": "kixi_compliance",
        "banco_id": None,
    }
    ident = (await _propor(api, ana, "criar_operador", dados=dados)).json()["id"]
    assert (await _aprovar(api, clara, ident)).status_code == 204
    token = _token_do_convite(mensageiro, "filipa@kixicapital.ao")

    def segredo(r: httpx.Response) -> str:
        return pyotp.parse_uri(r.json()["otpauth_uri"]).secret

    primeiro = segredo(await api.post("/api/v1/auth/convite/abrir", json={"token": token}))
    segundo = segredo(await api.post("/api/v1/auth/convite/abrir", json={"token": token}))
    assert primeiro != segundo
    pedido = {"token": token, "palavra_passe": NOVA_PALAVRA_PASSE}
    r = await api.post(
        "/api/v1/auth/convite/aceitar", json={**pedido, "codigo_totp": _codigo(primeiro)}
    )
    assert (r.status_code, r.json()["code"]) == (400, "codigo_invalido")
    r = await api.post(
        "/api/v1/auth/convite/aceitar", json={**pedido, "codigo_totp": _codigo(segundo)}
    )
    assert r.status_code == 204, r.text


async def test_rf_bko_03_uma_so_custodia_tambem_na_bd(engine: AsyncEngine) -> None:
    """Revisão B4: duas aprovações em simultâneo passavam ambas a validação."""
    await criar_banco(engine, custodia=True)
    with pytest.raises(Exception, match="ux_banco_custodia_flg"):
        await criar_banco(engine, custodia=True)


async def test_rf_bko_07_contas_kixi_aprovadas_pelo_compliance(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    ana: dict[str, str],
    bruno: dict[str, str],
    clara: dict[str, str],
) -> None:
    """Revisão A2: dois Operadores Kixi não criam, promovem nem reativam contas da Kixi
    sozinhos; aprova-o o Compliance. O resto continua com outro Operador, e o Compliance
    não o aprova nem o rejeita. A BD também o garante."""
    dados = {
        "nome_operador": "Gil",
        "email": "gil@kixicapital.ao",
        "papel": "kixi_financeiro",
        "banco_id": None,
    }
    criar = (await _propor(api, ana, "criar_operador", dados=dados)).json()["id"]
    banco = await criar_banco(engine)
    carla = await operador(engine, Papel.BANCO_ANALISTA, banco["id"])
    desativar = (await _propor(api, ana, "desativar_operador", carla["id"])).json()["id"]

    propostas = {p["id"]: p for p in (await api.get(PROPOSTAS, headers=cab(clara))).json()}
    assert propostas[criar]["exige_compliance"] is True
    assert propostas[desativar]["exige_compliance"] is False

    r = await _aprovar(api, bruno, criar)
    assert (r.status_code, r.json()["code"]) == (403, "exige_compliance")
    r = await _aprovar(api, clara, desativar)
    assert (r.status_code, r.json()["code"]) == (403, "exige_operador")
    r = await api.post(
        f"{PROPOSTAS}/{desativar}/rejeitar", headers=cab(clara), json={"nota": "Não"}
    )
    assert (r.status_code, r.json()["code"]) == (403, "exige_operador")

    # Na BD: um Operador Kixi não fica como quem aprovou a criação de uma conta Kixi.
    async with sessoes(engine)() as s:
        with pytest.raises(Exception, match="não pode ser aprovada"):
            await s.execute(
                text(
                    "UPDATE proposta_admin SET estado = 'aprovada', decidido_por = :quem,"
                    " decidido_em = now() WHERE id = :id"
                ),
                {"id": criar, "quem": bruno["id"]},
            )

    assert (await _aprovar(api, clara, criar)).status_code == 204
    assert (await _aprovar(api, bruno, desativar)).status_code == 204
    operadores = await _operadores(api, ana)
    assert operadores["gil@kixicapital.ao"]["papel"] == "kixi_financeiro"
    assert operadores[carla["email"]]["estado"] == "inativo"

    # O Compliance rejeita o que lhe cabe aprovar (aqui, reativar um Operador Kixi).
    async with sessoes(engine)() as s:
        await s.execute(
            text("UPDATE operador SET ativo = false WHERE id = :id"), {"id": bruno["id"]}
        )
        await s.commit()
    reativar = (await _propor(api, ana, "reativar_operador", bruno["id"])).json()["id"]
    r = await api.post(
        f"{PROPOSTAS}/{reativar}/rejeitar", headers=cab(clara), json={"nota": "Sem motivo."}
    )
    assert r.status_code == 204, r.text
