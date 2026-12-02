"""Tarefas da identidade. Idempotentes (correm com `acks_late` e podem repetir-se). Mesmo
padrão de `tarefas.py` (engine sem pool por execução, contexto `job:<nome>`)."""

import asyncio

from kixi.modules.identidade import service as identidade
from kixi.workers.celery_app import celery_app
from kixi.workers.tarefas import _correr


@celery_app.task(name="kixi.identidade.limpar_registos_pendentes")
def limpar_registos_pendentes() -> int:
    """RNF-13: apaga os registos que não verificaram o telefone em 24 h (a confirmar)."""
    return asyncio.run(_correr("limpar_registos_pendentes", identidade.limpar_registos_pendentes))
