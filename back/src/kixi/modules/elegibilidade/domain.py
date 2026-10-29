"""Elegibilidade e compromisso global (regra 6.3, RF-CAN-02).

Uma candidatura é aceite se  G + c ≤ L(nível) × S, onde
G = soma das contribuições mensais das participações ativas ou reservadas (todos os bancos),
c = contribuição da nova kixikila, S = salário validado pelo banco, L = limite do nível.
"""

from dataclasses import dataclass
from enum import StrEnum

from kixi.core.money import Centimos, percentagem
from kixi.modules.parametros.domain import PARAMETROS_PADRAO, NivelMercado, ParametrosFinanceiros


class MotivoRecusa(StrEnum):
    SEM_SALARIO_VALIDADO = "sem_salario_validado"
    EXCEDE_LIMITE = "excede_limite"
    TAXA_ANUAL_EM_ATRASO = "taxa_anual_em_atraso"
    EXCECAO_ABERTA = "excecao_aberta"


@dataclass(frozen=True, slots=True)
class ResultadoElegibilidade:
    elegivel: bool
    capacidade_total: Centimos
    capacidade_disponivel: Centimos
    motivo: MotivoRecusa | None = None


def capacidade(salario_validado: int, nivel: NivelMercado,
               parametros: ParametrosFinanceiros = PARAMETROS_PADRAO) -> Centimos:
    return percentagem(salario_validado, parametros.limite_por_nivel[nivel])


def verificar(
    *,
    salario_validado: int | None,
    compromisso_atual: int,
    contribuicao: int,
    nivel: NivelMercado,
    taxa_anual_em_atraso: bool = False,
    excecao_aberta: bool = False,
    parametros: ParametrosFinanceiros = PARAMETROS_PADRAO,
) -> ResultadoElegibilidade:
    if salario_validado is None or salario_validado <= 0:
        return ResultadoElegibilidade(False, Centimos(0), Centimos(0),
                                      MotivoRecusa.SEM_SALARIO_VALIDADO)

    total = capacidade(salario_validado, nivel, parametros)
    disponivel = Centimos(max(total - compromisso_atual, 0))

    motivo: MotivoRecusa | None = None
    if taxa_anual_em_atraso:
        motivo = MotivoRecusa.TAXA_ANUAL_EM_ATRASO
    elif excecao_aberta:
        motivo = MotivoRecusa.EXCECAO_ABERTA
    elif compromisso_atual + contribuicao > total:
        motivo = MotivoRecusa.EXCEDE_LIMITE

    return ResultadoElegibilidade(motivo is None, total, disponivel, motivo)
