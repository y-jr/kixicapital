"""kixi-worker e kixi-scheduler (secção 9.1): mesmo código que a API, processos separados.

    celery -A kixi.workers.celery_app worker -l info
    celery -A kixi.workers.celery_app beat -l info     # uma única instância, com lock
"""

from celery import Celery
from celery.schedules import crontab

from kixi.config import get_settings

settings = get_settings()

celery_app = Celery("kixi", broker=settings.redis_url, backend=settings.redis_url,
                    include=["kixi.workers.tarefas"])
celery_app.conf.update(
    timezone=settings.fuso_horario,
    task_acks_late=True,            # reexecução segura: todas as tarefas são idempotentes
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
)

# Disparos do calendário. As tarefas verificam elas próprias quais kixikilas estão em D-5/D0.
celery_app.conf.beat_schedule = {
    "gerar-lotes-de-cobranca": {"task": "kixi.liquidacao.gerar_lotes_cobranca",
                                "schedule": crontab(hour=6, minute=0)},
    "liquidar-ciclos-do-dia": {"task": "kixi.liquidacao.liquidar_ciclos_d0",
                               "schedule": crontab(hour=8, minute=0)},
    "expirar-candidaturas": {"task": "kixi.candidaturas.expirar",
                             "schedule": crontab(minute="*/15")},  # a confirmar
    "cobrar-taxa-anual": {"task": "kixi.faturacao.taxa_anual",
                          "schedule": crontab(hour=5, minute=30)},
    "balancete-diario": {"task": "kixi.razao.balancete_diario",
                         "schedule": crontab(hour=23, minute=30)},
}
