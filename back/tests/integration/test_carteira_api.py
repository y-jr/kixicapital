"""Carteira e movimentos (RF-CAR-01 a 03, ecrãs 11 e 20), sobre a BD real e a CLKC.

Os valores do mockup: comprometido 150.000 Kz por mês, reservado em análise 100.000 Kz e um
recebimento de 495.000 Kz com a comissão de 5.000 Kz descontada (cabeça de 500.000 Kz).
E o isolamento: cada participante só vê os seus movimentos (IDOR).
"""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from apoio import (
    KZ,
    GatewaySimulado,
    assinar_mandato,
    cab,
    candidatar,
    correr,
    criar_banco,
    extrato_que_confere,
    kixikila_ativa,
    kixikila_publicada,
    operador,
    participante_com_sessao,
    sessoes,
    validar,
)
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.fila import FilaMemoria
from kixi.core.security import Papel
from kixi.modules.liquidacao import clkc
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    """BD só deste teste: os jobs da CLKC tratam todos os ciclos devidos."""
    yield engine_isolado


async def _responder(engine: AsyncEngine, gateway: GatewaySimulado) -> None:
    for lote in gateway.novos_lotes():
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
        await correr(
            engine,
            liquidacao.importar_retorno,
            gateway.retorno(lote["banco"], gateway.executados(lote), lote_id=lote["lote_id"]),
        )


async def _ciclo(
    engine: AsyncEngine, fila: FilaMemoria, gateway: GatewaySimulado, custodia: str, ciclo: Any
) -> None:
    """D−5 (cobrança executada), D0 (liquidação) e o pagamento aprovado e confirmado."""
    await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    await _responder(engine, gateway)
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    assert d0.lote_pagamentos is not None
    assert (await extrato_que_confere(engine, custodia, ciclo.data_liquidacao)).confere
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    await correr(
        engine,
        clkc.aprovar_lote,
        fila,
        d0.lote_pagamentos,
        uuid.UUID(financeiro["id"]),
        uuid.uuid4().hex,
        ator=f"kixi_financeiro:{financeiro['id']}",
    )
    await _responder(engine, gateway)


async def _ativa_com(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    banco: uuid.UUID,
    analista: dict[str, str],
    participantes: list[dict[str, Any]],
    **kixikila: Any,
) -> dict[str, Any]:
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    k = await kixikila_publicada(
        api, criador, publicador, banco, participantes=len(participantes), **kixikila
    )
    candidaturas = []
    for posicao, p in enumerate(participantes, start=1):
        r = await candidatar(api, p, k["id"], preferencias=[posicao])
        assert r.status_code == 201, r.text
        candidaturas.append(r.json()["id"])
    for c in candidaturas:
        r = await api.post(
            f"/api/v1/banco/candidaturas/{c}/decisao",
            headers=cab(analista),
            json={"aprovado": True},
        )
        assert r.status_code == 200, r.text
    for p, c in zip(participantes, candidaturas, strict=True):
        assert (await assinar_mandato(api, mensageiro, p, c)).status_code == 200
    return k


