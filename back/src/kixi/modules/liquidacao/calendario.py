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


def datas_dos_ciclos(
    data_inicio: date,
    dia_liquidacao: int,
    ciclos: int,
    dias_antes_instrucao: int,
    feriados: Collection[date],
) -> list[tuple[date, date]]:
    """(D−5, D0) de cada ciclo (regra 6.2, RF-ORD-02). O ciclo k paga no dia de liquidação
    do k-ésimo mês a contar do mês de início (o mesmo mês que o mercado e o ecrã 09
    mostram); fins de semana e feriados passam para o dia útil seguinte (TC-21). A
    confirmar: se o primeiro D0 pode ser anterior à data de início (secção 16, Datas)."""
    datas = []
    for k in range(ciclos):
        mes = data_inicio.month - 1 + k
        d0 = proximo_dia_util(
            date(data_inicio.year + mes // 12, mes % 12 + 1, dia_liquidacao), feriados
        )
        datas.append((dias_uteis_antes(d0, dias_antes_instrucao, feriados), d0))
    return datas
