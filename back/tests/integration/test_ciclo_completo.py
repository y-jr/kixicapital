"""TC-16: uma kixikila do início ao fim, com o relógio controlado (S4, RF-LIQ, RF-RAZ).

6 participantes de 2 bancos (4 do banco A, criador e de custódia; 2 do banco B), 6 ciclos.
O relógio é a data `hoje` passada aos jobs (D−5, D0, primeiro dia útil do mês). O gateway e
os bancos são simulados com os envelopes do contrato da fila. No fim, cada um recebeu
exatamente uma cabeça líquida e o FLG e as "Kixikila em liquidação" estão a zero, depois de
pagas as comissões e transferida a receita (secção 10.3).
"""

import uuid
from collections.abc import AsyncIterator
from datetime import date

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
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.fila import FilaMemoria
from kixi.core.security import Papel
from kixi.modules.liquidacao import clkc, lancamentos
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.mercado import service as mercado
from kixi.modules.notificacoes.service import MensageiroMemoria
from kixi.modules.razao import service as razao
from kixi.modules.razao.models import TransacaoRazao

pytestmark = [pytest.mark.integration, pytest.mark.ciclo]


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    """BD só deste teste: os jobs tratam todos os ciclos e o FLG é global."""
    yield engine_isolado


def _conta(numero: str) -> str:
    return numero.replace(" ", "").upper().removeprefix("AO06")


async def _aprovar(
    engine: AsyncEngine, fila: FilaMemoria, lote_id: uuid.UUID, custodia: str, dia: date
) -> None:
    """A2: antes de aprovar uma saída do FLG, o banco de custódia envia o extrato."""
    assert (await extrato_que_confere(engine, custodia, dia)).confere
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    await correr(
        engine,
        clkc.aprovar_lote,
        fila,
        lote_id,
        uuid.UUID(financeiro["id"]),
        uuid.uuid4().hex,
        ator=f"kixi_financeiro:{financeiro['id']}",
    )


async def _responder(engine: AsyncEngine, gateway: GatewaySimulado) -> list[dict]:  # type: ignore[type-arg]
    """O gateway envia cada lote novo e o banco executa todas as instruções."""
    lotes = gateway.novos_lotes()
    for lote in lotes:
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
        resultado = await correr(
            engine,
            liquidacao.importar_retorno,
            gateway.retorno(lote["banco"], gateway.executados(lote), lote_id=lote["lote_id"]),
        )
        assert (resultado.executados, resultado.excecoes) == (len(lote["registos"]), 0)
    return lotes


