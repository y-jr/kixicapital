"""Calendário de liquidação (regra 6.2, questão 4 da secção 16)."""

import calendar
from collections.abc import Collection
from datetime import date, timedelta


def e_dia_util(dia: date, feriados: Collection[date]) -> bool:
    return dia.weekday() < 5 and dia not in feriados


def proximo_dia_util(dia: date, feriados: Collection[date]) -> date:
    """Fins de semana e feriados passam para o dia útil seguinte."""
    while not e_dia_util(dia, feriados):
        dia += timedelta(days=1)
    return dia


def dias_uteis_depois(inicio: date, dias: int, feriados: Collection[date]) -> date:
    """`dias` dias úteis depois de `inicio`, contados a partir do próprio dia, mesmo que
    esse não seja útil (sábado + 2 dias úteis = terça)."""
    dia = inicio
    for _ in range(dias):
        dia = proximo_dia_util(dia + timedelta(days=1), feriados)
    return dia


def dias_uteis_antes(fim: date, dias: int, feriados: Collection[date]) -> date:
    dia = fim
    restantes = dias
    while restantes:
        dia -= timedelta(days=1)
        if e_dia_util(dia, feriados):
            restantes -= 1
    return dia


def primeiro_dia_util_do_mes(ano: int, mes: int, feriados: Collection[date]) -> date:
    return proximo_dia_util(date(ano, mes, 1), feriados)


def _somar_meses(ano: int, mes: int, meses: int) -> tuple[int, int]:
    indice = mes - 1 + meses
    return ano + indice // 12, indice % 12 + 1


def d0_do_mes(
    ano: int, mes: int, dia_salario: int, dias_apos_salario: int, feriados: Collection[date]
) -> date:
    """D0 = D-salário + 2 dias úteis (regra 6.2). Num mês mais curto do que o D-salário
    (ex.: dia 31 em abril), conta o último dia do mês (a confirmar com o banco piloto)."""
    dia = min(dia_salario, calendar.monthrange(ano, mes)[1])
    return dias_uteis_depois(date(ano, mes, dia), dias_apos_salario, feriados)


def datas_dos_ciclos(
    data_inicio: date,
    dia_salario: int,
    ciclos: int,
    dias_antes_instrucao: int,
    feriados: Collection[date],
    dias_apos_salario: int = 2,
) -> list[tuple[date, date]]:
    """(D−5, D0) de cada ciclo (regra 6.2, RF-ORD-02, TC-21). O D0 é único por banco: o
    D-salário do banco criador + 2 dias úteis, mês a mês. O primeiro D0 é o primeiro que
    seja igual ou posterior à data de início; os seguintes, um por mês. O D−5 são 5 dias
    úteis antes do D0."""
    ano, mes = data_inicio.year, data_inicio.month
    primeiro = d0_do_mes(ano, mes, dia_salario, dias_apos_salario, feriados)
    if primeiro < data_inicio:
        ano, mes = _somar_meses(ano, mes, 1)
    datas = []
    for k in range(ciclos):
        a, m = _somar_meses(ano, mes, k)
        d0 = d0_do_mes(a, m, dia_salario, dias_apos_salario, feriados)
        datas.append((dias_uteis_antes(d0, dias_antes_instrucao, feriados), d0))
    return datas
