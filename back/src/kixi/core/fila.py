"""Envio de tarefas ao gateway bancário pela fila (regra 5 do CLAUDE.md, RF-BAN-02).

O backend só publica `send_task(nome, args=[envelope], queue=fila)`, pelo nome, sem importar
o gateway. Os casos de uso recebem uma `Fila`; a API usa `get_fila` (substituível nos
testes) e os workers a `FilaCelery`.
"""

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

from celery import Celery

from kixi.config import get_settings

_log = logging.getLogger("kixi.fila")

FILA_GATEWAY = "gateway"
FILA_KIXI = "kixi"


class Fila(Protocol):
    def enviar(self, tarefa: str, args: list[Any], fila: str) -> None: ...


@lru_cache
def _produtor() -> Celery:
    # Só publica: não consome nem regista tarefas (as do backend estão em kixi.workers).
    return Celery("kixi-produtor", broker=get_settings().redis_url)


class FilaCelery:
    def enviar(self, tarefa: str, args: list[Any], fila: str) -> None:
        _produtor().send_task(tarefa, args=args, queue=fila)


@dataclass
class FilaMemoria:
    """Para testes: guarda o que seria publicado."""

    enviadas: list[tuple[str, list[Any], str]] = field(default_factory=list)

    def enviar(self, tarefa: str, args: list[Any], fila: str) -> None:
        self.enviadas.append((tarefa, args, fila))


def get_fila() -> Fila:
    return FilaCelery()
