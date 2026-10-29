"""Calendário de liquidação (regra 6.2)."""

from collections.abc import Collection
from datetime import date, timedelta


def proximo_dia_util(dia: date, feriados: Collection[date]) -> date:
    """Fins de semana e feriados passam para o dia útil seguinte."""
    while dia.weekday() >= 5 or dia in feriados:
        dia += timedelta(days=1)
    return dia


def dias_uteis_depois(inicio: date, dias: int, feriados: Collection[date]) -> date:
    dia = inicio
    for _ in range(dias):
        dia = proximo_dia_util(dia + timedelta(days=1), feriados)
    return dia


def dias_uteis_antes(fim: date, dias: int, feriados: Collection[date]) -> date:
    dia = fim
    restantes = dias
    while restantes:
        dia -= timedelta(days=1)
        if dia.weekday() < 5 and dia not in feriados:
            restantes -= 1
    return dia
