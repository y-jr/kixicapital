"""Elegibilidade e compromisso global (regra 6.3, RF-CAN-02).

Uma candidatura é aceite se  G + c ≤ min(L) × S, onde
G = soma das contribuições mensais das participações ativas ou reservadas (todos os bancos),
c = contribuição da nova kixikila, S = salário validado pelo banco e
min(L) = o limite mais restritivo entre o nível da nova kixikila e os níveis das
participações ativas ou reservadas do utilizador (questão 6 da secção 16).

Exemplo (TC-03): S = 850.000 e G = 200.000 numa secundária. Uma terciária de 100.000 dá
min(L) = 30%: 300.000 > 255.000, recusada. Uma secundária de 100.001 dá min(L) = 40%:
300.001 ≤ 340.000, aceite.
"""

from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from kixi.core.money import Centimos, percentagem
from kixi.modules.parametros.domain import PARAMETROS_PADRAO, NivelMercado, ParametrosFinanceiros


class MotivoRecusa(StrEnum):
    SEM_SALARIO_VALIDADO = "sem_salario_validado"
    SALARIO_ABAIXO_DO_MINIMO = "salario_abaixo_do_minimo"
    EXCEDE_LIMITE = "excede_limite"
    TAXA_ANUAL_EM_ATRASO = "taxa_anual_em_atraso"
    # Regra 6.5: o banco reportou o incumprimento de uma contribuição do cliente.
    INCUMPRIMENTO_REPORTADO = "incumprimento_reportado"


@dataclass(frozen=True, slots=True)
class ResultadoElegibilidade:
    elegivel: bool
    capacidade_total: Centimos  # min(L) × S
    capacidade_disponivel: Centimos  # min(L) × S − G
    motivo: MotivoRecusa | None = None
    limite_aplicado: Decimal | None = None  # min(L)


def limite_aplicavel(
    nivel: NivelMercado,
    niveis_atuais: Collection[NivelMercado] = (),
    parametros: ParametrosFinanceiros = PARAMETROS_PADRAO,
) -> Decimal:
    """min(L) entre o nível da nova kixikila e os das participações vivas do utilizador."""
    return min(parametros.limite_por_nivel[n] for n in {nivel, *niveis_atuais})


def capacidade(
    salario_validado: int,
    nivel: NivelMercado,
    parametros: ParametrosFinanceiros = PARAMETROS_PADRAO,
    niveis_atuais: Collection[NivelMercado] = (),
) -> Centimos:
    return percentagem(salario_validado, limite_aplicavel(nivel, niveis_atuais, parametros))


def contribuicao_na_faixa(
    contribuicao: int,
    nivel: NivelMercado,
    parametros: ParametrosFinanceiros = PARAMETROS_PADRAO,
) -> bool:
    minimo, maximo = parametros.faixas_contribuicao[nivel]
    return minimo <= contribuicao <= maximo


def verificar(
    *,
    salario_validado: int | None,
    compromisso_atual: int,
    contribuicao: int,
    nivel: NivelMercado,
    niveis_atuais: Collection[NivelMercado] = (),
    taxa_anual_em_atraso: bool = False,
    incumprimento_reportado: bool = False,
    parametros: ParametrosFinanceiros = PARAMETROS_PADRAO,
) -> ResultadoElegibilidade:
    if salario_validado is None or salario_validado <= 0:
        return ResultadoElegibilidade(
            False, Centimos(0), Centimos(0), MotivoRecusa.SEM_SALARIO_VALIDADO
        )

    limite = limite_aplicavel(nivel, niveis_atuais, parametros)
    total = percentagem(salario_validado, limite)
    disponivel = Centimos(max(total - compromisso_atual, 0))
    minimo = parametros.salario_minimo_por_nivel.get(nivel)

    motivo: MotivoRecusa | None = None
    if taxa_anual_em_atraso:
        motivo = MotivoRecusa.TAXA_ANUAL_EM_ATRASO
    elif incumprimento_reportado:
        motivo = MotivoRecusa.INCUMPRIMENTO_REPORTADO
    elif minimo is not None and salario_validado < minimo:
        motivo = MotivoRecusa.SALARIO_ABAIXO_DO_MINIMO
    elif compromisso_atual + contribuicao > total:
        motivo = MotivoRecusa.EXCEDE_LIMITE

    return ResultadoElegibilidade(motivo is None, total, disponivel, motivo, limite)


def tetos_de_contribuicao(
    *,
    salario_validado: int | None,
    compromisso_atual: int,
    niveis_atuais: Collection[NivelMercado] = (),
    taxa_anual_em_atraso: bool = False,
    incumprimento_reportado: bool = False,
    parametros: ParametrosFinanceiros = PARAMETROS_PADRAO,
) -> dict[NivelMercado, Centimos]:
    """A maior contribuição compatível em cada nível: `verificar(..., contribuicao=c,
    nivel=n).elegivel` ⇔ `n in tetos and 0 < c ≤ tetos[n]` (mesma regra 6.3). Serve para o
    filtro "compatíveis" do mercado ir para a consulta, antes de paginar (RNF-16). Um nível
    ausente não tem nenhuma kixikila compatível."""
    if (
        salario_validado is None
        or salario_validado <= 0
        or taxa_anual_em_atraso
        or incumprimento_reportado
    ):
        return {}
    tetos: dict[NivelMercado, Centimos] = {}
    for nivel in parametros.limite_por_nivel:
        minimo = parametros.salario_minimo_por_nivel.get(nivel)
        if minimo is not None and salario_validado < minimo:
            continue
        total = percentagem(salario_validado, limite_aplicavel(nivel, niveis_atuais, parametros))
        if total - compromisso_atual > 0:
            tetos[nivel] = Centimos(total - compromisso_atual)
    return tetos
