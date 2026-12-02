"""Notificações (RF-NOT-01 a 03, ecrãs 15 e 16, Lei 22/11), sobre a BD real.

- outbox: gravada na transação do evento; o worker envia depois; idempotente; 5
  tentativas e `falhou`; silêncio noturno dos SMS;
- preferências: desligar suprime o opcional, nunca o obrigatório;
- caixa: cursor, não lidas e isolamento (IDOR); dispositivos de push;
- nenhum dado pessoal na tabela, na auditoria nem nos logs;
- eventos ligados: validação, aprovação, rejeição, sorteio, ativação, cancelamento,
  expiração e aviso prévio do débito.

Cada teste tem a sua BD: o worker trata todas as notificações pendentes.
"""

import itertools
import logging
import re
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from apoio import (
    PALAVRA_PASSE,
    cab,
    candidatar,
    codigo_sms,
    correr,
    criar_banco,
    kixikila_ativa,
    kixikila_publicada,
    operador,
    participante_com_sessao,
    sessoes,
    validar,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.security import Papel
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.notificacoes import service as notificacoes
from kixi.modules.notificacoes.service import MensageiroMemoria, PushMemoria

pytestmark = pytest.mark.integration

LUANDA = ZoneInfo("Africa/Luanda")


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado


def _as_10h(dias: int = 1) -> datetime:
    """Um instante de dia em Luanda, no futuro (fora do silêncio noturno)."""
    amanha = datetime.now(LUANDA) + timedelta(days=dias)
    return amanha.replace(hour=10, minute=0, second=0, microsecond=0)


async def _linhas(engine: AsyncEngine, utilizador: str, evento: str | None = None) -> list[Any]:
    async with engine.connect() as conn:
        return list(
            (
                await conn.execute(
                    text(
                        "SELECT evento, canal, estado, tentativas, erro, parametros::text AS p,"
                        " proxima_tentativa_em, referencia FROM notificacao"
                        " WHERE utilizador_id = :u AND (CAST(:e AS text) IS NULL OR evento = :e)"
                        " ORDER BY id"
                    ),
                    {"u": utilizador, "e": evento},
                )
            ).all()
        )


async def _enviar(
    engine: AsyncEngine, mensageiro: MensageiroMemoria, agora: datetime, push: Any = None
) -> Any:
    async def caso(session: Any) -> Any:
        return await notificacoes.enviar_pendentes(
            session, mensageiro=mensageiro, push=push or PushMemoria(), agora=agora
        )

    return await correr(engine, caso)


async def _verificar_email(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, p: dict[str, Any]
) -> None:
    [ligacao] = [
        m
        for m in mensageiro.enviadas
        if m.canal == "email" and m.destino == p["email"].lower() and "#token=" in m.texto
    ]
    token = re.search(r"#token=([\w-]+)", ligacao.texto)
    assert token
    r = await api.post("/api/v1/auth/email/verificar", json={"token": token.group(1)})
    assert r.status_code == 204, r.text


@pytest.fixture
async def banco(engine: AsyncEngine) -> dict[str, Any]:
    return await criar_banco(engine, nome="BAI")


@pytest.fixture
async def analista(engine: AsyncEngine, banco: dict[str, Any]) -> dict[str, str]:
    return await operador(engine, Papel.BANCO_ANALISTA, banco["id"])


@pytest.fixture
async def participante(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    banco: dict[str, Any],
    analista: dict[str, str],
) -> dict[str, Any]:
    p = await participante_com_sessao(api, mensageiro, banco["id"])
    await _verificar_email(api, mensageiro, p)
    await validar(api, analista, p)
    mensageiro.enviadas.clear()
    return p


# --- Outbox ------------------------------------------------------------------------------------


async def test_validacao_vai_para_o_outbox_e_o_worker_envia_uma_vez(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    """RF-ONB-05: a decisão do banco grava as notificações na mesma transação (sem envio
    imediato); o worker envia-as depois. Reexecutar não duplica."""
    linhas = await _linhas(engine, participante["id"], "validacao_aprovada")
    assert {(n.canal, n.estado) for n in linhas} == {
        ("sms", "pendente"),
        ("email", "pendente"),
        ("inapp", "enviada"),  # a caixa não tem envio
    }  # sem push: não há telemóvel registado
    assert mensageiro.enviadas == []

    resultado = await _enviar(engine, mensageiro, _as_10h())
    assert (resultado.enviadas, resultado.falhadas) == (2, 0)
    [sms] = [m for m in mensageiro.enviadas if m.canal == "sms"]
    assert sms.destino == "+244" + participante["telefone"].replace(" ", "")
    assert "BAI validou a tua conta" in sms.texto
    [email] = [m for m in mensageiro.enviadas if m.canal == "email"]
    assert email.destino == participante["email"].lower()

    # Outra vez: nada (o worker) e 0 novas (o evento repetido).
    assert (await _enviar(engine, mensageiro, _as_10h())).enviadas == 0
    assert len(mensageiro.enviadas) == 2
    referencia = linhas[0].referencia

    async def repetir(session: Any) -> int:
        criadas = await notificacoes.notificar(
            session,
            "validacao_aprovada",
            utilizador_id=uuid.UUID(participante["id"]),
            referencia=referencia,
            dados={"banco": "BAI"},
        )
        await session.commit()
        return criadas

    assert await correr(engine, repetir) == 0
    estados = {n.canal: n.estado for n in await _linhas(engine, participante["id"])}
    assert estados == {"sms": "enviada", "email": "enviada", "inapp": "enviada"}


async def test_cinco_tentativas_com_espera_e_depois_falhou(
    engine: AsyncEngine, participante: dict[str, Any]
) -> None:
    falha = MensageiroMemoria(falhar=True)
    agora = _as_10h()
    proximas = []
    for _ in range(5):
        await _enviar(engine, falha, agora)
        [sms] = [n for n in await _linhas(engine, participante["id"]) if n.canal == "sms"]
        proximas.append(sms.proxima_tentativa_em)
        agora = max(agora, sms.proxima_tentativa_em) + timedelta(seconds=1)
        if agora.astimezone(LUANDA).hour >= 21:  # fica de dia (silêncio noturno)
            agora = _as_10h(2)
    [sms] = [n for n in await _linhas(engine, participante["id"]) if n.canal == "sms"]
    assert (sms.estado, sms.tentativas, sms.erro) == ("falhou", 5, "OSError")
    esperas = [(b - a).total_seconds() for a, b in itertools.pairwise(proximas)]
    assert esperas[1] > esperas[0] > 0  # exponencial
    # Já não se tenta mais.
    assert (await _enviar(engine, MensageiroMemoria(), agora + timedelta(days=1))).enviadas == 0


async def test_sms_a_noite_fica_para_as_8h_e_o_email_sai(
    engine: AsyncEngine, participante: dict[str, Any]
) -> None:
    mensageiro = MensageiroMemoria()
    noite = _as_10h().replace(hour=22)
    resultado = await _enviar(engine, mensageiro, noite)
    assert [m.canal for m in mensageiro.enviadas] == ["email"]
    assert resultado.adiadas == 1
    [sms] = [n for n in await _linhas(engine, participante["id"]) if n.canal == "sms"]
    assert sms.estado == "pendente"
    assert sms.proxima_tentativa_em == (noite + timedelta(days=1)).replace(hour=8)
    await _enviar(engine, mensageiro, (noite + timedelta(days=1)).replace(hour=8))
    assert [m.canal for m in mensageiro.enviadas] == ["email", "sms"]


async def test_sem_dados_pessoais_na_tabela_na_auditoria_nem_nos_logs(
    engine: AsyncEngine,
    participante: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    await _enviar(engine, MensageiroMemoria(), _as_10h())
    async with engine.connect() as conn:
        tabela = (
            await conn.execute(
                text("SELECT string_agg(row_to_json(n)::text, '') FROM notificacao n")
            )
        ).scalar_one()
        auditoria = (
            await conn.execute(
                text(
                    "SELECT string_agg(coalesce(depois::text, '') || coalesce(antes::text, ''),"
                    " '') FROM auditoria WHERE entidade = 'notificacao'"
                )
            )
        ).scalar_one()
    telefone = participante["telefone"].replace(" ", "")[-9:]
    pessoais = [
        telefone,
        participante["email"].lower(),
        participante["nome_completo"],
        participante["bilhete_identidade"],
        participante["numero_conta"].replace(" ", "")[-12:],
    ]
    # M1 (revisão S5): nem os parâmetros (o nome do banco, a referência da kixikila, os
    # valores) ficam na auditoria, só ids, evento, canal e estado.
    assert '"parametros": "[omitido]"' in (auditoria or "")
    assert "BAI" not in (auditoria or "")
    registos = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    for dado in pessoais:
        assert dado not in tabela
        assert dado not in (auditoria or "")
        assert dado not in registos
    # O log leva o modelo, o canal e o id.
    assert {getattr(r, "evento", None) for r in caplog.records} >= {"validacao_aprovada"}


# --- RF-NOT-03: preferências -------------------------------------------------------------------


async def test_preferencias_suprimem_o_opcional_nunca_o_obrigatorio(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    participante: dict[str, Any],
    banco: dict[str, Any],
) -> None:
    r = await api.get("/api/v1/me/notificacoes/preferencias", headers=cab(participante))
    corpo = r.json()
    assert (corpo["sms_debitos_recebimentos"], corpo["novas_kixikilas"]) == (True, False)
    assert set(corpo["obrigatorias"]) == {"seguranca", "debito", "mandato", "falha", "cancelamento"}

    # Opt-in desligado: uma kixikila nova não gera nada para ele.
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    await kixikila_publicada(api, criador, publicador, banco["id"])
    assert await _linhas(engine, participante["id"], "kixikila_publicada") == []

    r = await api.put(
        "/api/v1/me/notificacoes/preferencias",
        headers=cab(participante),
        json={"sms_debitos_recebimentos": False, "novas_kixikilas": True},
    )
    assert r.status_code == 200, r.text
    k = await kixikila_publicada(api, criador, publicador, banco["id"])
    [alerta] = await _linhas(engine, participante["id"], "kixikila_publicada")
    assert (alerta.canal, alerta.referencia) == ("inapp", k["id"])  # push só com telemóvel

    eu = uuid.UUID(participante["id"])

    async def avisos(session: Any) -> None:
        dados = {"referencia": "K-1", "kixikila_id": uuid.uuid4()}
        await notificacoes.notificar(
            session, "aviso_debito", utilizador_id=eu, referencia="c1", dados=dados
        )
        await notificacoes.notificar(
            session, "kixikila_cancelada", utilizador_id=eu, referencia="p1", dados=dados
        )
        await session.commit()

    await correr(engine, avisos)
    # O débito é obrigatório: sem o SMS (desligado), mas por e-mail e na app.
    debito = {n.canal for n in await _linhas(engine, participante["id"], "aviso_debito")}
    assert debito == {"email", "inapp"}
    # O cancelamento é obrigatório e o SMS dele não se desliga.
    cancelada = {n.canal for n in await _linhas(engine, participante["id"], "kixikila_cancelada")}
    assert cancelada == {"sms", "email", "inapp"}


# --- Caixa (ecrã 15) e isolamento ------------------------------------------------------------


async def test_caixa_com_cursor_nao_lidas_e_isolamento(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
    banco: dict[str, Any],
    analista: dict[str, str],
) -> None:
    outro = await participante_com_sessao(api, mensageiro, banco["id"])
    await validar(api, analista, outro)
    eu = uuid.UUID(participante["id"])

    async def muitas(session: Any) -> None:
        for _ in range(34):
            await notificacoes.notificar(
                session,
                "candidatura_expirada",
                utilizador_id=eu,
                referencia=str(uuid.uuid4()),
                dados={"referencia": "K-9"},
            )
        await session.commit()

    await correr(engine, muitas)  # + a da validação = 35 na caixa
    r = await api.get("/api/v1/me/notificacoes", headers=cab(participante))
    pagina = r.json()
    assert (len(pagina["itens"]), pagina["nao_lidas"]) == (30, 35)
    assert pagina["proximo_cursor"]
    ids = [i["id"] for i in pagina["itens"]]
    assert ids == sorted(ids, reverse=True)  # mais recentes primeiro (UUIDv7)
    r = await api.get(
        "/api/v1/me/notificacoes",
        headers=cab(participante),
        params={"cursor": pagina["proximo_cursor"]},
    )
    resto = r.json()
    assert len(resto["itens"]) == 5 and resto["proximo_cursor"] is None
    assert resto["itens"][-1]["titulo"] == "Conta validada pelo BAI"

    # O outro só vê as dele e não mexe nas minhas (404, IDOR).
    dele = (await api.get("/api/v1/me/notificacoes", headers=cab(outro))).json()
    assert not set(ids) & {i["id"] for i in dele["itens"]}
    r = await api.post(f"/api/v1/me/notificacoes/{ids[0]}/lida", headers=cab(outro))
    assert r.status_code == 404
    r = await api.get(
        "/api/v1/me/notificacoes", headers=cab(participante), params={"cursor": "x" * 22 + "!"}
    )
    assert r.json()["code"] == "cursor_invalido"

    assert (
        await api.post(f"/api/v1/me/notificacoes/{ids[0]}/lida", headers=cab(participante))
    ).status_code == 204
    contagem = await api.get("/api/v1/me/notificacoes/nao-lidas", headers=cab(participante))
    assert contagem.json() == {"nao_lidas": 34}
    r = await api.post("/api/v1/me/notificacoes/lidas", headers=cab(participante))
    assert r.json() == {"marcadas": 34}
    contagem = await api.get("/api/v1/me/notificacoes/nao-lidas", headers=cab(participante))
    assert contagem.json() == {"nao_lidas": 0}
    assert (await api.get("/api/v1/me/notificacoes/nao-lidas", headers=cab(outro))).json()[
        "nao_lidas"
    ] == 1


# --- RF-NOT-02: dispositivos -------------------------------------------------------------------


async def test_dispositivo_cifrado_unico_e_isolado(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
    banco: dict[str, Any],
) -> None:
    token = "fcm:" + "A1b2C3d4" * 20
    pedido = {"token": token, "plataforma": "android"}
    r = await api.post("/api/v1/me/dispositivos", headers=cab(participante), json=pedido)
    assert r.status_code == 201, r.text
    meu = r.json()
    assert "token" not in meu
    de_novo = await api.post("/api/v1/me/dispositivos", headers=cab(participante), json=pedido)
    assert de_novo.json()["id"] == meu["id"]

    async with engine.connect() as conn:
        guardado = (
            await conn.execute(
                text("SELECT token_cifrado, token_hash FROM dispositivo WHERE id = :i"),
                {"i": meu["id"]},
            )
        ).one()
        auditoria = (
            await conn.execute(
                text(
                    "SELECT string_agg(depois::text, '') FROM auditoria"
                    " WHERE entidade = 'dispositivo'"
                )
            )
        ).scalar_one()
    assert token.encode() not in bytes(guardado.token_cifrado)
    assert token not in guardado.token_hash and token not in (auditoria or "")

    # Com telemóvel, os avisos passam a ir também por push (sem valores nem contas).
    eu = uuid.UUID(participante["id"])

    async def aviso(session: Any) -> None:
        await notificacoes.notificar(
            session,
            "aviso_debito",
            utilizador_id=eu,
            referencia="ciclo-x",
            dados={"referencia": "K-7", "valor": 15_000_000, "data": "2026-12-18"},
        )
        await session.commit()

    await correr(engine, aviso)
    push = PushMemoria()
    await _enviar(engine, MensageiroMemoria(), _as_10h(), push)
    [enviado] = push.enviadas
    assert enviado.token == token
    assert "Kz" not in enviado.titulo + enviado.corpo and "150" not in enviado.titulo

    # B1 (revisão S5): outra pessoa no mesmo telemóvel não fica com o token em silêncio.
    outro = await participante_com_sessao(api, mensageiro, banco["id"])
    r = await api.delete(f"/api/v1/me/dispositivos/{meu['id']}", headers=cab(outro))
    assert r.status_code == 404
    r = await api.post("/api/v1/me/dispositivos", headers=cab(outro), json=pedido)
    assert (r.status_code, r.json()["code"]) == (409, "dispositivo_de_outra_conta")
    assert (
        await api.delete(f"/api/v1/me/dispositivos/{meu['id']}", headers=cab(participante))
    ).status_code == 204
    r = await api.post("/api/v1/me/dispositivos", headers=cab(outro), json=pedido)
    assert r.status_code == 201 and r.json()["id"] != meu["id"]


async def _entrar(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, p: dict[str, Any]
) -> dict[str, str]:
    """Uma sessão nova (login + 2FA): o token de acesso e o refresh, para o logout."""
    desafio = (
        await api.post(
            "/api/v1/auth/login",
            json={"identificador": p["email"], "palavra_passe": PALAVRA_PASSE},
        )
    ).json()["desafio_id"]
    tokens = (
        await api.post(
            "/api/v1/auth/2fa", json={"desafio_id": desafio, "codigo": codigo_sms(mensageiro)}
        )
    ).json()
    return {
        "Authorization": f"Bearer {tokens['access_token']}",
        "refresh_token": tokens["refresh_token"],
    }


async def test_logout_apaga_os_dispositivos_dessa_sessao(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
    banco: dict[str, Any],
) -> None:
    """B1: o telemóvel fica ligado à sessão em que foi registado; o logout (e a recuperação
    da palavra-passe, que revoga as sessões) apaga-o, e o token fica livre para outra conta.
    O dispositivo de outra sessão do mesmo participante fica."""
    telemovel = await _entrar(api, mensageiro, participante)
    tablet = await _entrar(api, mensageiro, participante)
    pedido = {"token": "fcm:" + "Zz9" * 30, "plataforma": "android"}
    r = await api.post("/api/v1/me/dispositivos", headers=cab(telemovel), json=pedido)
    assert r.status_code == 201, r.text
    outro_pedido = {"token": "fcm:" + "Yy8" * 30, "plataforma": "ios"}
    r = await api.post("/api/v1/me/dispositivos", headers=cab(tablet), json=outro_pedido)
    assert r.status_code == 201, r.text
    outro = await participante_com_sessao(api, mensageiro, banco["id"])
    r = await api.post("/api/v1/me/dispositivos", headers=cab(outro), json=pedido)
    assert r.status_code == 409

    r = await api.post("/api/v1/auth/sair", json={"refresh_token": telemovel["refresh_token"]})
    assert r.status_code == 204
    async with engine.connect() as conn:
        plataformas = (
            (
                await conn.execute(
                    text("SELECT plataforma FROM dispositivo WHERE utilizador_id = :u"),
                    {"u": participante["id"]},
                )
            )
            .scalars()
            .all()
        )
    assert plataformas == ["ios"]  # só o da outra sessão
    r = await api.post("/api/v1/me/dispositivos", headers=cab(outro), json=pedido)
    assert r.status_code == 201, r.text


async def test_push_so_para_participantes_ativos_e_falha_parcial_nao_repete(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    participante: dict[str, Any],
) -> None:
    """B2: um participante suspenso não recebe push (como nos outros canais). B3: basta
    um telemóvel receber; o que já recebeu não recebe outra vez."""
    for token in ("fcm:" + "Aa1" * 30, "fcm:" + "Bb2" * 30):
        r = await api.post(
            "/api/v1/me/dispositivos",
            headers=cab(participante),
            json={"token": token, "plataforma": "android"},
        )
        assert r.status_code == 201, r.text
    eu = uuid.UUID(participante["id"])

    async def aviso(session: Any, referencia: str) -> None:
        await notificacoes.notificar(
            session,
            "kixikila_cancelada",
            utilizador_id=eu,
            referencia=referencia,
            dados={"referencia": "K-5"},
        )
        await session.commit()

    class PushFalhaUm(PushMemoria):
        async def enviar(self, mensagem: Any) -> None:
            if mensagem.token.startswith("fcm:Bb2"):
                raise OSError("token caducado")
            await super().enviar(mensagem)

    await correr(engine, aviso, "p-1")
    push = PushFalhaUm()
    await _enviar(engine, MensageiroMemoria(), _as_10h(), push)
    await _enviar(engine, MensageiroMemoria(), _as_10h(2), push)
    assert [m.token[:7] for m in push.enviadas] == ["fcm:Aa1"]  # uma vez só
    [linha] = [
        n
        for n in await _linhas(engine, participante["id"], "kixikila_cancelada")
        if n.canal == "push"
    ]
    assert (linha.estado, linha.tentativas) == ("enviada", 1)

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE utilizador SET estado = 'suspenso' WHERE id = :u"), {"u": eu}
        )
    await correr(engine, aviso, "p-2")
    push = PushMemoria()
    await _enviar(engine, MensageiroMemoria(), _as_10h(), push)
    assert push.enviadas == []
    falhadas = {
        (n.canal, n.estado, n.erro)
        for n in await _linhas(engine, participante["id"], "kixikila_cancelada")
        if n.referencia == "p-2" and n.canal != "inapp"
    }
    assert falhadas == {
        ("push", "falhou", "destinatario_inativo"),
        ("sms", "falhou", "destinatario_inativo"),
        ("email", "falhou", "destinatario_inativo"),
    }


async def test_notificacao_que_rebenta_nao_bloqueia_as_seguintes(
    engine: AsyncEngine,
    participante: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B4: um erro de BD dentro da entrega (SAVEPOINT) ou fora dela (transação nova) conta
    como tentativa e as outras notificações saem na mesma execução."""
    from kixi.modules.notificacoes import envio

    eu = uuid.UUID(participante["id"])

    async def avisos(session: Any) -> None:
        for referencia in ("veneno-bd", "veneno-fora", "boa"):
            await notificacoes.notificar(
                session,
                "kixikila_cancelada",
                utilizador_id=eu,
                referencia=referencia,
                dados={"referencia": "K-6"},
            )
        await session.commit()

    await correr(engine, avisos)
    extra_original = envio._extra

    async def extra_que_rebenta(session: Any, n: Any, banco: Any) -> Any:
        if n.referencia == "veneno-bd" and n.canal == "sms":
            await session.execute(text("SELECT 1 / 0"))  # dentro do savepoint
        return await extra_original(session, n, banco)

    monkeypatch.setattr(envio, "_extra", extra_que_rebenta)
    tratar_original = envio._tratar

    async def tratar(session: Any, notificacao_id: Any, *args: Any) -> Any:
        n = await session.get(envio.Notificacao, notificacao_id)
        if n is not None and n.referencia == "veneno-fora" and n.canal == "email":
            await session.execute(text("SELECT 1 / 0"))  # rebenta antes do savepoint
        return await tratar_original(session, notificacao_id, *args)

    monkeypatch.setattr(envio, "_tratar", tratar)
    mensageiro = MensageiroMemoria()
    await _enviar(engine, mensageiro, _as_10h())

    linhas = {
        (n.referencia, n.canal): n
        for n in await _linhas(engine, participante["id"], "kixikila_cancelada")
    }
    veneno = linhas[("veneno-bd", "sms")]
    assert (veneno.estado, veneno.tentativas, veneno.erro) == ("pendente", 1, "erro_bd")
    assert veneno.proxima_tentativa_em > _as_10h()
    fora = linhas[("veneno-fora", "email")]
    assert (fora.estado, fora.tentativas) == ("pendente", 1)
    for canal in ("sms", "email"):
        assert linhas[("boa", canal)].estado == "enviada"
    assert linhas[("veneno-fora", "sms")].estado == "enviada"


async def test_aviso_obrigatorio_sem_canal_da_log_de_erro(
    engine: AsyncEngine,
    participante: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Ponto 9: um aviso obrigatório que falha por falta de fornecedor fica num log de erro
    estruturado (`aviso_obrigatorio_falhou`), sem dados pessoais."""
    from kixi.modules.notificacoes.service import CanalIndisponivel

    class SemSms(MensageiroMemoria):
        async def entregar(self, mensagem: Any) -> None:
            if mensagem.canal == "sms":
                raise CanalIndisponivel("sem fornecedor")
            await super().entregar(mensagem)

    eu = uuid.UUID(participante["id"])

    async def aviso(session: Any) -> None:
        await notificacoes.notificar(
            session,
            "kixikila_cancelada",
            utilizador_id=eu,
            referencia="sem-canal",
            dados={"referencia": "K-8"},
        )
        await session.commit()

    await correr(engine, aviso)
    caplog.set_level(logging.INFO)
    await _enviar(engine, SemSms(), _as_10h())
    erros = [r for r in caplog.records if r.getMessage() == "aviso_obrigatorio_falhou"]
    assert len(erros) == 1
    [erro] = erros
    assert erro.levelno == logging.ERROR
    assert (erro.canal, erro.erro, erro.categoria) == ("sms", "canal_indisponivel", "cancelamento")
    assert participante["telefone"].replace(" ", "")[-9:] not in str(erro.__dict__)


async def test_alerta_opt_in_so_para_participantes_ativos(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    participante: dict[str, Any],
    banco: dict[str, Any],
) -> None:
    """Ponto 8: um participante suspenso com o alerta ligado não recebe nada."""
    r = await api.put(
        "/api/v1/me/notificacoes/preferencias",
        headers=cab(participante),
        json={"sms_debitos_recebimentos": True, "novas_kixikilas": True},
    )
    assert r.status_code == 200
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE utilizador SET estado = 'suspenso' WHERE id = :u"),
            {"u": participante["id"]},
        )
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    await kixikila_publicada(api, criador, publicador, banco["id"])
    assert await _linhas(engine, participante["id"], "kixikila_publicada") == []


# --- Eventos ligados ----------------------------------------------------------------------------


async def test_aprovacao_rejeicao_e_cancelamento_geram_as_notificacoes_certas(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
    banco: dict[str, Any],
    analista: dict[str, str],
) -> None:
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    k = await kixikila_publicada(api, criador, publicador, banco["id"], participantes=3)
    outro = await participante_com_sessao(api, mensageiro, banco["id"])
    await validar(api, analista, outro)
    terceiro = await participante_com_sessao(api, mensageiro, banco["id"])
    await validar(api, analista, terceiro)
    cand = {}
    for p in (participante, outro, terceiro):
        r = await candidatar(api, p, k["id"])
        assert r.status_code == 201, r.text
        cand[p["id"]] = r.json()["id"]

    r = await api.post(
        f"/api/v1/banco/candidaturas/{cand[participante['id']]}/decisao",
        headers=cab(analista),
        json={"aprovado": True},
    )
    assert r.status_code == 200, r.text
    mensagem = "Situação de crédito irregular neste momento."
    r = await api.post(
        f"/api/v1/banco/candidaturas/{cand[outro['id']]}/decisao",
        headers=cab(analista),
        json={"aprovado": False, "motivo_codigo": "outro", "mensagem": mensagem},
    )
    assert r.status_code == 200, r.text

    aprovada = await _linhas(engine, participante["id"], "candidatura_aprovada")
    assert {n.canal for n in aprovada} == {"sms", "email", "inapp"}
    assert aprovada[0].referencia == cand[participante["id"]]
    assert '"referencia": "' + k["referencia"] in aprovada[0].p
    rejeitada = await _linhas(engine, outro["id"], "candidatura_rejeitada")
    assert {n.canal for n in rejeitada} == {"sms", "email", "inapp"}
    assert mensagem not in rejeitada[0].p and "outro" not in rejeitada[0].p
    assert await _linhas(engine, terceiro["id"], "candidatura_aprovada") == []

    # Cancelamento (RF-MKT-06): os candidatos vivos (aprovado e em análise), não o rejeitado.
    r = await api.post(
        f"/api/v1/admin/kixikilas/{k['id']}/cancelar",
        headers=cab(criador),
        json={"motivo": "Sem procura suficiente."},
    )
    assert r.status_code == 200, r.text
    for p in (participante, terceiro):
        canais = {n.canal for n in await _linhas(engine, p["id"], "kixikila_cancelada")}
        assert canais == {"sms", "email", "inapp"}
    assert await _linhas(engine, outro["id"], "kixikila_cancelada") == []
    caixa = (await api.get("/api/v1/me/notificacoes", headers=cab(participante))).json()
    assert caixa["itens"][0]["titulo"] == f"A {k['referencia']} foi cancelada"
    assert caixa["itens"][0]["kixikila_id"] == k["id"]


async def test_sorteio_ativacao_e_aviso_de_debito(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    a = await criar_banco(engine, custodia=True, nome="BAI")
    ativa = await kixikila_ativa(
        api, engine, mensageiro, banco_criador=a["id"], bancos=[a["id"], a["id"]]
    )
    kixikila_id = uuid.UUID(ativa["kixikila"]["id"])
    async with sessoes(engine)() as s:
        ciclos = await liquidacao.ciclos_da_kixikila(s, kixikila_id)
        ordenadas = await candidaturas.ordenadas_da_kixikila(s, kixikila_id)
    recebe = {c.beneficiario_id: c.data_liquidacao for c in ciclos}
    for p in ativa["participantes"]:
        [sorteio] = [
            n for n in await _linhas(engine, p["id"], "sorteio_feito") if n.canal == "inapp"
        ]
        [minha] = [o for o in ordenadas if str(o.utilizador_id) == p["id"]]
        assert f'"posicao": {minha.posicao}' in sorteio.p
        assert f'"data": "{recebe[minha.id].isoformat()}"' in sorteio.p
        ativacao = await _linhas(engine, p["id"], "kixikila_ativa")
        assert {n.canal for n in ativacao} == {"sms", "email", "inapp"}

    # Aviso prévio do débito: na janela dos 3 dias antes do D−5, uma vez por ciclo e pessoa.
    d5 = ciclos[0].data_instrucao
    assert await correr(engine, notificacoes.avisar_debitos, d5 - timedelta(days=5)) == 0
    criadas = await correr(engine, notificacoes.avisar_debitos, d5 - timedelta(days=3))
    assert criadas == 2 * 3  # 2 participantes × (sms, e-mail, caixa)
    assert await correr(engine, notificacoes.avisar_debitos, d5 - timedelta(days=2)) == 0
    p = ativa["participantes"][0]
    [aviso] = [n for n in await _linhas(engine, p["id"], "aviso_debito") if n.canal == "inapp"]
    assert aviso.referencia == str(ciclos[0].id)
    caixa = (await api.get("/api/v1/me/notificacoes", headers=cab(p))).json()
    item = next(i for i in caixa["itens"] if i["evento"] == "aviso_debito")
    assert item["titulo"] == f"Débito de 100.000,00 Kz a {d5:%d/%m/%Y}"
    assert "••••" in item["detalhe"]  # a conta do mandato, mascarada


async def test_expiracao_avisa_o_candidato(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    participante: dict[str, Any],
    banco: dict[str, Any],
) -> None:
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    k = await kixikila_publicada(api, criador, publicador, banco["id"])
    r = await candidatar(api, participante, k["id"])
    assert r.status_code == 201, r.text
    depois = datetime.now(LUANDA) + timedelta(days=30)
    assert await correr(engine, candidaturas.expirar, depois) == 1
    assert await correr(engine, candidaturas.expirar, depois) == 0
    linhas = await _linhas(engine, participante["id"], "candidatura_expirada")
    assert {n.canal for n in linhas} == {"sms", "email", "inapp"}


async def test_fcm_token_sem_registo_apaga_o_dispositivo(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    participante: dict[str, Any],
) -> None:
    """RF-NOT-02 (S6): o FCM responde `UNREGISTERED` → o dispositivo apaga-se (auditado) e
    não se volta a tentar para ele; os outros telemóveis recebem. Sem nenhum válido, a
    notificação falha sem novas tentativas."""
    from kixi.modules.notificacoes.canais import TokenPushInvalido

    for token in ("fcm:" + "Cc3" * 30, "fcm:" + "Dd4" * 30):
        r = await api.post(
            "/api/v1/me/dispositivos",
            headers=cab(participante),
            json={"token": token, "plataforma": "android"},
        )
        assert r.status_code == 201, r.text
    eu = uuid.UUID(participante["id"])
    invalidos = {"fcm:Dd4"}

    class PushFcmFalso(PushMemoria):
        async def enviar(self, mensagem: Any) -> None:
            if mensagem.token[:7] in invalidos:
                raise TokenPushInvalido("UNREGISTERED")
            await super().enviar(mensagem)

    async def aviso(session: Any, referencia: str) -> None:
        await notificacoes.notificar(
            session,
            "kixikila_cancelada",
            utilizador_id=eu,
            referencia=referencia,
            dados={"referencia": "K-7"},
        )
        await session.commit()

    async def plataformas() -> int:
        async with engine.connect() as conn:
            return int(
                await conn.scalar(
                    text("SELECT count(*) FROM dispositivo WHERE utilizador_id = :u"), {"u": eu}
                )
                or 0
            )

    await correr(engine, aviso, "fcm-1")
    push = PushFcmFalso()
    await _enviar(engine, MensageiroMemoria(), _as_10h(), push)
    assert [m.token[:7] for m in push.enviadas] == ["fcm:Cc3"]
    assert await plataformas() == 1
    async with engine.connect() as conn:
        apagados = await conn.scalar(
            text(
                "SELECT count(*) FROM auditoria WHERE entidade = 'dispositivo'"
                " AND acao = 'remover_dispositivo_invalido'"
            )
        )
    assert apagados == 1

    invalidos.add("fcm:Cc3")
    await correr(engine, aviso, "fcm-2")
    await _enviar(engine, MensageiroMemoria(), _as_10h(2), push)
    assert await plataformas() == 0
    [linha] = [
        n
        for n in await _linhas(engine, participante["id"], "kixikila_cancelada")
        if n.canal == "push" and n.referencia == "fcm-2"
    ]
    assert (linha.estado, linha.erro, linha.tentativas) == ("falhou", "sem_dispositivo", 1)
