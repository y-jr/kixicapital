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

from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool

from kixi.config import get_settings
from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi, criar_motor
from kixi.core.envelope import EnvelopeInvalido
from kixi.core.fila import FilaCelery
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.faturacao import service as faturacao
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.parametros import service as parametros
from kixi.modules.parametros.service import taxa_e_mandato_incoerentes
from kixi.workers.celery_app import celery_app

_log = logging.getLogger("kixi.workers")

# M2 (revisão S5): o worker (que gera e cobra a taxa anual) não arranca com uma taxa que o
# texto atual do mandato não autorize.
if _problemas_da_taxa := taxa_e_mandato_incoerentes():
    raise RuntimeError("; ".join(_problemas_da_taxa))

# SQLSTATE de conflitos transitórios: falha de serialização e deadlock.
_SQLSTATE_TRANSITORIOS = frozenset({"40001", "40P01"})


class ErroTransitorio(Exception):
    """Um erro de BD ou de ligação que passa se a tarefa voltar a correr (M1)."""


# M1 (revisão S4): as mensagens do gateway não se perdem num erro transitório. Repetem-se
# com backoff exponencial (com variação aleatória), no máximo 5 vezes. Como as tarefas são
# idempotentes, repetir é seguro. Um envelope inválido não se repete: abre
# `mensagem_recusada` (dentro do caso de uso).
REPETICAO = {
    "autoretry_for": (
        ErroTransitorio,
        OperationalError,
        InterfaceError,
        ConnectionError,
        TimeoutError,
    ),
    "retry_backoff": True,
    "retry_backoff_max": 600,
    "retry_jitter": True,
    "max_retries": 5,
}


def transitorio(erro: BaseException) -> bool:
    """Ligações perdidas, timeouts, conflitos de serialização e deadlocks."""
    if isinstance(erro, (OperationalError, InterfaceError, ConnectionError, TimeoutError, OSError)):
        return True
    if isinstance(erro, DBAPIError):
        if erro.connection_invalidated:
            return True
        codigo = getattr(erro.orig, "sqlstate", None) or getattr(erro.orig, "pgcode", None)
        return codigo in _SQLSTATE_TRANSITORIOS
    return False


async def _correr[T](job: str, caso: Callable[[AsyncSession], Awaitable[T]]) -> T:
    engine = criar_motor(get_settings().database_url, poolclass=NullPool)
    try:
        fabrica = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
        with em_contexto(f"job:{job}"):
            async with fabrica() as session:
                # Os parâmetros versionados em vigor (RF-BKO-03), lidos no início da tarefa.
                await parametros.recarregar(session)
                await session.rollback()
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
    """Uma mensagem do gateway. Um envelope inválido é recusado (`mensagem_recusada`, só
    com os metadados) e não se repete; um erro transitório repete-se (M1)."""

    async def protegido(session: AsyncSession) -> None:
        try:
            await caso(session)
        except EnvelopeInvalido as erro:
            await liquidacao.registar_mensagem_recusada(session, tarefa, envelope, str(erro))

    try:
        asyncio.run(_correr(tarefa, protegido))
    except Exception as erro:
        if transitorio(erro):
            _log.warning("mensagem_por_repetir", extra={"tarefa": tarefa})
            raise ErroTransitorio(type(erro).__name__) from None
        raise


@celery_app.task(name="kixi.liquidacao.registar_envio", **REPETICAO)
def registar_envio(envelope: Any) -> None:
    """Contrato da fila: o gateway enviou (ou não) o lote."""

    async def caso(session: AsyncSession) -> None:
        await liquidacao.registar_envio(session, envelope)

    _mensagem("registar_envio", envelope, caso)


@celery_app.task(name="kixi.liquidacao.importar_retorno", **REPETICAO)
def importar_retorno(envelope: Any) -> None:
    """Contrato da fila: um ficheiro de retorno validado pelo gateway (RF-LIQ-02, TC-09)."""

    async def caso(session: AsyncSession) -> None:
        await liquidacao.importar_retorno(session, envelope)

    _mensagem("importar_retorno", envelope, caso)


@celery_app.task(name="kixi.liquidacao.importar_extrato", **REPETICAO)
def importar_extrato(envelope: Any) -> None:
    """Contrato v1.1: o extrato da conta FLG do banco de custódia (A2)."""

    async def caso(session: AsyncSession) -> None:
        await liquidacao.importar_extrato(session, envelope)

    _mensagem("importar_extrato", envelope, caso)


@celery_app.task(name="kixi.faturacao.taxa_anual")
def cobrar_taxa_anual() -> int:
    """RF-FAT-01 (05:30, antes da cobrança das 06:00): gera as taxas anuais vencidas
    (`pendente`); o débito vai no lote de cobrança D−5 seguinte do banco do participante.
    Idempotente (uma taxa por utilizador e ano)."""

    async def caso(session: AsyncSession) -> int:
        return (await faturacao.gerar_taxas_vencidas(session)).geradas

    return asyncio.run(_correr("taxa_anual", caso))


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
    """RF-RAZ-05, TC-14: a mesma verificação de `KIXI_BALANCETE_INTERVALO_MINUTOS` em
    minutos (2 por omissão; alerta em < 5 min)."""
    return asyncio.run(_verificar_balancete())