async def test_tc16_kixikila_completa(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    a = await criar_banco(engine, custodia=True, nome="Banco A")
    b = await criar_banco(engine, nome="Banco B", dia_salario=10)
    ativa = await kixikila_ativa(
        api,
        engine,
        mensageiro,
        banco_criador=a["id"],
        bancos=[a["id"]] * 4 + [b["id"]] * 2,
        contribuicao=250_000 * KZ,
        nivel="secundario",
    )
    kixikila_id = uuid.UUID(ativa["kixikila"]["id"])
    async with sessoes(engine)() as s:
        ciclos = await liquidacao.ciclos_da_kixikila(s, kixikila_id)
    assert len(ciclos) == 6
    fila = FilaMemoria()
    gateway = GatewaySimulado(fila)
    pagos: list[dict] = []  # type: ignore[type-arg]

    for ciclo in ciclos:
        # D−5: um lote por banco do participante, sem aprovação, logo na fila.
        cobranca = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
        assert (cobranca.ciclos, cobranca.contribuicoes, len(cobranca.lotes)) == (1, 6, 2)
        de_novo = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
        assert (de_novo.contribuicoes, de_novo.lotes) == (0, [])  # RF-LIQ-06
        lotes = await _responder(engine, gateway)
        assert sorted(len(lote["registos"]) for lote in lotes) == [2, 4]
        assert {lote["tipo"] for lote in lotes} == {"contribuicoes"}
        assert all(
            r["tipo"] == "debito" and r["valor"] == 250_000 * KZ
            for lote in lotes
            for r in lote["registos"]
        )

        # D0: liquida (com o IVA) e gera o pagamento, por aprovar: nada sai sem aprovação.
        d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
        assert d0.liquidados == 1 and d0.lote_pagamentos is not None
        assert (
            await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
        ).lote_pagamentos is None
        assert gateway.novos_lotes() == []
        await _aprovar(engine, fila, d0.lote_pagamentos, a["codigo"], ciclo.data_liquidacao)
        [pagamento] = await _responder(engine, gateway)
        assert (pagamento["banco"], pagamento["tipo"]) == (a["codigo"], "pagamentos")
        [registo] = pagamento["registos"]
        assert (registo["tipo"], registo["valor"]) == ("credito", 1_485_000 * KZ)
        pagos.append(registo)

    # Repartição no primeiro dia útil do mês seguinte ao último D0 (RF-LIQ-07).
    ultimo = ciclos[-1].data_liquidacao
    ano, mes = (ultimo.year + 1, 1) if ultimo.month == 12 else (ultimo.year, ultimo.month + 1)
    dia = liquidacao.primeiro_dia_util(ano, mes)
    antes = await correr(engine, liquidacao.reparticao_mensal, date(ano, mes, 1))
    if date(ano, mes, 1) < dia:
        assert antes.lote_comissoes is None and antes.lote_receita is None
    reparticao = await correr(engine, liquidacao.reparticao_mensal, dia)
    assert reparticao.lote_comissoes is not None and reparticao.lote_receita is not None
    de_novo = await correr(engine, liquidacao.reparticao_mensal, dia)
    assert (de_novo.lote_comissoes, de_novo.lote_receita) == (None, None)
    assert gateway.novos_lotes() == []  # por aprovar
    await _aprovar(engine, fila, reparticao.lote_comissoes, a["codigo"], dia)
    await _aprovar(engine, fila, reparticao.lote_receita, a["codigo"], dia)
    saidas = {lote["tipo"]: lote for lote in await _responder(engine, gateway)}
    assert sorted(r["valor"] for r in saidas["comissoes"]["registos"]) == [
        6 * 2_250 * KZ,
        6 * 2_250 * KZ,
    ]
    assert [r["valor"] for r in saidas["receita"]["registos"]] == [6 * 10_500 * KZ]

    # Cada participante recebeu exatamente uma cabeça líquida, na sua conta.
    contas = sorted(_conta(p["numero_conta"]) for p in ativa["participantes"])
    assert sorted(r["conta"] for r in pagos) == contas
    assert {r["valor"] for r in pagos} == {1_485_000 * KZ}

    async with sessoes(engine)() as s:
        verificacao = await razao.verificar_equilibrio(s)
        balancete = await razao.balancete(s)
        saldos = {c.codigo: c.saldo for c in balancete.contas}
        k = await mercado.obter(s, kixikila_id)
        pagamentos = await s.scalar(
            select(func.count()).where(TransacaoRazao.tipo == "pagamento_confirmado")
        )
    assert verificacao.equilibrado and balancete.total == 0
    assert not verificacao.contas_com_natureza_errada
    assert saldos[str(lancamentos.FLG)] == 0
    assert saldos[str(lancamentos.em_liquidacao(str(kixikila_id)))] == 0
    assert saldos[f"comissao_a_pagar_banco:{a['id']}"] == 0
    assert saldos[f"comissao_a_pagar_banco:{b['id']}"] == 0
    assert all(v == 0 for c, v in saldos.items() if c.startswith("a_pagar_participante:"))
    assert saldos["operacional_kixi"] == 6 * 10_500 * KZ
    assert saldos["iva_a_pagar"] == -6 * 128_947
    assert saldos["receita_comissoes"] == -6 * 921_053
    assert pagamentos == 6
    assert k.estado == "concluida"
    for p in ativa["participantes"]:
        capacidade = (await api.get("/api/v1/me/capacidade", headers=cab(p))).json()
        assert capacidade["compromisso_global"] == 0  # reservas libertadas

    # O balancete na API (RF-RAZ-04/05).
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    # O extrato do fim do dia: o FLG a zero também no banco.
    final = await extrato_que_confere(engine, a["codigo"], dia)
    assert (final.confere, final.saldo_razao) == (True, 0)
    r = await api.get(
        "/api/v1/admin/razao/balancete", headers=cab(financeiro), params={"data": dia.isoformat()}
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["total"], corpo["equilibrado"]) == (0, True)
    [em_liquidacao] = corpo["kixikilas_em_liquidacao"]
    assert (em_liquidacao["saldo"], em_liquidacao["estado"]) == (0, "concluida")
    verificacoes = {v["codigo"]: v["ok"] for v in corpo["verificacoes"]}
    assert verificacoes["kixikilas_concluidas_a_zero"] is True
    assert verificacoes["flg_confere"] is True  # A2: o último extrato confere com o razão
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM excecao")) == 0
