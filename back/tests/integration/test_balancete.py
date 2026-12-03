"""TC-14: o balancete apanha um desequilíbrio injetado (RF-RAZ-05) e TC-13 na conta do IVA.

O desequilíbrio só se consegue injetar como dono das tabelas, desligando os triggers do
razão (a app em produção não é dona; ver migrations/versions/README.md). Tudo numa
transação que no fim se desfaz.
"""

import logging
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from apoio import cab, correr, operador
from prometheus_client import REGISTRY
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi, uuid7
from kixi.core.security import Papel
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.liquidacao.lancamentos import IVA, OPERACIONAL
from kixi.modules.razao import service as razao
from kixi.modules.razao.domain import Transacao, credito, debito

pytestmark = pytest.mark.integration


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado


def _metrica(nome: str, **etiquetas: str) -> float | None:
    return REGISTRY.get_sample_value(nome, etiquetas)


async def _registar(session: AsyncSession, valor: int) -> bool:
    chave = f"teste:{uuid7()}"
    feito = await razao.registar(
        session,
        Transacao("teste", "TC-14", chave, (debito(OPERACIONAL, valor), credito(IVA, valor))),
    )
    await session.commit()
    return feito


async def test_tc14_desequilibrio_injetado_dispara_o_alerta(
    api: httpx.AsyncClient, engine: AsyncEngine, caplog: pytest.LogCaptureFixture
) -> None:
    assert await correr(engine, _registar, 1_000)
    assert (await correr(engine, liquidacao.verificar_balancete)).equilibrado
    assert _metrica("kixi_razao_desequilibrio_centimos") == 0  # RNF-14: equilibrado

    caplog.set_level(logging.ERROR, logger="kixi.clkc")
    async with engine.connect() as conn:
        transacao = await conn.begin()
        # Como dono: desliga os triggers do razão e acrescenta uma linha a uma transação fechada.
        await conn.execute(text("ALTER TABLE lancamento DISABLE TRIGGER USER"))
        await conn.execute(
            text(
                "INSERT INTO lancamento (id, transacao_id, conta_id, valor)"
                " SELECT :id, t.id, c.id, 1 FROM transacao_razao t, conta_razao c"
                " WHERE t.referencia = 'TC-14' AND c.codigo = 'flg_custodia' LIMIT 1"
            ),
            {"id": uuid7()},
        )
        session = AsyncSession(
            bind=conn,
            sync_session_class=SessaoKixi,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        with em_contexto("job:verificar_balancete"):
            verificacao = await liquidacao.verificar_balancete(session)
            await session.flush()
        assert not verificacao.equilibrado
        assert verificacao.total == 1 and len(verificacao.transacoes_desequilibradas) == 1
        excecoes = (
            await conn.execute(text("SELECT tipo, chave FROM excecao WHERE estado = 'aberta'"))
        ).all()
        assert [(t, c) for t, c in excecoes] == [("balancete_desequilibrado", "balancete")]
        assert any(r.message == "balancete_desequilibrado" for r in caplog.records)
        # RNF-14: o alerta RazaoDesequilibrado (gauge ≠ 0) e a exceção aberta por tipo.
        assert _metrica("kixi_razao_desequilibrio_centimos") == 1
        assert _metrica("kixi_razao_transacoes_desequilibradas") == 1
        assert _metrica("kixi_excecoes_abertas", tipo="balancete_desequilibrado") == 1
        assert _metrica("kixi_excecoes_abertas", tipo="contribuicao_em_falta") == 0
        await session.close()
        await transacao.rollback()

    # Desfeito: o razão volta a fechar e os triggers voltam a estar ligados.
    assert (await correr(engine, liquidacao.verificar_balancete)).equilibrado
    assert _metrica("kixi_razao_desequilibrio_centimos") == 0
    assert _metrica("kixi_excecoes_abertas", tipo="balancete_desequilibrado") == 0
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    compliance = await operador(engine, Papel.KIXI_COMPLIANCE)
    for quem in (financeiro, compliance):
        r = await api.get("/api/v1/admin/razao/balancete", headers=cab(quem))
        assert r.status_code == 200 and r.json()["equilibrado"] is True
    operador_kixi = await operador(engine, Papel.KIXI_OPERADOR)
    r = await api.get("/api/v1/admin/razao/balancete", headers=cab(operador_kixi))
    assert r.status_code == 403


async def test_linhas_de_uma_chave_que_nao_existe(engine: AsyncEngine) -> None:
    """`linhas_da_transacao` distingue "não lançado" (None) de "lançado" (as linhas): é por
    aqui que o D0 sabe quanto voltar a pagar (`_valor_a_pagar`)."""
    assert await correr(engine, razao.linhas_da_transacao, f"teste:{uuid7()}") is None
    chave = f"teste:{uuid7()}"
    t = Transacao("teste", "linhas", chave, (debito(OPERACIONAL, 9), credito(IVA, 9)))

    async def registar(session: AsyncSession) -> None:
        await razao.registar(session, t)
        await session.commit()

    await correr(engine, registar)
    assert await correr(engine, razao.linhas_da_transacao, chave) == {
        str(OPERACIONAL): 9,
        str(IVA): -9,
    }


async def test_tc13_conta_do_iva_e_imutavel(engine: AsyncEngine) -> None:
    """TC-13 na conta nova (questão 10): os lançamentos do IVA não se alteram nem apagam."""
    assert await correr(engine, _registar, 500)
    # Reprocessar a mesma chave não lança outra vez; com outros valores, recusa.
    chave = f"teste:{uuid.uuid4()}"
    t = Transacao("teste", "TC-13", chave, (debito(OPERACIONAL, 7), credito(IVA, 7)))

    async def duas_vezes(session: AsyncSession) -> tuple[bool, bool]:
        primeira = await razao.registar(session, t)
        segunda = await razao.registar(session, t)
        await session.commit()
        return primeira, segunda

    assert await correr(engine, duas_vezes) == (True, False)

    async def divergente(session: AsyncSession) -> None:
        await razao.registar(
            session, Transacao("teste", "TC-13", chave, (debito(OPERACIONAL, 8), credito(IVA, 8)))
        )

    with pytest.raises(razao.TransacaoDivergente):
        await correr(engine, divergente)
    for sql in (
        "UPDATE lancamento SET valor = valor * 2 WHERE conta_id ="
        " (SELECT id FROM conta_razao WHERE codigo = 'iva_a_pagar')",
        "DELETE FROM lancamento WHERE conta_id ="
        " (SELECT id FROM conta_razao WHERE codigo = 'iva_a_pagar')",
        "DELETE FROM conta_razao WHERE codigo = 'iva_a_pagar'",
    ):
        with pytest.raises(DBAPIError, match="só de acrescento"):
            async with engine.begin() as conn:
                await conn.execute(text(sql))
