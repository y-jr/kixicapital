"""Interface pública do módulo liquidacao.

CLKC: calendário, lotes, reconciliação, exceções e pagamentos (RF-LIQ).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from kixi.core.money import Centimos, percentagem
from kixi.modules.liquidacao.calendario import dias_uteis_depois
from kixi.modules.parametros.service import feriados_entre, parametros_financeiros

__all__ = ["SimulacaoCiclo", "liquido_do_beneficiario", "simular_ciclo", "somar_dias_uteis"]


def somar_dias_uteis(inicio: date, dias: int) -> date:
    """`dias` dias úteis depois de `inicio`, com os feriados de Angola (regra 6.2)."""
    return dias_uteis_depois(
        inicio, dias, feriados_entre(inicio, inicio + timedelta(days=dias * 3 + 30))
    )


def liquido_do_beneficiario(contribuicao: int, participantes: int) -> Centimos:
    """O que se recebe na sua vez: cabeça − 1% de comissão (regra 6.1; mercado 07 e 08)."""
    cabeca = contribuicao * participantes
    return Centimos(cabeca - percentagem(cabeca, parametros_financeiros().comissao_sobre_cabeca))


@dataclass(frozen=True, slots=True)
class SimulacaoCiclo:
    cabeca: int
    comissao: int
    parte_kixi: int
    parte_bancos: int
    liquido_beneficiario: int


def simular_ciclo(contribuicao: int, participantes: int) -> SimulacaoCiclo:
    """Pré-visualização do ciclo no backoffice (O03), com as percentagens dos parâmetros."""
    p = parametros_financeiros()
    cabeca = contribuicao * participantes
    comissao = percentagem(cabeca, p.comissao_sobre_cabeca)
    kixi = percentagem(comissao, p.parte_kixi_da_comissao)
    return SimulacaoCiclo(cabeca, comissao, kixi, comissao - kixi, cabeca - comissao)
