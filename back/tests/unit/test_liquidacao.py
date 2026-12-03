"""TC-01, TC-02 e lançamentos de um ciclo (regras 6.1 e 6.6, secção 10.3)."""

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kixi.core.money import imposto_incluido, kz
from kixi.modules.liquidacao.domain import banco_do_resto, calcular_liquidacao
from kixi.modules.liquidacao.lancamentos import (
    comissao_paga,
    contribuicao_creditada,
    liquidacao_do_ciclo,
    pagamento_confirmado,
    receita_transferida,
)
from kixi.modules.parametros.domain import PARAMETROS_PADRAO
from kixi.modules.razao.domain import saldos


def test_tc01_comissao_padrao_com_iva() -> None:
    liq = calcular_liquidacao(kz(250_000), ["A", "A", "A", "A", "B", "B"], banco_criador="A")

    assert liq.cabeca == kz(1_500_000)
    assert liq.comissao == kz(15_000)
    assert liq.parte_kixi == kz(10_500)  # K, com o IVA
    assert liq.iva == kz("1289.47")  # round(10.500,00 × 14/114)
    assert liq.receita_kixi == kz("9210.53")  # K − IVA
    assert liq.parte_bancos == {"A": kz(2_250), "B": kz(2_250)}
    assert liq.liquido_beneficiario == kz(1_485_000)


def test_iva_incluido() -> None:
    assert PARAMETROS_PADRAO.iva_taxa == Decimal("0.14")
    assert imposto_incluido(114, PARAMETROS_PADRAO.iva_taxa) == 14
    assert imposto_incluido(0, PARAMETROS_PADRAO.iva_taxa) == 0


def test_centimos_sobrantes_para_o_banco_com_mais_participantes() -> None:
    """Regra 6.1: 4 × 100.001 Kz, bancos A, A, B e C. B = 1.200,01: A recebe 400,01."""
    liq = calcular_liquidacao(kz(100_001), ["A", "A", "B", "C"], banco_criador="C")
    assert liq.parte_bancos == {"A": kz("400.01"), "B": kz(400), "C": kz(400)}


def test_empate_vai_para_o_criador_ou_para_o_primeiro_por_codigo() -> None:
    # cabeça 166.665,00 -> comissão 1.666,65 -> Kixi 1.166,66 -> bancos 499,99 / 5 = 99,99 + 4 c
    liq = calcular_liquidacao(kz(33_333), ["A", "B", "C", "D", "E"], banco_criador="C")
    assert liq.parte_kixi == 116_666
    assert liq.parte_bancos == {"A": 9_999, "B": 9_999, "C": 10_003, "D": 9_999, "E": 9_999}
    # O criador fora do empate: o primeiro por código (a confirmar).
    assert banco_do_resto(["B", "C", "C", "B"], "Z") == "B"
    assert banco_do_resto(["B", "C", "C", "B"], "C") == "C"
    assert banco_do_resto(["B", "C", "C", "A"], "B") == "C"


@given(
    contribuicao=st.integers(min_value=1, max_value=10**11),
    bancos=st.lists(
        st.sampled_from(["BAI", "BFA", "BIC", "BPC", "ATL", "SOL"]), min_size=2, max_size=6
    ),
    criador=st.sampled_from(["BAI", "BFA", "BIC", "BPC", "ATL", "SOL"]),
)
def test_tc02_conservacao_do_valor(contribuicao: int, bancos: list[str], criador: str) -> None:
    liq = calcular_liquidacao(contribuicao, bancos, banco_criador=criador)
    # líquido + receita + IVA + Σ bancos = cabeça, ao cêntimo.
    assert liq.liquido_beneficiario + liq.receita_kixi + liq.iva + liq.total_bancos == liq.cabeca
    assert set(liq.parte_bancos) == set(bancos)
    assert all(v >= 0 for v in liq.parte_bancos.values()) and liq.iva >= 0
    assert liq.receita_kixi >= 0
    # O resto vai para o banco certo: só ele pode ter mais do que os outros.
    quota = min(liq.parte_bancos.values())
    maiores = [b for b, v in liq.parte_bancos.items() if v > quota]
    assert maiores in ([], [banco_do_resto(bancos, criador)])
    assert max(liq.parte_bancos.values()) - quota < len(liq.parte_bancos)


@pytest.mark.parametrize("n", [1, 7])
def test_rejeita_numero_de_participantes_invalido(n: int) -> None:
    with pytest.raises(ValueError, match="participantes"):
        calcular_liquidacao(kz(1000), ["A"] * n, banco_criador="A")


@pytest.mark.parametrize("contribuicao", [0, -kz(1000)])
def test_rejeita_contribuicao_nula_ou_negativa(contribuicao: int) -> None:
    """Uma cabeça de zero ou negativa inverteria o sentido dos lançamentos (débito > 0)."""
    with pytest.raises(ValueError, match="positiva"):
        calcular_liquidacao(contribuicao, ["A", "B"], banco_criador="A")


def test_ciclo_completo_fecha_contas_a_zero() -> None:
    """Secção 10.3, com o IVA: no fim, só ficam a receita, o IVA a pagar e a conta
    operacional; o FLG e as contas transitórias ficam a zero."""
    bancos = ["A", "A", "A", "A", "B", "B"]
    liq = calcular_liquidacao(kz(250_000), bancos, banco_criador="A")
    transacoes = [contribuicao_creditada("K-1", f"p{i}", 1, kz(250_000)) for i in range(6)]
    transacoes.append(liquidacao_do_ciclo("K-1", 1, "u0", liq))
    transacoes.append(pagamento_confirmado("K-1", 1, "u0", liq.liquido_beneficiario))

    s = saldos(transacoes)
    assert s["kixikila_em_liquidacao:K-1"] == 0
    assert s["a_pagar_participante:u0"] == 0
    assert s["iva_a_pagar"] == -kz("1289.47")
    assert s["flg_custodia"] == liq.comissao  # fica só a comissão por repartir

    transacoes += [comissao_paga(b, f"i{b}", v) for b, v in liq.parte_bancos.items()]
    transacoes.append(receita_transferida("ik", liq.parte_kixi))
    s = saldos(transacoes)
    assert s["flg_custodia"] == 0
    assert all(s[f"comissao_a_pagar_banco:{b}"] == 0 for b in liq.parte_bancos)
    assert s["operacional_kixi"] == liq.parte_kixi
    assert sum(s.values()) == 0
