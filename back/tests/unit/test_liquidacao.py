"""TC-01, TC-02 e lançamentos de um ciclo (secções 6.1 e 10.3)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kixi.core.money import kz
from kixi.modules.liquidacao.domain import calcular_liquidacao
from kixi.modules.liquidacao.lancamentos import (
    contribuicao_creditada,
    liquidacao_do_ciclo,
    pagamento_confirmado,
)
from kixi.modules.razao.domain import saldos


def test_tc01_comissao_padrao() -> None:
    liq = calcular_liquidacao(kz(250_000), ["A", "A", "A", "A", "B", "B"], banco_criador="A")

    assert liq.cabeca == kz(1_500_000)
    assert liq.comissao == kz(15_000)
    assert liq.parte_kixi == kz(10_500)
    assert liq.parte_bancos == {"A": kz(2_250), "B": kz(2_250)}
    assert liq.liquido_beneficiario == kz(1_485_000)


def test_resto_da_divisao_vai_para_o_banco_criador() -> None:
    # cabeça 166.665,00 -> comissão 1.666,65 -> Kixi 1.166,66 -> bancos 499,99 / 5 = 99,99 + 4 c
    liq = calcular_liquidacao(kz(33_333), ["A", "B", "C", "D", "E"], banco_criador="C")
    assert liq.parte_kixi == 116_666
    assert liq.parte_bancos == {"A": 9_999, "B": 9_999, "C": 10_003, "D": 9_999, "E": 9_999}


@given(
    contribuicao=st.integers(min_value=1, max_value=10**11),
    bancos=st.lists(st.sampled_from(["BAI", "BFA", "BIC", "BPC", "ATL", "SOL"]),
                    min_size=2, max_size=6),
)
def test_tc02_conservacao_do_valor(contribuicao: int, bancos: list[str]) -> None:
    liq = calcular_liquidacao(contribuicao, bancos, banco_criador=bancos[0])
    assert liq.liquido_beneficiario + liq.parte_kixi + liq.total_bancos == liq.cabeca
    assert set(liq.parte_bancos) == set(bancos)
    assert all(v >= 0 for v in liq.parte_bancos.values())


@pytest.mark.parametrize("n", [1, 7])
def test_rejeita_numero_de_participantes_invalido(n: int) -> None:
    with pytest.raises(ValueError, match="participantes"):
        calcular_liquidacao(kz(1000), ["A"] * n, banco_criador="A")


def test_ciclo_completo_fecha_contas_a_zero() -> None:
    bancos = ["A", "A", "A", "A", "B", "B"]
    liq = calcular_liquidacao(kz(250_000), bancos, banco_criador="A")
    transacoes = [contribuicao_creditada("K-1", f"p{i}", 1, kz(250_000)) for i in range(6)]
    transacoes.append(liquidacao_do_ciclo("K-1", 1, "p0", liq))
    transacoes.append(pagamento_confirmado("K-1", 1, "p0", liq.liquido_beneficiario))

    s = saldos(transacoes)
    assert s["kixikila_em_liquidacao:K-1"] == 0
    assert s["a_pagar_participante:p0"] == 0
    assert s["flg_custodia"] == liq.comissao  # fica só a comissão por repartir
    assert sum(s.values()) == 0
