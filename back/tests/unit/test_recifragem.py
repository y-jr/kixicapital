"""`recifrar-campos` (RNF-07): validações que não precisam da BD (o resto é de integração)."""

import argparse

import pytest

from kixi import cli
from kixi.core.cifra import CampoCifrado
from kixi.core.recifragem import recifrar_campo


async def _evento(*_: object) -> None:  # falha antes da BD: nunca é chamado
    raise AssertionError


@pytest.mark.parametrize(
    "campo",
    [
        CampoCifrado("utilizador; DROP TABLE x", "bi_cifrado", "utilizador.bi"),
        CampoCifrado("utilizador", "bi_cifrado = NULL --", "utilizador.bi"),
        CampoCifrado("kixikila", "segredo", "k", gatilhos_a_suspender=("Trg Mau",)),
    ],
)
async def test_identificadores_invalidos_sao_recusados(campo: CampoCifrado) -> None:
    with pytest.raises(ValueError, match="identificador"):
        await recifrar_campo(None, campo, registar_evento=_evento)  # type: ignore[arg-type]


async def test_lote_tem_de_ser_positivo() -> None:
    with pytest.raises(ValueError, match="lote"):
        await recifrar_campo(None, cli.CAMPOS_CIFRADOS[0], 0, registar_evento=_evento)  # type: ignore[arg-type]


def test_opcao_lote_da_cli() -> None:
    assert cli._positivo("250") == 250
    for mau in ("0", "-1", "x"):
        with pytest.raises(argparse.ArgumentTypeError):
            cli._positivo(mau)
