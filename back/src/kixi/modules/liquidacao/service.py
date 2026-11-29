"""Interface pública do módulo liquidacao.

CLKC: calendário, lotes, reconciliação, exceções e pagamentos (RF-LIQ).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

from datetime import date, timedelta

from kixi.core.money import Centimos, percentagem
from kixi.modules.liquidacao.calendario import dias_uteis_depois
from kixi.modules.parametros.service import feriados_entre, parametros_financeiros

__all__ = ["liquido_do_beneficiario", "somar_dias_uteis"]


def somar_dias_uteis(inicio: date, dias: int) -> date:
    """`dias` dias úteis depois de `inicio`, com os feriados de Angola (regra 6.2)."""
    return dias_uteis_depois(
        inicio, dias, feriados_entre(inicio, inicio + timedelta(days=dias * 3 + 30))
    )


def liquido_do_beneficiario(contribuicao: int, participantes: int) -> Centimos:
    """O que se recebe na sua vez: cabeça − 1% de comissão (regra 6.1; mercado 07 e 08)."""
    cabeca = contribuicao * participantes
    return Centimos(cabeca - percentagem(cabeca, parametros_financeiros().comissao_sobre_cabeca))
