"""TC-03 e regra 6.3."""

from kixi.core.money import kz
from kixi.modules.elegibilidade.domain import MotivoRecusa, verificar
from kixi.modules.parametros.domain import NivelMercado

SALARIO = kz(850_000)


def test_tc03_terciario_recusa_acima_de_30_porcento() -> None:
    r = verificar(salario_validado=SALARIO, compromisso_atual=kz(200_000),
                  contribuicao=kz(100_000), nivel=NivelMercado.TERCIARIO)
    assert not r.elegivel
    assert r.motivo is MotivoRecusa.EXCEDE_LIMITE
    assert r.capacidade_total == kz(255_000)


def test_tc03_secundario_aceita_ate_40_porcento() -> None:
    r = verificar(salario_validado=SALARIO, compromisso_atual=kz(200_000),
                  contribuicao=kz(100_000), nivel=NivelMercado.SECUNDARIO)
    assert r.elegivel
    assert r.capacidade_total == kz(340_000)
    assert r.capacidade_disponivel == kz(140_000)


def test_primario_50_porcento() -> None:
    r = verificar(salario_validado=SALARIO, compromisso_atual=0,
                  contribuicao=kz(425_000), nivel=NivelMercado.PRIMARIO)
    assert r.elegivel


def test_sem_salario_validado() -> None:
    r = verificar(salario_validado=None, compromisso_atual=0, contribuicao=kz(1),
                  nivel=NivelMercado.TERCIARIO)
    assert r.motivo is MotivoRecusa.SEM_SALARIO_VALIDADO


def test_taxa_anual_em_atraso_bloqueia() -> None:
    r = verificar(salario_validado=SALARIO, compromisso_atual=0, contribuicao=kz(1),
                  nivel=NivelMercado.TERCIARIO, taxa_anual_em_atraso=True)
    assert r.motivo is MotivoRecusa.TAXA_ANUAL_EM_ATRASO
