"""Manutenção da auditoria (RNF-12; migrações 0012 e 0014). Idempotente: pode repetir-se.

A cada execução (beat: a cada 5 min):

1. garante as partições mensais e alerta se a DEFAULT tiver linhas (ligação normal);
2. sela as linhas ainda não seladas, com a ligação do papel `kixi_selador`
   (`KIXI_DATABASE_URL_SELO`; revisão pós-S6, M2): o kixi_app da API não insere selos;
3. atualiza as métricas e publica a âncora {numero, hash} fora da VPS (M3), se houver selos
   novos ou uma vez por hora.

Só o worker recebe `KIXI_CHAVE_SELO_AUDITORIA`, `KIXI_DATABASE_URL_SELO` e a âncora; a API
não. Durante uma migração, parar o beat (README das migrações, I1).

Métricas (Prometheus, `kixi.workers.metricas`; nomes para os alertas):
- `kixi_auditoria_linhas_por_selar`: linhas depois do último selo;
- `kixi_auditoria_ultimo_selo_timestamp_segundos`: `selado_em` (Unix) do último selo;
- `kixi_auditoria_linhas_na_padrao`: linhas na partição DEFAULT (devia ser 0);
- `kixi_auditoria_ancora_falhas_total`: publicações da âncora falhadas.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from prometheus_client import Counter, Gauge
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from kixi.config import get_settings
from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi
from kixi.modules.auditoria import service as auditoria
from kixi.workers.celery_app import celery_app
from kixi.workers.tarefas import _correr

_log = logging.getLogger("kixi.workers")

LINHAS_POR_SELAR = Gauge(
    "kixi_auditoria_linhas_por_selar",
    "Linhas de auditoria depois do último selo (RNF-12).",
    multiprocess_mode="mostrecent",
)
ULTIMO_SELO = Gauge(
    "kixi_auditoria_ultimo_selo_timestamp_segundos",
    "Instante (Unix) do último selo da auditoria.",
    multiprocess_mode="mostrecent",
)
LINHAS_NA_PADRAO = Gauge(
    "kixi_auditoria_linhas_na_padrao",
    "Linhas na partição DEFAULT da auditoria (falta a partição de algum mês).",
    multiprocess_mode="mostrecent",
)
ANCORA_FALHAS = Counter(
    "kixi_auditoria_ancora_falhas",
    "Publicações da âncora da auditoria (KIXI_ANCORA_AUDITORIA_URL) que falharam.",
)


async def _correr_selo[T](job: str, caso: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """Como `tarefas._correr`, mas com a ligação do kixi_selador."""
    engine = create_async_engine(auditoria.url_bd_selo(), poolclass=NullPool)
    try:
        fabrica = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
        with em_contexto(f"job:{job}"):
            async with fabrica() as session:
                return await caso(session)
    finally:
        await engine.dispose()


def _publicar_agora(selos_novos: bool, agora: datetime) -> bool:
    # O beat corre a cada 5 min: os minutos 0 a 4 de cada hora dão uma publicação por hora.
    return selos_novos or agora.minute < 5


async def selar_e_ancorar(
    sessao_selo: AsyncSession,
    chave: bytes,
    agora: datetime | None = None,
    margem_segundos: int | None = None,
) -> dict[str, Any]:
    """Sela, atualiza as métricas e publica a âncora. Separado da tarefa para os testes."""
    selagem = await auditoria.selar(sessao_selo, chave, margem_segundos=margem_segundos)
    estado = await auditoria.estado_selagem(sessao_selo)
    LINHAS_POR_SELAR.set(estado.linhas_por_selar)
    if estado.ultimo_selado_em is not None:
        ULTIMO_SELO.set(estado.ultimo_selado_em.timestamp())
    resultado: dict[str, Any] = {
        "ocupado": selagem.ocupado,
        "selos": len(selagem.selos),
        "linhas": selagem.linhas,
        "linhas_por_selar": estado.linhas_por_selar,
    }
    settings = get_settings()
    if settings.ancora_auditoria_url and _publicar_agora(
        bool(selagem.selos), agora or datetime.now(UTC)
    ):
        token = (
            settings.ancora_auditoria_token.get_secret_value()
            if settings.ancora_auditoria_token
            else None
        )
        publicada = await auditoria.publicar_ancora(estado, settings.ancora_auditoria_url, token)
        if not publicada and estado.ultimo_numero is not None:
            ANCORA_FALHAS.inc()
        resultado["ancora"] = publicada
    return resultado


@celery_app.task(name="kixi.auditoria.manter")
def manter() -> dict[str, Any]:
    resultado: dict[str, Any] = {}
    try:
        particoes = asyncio.run(
            _correr("garantir_particoes_auditoria", auditoria.garantir_particoes)
        )
        LINHAS_NA_PADRAO.set(particoes.linhas_na_padrao)
        resultado["particoes_criadas"] = particoes.criadas
        resultado["linhas_na_padrao"] = particoes.linhas_na_padrao
    except Exception:  # o alerta vai para os logs; a selagem corre na mesma
        _log.exception("auditoria: falhou a criação das partições")
        resultado["particoes_erro"] = True

    # Fora de dev, sem chave ou sem a ligação do kixi_selador, a tarefa falha (e alerta).
    chave = auditoria.chave_do_selo()

    async def caso(session: AsyncSession) -> dict[str, Any]:
        return await selar_e_ancorar(session, chave)

    resultado.update(asyncio.run(_correr_selo("selar_auditoria", caso)))
    return resultado
