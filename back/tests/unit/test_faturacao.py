"""Taxa anual: cálculo, aniversário e tentativas (RF-FAT-01, regra 6.6, TC-15 unitário)."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kixi.core.money import kz
from kixi.modules.elegibilidade.service import MotivoRecusa, verificar_candidatura
from kixi.modules.faturacao.domain import (
    ESTADOS_COBRAVEIS,
    ESTADOS_QUE_BLOQUEIAM,
    EstadoTaxa,
    aniversario,
    ano_devido,
    chave_instrucao,
    estado_apos_falha,
    tentativa_a_instruir,
    valores,
)
from kixi.modules.liquidacao.clkc import _codigo_para_aviso
from kixi.modules.liquidacao.lancamentos import (
    FLG,
    IVA,
    RECEITA_TAXA,
    receita_transferida,
    taxa_anual_cobrada,
)
from kixi.modules.parametros.domain import (
    PARAMETROS_ORDEM_PADRAO,
    PARAMETROS_PADRAO,
    PARAMETROS_TAXA_ANUAL_PADRAO,
    NivelMercado,
    ParametrosFinanceiros,
    ParametrosOrdem,
    verificar_taxa_e_mandato,
)
from kixi.modules.parametros.service import taxa_e_mandato_incoerentes
from kixi.modules.razao.domain import saldos

IVA_14 = PARAMETROS_PADRAO.iva_taxa


# --- Valor e IVA (regra 6.6, questões 5 e 10) ----------------------------------------------------


def test_taxa_de_1000_kz_com_iva_incluido() -> None:
    assert PARAMETROS_PADRAO.taxa_anual == kz(1_000) == 100_000
    taxa = valores(PARAMETROS_PADRAO.taxa_anual, IVA_14)
    assert (taxa.valor, taxa.iva, taxa.base) == (100_000, 12_281, 87_719)


@given(st.integers(min_value=1, max_value=10**12))
def test_base_mais_iva_e_o_valor(valor: int) -> None:
    taxa = valores(valor, IVA_14)
    esperado = (Decimal(valor) * Decimal(14) / Decimal(114)).quantize(
        Decimal(1), rounding=ROUND_HALF_UP
    )
    assert taxa.iva == int(esperado)
    assert taxa.base + taxa.iva == valor
    assert 0 <= taxa.iva < valor


def test_taxa_nula_ou_negativa_recusada() -> None:
    with pytest.raises(ValueError):
        valores(0, IVA_14)
    with pytest.raises(ValueError):
        valores(-1, IVA_14)


def test_lancamentos_da_taxa_somam_zero() -> None:
    transacao = taxa_anual_cobrada("u1", 2027, 100_000, 12_281)
    assert transacao.chave_idempotencia == "taxa_anual:u1:2027"
    assert saldos([transacao]) == {
        str(FLG): 100_000,
        str(RECEITA_TAXA): -87_719,
        str(IVA): -12_281,
    }
    # A repartição tira a receita e o IVA do FLG: no fim, o FLG fica a zero.
    final = saldos([transacao, receita_transferida("i1", 100_000)])
    assert final[str(FLG)] == 0


@given(st.integers(min_value=1, max_value=10**12))
def test_lancamentos_da_taxa_equilibrados(valor: int) -> None:
    taxa = valores(valor, IVA_14)
    transacao = taxa_anual_cobrada("u", 2030, taxa.valor, taxa.iva)
    assert sum(linha.valor for linha in transacao.linhas) == 0
    assert all(linha.valor != 0 for linha in transacao.linhas)


def test_lancamentos_com_iva_incoerente_recusados() -> None:
    with pytest.raises(ValueError):
        taxa_anual_cobrada("u", 2030, 100, 100)


# --- Aniversário (decisão 1, a confirmar) ---------------------------------------------


def test_aniversario_29_de_fevereiro_passa_a_28_nos_anos_comuns() -> None:
    primeira = date(2028, 2, 29)
    assert aniversario(primeira, 2029) == date(2029, 2, 28)
    assert aniversario(primeira, 2032) == date(2032, 2, 29)
    assert ano_devido(primeira, date(2029, 2, 27)) is None
    assert ano_devido(primeira, date(2029, 2, 28)) == 2029


def test_primeira_cobranca_no_primeiro_aniversario() -> None:
    primeira = date(2026, 12, 1)
    assert ano_devido(primeira, date(2026, 12, 1)) is None  # na ativação, não
    assert ano_devido(primeira, date(2027, 11, 30)) is None
    assert ano_devido(primeira, date(2027, 12, 1)) == 2027
    assert ano_devido(primeira, date(2028, 6, 1)) == 2027  # ainda o último aniversário
    assert ano_devido(primeira, date(2028, 12, 1)) == 2028
    # A alternativa (a confirmar): cobrar já no ano da ativação.
    assert ano_devido(primeira, date(2026, 12, 1), cobrar_no_ano_da_ativacao=True) == 2026
    assert PARAMETROS_TAXA_ANUAL_PADRAO.cobrar_no_ano_da_ativacao is False


@given(
    st.dates(min_value=date(2020, 1, 1), max_value=date(2100, 12, 31)),
    st.integers(min_value=0, max_value=3000),
)
def test_ano_devido_nunca_antes_do_aniversario(primeira: date, dias: int) -> None:
    hoje = date.fromordinal(primeira.toordinal() + dias)
    ano = ano_devido(primeira, hoje)
    if ano is not None:
        assert primeira.year < ano <= hoje.year
        assert aniversario(primeira, ano) <= hoje
        assert aniversario(primeira, ano + 1) > hoje


# --- Tentativas (decisão 5, a confirmar) ----------------------------------------------


def test_tentativas_e_estado_depois_de_cada_falha() -> None:
    maximo = PARAMETROS_TAXA_ANUAL_PADRAO.max_tentativas
    assert maximo == 3
    assert tentativa_a_instruir(0, 0) == 1  # a primeira
    assert tentativa_a_instruir(1, 0) == 1  # revogada sem resposta: a mesma
    assert tentativa_a_instruir(1, 1) == 2  # recusada: a seguinte
    assert estado_apos_falha(1, maximo) is EstadoTaxa.FALHOU
    assert estado_apos_falha(2, maximo) is EstadoTaxa.FALHOU
    assert estado_apos_falha(3, maximo) is EstadoTaxa.EM_ATRASO
    with pytest.raises(ValueError):
        tentativa_a_instruir(1, 2)
    assert chave_instrucao("u", 2027, 2) == "taxa:u:2027:2"


def test_estados_que_bloqueiam_e_cobraveis() -> None:
    assert set(ESTADOS_QUE_BLOQUEIAM) == {EstadoTaxa.FALHOU, EstadoTaxa.EM_ATRASO}
    assert set(ESTADOS_COBRAVEIS) == {EstadoTaxa.PENDENTE, EstadoTaxa.FALHOU}


def test_elegibilidade_recusa_com_taxa_em_atraso() -> None:
    """Regra 6.6: o booleano da faturação chega à elegibilidade e tem prioridade."""
    r = verificar_candidatura(
        salario_validado=kz(850_000),
        compromisso_atual=0,
        contribuicao=kz(10_000),
        nivel=NivelMercado.TERCIARIO,
        taxa_anual_em_atraso=True,
    )
    assert (r.elegivel, r.motivo) == (False, MotivoRecusa.TAXA_ANUAL_EM_ATRASO)


def test_mandato_v12_autoriza_a_taxa_e_so_o_seu_valor() -> None:
    """M2 (revisão S5): o débito fica preso ao valor que a versão do mandato autoriza."""
    p = PARAMETROS_ORDEM_PADRAO
    politica = PARAMETROS_TAXA_ANUAL_PADRAO
    assert p.versao_texto_mandato == "1.2"
    assert p.versao_texto_mandato in politica.versoes_mandato_com_taxa
    assert "taxa anual" in p.texto_mandato and "1.000,00 Kz" in p.texto_mandato
    assert politica.autoriza("1.2", kz(1_000))
    assert not politica.autoriza("1.2", kz(1_500))  # outro valor: ninguém o autorizou
    assert not politica.autoriza("1.1", kz(1_000))  # o texto 1.1 não fala da taxa
    assert not politica.autoriza(None, kz(1_000))


def test_taxa_nao_muda_sem_mudar_a_versao_do_mandato() -> None:
    """M2: a API e o worker não arrancam se a taxa em vigor não for a que o texto atual do
    mandato autoriza (e diz)."""
    assert taxa_e_mandato_incoerentes() == []
    padrao = (PARAMETROS_PADRAO, PARAMETROS_ORDEM_PADRAO, PARAMETROS_TAXA_ANUAL_PADRAO)
    assert verificar_taxa_e_mandato(*padrao) == []
    outra_taxa = ParametrosFinanceiros(taxa_anual=kz(1_500))
    problemas = verificar_taxa_e_mandato(
        outra_taxa, PARAMETROS_ORDEM_PADRAO, PARAMETROS_TAXA_ANUAL_PADRAO
    )
    assert any("mude a versão do texto" in x for x in problemas)
    assert any("não diz o valor" in x for x in problemas)
    versao_nova = ParametrosOrdem(versao_texto_mandato="1.3")
    assert verificar_taxa_e_mandato(PARAMETROS_PADRAO, versao_nova, PARAMETROS_TAXA_ANUAL_PADRAO)


def test_codigo_de_erro_normalizado_para_o_aviso() -> None:
    """B5 (revisão S5): nada que pareça um dado pessoal chega aos parâmetros de um aviso."""
    assert _codigo_para_aviso("assinatura_invalida") == "assinatura_invalida"
    assert _codigo_para_aviso("rejeitado_123456789") == "codigo_omitido"
    assert _codigo_para_aviso("conta.004.000.012") == "codigo_omitido"
    assert _codigo_para_aviso("www.exemplo.ao") == "codigo_omitido"
    assert _codigo_para_aviso("x" * 41) == "codigo_omitido"
    assert _codigo_para_aviso(None) is None
