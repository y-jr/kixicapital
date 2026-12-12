"""kixi-worker e kixi-scheduler (secção 9.1): mesmo código que a API, processos separados.

    celery -A kixi.workers.celery_app worker -l info            # consome a fila `kixi`
    celery -A kixi.workers.celery_app beat -l info              # uma única instância, com lock

As tarefas do backend vão para a fila `kixi` (a fila por omissão), onde também chegam as
mensagens do gateway (`kixi.liquidacao.registar_envio`, `kixi.liquidacao.importar_retorno`;
docs/contrato-fila-gateway.md). O gateway consome a fila `gateway`.
"""

import logging
from datetime import timedelta
from typing import Any

from celery import Celery, signals
from celery.schedules import crontab

from kixi.config import get_settings
from kixi.core.fila import FILA_KIXI
from kixi.core.registos import configurar_registos

settings = get_settings()

celery_app = Celery(
    "kixi",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=[
        "kixi.workers.tarefas",
        "kixi.workers.notificacoes",
        "kixi.workers.identidade",
        "kixi.workers.auditoria",
    ],
)
celery_app.conf.update(
    timezone=settings.fuso_horario,
    task_acks_late=True,  # reexecução segura: todas as tarefas são idempotentes
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_queue=FILA_KIXI,
    task_routes={"kixi.*": {"queue": FILA_KIXI}},
)


@signals.after_setup_logger.connect
def _registos_json(**_: Any) -> None:
    """Logs do logger `kixi` no worker em JSON, como na API (`core/registos.py`), para o
    Loki. Sem propagar ao root do Celery, para não sair cada linha duas vezes."""
    configurar_registos()
    logging.getLogger("kixi").propagate = False


# Disparos do calendário. As tarefas verificam elas próprias quais ciclos estão em D−5/D0.
celery_app.conf.beat_schedule = {
    "gerar-lotes-de-cobranca": {
        "task": "kixi.liquidacao.gerar_lotes_cobranca",
        "schedule": crontab(hour=6, minute=0),
    },
    "liquidar-ciclos-do-dia": {
        "task": "kixi.liquidacao.liquidar_ciclos_d0",
        "schedule": crontab(hour=8, minute=0),
    },
    # Corre todos os dias e só age a partir do primeiro dia útil do mês (chave por mês).
    "reparticao-mensal": {
        "task": "kixi.liquidacao.reparticao_mensal",
        "schedule": crontab(hour=7, minute=0),
    },
    "reenviar-lotes-aprovados": {
        "task": "kixi.liquidacao.enviar_lotes_aprovados",
        "schedule": crontab(minute="*/10"),
    },
    "expirar-candidaturas": {
        "task": "kixi.candidaturas.expirar",
        "schedule": crontab(minute="*/15"),
    },  # a confirmar
    "cobrar-taxa-anual": {
        "task": "kixi.faturacao.taxa_anual",
        "schedule": crontab(hour=5, minute=30),
    },
    "balancete-diario": {
        "task": "kixi.razao.balancete_diario",
        "schedule": crontab(hour=23, minute=30),
    },
    # RF-NOT: outbox (envia depois do commit), aviso prévio do débito e retenção.
    "enviar-notificacoes": {
        "task": "kixi.notificacoes.enviar",
        "schedule": timedelta(seconds=30),
    },
    # Às 9h (fora do silêncio noturno dos SMS). A confirmar.
    "aviso-de-debito": {
        "task": "kixi.notificacoes.aviso_debito",
        "schedule": crontab(hour=9, minute=0),
    },
    "retencao-de-notificacoes": {
        "task": "kixi.notificacoes.retencao",
        "schedule": crontab(hour=3, minute=15),
    },
    # RNF-13: registos pendentes com mais de 24 h. De hora a hora; a confirmar.
    "limpar-registos-pendentes": {
        "task": "kixi.identidade.limpar_registos_pendentes",
        "schedule": crontab(minute=20),
    },
    # TC-14: alerta em menos de 5 minutos (de 2 em 2 min por omissão; a confirmar).
    "verificar-equilibrio": {
        "task": "kixi.razao.verificar_equilibrio",
        "schedule": crontab(minute=f"*/{settings.balancete_intervalo_minutos}"),
    },
    # RNF-12: partições mensais da auditoria e selagem por hash encadeado (0012).
    "manter-auditoria": {
        "task": "kixi.auditoria.manter",
        "schedule": crontab(minute="*/5"),
    },
}

# RNF-14: métricas do worker (sinais do Celery e servidor HTTP no arranque do worker).
from kixi.workers import metricas as _metricas  # noqa: E402, F401
