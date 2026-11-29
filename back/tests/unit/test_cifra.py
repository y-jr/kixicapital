"""Cifragem por campo e hashes de pesquisa (RNF-07, RNF-13)."""

import pytest
from cryptography.exceptions import InvalidTag

from kixi.core.cifra import cifrar, decifrar, hash_pesquisa


def test_cifra_e_decifra() -> None:
    assert decifrar(cifrar("004718263LA041", "utilizador.bi"), "utilizador.bi") == "004718263LA041"


def test_mesmo_valor_cifra_diferente_de_cada_vez() -> None:
    assert cifrar("5417000000", "utilizador.nif") != cifrar("5417000000", "utilizador.nif")


def test_valor_nao_aparece_no_cifrado() -> None:
    assert b"004718263LA041" not in cifrar("004718263LA041", "utilizador.bi")


def test_cifrado_de_um_campo_nao_se_decifra_noutro() -> None:
    # O nome do campo entra como dado associado: copiar o BI para a coluna do NIF falha.
    with pytest.raises(InvalidTag):
        decifrar(cifrar("004718263LA041", "utilizador.bi"), "utilizador.nif")


def test_cifrado_adulterado_e_recusado() -> None:
    dados = bytearray(cifrar("004718263LA041", "utilizador.bi"))
    dados[-1] ^= 1
    with pytest.raises(InvalidTag):
        decifrar(bytes(dados), "utilizador.bi")


def test_hash_de_pesquisa_e_estavel_e_depende_do_campo() -> None:
    assert hash_pesquisa("004718263LA041", "bi") == hash_pesquisa("004718263LA041", "bi")
    assert hash_pesquisa("004718263LA041", "bi") != hash_pesquisa("004718263LA041", "conta")
    assert len(hash_pesquisa("x", "bi")) == 64
