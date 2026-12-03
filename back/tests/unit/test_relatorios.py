"""Relatórios (RF-BKO-05): período, faixas de idade e CSV (sem TC na secção 14)."""

import csv
import io
from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kixi.modules.relatorios.domain import (
    Coluna,
    ExcecaoParaRelatorio,
    PeriodoInvalido,
    Tabela,
    contar_excecoes,
    faixa_idade,
    meses_entre,
    neutralizar,
    para_csv,
    periodo,
    somar_anos,
)

LIMITES = (date(2024, 1, 1), date(2027, 12, 2))


def _ler(dados: bytes) -> list[list[str]]:
    texto = dados.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(texto, newline=""), delimiter=";"))


# --- período ------------------------------------------------------------------------------------


def test_periodo_por_omissao_sao_os_ultimos_6_meses() -> None:
    p = periodo(None, None, date(2026, 12, 2), 6, 24, *LIMITES)
    assert (p.de, p.ate) == (date(2026, 7, 1), date(2026, 12, 2))
    assert [f"{m:%Y-%m}" for m in p.meses()] == [
        "2026-07",
        "2026-08",
        "2026-09",
        "2026-10",
        "2026-11",
        "2026-12",
    ]


def test_periodo_comeca_no_dia_1_do_mes() -> None:
    p = periodo(date(2026, 3, 17), date(2026, 4, 2), date(2026, 12, 2), 6, 24, *LIMITES)
    assert p.de == date(2026, 3, 1)
    assert len(p.meses()) == 2


@pytest.mark.parametrize(
    ("de", "ate"),
    [
        (date(2026, 5, 1), date(2026, 4, 30)),
        (date(2024, 1, 1), date(2026, 1, 1)),
        # B3 (revisão S6): datas extremas são 422, não um OverflowError.
        (date(1, 1, 1), date(2026, 1, 1)),
        (date(2026, 1, 1), date(9999, 12, 31)),
        (None, date(9999, 12, 31)),
        (None, date(1, 1, 1)),
        (date(2023, 12, 31), None),
    ],
)
def test_periodo_invalido(de: date | None, ate: date | None) -> None:
    with pytest.raises(PeriodoInvalido):
        periodo(de, ate, date(2026, 12, 2), 6, 24, *LIMITES)


def test_periodo_por_omissao_nao_comeca_antes_do_minimo() -> None:
    p = periodo(None, date(2024, 2, 10), date(2026, 12, 2), 6, 24, *LIMITES)
    assert p.de == date(2024, 1, 1)


def test_somar_anos_com_29_de_fevereiro() -> None:
    assert somar_anos(date(2028, 2, 29), 1) == date(2029, 2, 28)
    assert somar_anos(date(2026, 12, 2), 1) == date(2027, 12, 2)


def test_meses_atravessam_o_ano() -> None:
    assert meses_entre(date(2026, 11, 5), date(2027, 2, 1)) == [
        date(2026, 11, 1),
        date(2026, 12, 1),
        date(2027, 1, 1),
        date(2027, 2, 1),
    ]


# --- exceções por idade -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("dias", "faixa"),
    [(0, "0-1 dias"), (1, "0-1 dias"), (2, "2-7 dias"), (30, "8-30 dias"), (31, "mais de 30 dias")],
)
def test_faixas_de_idade(dias: int, faixa: str) -> None:
    assert faixa_idade(dias, (1, 7, 30)) == faixa


def test_contar_excecoes_por_tipo_estado_banco_e_idade() -> None:
    hoje = date(2026, 12, 2)
    excecoes = [
        ExcecaoParaRelatorio("contribuicao_em_falta", "aberta", "b1", date(2026, 12, 1)),
        ExcecaoParaRelatorio("contribuicao_em_falta", "aberta", "b1", date(2026, 12, 2)),
        ExcecaoParaRelatorio("ficheiro_invalido", "aberta", None, date(2026, 10, 1)),
        ExcecaoParaRelatorio(
            "contribuicao_em_falta", "resolvida", "b1", date(2026, 10, 1), date(2026, 10, 3)
        ),
    ]
    assert contar_excecoes(excecoes, hoje, (1, 7, 30)) == {
        ("contribuicao_em_falta", "aberta", "b1", "0-1 dias"): 2,
        ("ficheiro_invalido", "aberta", None, "mais de 30 dias"): 1,
        ("contribuicao_em_falta", "resolvida", "b1", "2-7 dias"): 1,
    }


# --- CSV ----------------------------------------------------------------------------------------

_COLUNAS = [
    Coluna("banco", "Banco"),
    Coluna("valor", "Valor (cêntimos)", "centimos"),
    Coluna("data", "Data", "data"),
]


def test_csv_utf8_com_bom_ponto_e_virgula_e_crlf() -> None:
    tabela = Tabela(
        _COLUNAS,
        [
            {"banco": "Banco Angolano; de Teste", "valor": 123_456_789, "data": "2026-11-30"},
            {"banco": 'Banco "BFA"', "valor": 0, "data": None},
        ],
    )
    dados = para_csv(tabela)
    assert dados.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in dados
    assert dados.decode("utf-8-sig").count("\r\n") == 3
    assert _ler(dados) == [
        ["Banco", "Valor (cêntimos)", "Data"],
        ["Banco Angolano; de Teste", "123456789", "2026-11-30"],
        ['Banco "BFA"', "0", ""],
    ]


def test_csv_dinheiro_em_inteiros_nunca_float() -> None:
    tabela = Tabela(_COLUNAS, [{"banco": "X", "valor": 150_000, "data": None}])
    assert "150000" in para_csv(tabela).decode("utf-8-sig")
    with pytest.raises(TypeError):
        para_csv(Tabela(_COLUNAS, [{"banco": "X", "valor": 1500.0, "data": None}]))  # type: ignore[dict-item]


@pytest.mark.parametrize(
    "perigoso",
    ["=1+1", "+1", "-2+3", "@SUM(A1:A2)", "\t=1", "\r=1", '=HYPERLINK("http://x")'],
)
def test_csv_neutraliza_formulas(perigoso: str) -> None:
    assert neutralizar(perigoso) == "'" + perigoso
    tabela = Tabela([Coluna("banco", perigoso)], [{"banco": perigoso}])
    cabecalho, linha = _ler(para_csv(tabela))
    assert cabecalho == ["'" + perigoso]
    assert linha == ["'" + perigoso]


def test_csv_nao_mexe_em_texto_normal_nem_em_inteiros_negativos() -> None:
    assert neutralizar("Banco BAI") == "Banco BAI"
    assert neutralizar("KX-2026-0001") == "KX-2026-0001"
    tabela = Tabela([Coluna("v", "V", "inteiro")], [{"v": -5}])
    assert _ler(para_csv(tabela))[1] == ["-5"]


@given(st.text())
def test_csv_nenhuma_celula_de_texto_comeca_por_formula(texto: str) -> None:
    tabela = Tabela([Coluna("t", "T")], [{"t": texto}])
    for linha in _ler(para_csv(tabela))[1:]:
        for celula in linha:
            assert not celula.startswith(("=", "+", "-", "@", "\t", "\r"))
