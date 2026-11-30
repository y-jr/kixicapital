"""TC-03 e regra 6.3: G + c ≤ min(L) × S."""

from kixi.core.money import kz
from kixi.modules.elegibilidade.domain import (
    MotivoRecusa,
    contribuicao_na_faixa,
    limite_aplicavel,
    verificar,
)
from kixi.modules.parametros.domain import NivelMercado

SALARIO = kz(850_000)
T, S, P = NivelMercado.TERCIARIO, NivelMercado.SECUNDARIO, NivelMercado.PRIMARIO


def test_tc03_terciaria_recusada_com_compromisso_secundario() -> None:
    """200.000 numa secundária; uma terciária de 100.000 dá min(L) = 30%: 300.000 > 255.000."""
    r = verificar(
        salario_validado=SALARIO,
        compromisso_atual=kz(200_000),
        contribuicao=kz(100_000),
        nivel=T,
        niveis_atuais={S},
    )
    assert not r.elegivel
    assert r.motivo is MotivoRecusa.EXCEDE_LIMITE
    assert r.capacidade_total == kz(255_000)


def test_tc03_secundaria_aceite_com_compromisso_secundario() -> None:
    """Uma secundária de 100.001 dá min(L) = 40%: 300.001 ≤ 340.000."""
    r = verificar(
        salario_validado=SALARIO,
        compromisso_atual=kz(200_000),
        contribuicao=kz(100_001),
        nivel=S,
        niveis_atuais={S},
    )
    assert r.elegivel
    assert r.capacidade_total == kz(340_000)
    assert r.capacidade_disponivel == kz(140_000)


def test_tc03_compromisso_terciario_limita_a_secundaria() -> None:
    """Com o compromisso numa terciária, min(L) = 30% também para a secundária: recusada."""
    r = verificar(
        salario_validado=SALARIO,
        compromisso_atual=kz(200_000),
        contribuicao=kz(100_001),
        nivel=S,
        niveis_atuais={T},
    )
    assert not r.elegivel
    assert r.motivo is MotivoRecusa.EXCEDE_LIMITE
    assert r.capacidade_total == kz(255_000)
    assert limite_aplicavel(S, {T}) == limite_aplicavel(T)


def test_primario_50_porcento() -> None:
    r = verificar(salario_validado=SALARIO, compromisso_atual=0, contribuicao=kz(425_000), nivel=P)
    assert r.elegivel


def test_faixas_de_contribuicao() -> None:
    assert contribuicao_na_faixa(kz(10_000), T) and contribuicao_na_faixa(kz(100_000), T)
    assert not contribuicao_na_faixa(kz(100_001), T)
    assert contribuicao_na_faixa(kz(100_001), S) and not contribuicao_na_faixa(kz(500_001), S)
    assert contribuicao_na_faixa(kz(2_000_000), P) and not contribuicao_na_faixa(kz(9_999), T)


def test_sem_salario_validado() -> None:
    r = verificar(salario_validado=None, compromisso_atual=0, contribuicao=kz(1), nivel=T)
    assert r.motivo is MotivoRecusa.SEM_SALARIO_VALIDADO


def test_taxa_anual_em_atraso_bloqueia() -> None:
    r = verificar(
        salario_validado=SALARIO,
        compromisso_atual=0,
        contribuicao=kz(1),
        nivel=T,
        taxa_anual_em_atraso=True,
    )
    assert r.motivo is MotivoRecusa.TAXA_ANUAL_EM_ATRASO


def test_incumprimento_reportado_bloqueia() -> None:
    r = verificar(
        salario_validado=SALARIO,
        compromisso_atual=0,
        contribuicao=kz(1),
        nivel=T,
        incumprimento_reportado=True,
    )
    assert r.motivo is MotivoRecusa.INCUMPRIMENTO_REPORTADO
