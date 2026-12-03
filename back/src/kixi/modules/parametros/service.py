"""Interface pública do módulo parametros.

Taxas, limites, prazos e feriados versionados (RF-BKO-03).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

from datetime import date

from kixi.modules.parametros.domain import (
    PARAMETROS_AUTENTICACAO_PADRAO,
    PARAMETROS_LIQUIDACAO_PADRAO,
    PARAMETROS_NOTIFICACOES_PADRAO,
    PARAMETROS_ORDEM_PADRAO,
    PARAMETROS_PADRAO,
    PARAMETROS_RELATORIOS_PADRAO,
    PARAMETROS_TAXA_ANUAL_PADRAO,
    PARAMETROS_VALIDACAO_PADRAO,
    NivelMercado,
    ParametrosAutenticacao,
    ParametrosFinanceiros,
    ParametrosLiquidacao,
    ParametrosNotificacoes,
    ParametrosOrdem,
    ParametrosRelatorios,
    ParametrosTaxaAnual,
    ParametrosValidacao,
    feriados,
    verificar_taxa_e_mandato,
)

__all__ = [
    "NivelMercado",
    "ParametrosAutenticacao",
    "ParametrosFinanceiros",
    "ParametrosLiquidacao",
    "ParametrosNotificacoes",
    "ParametrosOrdem",
    "ParametrosRelatorios",
    "ParametrosTaxaAnual",
    "ParametrosValidacao",
    "feriados_entre",
    "parametros_autenticacao",
    "parametros_financeiros",
    "parametros_financeiros_da_versao",
    "parametros_liquidacao",
    "parametros_notificacoes",
    "parametros_ordem",
    "parametros_relatorios",
    "parametros_taxa_anual",
    "parametros_validacao",
    "taxa_e_mandato_incoerentes",
]


def parametros_autenticacao() -> ParametrosAutenticacao:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_AUTENTICACAO_PADRAO


def parametros_financeiros() -> ParametrosFinanceiros:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_PADRAO


def parametros_taxa_anual() -> ParametrosTaxaAnual:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_TAXA_ANUAL_PADRAO


def parametros_validacao() -> ParametrosValidacao:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_VALIDACAO_PADRAO


def parametros_ordem() -> ParametrosOrdem:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_ORDEM_PADRAO


def parametros_financeiros_da_versao(versao: int) -> ParametrosFinanceiros:
    """A versão gravada na kixikila (regra 8: a que estava em vigor na ativação). Só existe a
    versão por omissão enquanto não houver a tabela `parametro` em uso (RF-BKO-03)."""
    if versao != PARAMETROS_PADRAO.versao:
        # TODO(RF-BKO-03): ler esta versão da tabela `parametro`.
        raise LookupError(f"versão {versao} dos parâmetros financeiros desconhecida")
    return PARAMETROS_PADRAO


def parametros_liquidacao() -> ParametrosLiquidacao:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_LIQUIDACAO_PADRAO


def parametros_notificacoes() -> ParametrosNotificacoes:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_NOTIFICACOES_PADRAO


def feriados_entre(inicio: date, fim: date) -> frozenset[date]:
    """Feriados de Angola entre duas datas (regra 6.2; lista a confirmar)."""
    return frozenset(d for d in feriados(range(inicio.year, fim.year + 1)) if inicio <= d <= fim)


def taxa_e_mandato_incoerentes() -> list[str]:
    """M2 (revisão S5): os problemas entre a taxa anual em vigor e o texto atual do mandato
    (vazio se estiver certo). A API e o worker não arrancam com problemas."""
    return verificar_taxa_e_mandato(
        parametros_financeiros(), parametros_ordem(), parametros_taxa_anual()
    )


def parametros_relatorios() -> ParametrosRelatorios:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_RELATORIOS_PADRAO
