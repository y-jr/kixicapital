"""Taxa anual (RF-FAT-01, regra 6.6, questão 5). Puro: sem BD, sem FastAPI.

- **Valor**: 1.000 Kz por utilizador e por ano, IVA incluído (parâmetro em vigor na data da
  cobrança). IVA = round(valor × 14/114), com a mesma função da regra 6.1; a receita é o
  resto. Ex.: 100.000 cêntimos → IVA 12.281, receita 87.719.
- **Aniversário**: o da primeira ativação (o menor `kixikila.ativada_em` entre as
  participações ativas ou concluídas). A primeira cobrança é no 1.º aniversário (a
  confirmar). Um 29/02 passa a 28/02 nos anos comuns.
- **Tentativas**: cada débito recusado conta uma falha; à `max_tentativas`-ésima, a taxa
  fica `em_atraso` (a confirmar). Um débito que nunca chegou ao banco (lote recusado ou
  rejeitado, instrução revogada) não conta: repete-se a mesma tentativa.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from kixi.core.money import Centimos, imposto_incluido


class EstadoTaxa(StrEnum):
    PENDENTE = "pendente"  # gerada, ainda sem nenhuma falha
    PAGA = "paga"  # o banco executou o débito (final)
    FALHOU = "falhou"  # o último débito foi recusado; há nova tentativa no lote seguinte
    EM_ATRASO = "em_atraso"  # esgotou as tentativas: só a cobrança manual (TODO)


# Regra 6.6: a falha na cobrança bloqueia novas candidaturas (não as participações em curso).
ESTADOS_QUE_BLOQUEIAM = frozenset({EstadoTaxa.FALHOU, EstadoTaxa.EM_ATRASO})
# As que entram num lote de cobrança (D−5).
ESTADOS_COBRAVEIS = frozenset({EstadoTaxa.PENDENTE, EstadoTaxa.FALHOU})


@dataclass(frozen=True, slots=True)
class ValoresTaxa:
    valor: Centimos  # com o IVA
    iva: Centimos

    @property
    def base(self) -> Centimos:
        """A receita da Kixi (sem o IVA)."""
        return Centimos(self.valor - self.iva)


def valores(valor: int, iva_taxa: Decimal) -> ValoresTaxa:
    """O IVA contido na taxa (regras 6.1 e 6.6): base + IVA = valor, sempre."""
    if valor <= 0:
        raise ValueError("a taxa anual tem de ser positiva")
    return ValoresTaxa(Centimos(valor), imposto_incluido(valor, iva_taxa))


def aniversario(primeira_ativacao: date, ano: int) -> date:
    """O aniversário da primeira ativação no `ano`; o 29/02 passa a 28/02 nos anos comuns."""
    try:
        return primeira_ativacao.replace(year=ano)
    except ValueError:  # 29/02 num ano comum
        return date(ano, 2, 28)


def ano_devido(
    primeira_ativacao: date, hoje: date, cobrar_no_ano_da_ativacao: bool = False
) -> int | None:
    """O ano da taxa cujo aniversário é o mais recente até `hoje` (inclusive), ou None se
    ainda não chegou o primeiro. Os anos anteriores não se recuperam: só se cobra o último
    aniversário (um job parado mais de um ano não gera taxas atrasadas)."""
    primeiro_ano = primeira_ativacao.year + (0 if cobrar_no_ano_da_ativacao else 1)
    ano = hoje.year if aniversario(primeira_ativacao, hoje.year) <= hoje else hoje.year - 1
    return ano if ano >= primeiro_ano else None


def tentativa_a_instruir(tentativas: int, falhas: int) -> int:
    """O número da tentativa a pôr no lote: a mesma, se a última instruída ainda não teve
    resposta (e foi revogada, quem chama confere), ou a seguinte, se a última falhou."""
    if tentativas < 0 or falhas < 0 or falhas > tentativas:
        raise ValueError("contagem de tentativas incoerente")
    return tentativas if tentativas > falhas else tentativas + 1


def estado_apos_falha(tentativa: int, max_tentativas: int) -> EstadoTaxa:
    return EstadoTaxa.EM_ATRASO if tentativa >= max_tentativas else EstadoTaxa.FALHOU


def chave_instrucao(utilizador_id: str, ano: int, tentativa: int) -> str:
    """A chave semântica da instrução de débito: uma por utilizador, ano e tentativa."""
    return f"taxa:{utilizador_id}:{ano}:{tentativa}"
