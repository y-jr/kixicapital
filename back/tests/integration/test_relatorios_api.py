"""Relatórios do backoffice (RF-BKO-05): JSON, CSV, RBAC e auditoria.

RF-BKO-05 não tem TC na secção 14; os testes têm o nome do RF. Cada teste tem a sua BD (os
relatórios somam tudo o que lá está).
"""

import csv
import io
import uuid
from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from apoio import (
    KZ,
    GatewaySimulado,
    cab,
    correr,
    criar_banco,
    extrato_que_confere,
    kixikila_ativa,
    operador,
    sessoes,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.fila import FilaMemoria
from kixi.core.security import Papel
from kixi.modules.liquidacao import clkc
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration

URL = "/api/v1/admin/relatorios"


def _hoje_luanda() -> date:
    """O dia em Angola, como no razão e nos relatórios (perto da meia-noite, o dia do
    sistema pode ser outro)."""
    return datetime.now(ZoneInfo("Africa/Luanda")).date()


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado


@pytest.fixture
async def cenario(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    fila: FilaMemoria,
) -> dict[str, Any]:
    """Dois bancos, uma kixikila ativa (100.000 Kz × 2) e o 1.º ciclo cobrado, reconciliado
    e liquidado (D0)."""
    a = await criar_banco(engine, custodia=True, nome="Banco A")
    b = await criar_banco(engine, nome="=Banco B")  # nome "perigoso" para o CSV
    ativa = await kixikila_ativa(
        api, engine, mensageiro, banco_criador=a["id"], bancos=[a["id"], b["id"]]
    )
    async with sessoes(engine)() as s:
        ciclo = (await liquidacao.ciclos_da_kixikila(s, uuid.UUID(ativa["kixikila"]["id"])))[0]
    gateway = GatewaySimulado(fila)
    await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    for lote in gateway.novos_lotes():
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
        await correr(
            engine,
            liquidacao.importar_retorno,
            gateway.retorno(lote["banco"], gateway.executados(lote)),
        )
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    assert d0.liquidados == 1
    return {
        **ativa,
        "a": a,
        "b": b,
        "ciclo": ciclo,
        "lote_pagamentos": d0.lote_pagamentos,
        "gateway": gateway,
        "operador": await operador(engine, Papel.KIXI_OPERADOR),
        "financeiro": await operador(engine, Papel.KIXI_FINANCEIRO),
    }


def _ler_csv(dados: bytes) -> list[list[str]]:
    assert dados.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(io.StringIO(dados.decode("utf-8-sig"), newline=""), delimiter=";"))


