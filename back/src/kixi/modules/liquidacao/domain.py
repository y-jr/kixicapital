"""Cálculo da liquidação de um ciclo (regras 6.1 e 6.6, RF-LIQ-03).

cabeça = n × c
C = round(1% × cabeça)          comissão total, descontada na liquidação (IVA incluído)
K = round(70% × C)              parte da Kixi, com o IVA
IVA = round(K × 14/114)         IVA contido em K (questão 10 da secção 16)
receita = K − IVA               receita líquida da Kixi
B = C − K                       parte dos bancos, em partes iguais pelos bancos envolvidos
líquido = cabeça − C            o que o beneficiário recebe

Conservação (TC-02): líquido + receita + IVA + Σ bancos = cabeça, ao cêntimo.

Os cêntimos que sobram da divisão de B vão para o banco com mais participantes; num
empate, para o banco criador se estiver no empate, senão para o primeiro por código
(questão 9 da secção 16; o desempate sem o criador é `# a confirmar`).

O IVA sobre a parte dos bancos fica fora (`iva_sobre_parte_bancos`, a confirmar com o
fiscalista): os bancos recebem B por inteiro e tratam do seu IVA.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from kixi.core.money import Centimos, imposto_incluido, percentagem
from kixi.modules.parametros.domain import PARAMETROS_PADRAO, ParametrosFinanceiros


@dataclass(frozen=True, slots=True)
class Liquidacao:
    cabeca: Centimos
    comissao: Centimos
    parte_kixi: Centimos  # K, com o IVA incluído
    iva: Centimos  # contido em K, vai para "IVA a pagar"
    parte_bancos: dict[str, Centimos]  # código do banco -> parte
    liquido_beneficiario: Centimos

    @property
    def receita_kixi(self) -> Centimos:
        """K − IVA: o que fica em "Receita Kixi — comissões"."""
        return Centimos(self.parte_kixi - self.iva)

    @property
    def total_bancos(self) -> int:
        return sum(self.parte_bancos.values())


def banco_do_resto(bancos_dos_participantes: Sequence[str], banco_criador: str) -> str:
    """Quem fica com os cêntimos sobrantes (regra 6.1): o banco com mais participantes; num
    empate, o criador se estiver no empate, senão o primeiro por código (a confirmar)."""
    contagem = Counter(bancos_dos_participantes)
    maximo = max(contagem.values())
    empatados = sorted(banco for banco, n in contagem.items() if n == maximo)
    return banco_criador if banco_criador in empatados else empatados[0]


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
    iva = imposto_incluido(parte_kixi, parametros.iva_taxa)
    parte_bancos_total = comissao - parte_kixi

    envolvidos = sorted(set(bancos_dos_participantes))
    quota, resto = divmod(parte_bancos_total, len(envolvidos))
    parte_bancos = {banco: Centimos(quota) for banco in envolvidos}
    recebe_resto = banco_do_resto(bancos_dos_participantes, banco_criador)
    parte_bancos[recebe_resto] = Centimos(parte_bancos[recebe_resto] + resto)

    return Liquidacao(
        cabeca=cabeca,
        comissao=comissao,
        parte_kixi=parte_kixi,
        iva=iva,
        parte_bancos=parte_bancos,
        liquido_beneficiario=Centimos(cabeca - comissao),
    )
