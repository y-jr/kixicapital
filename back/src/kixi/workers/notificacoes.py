"""Tarefas das notificações (RF-NOT-01 a 03). Todas idempotentes: correm com `acks_late` e
podem repetir-se (a chave única da notificação e os estados garantem que nada duplica).
Mesmo padrão de `tarefas.py` (engine sem pool por execução, contexto `job:<nome>`)."""

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from kixi.modules.notificacoes import service as notificacoes
from kixi.workers.celery_app import celery_app
from kixi.workers.tarefas import _correr


@celery_app.task(name="kixi.notificacoes.enviar")
def enviar_notificacoes() -> int:
    """Outbox: envia as notificações pendentes (30 em 30 s), com novas tentativas e o
    silêncio noturno dos SMS."""

    async def caso(session: AsyncSession) -> int:
        return (await notificacoes.enviar_pendentes(session)).enviadas

    return asyncio.run(_correr("enviar_notificacoes", caso))


@celery_app.task(name="kixi.notificacoes.aviso_debito")
def aviso_debito() -> int:
    """RF-NOT-01: avisa dos débitos (D−5) dos próximos 3 dias. Diário."""
    return asyncio.run(_correr("aviso_debito", notificacoes.avisar_debitos))


@celery_app.task(name="kixi.notificacoes.retencao")
def retencao_notificacoes() -> int:
    """Lei 22/11: apaga as notificações com mais de 12 meses (a confirmar com o DPO)."""
    return asyncio.run(_correr("retencao_notificacoes", notificacoes.apagar_antigas))
