"""Invariantes do razão, TC-21 (feriados) e TC-10 (ficheiro inválido)."""

from datetime import date

import pytest

from kixi.core.money import formatar_kz, kz
from kixi.modules.liquidacao.calendario import (
    datas_dos_ciclos,
    dias_uteis_antes,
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
from kixi_bank_gateway.formato import (
    FicheiroInvalido,
    RegistoInstrucao,
    gerar_ficheiro,
    ler_retorno,
)

FLG = CodigoConta(TipoConta.FLG_CUSTODIA)
RECEITA = CodigoConta(TipoConta.RECEITA_COMISSOES)


def test_transacao_desequilibrada_e_recusada() -> None:
    with pytest.raises(TransacaoDesequilibrada):
        Transacao("x", "r", "k", (debito(FLG, 100), credito(RECEITA, 99)))


def test_estorno_anula_a_transacao() -> None:
    t = Transacao("x", "r", "k1", (debito(FLG, 100), credito(RECEITA, 100)))
    assert all(v == 0 for v in saldos([t, t.estorno("k2")]).values())


def test_tc21_feriado_passa_para_dia_util() -> None:
    # 11/11/2026 (Dia da Independência) é quarta-feira
    assert proximo_dia_util(date(2026, 11, 11), {date(2026, 11, 11)}) == date(2026, 11, 12)
    assert proximo_dia_util(date(2026, 11, 14), set()) == date(2026, 11, 16)  # sábado


def test_d_menos_5_conta_dias_uteis() -> None:
    assert dias_uteis_antes(date(2026, 11, 20), 5, set()) == date(2026, 11, 13)


def test_rf_ord_02_calendario_do_mockup_o04() -> None:
    """O04: K-1045 começa a 01/12/2026, dia 25. O Natal passa para 28/12 (26 e 27 são fim
    de semana) e 25/04/2027 (domingo) passa para 26/04."""
    feriados = {date(2026, 12, 25), date(2027, 1, 1), date(2027, 2, 4), date(2027, 4, 4)}
    datas = datas_dos_ciclos(date(2026, 12, 1), 25, 6, 5, feriados)
    assert [d0 for _, d0 in datas] == [
        date(2026, 12, 28),
        date(2027, 1, 25),
        date(2027, 2, 25),
        date(2027, 3, 25),
        date(2027, 4, 26),
        date(2027, 5, 25),
    ]
    # D−5 em dias úteis: 28/12 (2.ª) − 5 = 18/12 (6.ª), sem contar o Natal.
    assert datas[0][0] == date(2026, 12, 18)
    assert all(d5 < d0 for d5, d0 in datas)


def test_formato_kz() -> None:
    assert formatar_kz(kz(1_485_000)) == "1.485.000,00 Kz"


def _retorno(total_cabecalho: int) -> bytes:
    return (
        f"#KIXI;versao=1;banco=BAI;lote=L1;data=2026-11-13;registos=1;total={total_cabecalho}\n"
        "referencia;estado;valor;motivo\nr1;executado;25000000;\n"
    ).encode()


def test_retorno_valido() -> None:
    _, registos = ler_retorno(_retorno(25_000_000), "BAI")
    assert registos[0].referencia == "r1"


def test_tc10_total_errado_rejeita_o_ficheiro_inteiro() -> None:
    with pytest.raises(FicheiroInvalido, match="total"):
        ler_retorno(_retorno(1), "BAI")


def test_gerar_ficheiro_tem_controlo() -> None:
    conteudo = gerar_ficheiro(
        "BAI", "L1", date(2026, 11, 13), [RegistoInstrucao("r1", "debito", "0040", 25_000_000)]
    )
    assert conteudo.startswith(b"#KIXI;versao=1;banco=BAI;lote=L1")
