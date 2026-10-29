"""Parâmetros financeiros versionados (RF-BKO-03).

Os valores por omissão vêm do inquérito "Respostas Financeiras Para Desenvolvimento".
Em produção são lidos da tabela `parametro`; uma kixikila usa sempre a versão em vigor
na sua ativação. Os itens marcados "a confirmar" estão na secção 16 dos requisitos.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from kixi.core.money import Centimos, kz


class NivelMercado(StrEnum):
    PRIMARIO = "primario"
    SECUNDARIO = "secundario"
    TERCIARIO = "terciario"


@dataclass(frozen=True, slots=True)
class ParametrosFinanceiros:
    versao: int = 1
    comissao_sobre_cabeca: Decimal = Decimal("0.01")  # 1% de cada cabeça
    parte_kixi_da_comissao: Decimal = Decimal("0.70")  # 70% Kixi, 30% bancos
    max_participantes: int = 6
    min_participantes: int = 2
    taxa_anual: Centimos = field(default_factory=lambda: kz(1000))  # a confirmar (500 ou 1000)
    prazo_resposta_banco_dias_uteis: int = 2
    dias_antes_instrucao: int = 5  # D-5
    # Mapeamento pela ordem do inquérito — a confirmar.
    limite_por_nivel: dict[NivelMercado, Decimal] = field(
        default_factory=lambda: {
            NivelMercado.TERCIARIO: Decimal("0.30"),
            NivelMercado.SECUNDARIO: Decimal("0.40"),
            NivelMercado.PRIMARIO: Decimal("0.50"),
        }
    )


PARAMETROS_PADRAO = ParametrosFinanceiros()
