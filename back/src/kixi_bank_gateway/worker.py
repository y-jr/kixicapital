"""Casca Celery do gateway. A lógica está em `servico.py` (testável sem Celery).

    celery -A kixi_bank_gateway.worker worker -Q gateway -B -s /tmp/celerybeat-gateway -l info

Uma única instância com `-B` (beat embutido): a recolha de retornos corre de 5 em 5 minutos
por banco configurado. O trinco no Redis evita duas recolhas do mesmo banco em simultâneo.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

from celery import Celery, Task
from kombu.exceptions import OperationalError

from . import servico
from .adaptadores import ErroTransporte
from .arquivo import ErroArquivo
from .config import bancos_configurados, carregar_config

log = logging.getLogger("kixi_bank_gateway")

TENTATIVAS_ENVIO = 3  # a confirmar: 3 repetições, de minuto a minuto, antes de `ok: false`
ESPERA_ENTRE_TENTATIVAS = 60


def agenda_retornos(env: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """Beat: `gateway.recolher_retornos(banco)` para cada banco configurado."""
    segundos = float(env.get("GATEWAY_RETORNOS_SEGUNDOS") or 300)  # a confirmar: 5 min
    return {
        f"recolher-retornos-{banco}": {
            "task": "gateway.recolher_retornos",
            "schedule": segundos,
            "args": (banco,),
            "options": {"queue": "gateway"},
        }
        for banco in bancos_configurados(env)
    }


celery_app = Celery(
    "kixi_bank_gateway", broker=os.environ.get("GATEWAY_REDIS_URL", "redis://localhost:6379/0")
)
celery_app.conf.update(
    task_routes={"gateway.*": {"queue": "gateway"}},
    task_serializer="json",
    accept_content=["json"],  # nada de pickle vindo da fila
    task_ignore_result=True,
    task_acks_late=True,  # reexecução segura: as tarefas são idempotentes
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    timezone="Africa/Luanda",
    beat_schedule=agenda_retornos(os.environ),
)


# Publicação para a fila `kixi`: o kombu repete com recuo (1 s, 3 s, 5 s, … até 30 s) antes de
# desistir (M1). Se mesmo assim falhar, a tarefa repete; o ficheiro fica no arquivo e pode
# republicar-se com `python -m kixi_bank_gateway.cli reprocessar`.
POLITICA_PUBLICACAO = {
    "max_retries": 6,
    "interval_start": 1,
    "interval_step": 2,
    "interval_max": 30,
}


def _enviar_tarefa(nome: str, args: list[Any], fila: str) -> None:
    celery_app.send_task(nome, args=args, queue=fila, retry=True, retry_policy=POLITICA_PUBLICACAO)


@lru_cache(maxsize=1)
def contexto() -> servico.Contexto:
    """Monta tudo no primeiro uso (não na importação), com a configuração do ambiente."""
    import redis

    from .montagem import montar_contexto, trinco_redis

    config = carregar_config(os.environ)
    return montar_contexto(
        config,
        enviar_tarefa=_enviar_tarefa,
        trinco=trinco_redis(redis.Redis.from_url(config.redis_url)),
    )


@celery_app.task(name="gateway.enviar_lote", bind=True, max_retries=TENTATIVAS_ENVIO)
def enviar_lote(self: Task, envelope: object, id_lote: str | None = None) -> None:
    """Contrato: `send_task("gateway.enviar_lote", args=[envelope], queue="gateway")`."""
    ultima = self.request.retries >= TENTATIVAS_ENVIO
    try:
        servico.tratar_enviar_lote(contexto(), envelope, id_lote, ultima_tentativa=ultima)
    except (ErroTransporte, ErroArquivo, servico.Ocupado, OperationalError) as exc:
        # Só falhas confirmadas ou antes de haver recibo; com recibo gravado, a repetição só
        # volta a publicar o mesmo recibo.
        log.warning("envio_a_repetir", extra={"codigo": type(exc).__name__})
        raise self.retry(exc=exc, countdown=ESPERA_ENTRE_TENTATIVAS) from None


@celery_app.task(
    name="gateway.recolher_retornos",
    autoretry_for=(OperationalError,),  # a fila `kixi` não aceitou a publicação
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=5,
)
def recolher_retornos(banco: str) -> None:
    """Periódica (beat). Fora do contrato da fila."""
    try:
        servico.recolher_retornos(contexto(), banco)
    except (ErroTransporte, ErroArquivo) as exc:
        # A próxima execução do beat tenta outra vez; os ficheiros ficam no servidor.
        log.error("recolha_falhou", extra={"banco": banco, "codigo": str(exc)})
