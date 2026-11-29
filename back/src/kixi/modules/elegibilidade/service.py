"""Interface pública do módulo elegibilidade.

Compromisso global, reservas de capacidade e limites por nível (RF-CAN-02/03).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

Só regras: o salário (onboarding) e o compromisso (candidaturas) chegam de quem chama, para
este módulo não depender dos outros.
"""

from kixi.core.money import Centimos
from kixi.modules.elegibilidade.domain import (
    MotivoRecusa,
    ResultadoElegibilidade,
    capacidade,
    verificar,
)
from kixi.modules.parametros.service import NivelMercado, parametros_financeiros

__all__ = [
    "MotivoRecusa",
    "ResultadoElegibilidade",
    "capacidade_por_nivel",
    "verificar_candidatura",
]


def verificar_candidatura(
    *,
    salario_validado: int | None,
    compromisso_atual: int,
    contribuicao: int,
    nivel: NivelMercado,
) -> ResultadoElegibilidade:
    """Regra 6.3: G + c ≤ L(nível) × S. A taxa anual em atraso e as exceções abertas
    (regras 6.3 e 6.6) ainda não existem: TODO(FAT S5, exceções S4)."""
    return verificar(
        salario_validado=salario_validado,
        compromisso_atual=compromisso_atual,
        contribuicao=contribuicao,
        nivel=nivel,
        taxa_anual_em_atraso=False,
        excecao_aberta=False,
        parametros=parametros_financeiros(),
    )


def capacidade_por_nivel(salario_validado: int) -> dict[NivelMercado, Centimos]:
    p = parametros_financeiros()
    return {nivel: capacidade(salario_validado, nivel, p) for nivel in p.limite_por_nivel}
