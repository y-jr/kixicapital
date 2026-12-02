"""Regras puras da conta (RF-AUT-01, RNF-06)."""

from datetime import date

import pytest

from kixi.core.excecoes import ErroNegocio
from kixi.modules.identidade import domain


@pytest.mark.parametrize(
    "telefone",
    ["923555121", "923 555 121", "+244 923 555 121", "244923555121", "(+244) 923-555-121"],
)
def test_telefone_normalizado(telefone: str) -> None:
    assert domain.normalizar_telefone(telefone) == "+244923555121"


@pytest.mark.parametrize("telefone", ["823555121", "92355512", "+351923555121", "abc"])
def test_telefone_invalido(telefone: str) -> None:
    with pytest.raises(ErroNegocio) as erro:
        domain.normalizar_telefone(telefone)
    assert erro.value.codigo == "telefone_invalido"


def test_bi_normalizado() -> None:
    assert domain.normalizar_bi(" 004718263la041 ") == "004718263LA041"


def test_conta_aceita_iban_ao06() -> None:
    assert domain.normalizar_conta("AO06 0040.0000-1234") == "004000001234"


@pytest.mark.parametrize(
    ("nascimento", "hoje", "esperado"),
    [
        (date(2008, 11, 29), date(2026, 11, 29), 18),
        (date(2008, 11, 30), date(2026, 11, 29), 17),
        (date(2008, 2, 29), date(2026, 2, 28), 17),
    ],
)
def test_idade(nascimento: date, hoje: date, esperado: int) -> None:
    assert domain.idade(nascimento, hoje) == esperado


def test_data_de_nascimento_no_futuro_e_recusada() -> None:
    with pytest.raises(ErroNegocio):
        domain.validar_idade(date(2030, 1, 1), date(2026, 11, 29), 18)


def test_palavra_passe_curta_ou_igual_a_dado_da_conta() -> None:
    with pytest.raises(ErroNegocio):
        domain.validar_palavra_passe("curta", 12, 128)
    with pytest.raises(ErroNegocio):
        domain.validar_palavra_passe("maria@exemplo.ao", 12, 128, "Maria@Exemplo.ao")
    domain.validar_palavra_passe("frase longa sem regras", 12, 128, "maria@exemplo.ao")


# --- RNF-09: atraso progressivo depois das falhas de login (S6) -----------------------------


def test_atraso_progressivo_cresce_e_tem_teto() -> None:
    from kixi.modules.identidade.domain import atraso_progressivo

    assert [atraso_progressivo(n, 250, 2000) for n in range(1, 8)] == [
        0.0,
        0.25,
        0.5,
        1.0,
        2.0,
        2.0,
        2.0,
    ]
    assert atraso_progressivo(10**6, 250, 2000) == 2.0  # sem potências gigantes
    assert atraso_progressivo(3, 0, 2000) == 0.0  # desligado
