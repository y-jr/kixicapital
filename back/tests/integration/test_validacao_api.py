"""Validação bancária (RF-ONB-01 a 05, RF-BKO-01; TC-17).

A secção 14 não tem TC para RF-ONB-01 a 05; os testes têm o nome do RF.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from apoio import PALAVRA_PASSE, codigo_sms, pedido_registo
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi, uuid7
from kixi.core.security import Papel, emitir_token_acesso
from kixi.modules.identidade.service import criar_operador
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration

SALARIO = 85_000_000  # 850.000 Kz em cêntimos (mockup B04)


async def _novo_banco(engine: AsyncEngine, nome: str) -> uuid.UUID:
    banco = uuid7()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO banco (id, codigo, nome, dia_processamento_salarios, custodia_flg,"
                " ativo) VALUES (:id, :codigo, :nome, 25, false, true)"
            ),
            {"id": banco, "codigo": banco.hex[-8:], "nome": nome},
        )
    return banco


async def _operador(engine: AsyncEngine, banco: uuid.UUID, papel: Papel) -> dict[str, str]:
    sessoes = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
    with em_contexto("cli:criar-operador"):
        async with sessoes() as session:
            operador_id, _ = await criar_operador(
                session,
                nome="Operador de teste",
                email=f"op.{uuid.uuid4().hex[:8]}@banco.ao",
                papel=papel,
                palavra_passe=PALAVRA_PASSE,
                banco_id=banco,
            )
    token = emitir_token_acesso(str(operador_id), papel, str(banco), sessao_id=str(uuid7()))
    return {"id": str(operador_id), "Authorization": f"Bearer {token}"}


async def _sms_da_validacao(
    engine: AsyncEngine, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> list[Any]:
    """Corre o worker das notificações (de dia) e devolve os SMS para este participante."""
    from zoneinfo import ZoneInfo

    from kixi.modules.notificacoes import service as notificacoes
    from kixi.modules.notificacoes.service import PushMemoria

    dia = (datetime.now(ZoneInfo("Africa/Luanda")) + timedelta(days=1)).replace(hour=10)
    sessoes = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
    with em_contexto("job:teste"):
        async with sessoes() as session:
            await notificacoes.enviar_pendentes(
                session, mensageiro=mensageiro, push=PushMemoria(), agora=dia
            )
    telefone = "+244" + re.sub(r"\D", "", participante["telefone"])[-9:]
    return [
        m
        for m in mensageiro.enviadas
        if m.canal == "sms" and m.destino == telefone and "conta" in m.texto
    ]


@pytest.fixture
async def analista(engine: AsyncEngine, banco_id: uuid.UUID) -> dict[str, str]:
    return await _operador(engine, banco_id, Papel.BANCO_ANALISTA)


@pytest.fixture
async def outro_banco(engine: AsyncEngine) -> dict[str, str]:
    banco = await _novo_banco(engine, "Outro Banco")
    return await _operador(engine, banco, Papel.BANCO_SUPERVISOR)


@pytest.fixture
async def participante(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, banco_id: uuid.UUID
) -> dict[str, Any]:
    """Registado, telefone verificado e com sessão aberta (como depois do ecrã 03)."""
    pedido = pedido_registo(banco_id)
    corpo = (await api.post("/api/v1/auth/registo", json=pedido)).json()
    await api.post(
        "/api/v1/auth/otp/verificar",
        json={"desafio_id": corpo["desafio_id"], "codigo": codigo_sms(mensageiro)},
    )
    desafio = (
        await api.post(
            "/api/v1/auth/login",
            json={"identificador": pedido["email"], "palavra_passe": PALAVRA_PASSE},
        )
    ).json()["desafio_id"]
    tokens = (
        await api.post(
            "/api/v1/auth/2fa", json={"desafio_id": desafio, "codigo": codigo_sms(mensageiro)}
        )
    ).json()
    return {
        **pedido,
        "id": corpo["utilizador_id"],
        "Authorization": f"Bearer {tokens['access_token']}",
    }


def _cab(quem: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": quem["Authorization"]}


async def _fila(api: httpx.AsyncClient, quem: dict[str, Any], **query: str) -> list[Any]:
    r = await api.get("/api/v1/banco/validacoes", headers=_cab(quem), params=query)
    assert r.status_code == 200, r.text
    lista: list[Any] = r.json()
    return lista


async def _validacao_de(api: httpx.AsyncClient, analista: dict[str, str], nome: str) -> str:
    validacoes = [v for v in await _fila(api, analista) if v["cliente"] == nome]
    return str(validacoes[0]["id"])


async def _decidir(
    api: httpx.AsyncClient, quem: dict[str, Any], validacao: str, **decisao: Any
) -> httpx.Response:
    return await api.post(
        f"/api/v1/banco/validacoes/{validacao}/decisao", headers=_cab(quem), json=decisao
    )


async def _me(api: httpx.AsyncClient, participante: dict[str, Any]) -> dict[str, Any]:
    r = await api.get("/api/v1/me", headers=_cab(participante))
    assert r.status_code == 200, r.text
    corpo: dict[str, Any] = r.json()
    return corpo


def _aprovar() -> dict[str, Any]:
    return {
        "aprovado": True,
        "salario_mensal_liquido": SALARIO,
        "titularidade_confirmada": True,
        "credito_regular": True,
    }


# --- RF-ONB-01: o pedido nasce com o registo --------------------------------------------------


async def test_registo_cria_o_pedido_de_validacao(
    api: httpx.AsyncClient, participante: dict[str, Any]
) -> None:
    perfil = await _me(api, participante)
    validacao = perfil["validacao"]
    assert validacao["estado"] == "pendente"
    assert validacao["banco_nome"] == "Banco Teste"
    assert validacao["salario_validado"] is None
    # 2 dias úteis (a confirmar), nunca a um fim de semana.
    prazo = datetime.fromisoformat(validacao["prazo_decisao"]).date()
    assert prazo.weekday() < 5
    assert perfil["conta_mascarada"].count("•") == 4
    assert perfil["email_verificado"] is False


# --- RF-BKO-01, B03: fila do banco ------------------------------------------------------------


async def test_fila_do_banco_mostra_dados_mascarados(
    api: httpx.AsyncClient, analista: dict[str, str], participante: dict[str, Any]
) -> None:
    [linha] = [
        v
        for v in await _fila(api, analista, estado="pendente")
        if v["cliente"] == participante["nome_completo"]
    ][-1:]
    bi = participante["bilhete_identidade"].upper()
    assert linha["bi_mascarado"] == f"{bi[:2]}••••••{bi[-5:]}"
    assert re.fullmatch(r"\d{4} •••• \d{4}", linha["conta_mascarada"])
    assert linha["estado"] == "pendente"
    assert bi not in str(linha)


async def test_tc17_outro_banco_nao_ve_nem_decide(
    api: httpx.AsyncClient,
    analista: dict[str, str],
    outro_banco: dict[str, str],
    participante: dict[str, Any],
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    assert validacao not in {v["id"] for v in await _fila(api, outro_banco)}
    r = await api.get(f"/api/v1/banco/validacoes/{validacao}", headers=_cab(outro_banco))
    assert r.status_code == 404
    assert (await _decidir(api, outro_banco, validacao, **_aprovar())).status_code == 404
    r = await api.post(f"/api/v1/banco/validacoes/{validacao}/revalidar", headers=_cab(outro_banco))
    assert r.status_code == 404


async def test_participante_nao_entra_no_portal_do_banco(
    api: httpx.AsyncClient, participante: dict[str, Any]
) -> None:
    r = await api.get("/api/v1/banco/validacoes", headers=_cab(participante))
    assert r.status_code == 403


# --- B04: detalhe com dados completos, auditado -----------------------------------------------


async def test_detalhe_mostra_dados_completos_e_fica_auditado(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    analista: dict[str, str],
    participante: dict[str, Any],
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    r = await api.get(f"/api/v1/banco/validacoes/{validacao}", headers=_cab(analista))
    assert r.status_code == 200
    detalhe = r.json()
    assert detalhe["cliente"]["bilhete_identidade"] == participante["bilhete_identidade"].upper()
    assert detalhe["cliente"]["nif"] == participante["nif"]
    assert detalhe["cliente"]["completos"] is True
    # Minimização (Lei 22/11): o banco não precisa do e-mail nem do telefone.
    assert "email" not in detalhe["cliente"] and "telefone" not in detalhe["cliente"]
    assert r.headers["cache-control"] == "no-store"
    assert detalhe["limites_por_nivel"] == {
        "terciario": "0.30",
        "secundario": "0.40",
        "primario": "0.50",
    }

    async with engine.connect() as conn:
        registo = (
            await conn.execute(
                text(
                    "SELECT ator, depois::text AS depois FROM auditoria"
                    " WHERE acao = 'consultar_dados_completos' AND entidade_id = :u"
                ),
                {"u": participante["id"]},
            )
        ).one()
    assert registo.ator == f"banco_analista:{analista['id']}"
    assert participante["nif"] not in registo.depois


# --- RF-ONB-02/03/05: decisão -----------------------------------------------------------------


async def test_aprovar_guarda_o_salario_valida_12_meses_e_avisa(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    analista: dict[str, str],
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    r = await _decidir(api, analista, validacao, **_aprovar())
    assert r.status_code == 204, r.text

    perfil = (await _me(api, participante))["validacao"]
    assert perfil["estado"] == "aprovada"
    assert perfil["salario_validado"] == SALARIO
    expira = datetime.fromisoformat(perfil["expira_em"])
    assert timedelta(days=360) < expira - datetime.now(UTC) < timedelta(days=370)
    # RF-ONB-05 pelo outbox (S5): gravado na transação da decisão, enviado pelo worker.
    [sms] = await _sms_da_validacao(engine, mensageiro, participante)
    assert "validou a tua conta" in sms.texto

    # Uma só decisão por pedido.
    r = await _decidir(api, analista, validacao, aprovado=False, motivo="engano")
    assert (r.status_code, r.json()["code"]) == (409, "ja_decidida")


@pytest.mark.parametrize(
    ("decisao", "codigo"),
    [
        (
            {"aprovado": True, "titularidade_confirmada": True, "credito_regular": True},
            "salario_obrigatorio",
        ),
        (
            {"aprovado": True, "salario_mensal_liquido": SALARIO, "titularidade_confirmada": True},
            "verificacoes_incompletas",
        ),
        ({"aprovado": False}, "motivo_obrigatorio"),
        ({"aprovado": False, "motivo": "   "}, "motivo_obrigatorio"),
    ],
    ids=["sem-salario", "sem-verificacoes", "sem-motivo", "motivo-vazio"],
)
async def test_decisao_incompleta_e_recusada(
    api: httpx.AsyncClient,
    analista: dict[str, str],
    participante: dict[str, Any],
    decisao: dict[str, Any],
    codigo: str,
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    r = await _decidir(api, analista, validacao, **decisao)
    assert (r.status_code, r.json()["code"]) == (422, codigo)


async def test_rejeitar_mostra_o_motivo_ao_participante(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    analista: dict[str, str],
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    motivo = "A conta indicada não é uma conta-salário."
    assert (
        await _decidir(api, analista, validacao, aprovado=False, motivo=motivo)
    ).status_code == 204
    perfil = (await _me(api, participante))["validacao"]
    assert (perfil["estado"], perfil["motivo"]) == ("rejeitada", motivo)
    # O SMS não leva o motivo (pode ter dados do cliente): só manda ver na app.
    [sms] = await _sms_da_validacao(engine, mensageiro, participante)
    assert "não validou a tua conta" in sms.texto and motivo not in sms.texto
    async with engine.connect() as conn:
        guardado = (
            await conn.execute(
                text(
                    "SELECT string_agg(parametros::text, '') FROM notificacao"
                    " WHERE utilizador_id = :u"
                ),
                {"u": participante["id"]},
            )
        ).scalar_one()
    assert motivo not in guardado


# --- RF-ONB-04: validade e revalidação --------------------------------------------------------


async def test_aprovada_expira_ao_fim_da_validade(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    analista: dict[str, str],
    participante: dict[str, Any],
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    await _decidir(api, analista, validacao, **_aprovar())
    # A decisão é imutável na BD: para simular a passagem de 12 meses, desliga-se o trigger
    # (como superutilizador dos testes; a app em produção não o pode fazer).
    async with engine.begin() as conn:
        await conn.execute(
            text("ALTER TABLE validacao_bancaria DISABLE TRIGGER trg_validacao_bancaria_decidida")
        )
        await conn.execute(
            text(
                "UPDATE validacao_bancaria SET expira_em = now() - interval '1 day' WHERE id = :v"
            ),
            {"v": validacao},
        )
        await conn.execute(
            text(
                "ALTER TABLE validacao_bancaria ENABLE ALWAYS TRIGGER"
                " trg_validacao_bancaria_decidida"
            )
        )

    assert (await _me(api, participante))["validacao"]["estado"] == "expirada"
    assert validacao in {v["id"] for v in await _fila(api, analista, estado="expirada")}


async def test_banco_pede_revalidacao(
    api: httpx.AsyncClient, analista: dict[str, str], participante: dict[str, Any]
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    r = await api.post(f"/api/v1/banco/validacoes/{validacao}/revalidar", headers=_cab(analista))
    assert (r.status_code, r.json()["code"]) == (409, "ja_pendente")

    await _decidir(api, analista, validacao, **_aprovar())
    r = await api.post(f"/api/v1/banco/validacoes/{validacao}/revalidar", headers=_cab(analista))
    assert r.status_code == 201
    perfil = (await _me(api, participante))["validacao"]
    assert perfil["estado"] == "pendente"


# --- Regras na BD -----------------------------------------------------------------------------


async def test_decisao_e_imutavel_na_bd(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    analista: dict[str, str],
    participante: dict[str, Any],
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    await _decidir(api, analista, validacao, **_aprovar())
    with pytest.raises(IntegrityError, match="imutável"):
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE validacao_bancaria SET salario_validado = 999999999 WHERE id = :v"),
                {"v": validacao},
            )


async def test_bd_recusa_aprovar_sem_salario_e_dois_pedidos_pendentes(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    analista: dict[str, str],
    participante: dict[str, Any],
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    with pytest.raises(IntegrityError, match="ck_validacao_bancaria_aprovada_completa"):
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE validacao_bancaria SET estado = 'aprovada' WHERE id = :v"),
                {"v": validacao},
            )
    with pytest.raises(IntegrityError, match="ux_validacao_bancaria_pendente"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO validacao_bancaria (id, utilizador_id, banco_id,"
                    " conta_bancaria_id, estado, prazo_decisao)"
                    " SELECT :n, utilizador_id, banco_id, conta_bancaria_id, 'pendente',"
                    " prazo_decisao FROM validacao_bancaria WHERE id = :v"
                ),
                {"n": uuid7(), "v": validacao},
            )


# --- Revisão de segurança S1 ------------------------------------------------------------------


async def test_revalidacao_rejeitada_anula_o_salario_anterior(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    analista: dict[str, str],
    participante: dict[str, Any],
) -> None:
    from kixi.modules.onboarding.service import salario_validado_vigente

    async def salario() -> int | None:
        async with async_sessionmaker(engine, sync_session_class=SessaoKixi)() as s:
            return await salario_validado_vigente(s, uuid.UUID(participante["id"]))

    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    await _decidir(api, analista, validacao, **_aprovar())
    assert await salario() == SALARIO
    nova = (
        await api.post(f"/api/v1/banco/validacoes/{validacao}/revalidar", headers=_cab(analista))
    ).json()["id"]
    assert await salario() == SALARIO  # a pendente não muda nada
    await _decidir(api, analista, nova, aprovado=False, motivo="Salário deixou de ser creditado.")
    assert await salario() is None


async def test_so_se_revalida_o_pedido_mais_recente(
    api: httpx.AsyncClient, analista: dict[str, str], participante: dict[str, Any]
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    await _decidir(api, analista, validacao, **_aprovar())
    nova = (
        await api.post(f"/api/v1/banco/validacoes/{validacao}/revalidar", headers=_cab(analista))
    ).json()["id"]
    await _decidir(api, analista, nova, **_aprovar())
    r = await api.post(f"/api/v1/banco/validacoes/{validacao}/revalidar", headers=_cab(analista))
    assert (r.status_code, r.json()["code"]) == (409, "nao_e_a_mais_recente")


async def test_depois_da_decisao_o_detalhe_fica_mascarado(
    api: httpx.AsyncClient, analista: dict[str, str], participante: dict[str, Any]
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    await _decidir(api, analista, validacao, **_aprovar())
    cliente = (
        await api.get(f"/api/v1/banco/validacoes/{validacao}", headers=_cab(analista))
    ).json()["cliente"]
    assert cliente["completos"] is False
    assert cliente["nif"] is None and cliente["data_nascimento"] is None
    assert "•" in cliente["bilhete_identidade"] and "•" in cliente["numero_conta"]


async def test_consultas_de_dados_completos_limitadas(
    api: httpx.AsyncClient, analista: dict[str, str], participante: dict[str, Any]
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    respostas = [
        (await api.get(f"/api/v1/banco/validacoes/{validacao}", headers=_cab(analista))).status_code
        for _ in range(61)
    ]
    assert respostas[:60] == [200] * 60 and respostas[60] == 429


async def test_sem_telefone_verificado_nao_ha_pedido_na_fila(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
) -> None:
    # Ninguém põe dados de terceiros na fila do banco sem provar que tem o telefone.
    corpo = (await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id))).json()

    async def pedidos() -> int:
        async with engine.connect() as conn:
            return int(
                await conn.scalar(
                    text("SELECT count(*) FROM validacao_bancaria WHERE utilizador_id = :u"),
                    {"u": corpo["utilizador_id"]},
                )
            )

    assert await pedidos() == 0
    await api.post(
        "/api/v1/auth/otp/verificar",
        json={"desafio_id": corpo["desafio_id"], "codigo": codigo_sms(mensageiro)},
    )
    assert await pedidos() == 1


async def test_salario_acima_do_teto_e_recusado(
    api: httpx.AsyncClient, analista: dict[str, str], participante: dict[str, Any]
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    r = await _decidir(api, analista, validacao, **{**_aprovar(), "salario_mensal_liquido": 2**62})
    assert (r.status_code, r.json()["code"]) == (422, "salario_fora_do_limite")


async def test_pendentes_aparecem_primeiro_na_fila(
    api: httpx.AsyncClient,
    analista: dict[str, str],
    participante: dict[str, Any],
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    await _decidir(api, analista, validacao, **_aprovar())
    estados = [v["estado"] for v in await _fila(api, analista)]
    assert estados == sorted(estados, key=lambda e: e != "pendente")


async def test_motivo_sem_caracteres_de_controlo(
    api: httpx.AsyncClient,
    analista: dict[str, str],
    participante: dict[str, Any],
) -> None:
    validacao = await _validacao_de(api, analista, participante["nome_completo"])
    await _decidir(api, analista, validacao, aprovado=False, motivo="Conta‮ inválida.")
    assert (await _me(api, participante))["validacao"]["motivo"] == "Conta inválida."
