"""Cursores de paginação assinados (RNF-16, pós-S6): o cliente não os fabrica nem altera."""

import base64
import json

import pytest

from kixi.core.cursor import codificar, ler
from kixi.core.excecoes import ErroNegocio


def test_ida_e_volta() -> None:
    cursor = codificar("mercado", ["2027-02-01", "0193a"])
    assert ler("mercado", cursor, 2) == ["2027-02-01", "0193a"]
    assert "=" not in cursor and "/" not in cursor and "+" not in cursor  # seguro em URLs


def _forjado(valores: list[str]) -> str:
    """Corpo trocado com a assinatura de outro cursor."""
    _, mac = codificar("mercado", ["2027-02-01", "x"]).split(".")
    corpo = base64.urlsafe_b64encode(json.dumps(["mercado", *valores]).encode()).decode()
    return f"{corpo.rstrip('=')}.{mac}"


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "sem-ponto",
        "a.b.c",
        "!!!.???",
        _forjado(["1999-01-01", "x"]),
        codificar("outro", ["2027-02-01", "x"]),
        codificar("mercado", ["2027-02-01"]),
    ],
)
def test_cursor_invalido(cursor: str) -> None:
    with pytest.raises(ErroNegocio) as erro:
        ler("mercado", cursor, 2)
    assert (erro.value.codigo, erro.value.status) == ("cursor_invalido", 400)
