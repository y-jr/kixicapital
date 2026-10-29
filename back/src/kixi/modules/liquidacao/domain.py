"""Cálculo da liquidação de um ciclo (regra 6.1, RF-LIQ-03).

cabeça = n × c
C = round(1% × cabeça)          comissão total, descontada na liquidação
K = round(70% × C)              parte da Kixi
B = C − K                       parte dos bancos, em partes iguais pelos bancos envolvidos
líquido = cabeça − C            o que o beneficiário recebe

Os cêntimos que sobram da divisão de B vão para o banco criador quando ele está entre os
bancos envolvidos; caso contrário, para o primeiro banco por ordem de código
(questão em aberto n.º 9 da secção 16).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from kixi.core.money import Centimos, percentagem
from kixi.modules.parametros.domain import PARAMETROS_PADRAO, ParametrosFinanceiros


@dataclass(frozen=True, slots=True)
class Liquidacao:
    cabeca: Centimos
    comissao: Centimos
    parte_kixi: Centimos
    parte_bancos: dict[str, Centimos]
    liquido_beneficiario: Centimos

    @property
    def total_bancos(self) -> int:
        return sum(self.parte_bancos.values())


def calcular_liquidacao(
    contribuicao: int,
    bancos_dos_participantes: Sequence[str],
    banco_criador: str,
    parametros: ParametrosFinanceiros = PARAMETROS_PADRAO,
) -> Liquidacao:
    """`bancos_dos_participantes` tem um código de banco por participante (com repetições)."""
    n = len(bancos_dos_participantes)
    if not parametros.min_participantes <= n <= parametros.max_participantes:
        raise ValueError(
            f"número de participantes inválido: {n} "
            f"(permitido {parametros.min_participantes}–{parametros.max_participantes})"
        )
    if contribuicao <= 0:
        raise ValueError("a contribuição tem de ser positiva")

    cabeca = Centimos(contribuicao * n)
    comissao = percentagem(cabeca, parametros.comissao_sobre_cabeca)
    parte_kixi = percentagem(comissao, parametros.parte_kixi_da_comissao)
    parte_bancos_total = comissao - parte_kixi

    envolvidos = sorted(set(bancos_dos_participantes))
    quota, resto = divmod(parte_bancos_total, len(envolvidos))
    parte_bancos = {banco: Centimos(quota) for banco in envolvidos}
    recebe_resto = banco_criador if banco_criador in parte_bancos else envolvidos[0]
    parte_bancos[recebe_resto] = Centimos(parte_bancos[recebe_resto] + resto)

    return Liquidacao(
        cabeca=cabeca,
        comissao=comissao,
        parte_kixi=parte_kixi,
        parte_bancos=parte_bancos,
        liquido_beneficiario=Centimos(cabeca - comissao),
    )
