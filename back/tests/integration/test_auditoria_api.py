"""Consulta da auditoria no backoffice (O09, RF-BKO-06): filtros, páginas, RBAC, quem fez
cada ação e a própria consulta auditada.

RF-BKO-06 não tem TC na secção 14; os testes têm o nome do RF. Cada teste tem a sua BD.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from apoio import cab, criar_banco, operador, sessoes
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.security import Papel

pytestmark = pytest.mark.integration

URL = "/api/v1/admin/auditoria"


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado


async def _evento(
    engine: AsyncEngine,
    ator: str,
    acao: str,
    entidade: str = "kixikila",
    entidade_id: str = "K-1",
    em: datetime | None = None,
    depois: str | None = None,
) -> None:
    """Uma linha de auditoria escrita diretamente (como o dono das tabelas faria)."""
    async with sessoes(engine)() as s:
        await s.execute(
            text(
                "INSERT INTO auditoria (id, ator, acao, entidade, entidade_id, depois, ip, em) "
                "VALUES (kixi_uuid7(), :ator, :acao, :entidade, :eid, CAST(:depois AS jsonb), "
                "'10.24.8.113', :em)"
            ),
            {
                "ator": ator,
                "acao": acao,
                "entidade": entidade,
                "eid": entidade_id,
                "depois": depois,
                "em": em or datetime.now(UTC),
            },
        )
        await s.commit()


@pytest.fixture
async def compliance(engine: AsyncEngine) -> dict[str, str]:
    return await operador(engine, Papel.KIXI_COMPLIANCE)


async def _pesquisar(api: httpx.AsyncClient, quem: dict[str, str], **params: Any) -> dict[str, Any]:
    r = await api.get(URL, headers=cab(quem), params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def test_rf_bko_06_so_o_compliance_consulta(
    api: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    banco = await criar_banco(engine)
    for papel, banco_id in (
        (Papel.KIXI_OPERADOR, None),
        (Papel.KIXI_FINANCEIRO, None),
        (Papel.BANCO_SUPERVISOR, banco["id"]),
    ):
        quem = await operador(engine, papel, banco_id)
        assert (await api.get(URL, headers=cab(quem))).status_code == 403
    assert (await api.get(URL)).status_code == 401


async def test_rf_bko_06_filtros_e_quem_fez(
    api: httpx.AsyncClient, engine: AsyncEngine, compliance: dict[str, str]
) -> None:
    banco = await criar_banco(engine)
    analista = await operador(engine, Papel.BANCO_ANALISTA, banco["id"])
    participante = f"participante:{uuid.uuid4()}"
    await _evento(engine, f"banco_analista:{analista['id']}", "decidir_validacao", "validacao")
    await _evento(engine, participante, "candidatar", "candidatura", "C-1")
    await _evento(engine, "job:clkc", "gerar_lote", "lote", "L-1")

    todos = await _pesquisar(api, compliance, entidade_id="L-1")
    assert [(i["acao"], i["quem"]["tipo"]) for i in todos["itens"]] == [("gerar_lote", "sistema")]

    [linha] = (await _pesquisar(api, compliance, acao="decidir_validacao"))["itens"]
    assert linha["quem"] == {
        "tipo": "operador",
        "papel": "banco_analista",
        "nome": "Operador de teste",
        "banco": banco["codigo"],
        "ativo": True,
    }
    assert linha["ip"] == "10.24.8.113"

    [linha] = (await _pesquisar(api, compliance, ator=participante))["itens"]
    assert linha["quem"] == {
        "tipo": "participante",
        "papel": "participante",
        "nome": None,
        "banco": None,
        "ativo": None,
    }
    assert (await _pesquisar(api, compliance, entidade="candidatura"))["itens"][0][
        "entidade_id"
    ] == "C-1"


async def test_rf_bko_06_intervalo_e_paginas(
    api: httpx.AsyncClient, engine: AsyncEngine, compliance: dict[str, str]
) -> None:
    agora = datetime.now(UTC)
    for n in range(5):
        quando = agora - timedelta(hours=n)
        await _evento(engine, "job:teste", "passo", entidade_id=f"P-{n}", em=quando)
    await _evento(engine, "job:teste", "passo", entidade_id="antigo", em=agora - timedelta(days=10))

    vistos: list[str] = []
    pagina = await _pesquisar(api, compliance, acao="passo", limite=2)
    while True:
        vistos += [i["entidade_id"] for i in pagina["itens"]]
        if pagina["proximo_cursor"] is None:
            break
        pagina = await _pesquisar(
            api, compliance, acao="passo", limite=2, cursor=pagina["proximo_cursor"]
        )
    assert vistos == ["P-0", "P-1", "P-2", "P-3", "P-4"]  # últimos 7 dias, mais recente primeiro

    antigos = await _pesquisar(
        api,
        compliance,
        acao="passo",
        de=(agora - timedelta(days=11)).isoformat(),
        ate=(agora - timedelta(days=9)).isoformat(),
    )
    assert [i["entidade_id"] for i in antigos["itens"]] == ["antigo"]


@pytest.mark.parametrize(
    ("params", "estado", "codigo"),
    [
        ({"de": "2026-12-01T00:00:00"}, 422, "data_invalida"),  # sem fuso
        ({"de": "2026-12-10T00:00:00Z", "ate": "2026-12-01T00:00:00Z"}, 422, "intervalo_invalido"),
        ({"de": "2026-01-01T00:00:00Z", "ate": "2026-12-01T00:00:00Z"}, 422, "intervalo_grande"),
        ({"cursor": "abc.def"}, 400, "cursor_invalido"),
    ],
)
async def test_rf_bko_06_pedidos_invalidos(
    api: httpx.AsyncClient,
    compliance: dict[str, str],
    params: dict[str, str],
    estado: int,
    codigo: str,
) -> None:
    r = await api.get(URL, headers=cab(compliance), params=params)
    assert r.status_code == estado, r.text
    assert r.json()["code"] == codigo


async def test_rf_bko_06_a_consulta_fica_auditada_sem_dados_pessoais(
    api: httpx.AsyncClient, engine: AsyncEngine, compliance: dict[str, str]
) -> None:
    await _evento(
        engine,
        "job:teste",
        "alterar",
        "utilizador",
        "U-1",
        depois='{"estado": "ativo", "bilhete_identidade": "[omitido]"}',
    )
    await _pesquisar(api, compliance, entidade="utilizador")
    consultas = await _pesquisar(api, compliance, acao="consultar_auditoria")
    assert consultas["itens"], "a consulta tem de ficar na auditoria"
    registo = consultas["itens"][-1]
    assert registo["ator"] == f"kixi_compliance:{compliance['id']}"
    assert registo["depois"]["entidade"] == "utilizador"
    [linha] = (await _pesquisar(api, compliance, entidade_id="U-1"))["itens"]
    assert linha["depois"]["bilhete_identidade"] == "[omitido]"


async def test_rf_bko_06_limite_de_pedidos(
    api: httpx.AsyncClient, compliance: dict[str, str]
) -> None:
    from kixi.modules.parametros.domain import PARAMETROS_AUDITORIA_PADRAO

    p = PARAMETROS_AUDITORIA_PADRAO

    estados = [
        (await api.get(URL, headers=cab(compliance))).status_code
        for _ in range(p.consultas_por_minuto + 1)
    ]
    assert estados[-1] == 429
    assert set(estados[:-1]) == {200}
