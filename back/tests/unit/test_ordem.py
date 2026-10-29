"""TC-08 e regra 6.4."""

from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kixi.modules.candidaturas.ordem import atribuir_posicoes

FECHO = date(2026, 11, 20)


def test_tc08_ordem_reproduzivel() -> None:
    prefs = {"ana": [1, 2], "beto": [1], "carla": [1, 3], "dino": [2]}
    a = atribuir_posicoes("K-1029", FECHO, prefs)
    b = atribuir_posicoes("K-1029", FECHO, dict(reversed(list(prefs.items()))))
    assert a == b
    assert sorted(a.posicoes.values()) == [1, 2, 3, 4]


def test_semente_muda_com_a_kixikila() -> None:
    prefs = {f"p{i}": [1] for i in range(6)}
    assert (atribuir_posicoes("K-1", FECHO, prefs).semente
            != atribuir_posicoes("K-2", FECHO, prefs).semente)


@given(st.lists(st.lists(st.integers(1, 6), min_size=1, max_size=6), min_size=6, max_size=6))
def test_cada_posicao_atribuida_uma_vez(listas: list[list[int]]) -> None:
    prefs = {f"p{i}": lista for i, lista in enumerate(listas)}
    r = atribuir_posicoes("K-9", FECHO, prefs)
    assert sorted(r.posicoes.values()) == [1, 2, 3, 4, 5, 6]


def test_rejeita_posicao_fora_do_intervalo() -> None:
    with pytest.raises(ValueError, match="fora"):
        atribuir_posicoes("K-1", FECHO, {"a": [3], "b": [1]})