async def test_carteira_com_os_valores_do_mockup_e_isolamento(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    a = await criar_banco(engine, custodia=True, nome="BAI")
    analista = await operador(engine, Papel.BANCO_ANALISTA, a["id"])

    # K-0987 do mockup: 2 × 250.000 Kz (cabeça 500.000); eu recebo no ciclo 1.
    antiga = await kixikila_ativa(
        api,
        engine,
        mensageiro,
        banco_criador=a["id"],
        bancos=[a["id"], a["id"]],
        contribuicao=250_000 * KZ,
        nivel="secundario",
    )
    eu, colega = antiga["participantes"]
    async with sessoes(engine)() as s:
        ciclos = await liquidacao.ciclos_da_kixikila(s, uuid.UUID(antiga["kixikila"]["id"]))
    fila = FilaMemoria()
    gateway = GatewaySimulado(fila)
    for ciclo in ciclos:
        await _ciclo(engine, fila, gateway, a["codigo"], ciclo)

    # K-1041: ativa, 150.000 Kz por mês (com outra pessoa).
    outro = await participante_com_sessao(api, mensageiro, a["id"])
    await validar(api, analista, outro)
    ativa = await _ativa_com(
        api,
        engine,
        mensageiro,
        a["id"],
        analista,
        [eu, outro],
        contribuicao_mensal=150_000 * KZ,
        nivel="secundario",
    )
    # K-1045: em análise, 100.000 Kz.
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    em_analise = await kixikila_publicada(
        api, criador, publicador, a["id"], participantes=3, contribuicao_mensal=100_000 * KZ
    )
    assert (await candidatar(api, eu, em_analise["id"])).status_code == 201

    r = await api.get("/api/v1/me/carteira", headers=cab(eu))
    assert r.status_code == 200, r.text
    carteira = r.json()
    assert carteira["comprometido_mes"] == 150_000 * KZ
    assert carteira["reservado_em_analise"] == 100_000 * KZ
    assert carteira["total_recebido"] == 495_000 * KZ
    assert carteira["total_contribuido"] == 2 * 250_000 * KZ
    # Regra 6.3: min(L) = 30% (terciário e secundário) × 850.000 − 250.000 = 5.000 Kz.
    assert carteira["capacidade_disponivel"] == 5_000 * KZ
    async with sessoes(engine)() as s:
        ciclos_ativa = await liquidacao.ciclos_da_kixikila(s, uuid.UUID(ativa["id"]))
    debito = carteira["proximo_debito"]
    assert (debito["data"], debito["valor"], debito["referencia"]) == (
        ciclos_ativa[0].data_instrucao.isoformat(),
        150_000 * KZ,
        ativa["referencia"],
    )
    recebimento = carteira["proximo_recebimento"]
    assert recebimento["valor"] == 297_000 * KZ  # 2 × 150.000 − 1%
    assert recebimento["data"] == ciclos_ativa[0].data_liquidacao.isoformat()
    assert recebimento["condicional"] is False

    r = await api.get("/api/v1/me/movimentos", headers=cab(eu))
    movimentos = r.json()
    tipos = [(m["tipo"], m["valor"]) for m in movimentos["itens"]]
    assert sorted(tipos) == sorted(
        [
            ("contribuicao", -250_000 * KZ),
            ("contribuicao", -250_000 * KZ),
            ("recebimento", 495_000 * KZ),
        ]
    )
    [recebido] = [m for m in movimentos["itens"] if m["tipo"] == "recebimento"]
    assert (recebido["cabeca"], recebido["comissao"]) == (500_000 * KZ, 5_000 * KZ)
    assert recebido["descricao"] == f"Recebimento {antiga['kixikila']['referencia']}"
    assert recebido["data"] == ciclos[0].data_liquidacao.isoformat()
    assert [m["data"] for m in movimentos["itens"]] == sorted(
        (m["data"] for m in movimentos["itens"]), reverse=True
    )
    proximos = {(p["tipo"], p["referencia"]) for p in movimentos["proximos"]}
    assert ("debito", ativa["referencia"]) in proximos
    assert ("recebimento", ativa["referencia"]) in proximos
    so_recebimentos = (
        await api.get("/api/v1/me/movimentos", headers=cab(eu), params={"tipo": "recebimentos"})
    ).json()
    assert [m["tipo"] for m in so_recebimentos["itens"]] == ["recebimento"]
    taxas = (
        await api.get("/api/v1/me/movimentos", headers=cab(eu), params={"tipo": "taxas"})
    ).json()
    assert taxas["itens"] == []

    # Isolamento: o colega da K-0987 só vê o recebimento dele (no ciclo 2) e não o meu.
    dele = (await api.get("/api/v1/me/movimentos", headers=cab(colega))).json()
    assert not {m["id"] for m in dele["itens"]} & {m["id"] for m in movimentos["itens"]}
    assert [m["valor"] for m in dele["itens"] if m["tipo"] == "recebimento"] == [495_000 * KZ]
    carteira_dele = (await api.get("/api/v1/me/carteira", headers=cab(colega))).json()
    assert (carteira_dele["comprometido_mes"], carteira_dele["reservado_em_analise"]) == (0, 0)
    # Sem nada: tudo a zero.
    novo = await participante_com_sessao(api, mensageiro, a["id"])
    vazia = (await api.get("/api/v1/me/carteira", headers=cab(novo))).json()
    assert vazia["total_recebido"] == vazia["total_contribuido"] == 0
    assert vazia["proximo_debito"] is None and vazia["capacidade_disponivel"] == 0
    assert (await api.get("/api/v1/me/movimentos", headers=cab(novo))).json()["itens"] == []

    # Só participantes; e um cursor adulterado é recusado.
    r = await api.get("/api/v1/me/carteira", headers=cab(analista))
    assert r.status_code == 403
    r = await api.get("/api/v1/me/movimentos", headers=cab(eu), params={"cursor": "%%%"})
    assert r.json()["code"] == "cursor_invalido"
