"""Interface pública do módulo elegibilidade.

Compromisso global, reservas de capacidade e limites por nível (RF-CAN-02/03).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

Só regras: o salário (onboarding), o compromisso e os níveis (candidaturas), o
incumprimento reportado (liquidação) e a taxa anual em atraso (faturação) chegam de quem
chama, para este módulo não depender dos outros.
"""

from collections.abc import Collection

from kixi.core.money import Centimos
from kixi.modules.elegibilidade.domain import (
    MotivoRecusa,
    ResultadoElegibilidade,
    capacidade,
    contribuicao_na_faixa,
    tetos_de_contribuicao,
    verificar,
)
from kixi.modules.parametros.service import NivelMercado, parametros_financeiros

__all__ = [
    "MotivoRecusa",
    "ResultadoElegibilidade",
    "capacidade_no_nivel",
    "capacidade_por_nivel",
    "contribuicao_na_faixa_do_nivel",
    "tetos_compativeis",
    "verificar_candidatura",
]


def verificar_candidatura(
    *,
    salario_validado: int | None,
    compromisso_atual: int,
    contribuicao: int,
    nivel: NivelMercado,
    niveis_atuais: Collection[NivelMercado] = (),
    incumprimento_reportado: bool = False,
    taxa_anual_em_atraso: bool = False,
) -> ResultadoElegibilidade:
    """Regra 6.3: G + c ≤ min(L) × S. Bloqueia quem tem um incumprimento reportado pelo
    banco (regra 6.5) ou uma taxa anual cuja cobrança falhou (regra 6.6; o booleano vem da
    faturação, por quem chama)."""
    return verificar(
        salario_validado=salario_validado,
        compromisso_atual=compromisso_atual,
        contribuicao=contribuicao,
        nivel=nivel,
        niveis_atuais=niveis_atuais,
        taxa_anual_em_atraso=taxa_anual_em_atraso,
        incumprimento_reportado=incumprimento_reportado,
        parametros=parametros_financeiros(),
    )


def capacidade_no_nivel(
    salario_validado: int, nivel: NivelMercado, niveis_atuais: Collection[NivelMercado] = ()
) -> Centimos:
    """min(L) × S para uma kixikila do `nivel`, com os níveis em que o utilizador já está."""
    return capacidade(salario_validado, nivel, parametros_financeiros(), niveis_atuais)


def capacidade_por_nivel(
    salario_validado: int, niveis_atuais: Collection[NivelMercado] = ()
) -> dict[NivelMercado, Centimos]:
    p = parametros_financeiros()
    return {
        nivel: capacidade(salario_validado, nivel, p, niveis_atuais) for nivel in p.limite_por_nivel
    }


def contribuicao_na_faixa_do_nivel(contribuicao: int, nivel: NivelMercado) -> bool:
    return contribuicao_na_faixa(contribuicao, nivel, parametros_financeiros())


def tetos_compativeis(
    *,
    salario_validado: int | None,
    compromisso_atual: int,
    niveis_atuais: Collection[NivelMercado] = (),
    incumprimento_reportado: bool = False,
    taxa_anual_em_atraso: bool = False,
) -> dict[NivelMercado, Centimos]:
    """A maior contribuição compatível por nível (equivalente a `verificar_candidatura`),
    para filtrar o mercado na consulta. Um nível ausente não tem nenhuma compatível."""
    return tetos_de_contribuicao(
        salario_validado=salario_validado,
        compromisso_atual=compromisso_atual,
        niveis_atuais=niveis_atuais,
        taxa_anual_em_atraso=taxa_anual_em_atraso,
        incumprimento_reportado=incumprimento_reportado,
        parametros=parametros_financeiros(),
    )
