"""`razao.registar_varias` (RNF-02, TC-22): as garantias de `registar` (RF-RAZ-01, RF-LIQ-06)
para muitas transações de uma vez — idempotente pela chave, divergência é erro, sem commit —
e o que a BD verifica no COMMIT continua a valer."""

import uuid

import pytest
from apoio import sessoes
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.modules.liquidacao import lancamentos
from kixi.modules.razao import service as razao
from kixi.modules.razao.models import ContaRazao, Lancamento, TransacaoRazao

pytestmark = pytest.mark.integration


def _contribuicoes(kixikila: str, n: int, valor: int = 10_000) -> list[razao.Transacao]:
    """`n` contribuições de uma kixikila nova (cria a conta "em liquidação" dela)."""
    return [lancamentos.contribuicao_creditada(kixikila, f"p{i}", 1, valor + i) for i in range(n)]


async def _contagem(engine: AsyncEngine, prefixo: str) -> tuple[int, int, int]:
    async with sessoes(engine)() as s:
        transacoes = await s.scalar(
            select(func.count()).where(TransacaoRazao.chave_idempotencia.like(f"{prefixo}%"))
        )
        linhas = await s.scalar(
            select(func.count())
            .select_from(Lancamento)
            .join(TransacaoRazao, TransacaoRazao.id == Lancamento.transacao_id)
            .where(TransacaoRazao.chave_idempotencia.like(f"{prefixo}%"))
        )
        contas = await s.scalar(
            select(func.count()).where(ContaRazao.codigo.like(f"%{prefixo.split(':')[1]}%"))
        )
    return int(transacoes or 0), int(linhas or 0), int(contas or 0)


async def test_regista_em_blocos_e_e_idempotente(engine: AsyncEngine) -> None:
    kixikila = str(uuid.uuid4())
    prefixo = f"contrib:{kixikila}:"
    transacoes = _contribuicoes(kixikila, 2_500)  # mais do que um bloco de INSERT
    async with sessoes(engine)() as s:
        assert await razao.registar_varias(s, transacoes) == 2_500
        await s.commit()
    assert await _contagem(engine, prefixo) == (2_500, 5_000, 1)
    async with sessoes(engine)() as s:
        assert await razao.saldo(s, lancamentos.em_liquidacao(kixikila)) == -sum(
            10_000 + i for i in range(2_500)
        )
        # Reprocessar (TC-09): nada muda; um lote misto só insere as novas.
        assert await razao.registar_varias(s, transacoes) == 0
        assert await razao.registar_varias(s, _contribuicoes(kixikila, 2_502)) == 2
        assert await razao.registar(s, transacoes[0]) is False
        await s.commit()
    assert await _contagem(engine, prefixo) == (2_502, 5_004, 1)


async def test_chave_existente_com_outros_valores_e_erro(engine: AsyncEngine) -> None:
    kixikila = str(uuid.uuid4())
    async with sessoes(engine)() as s:
        await razao.registar_varias(s, _contribuicoes(kixikila, 3))
        await s.commit()
    outra = _contribuicoes(str(uuid.uuid4()), 2)
    divergente = lancamentos.contribuicao_creditada(kixikila, "p1", 1, 99_999)
    async with sessoes(engine)() as s:
        with pytest.raises(razao.TransacaoDivergente):
            await razao.registar_varias(s, [*outra, divergente])
        await s.rollback()
    assert await _contagem(engine, f"contrib:{kixikila}:") == (3, 6, 1)


async def test_a_mesma_chave_duas_vezes_no_lote(engine: AsyncEngine) -> None:
    kixikila = str(uuid.uuid4())
    [t] = _contribuicoes(kixikila, 1)
    async with sessoes(engine)() as s:
        assert await razao.registar_varias(s, [t, t]) == 1  # igual: uma só
        with pytest.raises(razao.TransacaoDivergente):
            await razao.registar_varias(
                s, [t, lancamentos.contribuicao_creditada(kixikila, "p0", 1, 1)]
            )
        await s.rollback()


async def test_lista_vazia(engine: AsyncEngine) -> None:
    async with sessoes(engine)() as s:
        assert await razao.registar_varias(s, []) == 0
