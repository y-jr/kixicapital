"""Regras do razão garantidas pela BD (RF-RAZ-01, RF-RAZ-02, TC-13).

Convenção de sinal: débito > 0, crédito < 0 (`razao/domain.py`).
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from kixi.core.db import uuid7

pytestmark = pytest.mark.integration


async def _conta(conn: AsyncConnection, codigo: str) -> uuid.UUID:
    resultado = await conn.execute(
        text("SELECT id FROM conta_razao WHERE codigo = :c"), {"c": codigo}
    )
    return resultado.scalar_one()


async def _transacao(conn: AsyncConnection, linhas: list[int]) -> uuid.UUID:
    """Cria uma transação do razão com as linhas dadas, alternando entre duas contas fixas."""
    contas = [await _conta(conn, "flg_custodia"), await _conta(conn, "operacional_kixi")]
    transacao_id = uuid7()
    await conn.execute(
        text(
            "INSERT INTO transacao_razao (id, tipo, referencia, chave_idempotencia) "
            "VALUES (:id, 'teste', 'TC-13', :chave)"
        ),
        {"id": transacao_id, "chave": f"teste:{transacao_id}"},
    )
    await _lancamentos(conn, transacao_id, contas, linhas)
    return transacao_id


async def _lancamentos(
    conn: AsyncConnection, transacao_id: uuid.UUID, contas: list[uuid.UUID], linhas: list[int]
) -> None:
    for i, valor in enumerate(linhas):
        await conn.execute(
            text(
                "INSERT INTO lancamento (id, transacao_id, conta_id, valor) "
                "VALUES (:id, :t, :c, :v)"
            ),
            {"id": uuid7(), "t": transacao_id, "c": contas[i % 2], "v": valor},
        )


@pytest.fixture
async def transacao_fechada(engine: AsyncEngine) -> uuid.UUID:
    async with engine.begin() as conn:
        return await _transacao(conn, [150_000, -150_000])


# --- RF-RAZ-01: equilíbrio verificado no COMMIT -------------------------------------------


async def test_transacao_equilibrada_e_aceite(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        transacao_id = await _transacao(conn, [100_000, -99_000, -1_000])

    async with engine.connect() as conn:
        soma = await conn.scalar(
            text("SELECT sum(valor) FROM lancamento WHERE transacao_id = :t"),
            {"t": transacao_id},
        )
    assert soma == 0


async def test_linhas_entram_uma_a_uma_e_so_se_verifica_no_commit(engine: AsyncEngine) -> None:
    # A meio, a transação está desequilibrada; o trigger diferido não pode disparar aqui.
    async with engine.begin() as conn:
        transacao_id = await _transacao(conn, [500])
        contas = [await _conta(conn, "operacional_kixi")]
        await _lancamentos(conn, transacao_id, contas, [-500])


async def test_soma_diferente_de_zero_e_recusada_no_commit(engine: AsyncEngine) -> None:
    with pytest.raises(IntegrityError, match="não soma zero"):
        async with engine.begin() as conn:
            await _transacao(conn, [100_000, -99_999])


async def test_transacao_com_uma_so_linha_e_recusada(engine: AsyncEngine) -> None:
    with pytest.raises(IntegrityError, match="2 ou mais"):
        async with engine.begin() as conn:
            await _transacao(conn, [100_000])


async def test_transacao_sem_lancamentos_e_recusada(engine: AsyncEngine) -> None:
    with pytest.raises(IntegrityError, match="2 ou mais"):
        async with engine.begin() as conn:
            await _transacao(conn, [])


async def test_lancamento_com_valor_zero_e_recusado(engine: AsyncEngine) -> None:
    with pytest.raises(IntegrityError, match="ck_lancamento_nao_zero"):
        async with engine.begin() as conn:
            await _transacao(conn, [0, 0])


async def test_nao_se_acrescentam_lancamentos_a_transacao_fechada(
    engine: AsyncEngine, transacao_fechada: uuid.UUID
) -> None:
    # Um par equilibrado manteria a soma zero, mas alteraria uma transação já registada.
    with pytest.raises(IntegrityError, match="está fechada"):
        async with engine.begin() as conn:
            contas = [await _conta(conn, "flg_custodia"), await _conta(conn, "operacional_kixi")]
            await _lancamentos(conn, transacao_fechada, contas, [700, -700])


async def test_data_da_transacao_vem_da_bd(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        transacao_id = uuid7()
        await conn.execute(
            text(
                "INSERT INTO transacao_razao (id, tipo, referencia, chave_idempotencia, criada_em)"
                " VALUES (:id, 'teste', 'carimbo', :chave, '2000-01-01')"
            ),
            {"id": transacao_id, "chave": f"teste:{transacao_id}"},
        )
        contas = [await _conta(conn, "flg_custodia"), await _conta(conn, "operacional_kixi")]
        await _lancamentos(conn, transacao_id, contas, [1, -1])
        carimbo_da_bd = await conn.scalar(
            text(
                "SELECT criada_em = now() AND criada_xid = pg_current_xact_id()::text::bigint "
                "FROM transacao_razao WHERE id = :t"
            ),
            {"t": transacao_id},
        )
    assert carimbo_da_bd is True


async def test_chave_de_idempotencia_e_unica(
    engine: AsyncEngine, transacao_fechada: uuid.UUID
) -> None:
    with pytest.raises(IntegrityError, match="uq_transacao_razao_chave_idempotencia"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO transacao_razao (id, tipo, referencia, chave_idempotencia) "
                    "VALUES (:id, 'teste', 'repetida', :chave)"
                ),
                {"id": uuid7(), "chave": f"teste:{transacao_fechada}"},
            )


# --- RF-RAZ-02 / TC-13: lançamentos imutáveis ---------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE lancamento SET valor = valor * 2 WHERE transacao_id = :t",
        "DELETE FROM lancamento WHERE transacao_id = :t",
        "UPDATE transacao_razao SET referencia = 'alterada' WHERE id = :t",
        "DELETE FROM transacao_razao WHERE id = :t",
        "TRUNCATE lancamento",
        "TRUNCATE transacao_razao CASCADE",
    ],
    ids=[
        "update-lancamento",
        "delete-lancamento",
        "update-transacao",
        "delete-transacao",
        "truncate-lancamento",
        "truncate-transacao",
    ],
)
async def test_tc13_razao_recusa_alteracoes(
    engine: AsyncEngine, transacao_fechada: uuid.UUID, sql: str
) -> None:
    with pytest.raises(IntegrityError, match="só de acrescento"):
        async with engine.begin() as conn:
            parametros = {"t": transacao_fechada} if ":t" in sql else {}
            await conn.execute(text(sql), parametros)

    async with engine.connect() as conn:
        linhas = await conn.scalar(
            text("SELECT count(*) FROM lancamento WHERE transacao_id = :t"),
            {"t": transacao_fechada},
        )
    assert linhas == 2


async def test_estorno_corrige_por_nova_transacao(
    engine: AsyncEngine, transacao_fechada: uuid.UUID
) -> None:
    # A única forma de corrigir: uma transação nova com os sinais trocados.
    async with engine.begin() as conn:
        await _transacao(conn, [-150_000, 150_000])


# --- Ataques da revisão de segurança S0: tabelas temporárias com o mesmo nome -------------


async def test_tabela_temporaria_nao_engana_a_soma_zero(engine: AsyncEngine) -> None:
    with pytest.raises(IntegrityError, match="2 ou mais"):
        async with engine.begin() as conn:
            contas = [await _conta(conn, "flg_custodia")]
            transacao_id = await _transacao(conn, [])
            # Sem search_path fixo, o trigger leria esta tabela equilibrada em vez da real.
            await conn.execute(
                text(
                    "CREATE TEMP TABLE lancamento (transacao_id uuid, valor bigint) ON COMMIT DROP"
                )
            )
            await conn.execute(
                text("INSERT INTO pg_temp.lancamento VALUES (:t, 1), (:t, -1)"),
                {"t": transacao_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO public.lancamento (id, transacao_id, conta_id, valor) "
                    "VALUES (:id, :t, :c, 999999)"
                ),
                {"id": uuid7(), "t": transacao_id, "c": contas[0]},
            )


async def test_tabela_temporaria_nao_reabre_transacao_fechada(
    engine: AsyncEngine, transacao_fechada: uuid.UUID
) -> None:
    with pytest.raises(IntegrityError, match="está fechada"):
        async with engine.begin() as conn:
            contas = [await _conta(conn, "flg_custodia"), await _conta(conn, "operacional_kixi")]
            await conn.execute(
                text(
                    "CREATE TEMP TABLE transacao_razao ON COMMIT DROP AS "
                    "SELECT CAST(:t AS uuid) AS id, "
                    "pg_current_xact_id()::text::bigint AS criada_xid, now() AS criada_em"
                ),
                {"t": transacao_fechada},
            )
            for i, valor in enumerate([700, -700]):
                await conn.execute(
                    text(
                        "INSERT INTO public.lancamento (id, transacao_id, conta_id, valor) "
                        "VALUES (:id, :t, :c, :v)"
                    ),
                    {"id": uuid7(), "t": transacao_fechada, "c": contas[i], "v": valor},
                )


async def test_savepoint_nao_abre_excecao_a_transacao_fechada(
    engine: AsyncEngine,
) -> None:
    # Lançamentos dentro de um savepoint pertencem à mesma transação de BD de topo.
    async with engine.begin() as conn:
        transacao_id = await _transacao(conn, [300, -300])
        async with conn.begin_nested():
            contas = [await _conta(conn, "flg_custodia"), await _conta(conn, "operacional_kixi")]
            await _lancamentos(conn, transacao_id, contas, [50, -50])


async def test_contas_do_razao_nao_mudam_de_significado(engine: AsyncEngine) -> None:
    # Trocar flg_custodia por operacional_kixi mudaria o sentido de todos os saldos.
    with pytest.raises(IntegrityError, match="só de acrescento"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE conta_razao SET tipo = 'operacional_kixi' WHERE codigo = 'flg_custodia'"
                )
            )


# --- Contas fixas (secção 10.2) ------------------------------------------------------------


async def test_contas_fixas_do_razao_existem(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        resultado = await conn.execute(
            text("SELECT codigo, tipo FROM conta_razao WHERE dono_id IS NULL")
        )
        contas = {codigo: tipo for codigo, tipo in resultado}
    assert contas == {
        "flg_custodia": "flg_custodia",
        "receita_comissoes": "receita_comissoes",
        "receita_taxa_anual": "receita_taxa_anual",
        "operacional_kixi": "operacional_kixi",
        "iva_a_pagar": "iva_a_pagar",  # S4, questão 10
    }
