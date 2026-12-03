"""Invariantes do razão e TC-21 (feriados, regra 6.2).

Os testes do formato dos ficheiros bancários (TC-10) passaram para `test_gateway_formato.py`
(formato v1 do gateway, S4).
"""

from datetime import date

import pytest

from kixi.core.money import formatar_kz, kz
from kixi.modules.liquidacao.calendario import (
    d0_do_mes,
    datas_dos_ciclos,
    dias_uteis_antes,
    dias_uteis_depois,
    proximo_dia_util,
)
from kixi.modules.razao.domain import (
    CodigoConta,
    TipoConta,
    Transacao,
    TransacaoDesequilibrada,
    credito,
    debito,
    saldos,
)

FLG = CodigoConta(TipoConta.FLG_CUSTODIA)
RECEITA = CodigoConta(TipoConta.RECEITA_COMISSOES)


def test_transacao_desequilibrada_e_recusada() -> None:
    with pytest.raises(TransacaoDesequilibrada):
        Transacao("x", "r", "k", (debito(FLG, 100), credito(RECEITA, 99)))


def test_transacao_com_uma_linha_ou_linha_a_zero_e_recusada() -> None:
    """Invariante 2: pelo menos 2 linhas, nenhuma a zero (débito > 0, crédito < 0)."""
    with pytest.raises(TransacaoDesequilibrada, match="2 linhas"):
        Transacao("x", "r", "k", (debito(FLG, 100),))
    with pytest.raises(TransacaoDesequilibrada, match="zero"):
        Transacao("x", "r", "k", (debito(FLG, 100), credito(RECEITA, 100), debito(FLG, 0)))


def test_conta_de_tipo_desconhecido_conta_como_natureza_errada() -> None:
    """Uma conta com um tipo que este código não conhece (ex.: de uma versão mais nova) não
    parte o balancete: aparece com a natureza errada, para alguém ver."""
    from kixi.modules.razao.service import SaldoConta

    assert SaldoConta("flg_custodia", "flg_custodia", None, 100).natureza_certa
    assert not SaldoConta("tipo_novo:x", "tipo_novo", "x", 100).natureza_certa


def test_estorno_anula_a_transacao() -> None:
    t = Transacao("x", "r", "k1", (debito(FLG, 100), credito(RECEITA, 100)))
    assert all(v == 0 for v in saldos([t, t.estorno("k2")]).values())


def test_contas_do_sistema_nao_tem_dono() -> None:
    with pytest.raises(ValueError, match="dono"):
        CodigoConta(TipoConta.IVA_A_PAGAR, "x")
    with pytest.raises(ValueError, match="dono"):
        CodigoConta(TipoConta.A_PAGAR_PARTICIPANTE)


def test_tc21_feriado_passa_para_dia_util() -> None:
    # 11/11/2026 (Dia da Independência) é quarta-feira
    assert proximo_dia_util(date(2026, 11, 11), {date(2026, 11, 11)}) == date(2026, 11, 12)
    assert proximo_dia_util(date(2026, 11, 14), set()) == date(2026, 11, 16)  # sábado


def test_tc21_d0_e_o_d_salario_mais_2_dias_uteis() -> None:
    """Regra 6.2: D-salário 09/11/2026 (2.ª) dá D0 12/11 (5.ª), porque 11/11 é feriado."""
    feriados = {date(2026, 11, 2), date(2026, 11, 11)}
    assert d0_do_mes(2026, 11, 9, 2, feriados) == date(2026, 11, 12)
    # Conta-se a partir do próprio dia, mesmo que não seja útil: sábado + 2 = terça.
    assert dias_uteis_depois(date(2026, 11, 14), 2, set()) == date(2026, 11, 17)
    # Num mês mais curto do que o D-salário, conta o último dia do mês (a confirmar).
    assert d0_do_mes(2027, 2, 30, 2, set()) == date(2027, 3, 2)


def test_tc21_primeiro_d0_nao_e_anterior_ao_inicio() -> None:
    feriados = {date(2026, 11, 2), date(2026, 11, 11)}
    # Início a 01/11: o D0 de novembro (12/11) já conta.
    assert datas_dos_ciclos(date(2026, 11, 1), 9, 1, 5, feriados) == [
        (date(2026, 11, 4), date(2026, 11, 12))
    ]
    # Início a 13/11: o de novembro já passou; o primeiro é o de dezembro.
    datas = datas_dos_ciclos(date(2026, 11, 13), 9, 2, 5, feriados)
    assert [d0 for _, d0 in datas] == [date(2026, 12, 11), date(2027, 1, 12)]


def test_d_menos_5_conta_dias_uteis() -> None:
    assert dias_uteis_antes(date(2026, 11, 20), 5, set()) == date(2026, 11, 13)


def test_rf_ord_02_calendario_do_mockup_o04() -> None:
    """O04: K-1045 começa a 01/12/2026, com o D-salário 25 do banco criador. D0 = D-salário +
    2 dias úteis (regra 6.2): o Natal (6.ª) conta-se a partir do próprio dia, 2.ª 28/12 e 3.ª
    29/12; 25/02/2027 (5.ª) dá 01/03."""
    feriados = {date(2026, 12, 25), date(2027, 1, 1), date(2027, 2, 4), date(2027, 4, 4)}
    datas = datas_dos_ciclos(date(2026, 12, 1), 25, 6, 5, feriados)
    assert [d0 for _, d0 in datas] == [
        date(2026, 12, 29),
        date(2027, 1, 27),
        date(2027, 3, 1),
        date(2027, 3, 29),
        date(2027, 4, 27),
        date(2027, 5, 27),
    ]
    # D−5 em dias úteis: 29/12 (3.ª) − 5 = 21/12 (2.ª), sem contar o Natal.
    assert datas[0][0] == date(2026, 12, 21)
    assert all(d5 < d0 for d5, d0 in datas)


def test_formato_kz() -> None:
    assert formatar_kz(kz(1_485_000)) == "1.485.000,00 Kz"
