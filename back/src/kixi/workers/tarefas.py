"""Tarefas agendadas e mensagens do gateway. Cada uma é idempotente (RF-LIQ-06) e auditada
(RF-BKO-06): as tarefas usam `acks_late`, por isso assume-se que podem correr duas vezes.

Padrão: um engine sem pool por execução (cada tarefa corre no seu event loop), o contexto
`job:<nome>` para a auditoria e uma transação por unidade de trabalho (o caso de uso faz o
commit). Nenhum log leva o conteúdo das mensagens (têm números de conta).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from kixi.config import get_settings
from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi
from kixi.core.envelope import EnvelopeInvalido, id_do_envelope
from kixi.core.fila import FilaCelery
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.liquidacao import service as liquidacao
from kixi.workers.celery_app import celery_app

_log = logging.getLogger("kixi.workers")


async def _correr[T](job: str, caso: Callable[[AsyncSession], Awaitable[T]]) -> T:
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    try:
        fabrica = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
        with em_contexto(f"job:{job}"):
            async with fabrica() as session:
                return await caso(session)
    finally:
        await engine.dispose()


async def _expirar() -> int:
    return await _correr("expirar_candidaturas", candidaturas.expirar)


@celery_app.task(name="kixi.candidaturas.expirar")
def expirar_candidaturas() -> int:
    """RF-CAN-05: expira candidaturas sem resposta do banco e liberta vaga e capacidade."""
    return asyncio.run(_expirar())


@celery_app.task(name="kixi.liquidacao.gerar_lotes_cobranca")
def gerar_lotes_cobranca() -> int:
    """RF-LIQ-01 (D−5): contribuições e lotes de cobrança por banco; saem logo pela fila."""

    async def caso(session: AsyncSession) -> int:
        return (await liquidacao.gerar_lotes_cobranca(session, FilaCelery())).contribuicoes

    return asyncio.run(_correr("gerar_lotes_cobranca", caso))


@celery_app.task(name="kixi.liquidacao.liquidar_ciclos_d0")
def liquidar_ciclos_d0() -> int:
    """RF-LIQ-03/05 (D0): liquida os ciclos reconciliados (lote de pagamento por aprovar) e
    suspende os que têm contribuições em falta."""

    async def caso(session: AsyncSession) -> int:
        return (await liquidacao.liquidar_ciclos_d0(session)).liquidados

    return asyncio.run(_correr("liquidar_ciclos_d0", caso))


@celery_app.task(name="kixi.liquidacao.reparticao_mensal")
def reparticao_mensal() -> str | None:
    """RF-LIQ-07: no primeiro dia útil do mês, os lotes de comissões e de receita."""

    async def caso(session: AsyncSession) -> str | None:
        return (await liquidacao.reparticao_mensal(session)).periodo

    return asyncio.run(_correr("reparticao_mensal", caso))


@celery_app.task(name="kixi.liquidacao.enviar_lotes_aprovados")
def enviar_lotes_aprovados() -> int:
    """Volta a pôr na fila os lotes aprovados que o gateway ainda não confirmou."""

    async def caso(session: AsyncSession) -> int:
        return await liquidacao.enviar_lotes_aprovados(session, FilaCelery())

    return asyncio.run(_correr("enviar_lotes_aprovados", caso))


def _mensagem(tarefa: str, envelope: Any, caso: Callable[[AsyncSession], Awaitable[Any]]) -> None:
    """Uma mensagem do gateway: um envelope inválido é recusado e registado sem o conteúdo
    (contrato da fila); não se repete (repetir não o tornaria válido)."""
    try:
        asyncio.run(_correr(tarefa, caso))
    except EnvelopeInvalido as erro:
        _log.error(
            "mensagem_recusada",
            extra={"tarefa": tarefa, "id": id_do_envelope(envelope), "erro": str(erro)},
        )


@celery_app.task(name="kixi.liquidacao.registar_envio")
def registar_envio(envelope: Any) -> None:
    """Contrato da fila: o gateway enviou (ou não) o lote."""

    async def caso(session: AsyncSession) -> None:
        await liquidacao.registar_envio(session, envelope)

    _mensagem("registar_envio", envelope, caso)


@celery_app.task(name="kixi.liquidacao.importar_retorno")
def importar_retorno(envelope: Any) -> None:
    """Contrato da fila: um ficheiro de retorno validado pelo gateway (RF-LIQ-02, TC-09)."""

    async def caso(session: AsyncSession) -> None:
        await liquidacao.importar_retorno(session, envelope)

    _mensagem("importar_retorno", envelope, caso)


@celery_app.task(name="kixi.faturacao.taxa_anual")
def cobrar_taxa_anual() -> None:
    """RF-FAT-01 (S5): inclui a taxa anual no lote do banco no aniversário da ativação."""
    raise NotImplementedError


async def _verificar_balancete() -> bool:
    async def caso(session: AsyncSession) -> bool:
        verificacao = await liquidacao.verificar_balancete(session)
        await session.commit()
        return verificacao.equilibrado

    return await _correr("verificar_balancete", caso)


@celery_app.task(name="kixi.razao.balancete_diario")
def balancete_diario() -> bool:
    """RF-RAZ-05: o razão soma zero; se não, exceção e erro no log. O "FLG = extrato do
    banco" fica a confirmar (ainda não há extrato)."""
    return asyncio.run(_verificar_balancete())


@celery_app.task(name="kixi.razao.verificar_equilibrio")
def verificar_equilibrio() -> bool:
    """RF-RAZ-05, TC-14: a mesma verificação de 5 em 5 minutos (alerta em < 5 min)."""
    return asyncio.run(_verificar_balancete())