async def test_rf_bko_05_volume_por_mes_e_banco(
    api: httpx.AsyncClient, cenario: dict[str, Any]
) -> None:
    mes = cenario["ciclo"].data_liquidacao
    r = await api.get(
        f"{URL}/volume",
        headers=cab(cenario["operador"]),
        params={"de": mes.replace(day=1).isoformat(), "ate": mes.isoformat()},
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["tipo"] == "volume"
    assert corpo["filtros"]["de"] == mes.replace(day=1).isoformat()
    assert {c["chave"]: c["tipo"] for c in corpo["colunas"]}["valor_contribuicoes"] == "centimos"
    por_banco = {linha["banco_codigo"]: linha for linha in corpo["linhas"]}
    for banco in ("a", "b"):
        linha = por_banco[cenario[banco]["codigo"]]
        assert linha["mes"] == f"{mes:%Y-%m}"
        assert (linha["contribuicoes"], linha["contribuicoes_creditadas"]) == (1, 1)
        assert linha["valor_contribuicoes"] == 100_000 * KZ  # cêntimos, inteiro
    total = por_banco[None]
    assert total["banco"] == "Todos"
    assert total["valor_contribuicoes"] == 200_000 * KZ
    # Liquidado mas o pagamento ainda não foi aprovado: nenhuma cabeça paga, em inteiros.
    assert {(linha["cabecas_pagas"], linha["valor_pago"]) for linha in corpo["linhas"]} == {(0, 0)}


async def test_rf_bko_05_cabecas_pagas_pelo_banco_do_beneficiario(
    api: httpx.AsyncClient, engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    """O pagamento aprovado e confirmado pelo banco conta no banco do beneficiário, no mês
    do retorno (o "Todos" vem do razão, pela data de registo: o mesmo mês)."""
    hoje = _hoje_luanda()
    d0 = cenario["ciclo"].data_liquidacao  # o extrato tem de ser do D0 ou depois (A2)
    assert (await extrato_que_confere(engine, cenario["a"]["codigo"], d0)).confere
    await correr(
        engine,
        clkc.aprovar_lote,
        fila,
        cenario["lote_pagamentos"],
        uuid.UUID(cenario["financeiro"]["id"]),
        uuid.uuid4().hex,
        ator=f"kixi_financeiro:{cenario['financeiro']['id']}",
    )
    gateway = cenario["gateway"]
    [lote] = gateway.novos_lotes()
    await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
    await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(lote["banco"], gateway.executados(lote), lote_id=lote["lote_id"]),
    )
    [beneficiario] = [
        p
        for p in cenario["participantes"]
        if p["candidatura"] == str(cenario["ciclo"].beneficiario_id)
    ]
    liquido = liquidacao.liquido_do_beneficiario(100_000 * KZ, 2)
    r = await api.get(
        f"{URL}/volume",
        headers=cab(cenario["financeiro"]),
        params={"de": hoje.replace(day=1).isoformat(), "ate": hoje.isoformat()},
    )
    assert r.status_code == 200, r.text
    pagas = {
        linha["banco_codigo"]: (linha["cabecas_pagas"], linha["valor_pago"])
        for linha in r.json()["linhas"]
        if linha["mes"] == f"{hoje:%Y-%m}"
    }
    codigo = {cenario[x]["id"]: cenario[x]["codigo"] for x in ("a", "b")}
    outro = next(c for i, c in codigo.items() if i != beneficiario["banco"])
    assert pagas[codigo[beneficiario["banco"]]] == (1, liquido)
    assert pagas[outro] == (0, 0)
    assert pagas[None] == (1, liquido)


async def test_rf_bko_05_excecoes_por_tipo_estado_banco_e_idade(
    api: httpx.AsyncClient, engine: AsyncEngine, cenario: dict[str, Any]
) -> None:
    """Exceções em aberto no período, só contagens (RNF-13): uma referência desconhecida no
    retorno do banco B e um ficheiro inválido do banco A."""
    gateway = cenario["gateway"]
    b, a = cenario["b"], cenario["a"]
    desconhecida = {"referencia": "KXDESCONHECIDA", "estado": "executado", "valor": 1, "motivo": ""}
    await correr(engine, liquidacao.importar_retorno, gateway.retorno(b["codigo"], [desconhecida]))
    await correr(
        engine, liquidacao.importar_retorno, gateway.retorno(a["codigo"], [], valido=False)
    )
    hoje = _hoje_luanda()
    params = {"de": hoje.replace(day=1).isoformat(), "ate": hoje.isoformat()}

    r = await api.get(f"{URL}/excecoes", headers=cab(cenario["financeiro"]), params=params)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["tipo"] == "excecoes"
    assert [c["chave"] for c in corpo["colunas"]] == [
        "tipo",
        "estado",
        "banco_codigo",
        "banco",
        "idade",
        "excecoes",
    ]
    assert {
        (linha["tipo"], linha["estado"], linha["banco_codigo"], linha["idade"]): linha["excecoes"]
        for linha in corpo["linhas"]
    } == {
        ("ficheiro_rejeitado", "aberta", a["codigo"], "0-1 dias"): 1,
        ("referencia_desconhecida", "aberta", b["codigo"], "0-1 dias"): 1,
    }
    texto = r.text.lower()
    for p in cenario["participantes"]:
        for dado in (p["email"].lower(), p["nome_completo"].lower(), p["id"]):
            assert dado not in texto

    # Filtro por banco e CSV.
    r = await api.get(
        f"{URL}/excecoes",
        headers=cab(cenario["operador"]),
        params={**params, "banco": str(b["id"]), "formato": "csv"},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    cabecalho, *linhas = _ler_csv(r.content)
    assert cabecalho == [
        "Tipo",
        "Estado",
        "Código do banco",
        "Banco",
        "Tempo em aberto",
        "Exceções",
    ]
    assert linhas == [
        ["referencia_desconhecida", "aberta", b["codigo"], "'=Banco B", "0-1 dias", "1"]
    ]

    # Um período antes de as exceções existirem não as tem.
    antes = hoje.replace(day=1) - timedelta(days=1)
    r = await api.get(
        f"{URL}/excecoes",
        headers=cab(cenario["operador"]),
        params={"de": antes.replace(day=1).isoformat(), "ate": antes.isoformat()},
    )
    assert r.json()["linhas"] == []


async def test_rf_bko_05_comissao_por_banco(
    api: httpx.AsyncClient, cenario: dict[str, Any]
) -> None:
    r = await api.get(f"{URL}/comissao-banco", headers=cab(cenario["financeiro"]))
    assert r.status_code == 200, r.text
    linhas = r.json()["linhas"]
    # Liquidado agora: a comissão está no mês corrente do razão (data de registo).
    mes = f"{_hoje_luanda():%Y-%m}"
    comissoes = {
        linha["banco_codigo"]: linha["comissao"] for linha in linhas if linha["mes"] == mes
    }
    esperado = liquidacao.simular_ciclo(100_000 * KZ, 2).parte_bancos
    assert comissoes[cenario["a"]["codigo"]] + comissoes[cenario["b"]["codigo"]] == esperado
    assert all(isinstance(v, int) for v in comissoes.values())

    # Filtro por banco.
    r = await api.get(
        f"{URL}/comissao-banco",
        headers=cab(cenario["financeiro"]),
        params={"banco": str(cenario["b"]["id"])},
    )
    assert {linha["banco_codigo"] for linha in r.json()["linhas"]} == {cenario["b"]["codigo"]}


async def test_rf_bko_05_kixikilas_ativas_e_participantes_sem_dados_pessoais(
    api: httpx.AsyncClient, cenario: dict[str, Any]
) -> None:
    r = await api.get(f"{URL}/kixikilas-ativas", headers=cab(cenario["operador"]))
    assert r.status_code == 200, r.text
    [linha] = r.json()["linhas"]
    assert linha["referencia"] == cenario["kixikila"]["referencia"]
    assert (linha["participantes"], linha["cabeca"]) == (2, 200_000 * KZ)

    r = await api.get(f"{URL}/participantes", headers=cab(cenario["operador"]))
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["filtros"]["de"] is None  # retrato de agora
    contagens = {
        (linha["dimensao"], linha["valor"], linha["banco_codigo"]): linha["participantes"]
        for linha in corpo["linhas"]
    }
    for banco in ("a", "b"):
        assert contagens[("estado", "ativo", cenario[banco]["codigo"])] == 1
        assert contagens[("nivel", "terciario", cenario[banco]["codigo"])] == 1
    texto = r.text.lower()
    for p in cenario["participantes"]:
        for dado in (p["email"].lower(), p["nome_completo"].lower(), p["id"]):
            assert dado not in texto


async def test_rf_bko_05_csv_para_download(
    api: httpx.AsyncClient, engine: AsyncEngine, cenario: dict[str, Any]
) -> None:
    mes = cenario["ciclo"].data_liquidacao
    params = {"de": mes.isoformat(), "ate": mes.isoformat(), "formato": "csv"}
    r = await api.get(f"{URL}/volume", headers=cab(cenario["operador"]), params=params)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"].startswith('attachment; filename="kixi-volume-')
    assert b"\r\n" in r.content
    cabecalho, *linhas = _ler_csv(r.content)
    assert cabecalho[:3] == ["Mês", "Código do banco", "Banco"]
    assert "Valor das contribuições (cêntimos)" in cabecalho
    valores = {linha[1]: linha for linha in linhas}
    linha_b = valores[cenario["b"]["codigo"]]
    assert linha_b[2] == "'=Banco B"  # fórmula neutralizada
    assert linha_b[cabecalho.index("Valor das contribuições (cêntimos)")] == str(100_000 * KZ)

    # Accept: text/csv também serve.
    r = await api.get(
        f"{URL}/kixikilas-ativas",
        headers={**cab(cenario["operador"]), "Accept": "text/csv"},
    )
    assert r.headers["content-type"].startswith("text/csv")

    # Cada exportação fica auditada, sem dados pessoais.
    async with engine.connect() as conn:
        eventos = (
            await conn.execute(
                text(
                    "SELECT entidade_id, ator, depois ->> 'formato' AS formato FROM auditoria"
                    " WHERE acao = 'exportar_relatorio' ORDER BY em"
                )
            )
        ).all()
    assert [(e.entidade_id, e.formato) for e in eventos] == [
        ("volume", "csv"),
        ("kixikilas-ativas", "csv"),
    ]
    assert eventos[0].ator == f"kixi_operador:{cenario['operador']['id']}"


async def test_rf_bko_05_rbac_e_erros(
    api: httpx.AsyncClient, engine: AsyncEngine, cenario: dict[str, Any]
) -> None:
    participante = cenario["participantes"][0]
    analista = next(iter(cenario["analistas"].values()))
    compliance = await operador(engine, Papel.KIXI_COMPLIANCE)
    supervisor = await operador(engine, Papel.BANCO_SUPERVISOR, cenario["a"]["id"])
    for quem in (participante, analista, supervisor, compliance):
        for tipo in ("volume", "participantes"):
            for formato in ("json", "csv"):
                r = await api.get(f"{URL}/{tipo}", headers=cab(quem), params={"formato": formato})
                assert r.status_code == 403, (quem.get("id"), tipo, r.text)
    assert (await api.get(f"{URL}/volume")).status_code == 401

    op = cab(cenario["operador"])
    assert (await api.get(f"{URL}/desempenho", headers=op)).status_code == 422
    r = await api.get(
        f"{URL}/excecoes", headers=op, params={"de": "2026-05-01", "ate": "2026-04-01"}
    )
    assert (r.status_code, r.json()["code"]) == (422, "periodo_invalido")
    r = await api.get(f"{URL}/volume", headers=op, params={"de": "2026-05-01", "ate": "2026-04-01"})
    assert (r.status_code, r.json()["code"]) == (422, "periodo_invalido")
    r = await api.get(f"{URL}/volume", headers=op, params={"de": "2020-01-01", "ate": "2026-04-01"})
    assert (r.status_code, r.json()["code"]) == (422, "periodo_invalido")


async def test_b3_datas_extremas_dao_422(api: httpx.AsyncClient, engine: AsyncEngine) -> None:
    # B3 (revisão S6): antes, um OverflowError dava 500.
    op = cab(await operador(engine, Papel.KIXI_OPERADOR))
    for params in (
        {"ate": "9999-12-31"},
        {"de": "0001-01-01", "ate": "2026-01-01"},
        {"de": "0001-01-01"},
        {"ate": "0001-01-01"},
    ):
        for tipo in ("volume", "comissao-banco", "kixikilas-ativas"):
            r = await api.get(f"{URL}/{tipo}", headers=op, params=params)
            assert (r.status_code, r.json()["code"]) == (422, "periodo_invalido"), params
