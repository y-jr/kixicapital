"""Quem aprova cada proposta de gestão (revisão de segurança A2)."""

import pytest

from kixi.core.security import Papel
from kixi.modules.administracao.domain import PAPEIS_KIXI, TipoProposta, exige_compliance


def test_papeis_kixi_sao_os_do_enum() -> None:
    assert {p.value for p in Papel if p.value.startswith("kixi_")} == PAPEIS_KIXI


@pytest.mark.parametrize(
    ("tipo", "dados", "papel_alvo", "esperado"),
    [
        (TipoProposta.CRIAR_OPERADOR, {"papel": "kixi_financeiro"}, None, True),
        (TipoProposta.CRIAR_OPERADOR, {"papel": "banco_analista"}, None, False),
        (TipoProposta.MUDAR_PAPEL_OPERADOR, {"papel": "kixi_operador"}, "kixi_financeiro", True),
        (TipoProposta.MUDAR_PAPEL_OPERADOR, {"papel": "banco_supervisor"}, "banco_analista", False),
        (TipoProposta.REATIVAR_OPERADOR, {}, "kixi_compliance", True),
        (TipoProposta.REATIVAR_OPERADOR, {}, "banco_analista", False),
        (TipoProposta.DESATIVAR_OPERADOR, {}, "kixi_operador", False),
        (TipoProposta.REPOR_ACESSO_OPERADOR, {}, "kixi_operador", False),
        (TipoProposta.CRIAR_BANCO, {"codigo": "BFA"}, None, False),
    ],
)
def test_exige_compliance(
    tipo: TipoProposta, dados: dict[str, object], papel_alvo: str | None, esperado: bool
) -> None:
    assert exige_compliance(tipo, dados, papel_alvo) is esperado
