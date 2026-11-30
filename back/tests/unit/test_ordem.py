"""TC-08 e regra 6.4 (com compromisso e revelação, revisão de segurança S3)."""

import hashlib
from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kixi.modules.candidaturas.ordem import (
    atribuir_posicoes,
    compromisso_de,
    novo_segredo,
    semente_para,
)

FECHO = date(2026, 11, 20)
SEGREDO = "ab" * 32


def test_tc08_ordem_reproduzivel() -> None:
    prefs = {"ana": [1, 2], "beto": [1], "carla": [1, 3], "dino": [2]}
    a = atribuir_posicoes("K-1029", FECHO, SEGREDO, prefs)
    b = atribuir_posicoes("K-1029", FECHO, SEGREDO, dict(reversed(list(prefs.items()))))
    assert a == b
    assert sorted(a.posicoes.values()) == [1, 2, 3, 4]


def test_semente_muda_com_a_kixikila_e_com_o_segredo() -> None:
    prefs = {f"p{i}": [1] for i in range(6)}
    base = atribuir_posicoes("K-1", FECHO, SEGREDO, prefs).semente
    assert base != atribuir_posicoes("K-2", FECHO, SEGREDO, prefs).semente
    assert base != atribuir_posicoes("K-1", FECHO, "cd" * 32, prefs).semente
    assert base == semente_para("K-1", FECHO, SEGREDO)


def test_compromisso_verifica_o_segredo_revelado() -> None:
    segredo = novo_segredo()
    assert len(segredo) == 64 and segredo != novo_segredo()
    assert compromisso_de(segredo) == hashlib.sha256(bytes.fromhex(segredo)).hexdigest()


def test_ordem_base_nao_depende_da_ordem_de_chegada() -> None:
    """Revisão S3: os ids seguem a ordem de chegada, mas quem fica em 1.º no sorteio
    depende do segredo, não de quem chegou primeiro ou em último."""
    prefs = {f"0193-{i:04d}": [1] for i in range(6)}
    ordens = {
        atribuir_posicoes("K-1", FECHO, f"{s:02x}" * 32, prefs).ordem_sorteio[0] for s in range(40)
    }
    assert len(ordens) > 1  # quem fica em 1.º muda com o segredo


@given(st.lists(st.lists(st.integers(1, 6), min_size=1, max_size=6), min_size=6, max_size=6))
def test_cada_posicao_atribuida_uma_vez(listas: list[list[int]]) -> None:
    prefs = {f"p{i}": lista for i, lista in enumerate(listas)}
    r = atribuir_posicoes("K-9", FECHO, SEGREDO, prefs)
    assert sorted(r.posicoes.values()) == [1, 2, 3, 4, 5, 6]


def test_rejeita_posicao_fora_do_intervalo() -> None:
    with pytest.raises(ValueError, match="fora"):
        atribuir_posicoes("K-1", FECHO, SEGREDO, {"a": [3], "b": [1]})
