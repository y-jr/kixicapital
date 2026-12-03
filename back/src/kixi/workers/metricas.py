"""Exposição das métricas do worker Celery ao Prometheus (RNF-14).

- `kixi_job_falhas_total{tarefa}` e `kixi_job_duracao_segundos{tarefa}` vêm dos sinais do Celery
  (`task_failure`, `task_prerun`/`task_postrun`), com o nome registado da tarefa. Uma
  tarefa com novas tentativas (`autoretry_for`) só conta como falha quando desiste.
- O servidor HTTP (`GET /metrics`) arranca no processo principal do worker (`celeryd_init`),
  em `KIXI_METRICAS_ENDERECO:KIXI_METRICAS_PORTA` (127.0.0.1:9101 por omissão; no compose,
  0.0.0.0 só na rede interna, sem `ports:`). `KIXI_METRICAS_PORTA=0` desliga. O `beat` não
  arranca servidor (não recebe `celeryd_init`).
- Pool `prefork`: com `PROMETHEUS_MULTIPROC_DIR` (pasta vazia, tmpfs), o servidor junta os
  valores de todos os processos filhos (`MultiProcessCollector`) e cada filho que sai é
  marcado (`worker_process_shutdown`). Sem essa variável, o servidor só vê o seu próprio
  processo: serve para `--pool=solo`/`threads`, e fica um aviso no log para o `prefork`.
"""

import logging
import os
import time
from pathlib import Path
from typing import Any

from celery import signals
from prometheus_client import REGISTRY, CollectorRegistry, multiprocess, start_http_server

from kixi.config import get_settings
from kixi.core import metricas

_log = logging.getLogger("kixi.workers.metricas")
_inicios: dict[str, float] = {}
_servidor: Any = None
_POOLS_DE_UM_PROCESSO = frozenset({"solo", "threads", "eventlet", "gevent"})


def _pasta_multiprocesso() -> Path | None:
    pasta = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    return Path(pasta) if pasta else None


def limpar_pasta_multiprocesso(pasta: Path, pid_atual: int) -> int:
    """Apaga os ficheiros `*.db` de processos anteriores (um worker que reinicia sem tmpfs
    não herda contadores de outra vida). Mantém os do processo atual."""
    apagados = 0
    for ficheiro in pasta.glob("*.db"):
        if not ficheiro.stem.endswith(f"_{pid_atual}"):
            ficheiro.unlink(missing_ok=True)
            apagados += 1
    return apagados


def registo_a_expor() -> CollectorRegistry:
    """O registo que o servidor HTTP serve: o agregado dos processos (multiprocesso) ou o
    deste processo."""
    pasta = _pasta_multiprocesso()
    if pasta is None:
        return REGISTRY
    registo = CollectorRegistry()
    multiprocess.MultiProcessCollector(registo, path=str(pasta))
    return registo


def iniciar_servidor(porta: int | None = None, endereco: str | None = None) -> Any:
    """Arranca o servidor de métricas (uma vez por processo). Devolve o servidor WSGI, ou
    None se estiver desligado ou a porta estiver ocupada (o worker continua)."""
    global _servidor
    if _servidor is not None:
        return _servidor
    settings = get_settings()
    porta = settings.metricas_porta if porta is None else porta
    endereco = settings.metricas_endereco if endereco is None else endereco
    if porta <= 0:
        return None
    try:
        servidor, _ = start_http_server(porta, addr=endereco, registry=registo_a_expor())
    except OSError as erro:
        _log.error("metricas_por_arrancar", extra={"porta": porta, "erro": type(erro).__name__})
        return None
    _servidor = servidor
    _log.info("metricas_a_servir", extra={"porta": servidor.server_port})
    return servidor


@signals.celeryd_init.connect
def _ao_arrancar_worker(options: dict[str, Any] | None = None, **_: Any) -> None:
    pasta = _pasta_multiprocesso()
    if pasta is not None:
        pasta.mkdir(parents=True, exist_ok=True)
        limpar_pasta_multiprocesso(pasta, os.getpid())
    elif str((options or {}).get("pool_cls", "prefork")) not in _POOLS_DE_UM_PROCESSO:
        # Os filhos do prefork escreveriam métricas que este servidor não vê.
        _log.warning("metricas_sem_multiprocesso")
    iniciar_servidor()


@signals.worker_process_shutdown.connect
def _ao_sair_processo(pid: int | None = None, **_: Any) -> None:
    pasta = _pasta_multiprocesso()
    if pasta is not None:
        multiprocess.mark_process_dead(pid or os.getpid(), str(pasta))


@signals.task_prerun.connect
def _antes_da_tarefa(task_id: str | None = None, **_: Any) -> None:
    if task_id:
        _inicios[task_id] = time.monotonic()


@signals.task_postrun.connect
def _depois_da_tarefa(task_id: str | None = None, task: Any = None, **_: Any) -> None:
    inicio = _inicios.pop(task_id, None) if task_id else None
    if inicio is not None:
        metricas.JOB_DURACAO.labels(metricas.etiqueta_tarefa(getattr(task, "name", None))).observe(
            time.monotonic() - inicio
        )


@signals.task_failure.connect
def _tarefa_falhou(sender: Any = None, **_: Any) -> None:
    metricas.JOB_FALHAS.labels(metricas.etiqueta_tarefa(getattr(sender, "name", None))).inc()
