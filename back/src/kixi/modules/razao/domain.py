"""Livro-razão de dupla entrada (RF-RAZ-01 a 05, secção 10 dos requisitos).

Convenção de sinal: débito positivo, crédito negativo. Cada transação tem pelo menos
duas linhas e soma zero. Lançamentos são imutáveis; correções só por estorno.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class TipoConta(StrEnum):
    FLG_CUSTODIA = "flg_custodia"                      # ativo, espelha a conta real
    KIXIKILA_EM_LIQUIDACAO = "kixikila_em_liquidacao"  # passivo transitório, uma por kixikila
    A_PAGAR_PARTICIPANTE = "a_pagar_participante"      # passivo, uma por participante
    A_RECEBER_BANCO = "a_receber_banco"                # ativo, uma por banco
    COMISSAO_A_PAGAR_BANCO = "comissao_a_pagar_banco"  # passivo, uma por banco
    RECEITA_COMISSOES = "receita_comissoes"
    RECEITA_TAXA_ANUAL = "receita_taxa_anual"
    OPERACIONAL_KIXI = "operacional_kixi"


@dataclass(frozen=True, slots=True)
class CodigoConta:
    tipo: TipoConta
    dono: str | None = None  # id da kixikila, participante ou banco

    def __str__(self) -> str:
        return self.tipo.value if self.dono is None else f"{self.tipo.value}:{self.dono}"


@dataclass(frozen=True, slots=True)
class Linha:
    conta: CodigoConta
    valor: int  # cêntimos; débito > 0, crédito < 0


class TransacaoDesequilibrada(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Transacao:
    tipo: str
    referencia: str
    chave_idempotencia: str
    linhas: tuple[Linha, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if len(self.linhas) < 2:
            raise TransacaoDesequilibrada("uma transação precisa de pelo menos 2 linhas")
        if any(linha.valor == 0 for linha in self.linhas):
            raise TransacaoDesequilibrada("linhas com valor zero não são permitidas")
        if sum(linha.valor for linha in self.linhas) != 0:
            raise TransacaoDesequilibrada(f"{self.referencia}: soma diferente de zero")

    def estorno(self, chave_idempotencia: str) -> "Transacao":
        return Transacao(
            tipo=f"estorno:{self.tipo}",
            referencia=self.referencia,
            chave_idempotencia=chave_idempotencia,
            linhas=tuple(Linha(linha.conta, -linha.valor) for linha in self.linhas),
        )


def debito(conta: CodigoConta, valor: int) -> Linha:
    return Linha(conta, abs(valor))


def credito(conta: CodigoConta, valor: int) -> Linha:
    return Linha(conta, -abs(valor))


def saldos(transacoes: list[Transacao]) -> dict[str, int]:
    resultado: dict[str, int] = {}
    for transacao in transacoes:
        for linha in transacao.linhas:
            chave = str(linha.conta)
            resultado[chave] = resultado.get(chave, 0) + linha.valor
    return resultado
