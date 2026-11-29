"""Interface pública do módulo parametros.

Taxas, limites, prazos e feriados versionados (RF-BKO-03).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

from kixi.modules.parametros.domain import (
    PARAMETROS_AUTENTICACAO_PADRAO,
    PARAMETROS_PADRAO,
    ParametrosAutenticacao,
    ParametrosFinanceiros,
)

__all__ = [
    "ParametrosAutenticacao",
    "ParametrosFinanceiros",
    "parametros_autenticacao",
    "parametros_financeiros",
]


def parametros_autenticacao() -> ParametrosAutenticacao:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_AUTENTICACAO_PADRAO


def parametros_financeiros() -> ParametrosFinanceiros:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_PADRAO
