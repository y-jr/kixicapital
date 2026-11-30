"""Interface pública do módulo parametros.

Taxas, limites, prazos e feriados versionados (RF-BKO-03).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

from datetime import date

from kixi.modules.parametros.domain import (
    PARAMETROS_AUTENTICACAO_PADRAO,
    PARAMETROS_ORDEM_PADRAO,
    PARAMETROS_PADRAO,
    PARAMETROS_VALIDACAO_PADRAO,
    NivelMercado,
    ParametrosAutenticacao,
    ParametrosFinanceiros,
    ParametrosOrdem,
    ParametrosValidacao,
    feriados,
)

__all__ = [
    "NivelMercado",
    "ParametrosAutenticacao",
    "ParametrosFinanceiros",
    "ParametrosOrdem",
    "ParametrosValidacao",
    "feriados_entre",
    "parametros_autenticacao",
    "parametros_financeiros",
    "parametros_ordem",
    "parametros_validacao",
]


def parametros_autenticacao() -> ParametrosAutenticacao:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_AUTENTICACAO_PADRAO


def parametros_financeiros() -> ParametrosFinanceiros:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_PADRAO


def parametros_validacao() -> ParametrosValidacao:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_VALIDACAO_PADRAO


def parametros_ordem() -> ParametrosOrdem:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_ORDEM_PADRAO


def feriados_entre(inicio: date, fim: date) -> frozenset[date]:
    """Feriados de Angola entre duas datas (regra 6.2; lista a confirmar)."""
    return frozenset(d for d in feriados(range(inicio.year, fim.year + 1)) if inicio <= d <= fim)
