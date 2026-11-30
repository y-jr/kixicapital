"""Tarefas agendadas. Cada uma deve ser idempotente (RF-LIQ-06) e auditada (RF-BKO-06)."""

import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from kixi.config import get_settings
from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi
from kixi.modules.candidaturas import service as candidaturas
from kixi.workers.celery_app import celery_app


async def _expirar() -> int:
    # Um engine por execução (cada tarefa corre no seu event loop) e sem pool partilhado.
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    try:
        fabrica = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
        with em_contexto("job:expirar_candidaturas"):
            async with fabrica() as session:
                return await candidaturas.expirar(session)
    finally:
        await engine.dispose()


@celery_app.task(name="kixi.liquidacao.gerar_lotes_cobranca")
def gerar_lotes_cobranca() -> None:
    """RF-LIQ-01: lote de contribuições por banco para os ciclos em D-5."""
    raise NotImplementedError


@celery_app.task(name="kixi.liquidacao.liquidar_ciclos_d0")
def liquidar_ciclos_d0() -> None:
    """RF-LIQ-03/05: liquida ciclos reconciliados; abre exceção para os incompletos."""
    raise NotImplementedError


@celery_app.task(name="kixi.candidaturas.expirar")
def expirar_candidaturas() -> int:
    """RF-CAN-05: expira candidaturas sem resposta do banco e liberta vaga e capacidade."""
    return asyncio.run(_expirar())


@celery_app.task(name="kixi.faturacao.taxa_anual")
def cobrar_taxa_anual() -> None:
    """RF-FAT-01: inclui a taxa anual no lote do banco no aniversário da primeira ativação."""
    raise NotImplementedError


@celery_app.task(name="kixi.razao.balancete_diario")
def balancete_diario() -> None:
    """RF-RAZ-05: verifica que o razão soma zero e que o FLG bate com o banco; alerta se não."""
    raise NotImplementedError
