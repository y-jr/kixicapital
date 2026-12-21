import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from kixi.config import get_settings
from kixi.modelos import metadata

target_metadata = metadata

# Tabelas já migradas. Os modelos dos outros módulos existem em `kixi.modelos`, mas só
# entram no esquema na migração do sprint que os implementa (secção 15 dos requisitos).
# Quando um módulo novo for migrado, acrescentar aqui as suas tabelas antes do autogenerate.
TABELAS_MIGRADAS = frozenset(
    {
        # S0 — persistência base
        "banco",  # dependência de FK de conta_bancaria e operador
        "utilizador",
        "conta_bancaria",
        "operador",
        "parametro",
        "auditoria",
        "conta_razao",
        "transacao_razao",
        "lancamento",
        "sessao",  # S0 passo 3 — refresh tokens (RNF-08)
        # S1 — validação bancária
        "validacao_bancaria",
        # S2 — mercado e candidaturas
        "kixikila",
        "participacao",
        "reserva_capacidade",
        # S3 — ordem de recebimento (calendário)
        "ciclo",
        # S4 — razão, CLKC e exceções
        "contribuicao",
        "lote",
        "instrucao",
        "ficheiro_bancario",
        "excecao",
        "excecao_evento",
        "extrato_flg",  # S4, revisão de segurança (0008)
        "verificacao_razao",
        # S5 — taxa anual (0009)
        "taxa_anual",
        # S5 — notificações (0010)
        "notificacao",
        "preferencias_notificacao",
        "dispositivo",
        # Pós-S6 — selos da auditoria (0012; as partições `auditoria_p*` ficam de fora)
        "auditoria_selo",
        # Backoffice — operadores, bancos e convites (0016)
        "proposta_admin",
        "convite_operador",
    }
)


def _incluir(objeto, nome, tipo, refletido, comparar_com) -> bool:  # type: ignore[no-untyped-def]
    if tipo == "table":
        return nome in TABELAS_MIGRADAS
    tabela = getattr(objeto, "table", None)
    return tabela is None or tabela.name in TABELAS_MIGRADAS


def _url() -> str:
    # Os testes de integração injetam o URL do contentor por `sqlalchemy.url`.
    return context.config.get_main_option("sqlalchemy.url") or get_settings().database_url


def _correr(connection) -> None:  # type: ignore[no-untyped-def]
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_object=_incluir,
    )
    with context.begin_transaction():
        context.run_migrations()


async def _online() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as conn:
        await conn.run_sync(_correr)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(
        url=_url(), target_metadata=target_metadata, literal_binds=True, include_object=_incluir
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_online())
