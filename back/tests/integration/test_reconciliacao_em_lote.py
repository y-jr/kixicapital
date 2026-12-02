"""A reconciliação credita as contribuições em lote (RNF-02, TC-22) sem mudar o resultado
registo a registo (RF-LIQ-02, RF-LIQ-06, TC-09): um ficheiro com contribuições executadas,
a mesma referência duas vezes, um débito recusado e um valor diferente, misturados."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from apoio import GatewaySimulado, correr, criar_banco, kixikila_ativa, sessoes
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.fila import FilaMemoria
from kixi.modules.liquidacao import lancamentos
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.liquidacao.models import Ciclo, Contribuicao, Excecao, Instrucao
from kixi.modules.notificacoes.service import MensageiroMemoria
from kixi.modules.razao import service as razao
from kixi.modules.razao.models import TransacaoRazao

pytestmark = pytest.mark.integration


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado


async def _estado(engine: AsyncEngine) -> dict[str, Any]:
    async with sessoes(engine)() as s:
        return {
            "transacoes": await s.scalar(select(func.count()).select_from(TransacaoRazao)),
            "contribuicoes": dict(
                (
                    await s.execute(
                        select(Contribuicao.estado, func.count()).group_by(Contribuicao.estado)
                    )
                ).all()
            ),
            "instrucoes": dict(
                (
                    await s.execute(
                        select(Instrucao.estado, func.count()).group_by(Instrucao.estado)
                    )
                ).all()
            ),
            "ciclo": await s.scalar(select(Ciclo.estado).where(Ciclo.numero == 1)),
            "excecoes": sorted((await s.scalars(select(Excecao.tipo))).all()),
        }


async def test_ficheiro_misto_da_o_mesmo_que_registo_a_registo(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    a = await criar_banco(engine, custodia=True, nome="Banco A")
    ativa = await kixikila_ativa(
        api, engine, mensageiro, banco_criador=a["id"], bancos=[a["id"]] * 4
    )
    kixikila_id = uuid.UUID(ativa["kixikila"]["id"])
    async with sessoes(engine)() as s:
        [ciclo, *_] = await liquidacao.ciclos_da_kixikila(s, kixikila_id)
    fila = FilaMemoria()
    gateway = GatewaySimulado(fila)
    await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    [lote] = gateway.novos_lotes()
    await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
    r1, r2, r3, r4 = gateway.executados(lote)

    # 1 executado, o mesmo outra vez (ignorado), 2 recusado, 3 com outro valor (exceção, e
    # credita antes o que espera), 4 executado.
    registos = [
        r1,
        r1,
        {**r2, "estado": "recusado", "motivo": "saldo_insuficiente"},
        {**r3, "valor": r3["valor"] + 1},
        r4,
    ]
    resultado = await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(lote["banco"], registos, lote_id=lote["lote_id"]),
    )
    assert (
        resultado.executados,
        resultado.ignorados,
        resultado.recusados,
        resultado.excecoes,
    ) == (2, 1, 1, 1)
    estado = await _estado(engine)
    assert estado["transacoes"] == 2
    assert estado["contribuicoes"] == {"creditada": 2, "falha": 1, "pendente": 1}
    assert estado["instrucoes"] == {"executada": 2, "recusada": 1, "enviada": 1}
    assert (estado["ciclo"], estado["excecoes"]) == ("em_cobranca", ["valor_divergente"])

    # Num ficheiro seguinte chegam a recusada (o banco cobre até D0) e a do valor certo: o
    # ciclo fica reconciliado e "Kixikila em liquidação" tem as 4 contribuições.
    resultado = await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(lote["banco"], [r2, r3, r1], lote_id=lote["lote_id"]),
    )
    assert (resultado.executados, resultado.ignorados, resultado.excecoes) == (2, 1, 0)
    estado = await _estado(engine)
    assert estado["transacoes"] == 4
    assert estado["contribuicoes"] == {"creditada": 4}
    assert estado["ciclo"] == "reconciliado"
    async with sessoes(engine)() as s:
        assert await razao.saldo(s, lancamentos.em_liquidacao(str(kixikila_id))) == -sum(
            r["valor"] for r in (r1, r2, r3, r4)
        )
        assert (await razao.verificar_equilibrio(s)).equilibrado
