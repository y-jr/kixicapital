"""Interface pública do módulo razao.

Contas, transações de dupla entrada, saldos e balancete (RF-RAZ).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

O razão só se mexe por `registar`: idempotente pela chave da transação (RF-LIQ-06), cria
as contas por dono quando são precisas e nunca faz commit (entra na transação de quem
chama: o lançamento e a mudança de estado que o justifica ficam juntos ou não ficam). A BD
garante o resto: só de acrescento, soma zero no COMMIT e transação fechada (migração 0001).

As datas dos saldos são as de registo (`criada_em`, sempre o `now()` da BD), no fuso de
Angola: `saldo(conta, em=d)` conta o que foi lançado até ao fim do dia `d`.
"""

import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.ids import uuid7
from kixi.modules.razao.domain import (
    CodigoConta,
    TipoConta,
    Transacao,
    saldo_com_natureza_certa,
)
from kixi.modules.razao.models import ContaRazao, Lancamento, TransacaoRazao

__all__ = [
    "Balancete",
    "CodigoConta",
    "SaldoConta",
    "TipoConta",
    "Transacao",
    "TransacaoDivergente",
    "Verificacao",
    "balancete",
    "fim_do_dia",
    "linhas_da_transacao",
    "registar",
    "registar_varias",
    "resumo_por_tipo",
    "saldo",
    "saldos",
    "soma_creditos",
    "verificar_equilibrio",
]


class TransacaoDivergente(RuntimeError):
    """A chave já existe com outras linhas: um erro de programação, nunca um no-op."""


def fim_do_dia(dia: date) -> datetime:
    """O instante em que acaba `dia` no fuso de Angola (exclusivo)."""
    zona = ZoneInfo(get_settings().fuso_horario)
    return datetime.combine(dia + timedelta(days=1), time(0), tzinfo=zona)


async def linhas_da_transacao(session: AsyncSession, chave: str) -> dict[str, int] | None:
    """Saldo por conta de uma transação registada, ou None se não existir."""
    linhas = await session.execute(
        select(ContaRazao.codigo, func.sum(Lancamento.valor))
        .join(Lancamento, Lancamento.conta_id == ContaRazao.id)
        .join(TransacaoRazao, TransacaoRazao.id == Lancamento.transacao_id)
        .where(TransacaoRazao.chave_idempotencia == chave)
        .group_by(ContaRazao.codigo)
    )
    resultado = {codigo: int(valor) for codigo, valor in linhas.all()}
    if resultado:
        return resultado
    existe = await session.scalar(
        select(TransacaoRazao.id).where(TransacaoRazao.chave_idempotencia == chave)
    )
    return {} if existe is not None else None


def _por_conta(transacao: Transacao) -> dict[str, int]:
    resultado: dict[str, int] = {}
    for linha in transacao.linhas:
        resultado[str(linha.conta)] = resultado.get(str(linha.conta), 0) + linha.valor
    return resultado


async def registar(session: AsyncSession, transacao: Transacao) -> bool:
    """Regista a transação (RF-RAZ-01). Devolve False se a chave já existir com as mesmas
    linhas (reprocessamento: nada muda). **Sem commit.**"""
    return await registar_varias(session, [transacao]) == 1


# Linhas por INSERT ou por lista IN: longe do limite de 32.767 parâmetros por consulta do
# asyncpg, e poucas idas à BD num ficheiro de retorno com milhares de registos (RNF-02).
_BLOCO = 2_000


def _blocos[T](itens: Sequence[T]) -> Iterator[Sequence[T]]:
    for inicio in range(0, len(itens), _BLOCO):
        yield itens[inicio : inicio + _BLOCO]


async def _contas_ids(session: AsyncSession, contas: set[CodigoConta]) -> dict[str, uuid.UUID]:
    """O id de cada conta, criando as que faltam. Por ordem do código: duas transações que
    criem as mesmas contas esperam uma pela outra pela mesma ordem (sem impasses)."""
    por_codigo = {str(c): c for c in contas}
    codigos = sorted(por_codigo)

    async def ler(quais: Sequence[str]) -> dict[str, uuid.UUID]:
        ids: dict[str, uuid.UUID] = {}
        for bloco in _blocos(quais):
            linhas = await session.execute(
                select(ContaRazao.codigo, ContaRazao.id).where(ContaRazao.codigo.in_(bloco))
            )
            ids.update({codigo: conta_id for codigo, conta_id in linhas.all()})
        return ids

    ids = await ler(codigos)
    em_falta = [c for c in codigos if c not in ids]
    if em_falta:
        # Duas transações a criar a mesma conta: a segunda espera pela primeira e não faz
        # nada. `conta_razao` é só de acrescento; ON CONFLICT DO NOTHING não é um UPDATE.
        for bloco in _blocos(em_falta):
            await session.execute(
                pg_insert(ContaRazao)
                .values(
                    [
                        {
                            "id": uuid7(),
                            "codigo": codigo,
                            "tipo": por_codigo[codigo].tipo.value,
                            "dono_id": por_codigo[codigo].dono,
                        }
                        for codigo in bloco
                    ]
                )
                .on_conflict_do_nothing(index_elements=["codigo"])
            )
        ids.update(await ler(em_falta))
    if len(ids) != len(codigos):  # pragma: no cover - só se a BD falhar
        raise RuntimeError("contas do razão por criar")
    return ids


async def _linhas_das_transacoes(
    session: AsyncSession, chaves: Sequence[str]
) -> dict[str, dict[str, int]]:
    """Saldo por conta de cada transação registada (as que existem)."""
    resultado: dict[str, dict[str, int]] = {}
    for bloco in _blocos(chaves):
        linhas = await session.execute(
            select(TransacaoRazao.chave_idempotencia, ContaRazao.codigo, func.sum(Lancamento.valor))
            .join(Lancamento, Lancamento.transacao_id == TransacaoRazao.id)
            .join(ContaRazao, ContaRazao.id == Lancamento.conta_id)
            .where(TransacaoRazao.chave_idempotencia.in_(bloco))
            .group_by(TransacaoRazao.chave_idempotencia, ContaRazao.codigo)
        )
        for chave, codigo, valor in linhas.all():
            resultado.setdefault(chave, {})[codigo] = int(valor)
    return resultado


async def registar_varias(session: AsyncSession, transacoes: Sequence[Transacao]) -> int:
    """`registar` para muitas transações de uma vez (ex.: um ficheiro de retorno, RNF-02),
    com as mesmas garantias: idempotente pela chave (uma chave já registada com as mesmas
    linhas não muda nada; com outras é `TransacaoDivergente`) e **sem commit**. A BD continua
    a verificar cada transação no COMMIT (soma zero, 2 ou mais linhas, transação fechada).
    Devolve quantas foram inseridas."""
    unicas: dict[str, Transacao] = {}
    for transacao in transacoes:
        anterior = unicas.setdefault(transacao.chave_idempotencia, transacao)
        if _por_conta(anterior) != _por_conta(transacao):
            raise TransacaoDivergente(
                f"a chave {transacao.chave_idempotencia} aparece duas vezes com outros valores"
            )
    if not unicas:
        return 0
    contas = await _contas_ids(
        session, {linha.conta for t in unicas.values() for linha in t.linhas}
    )
    chaves = sorted(unicas)
    ids = {chave: uuid7() for chave in chaves}
    inseridas: set[str] = set()
    for bloco in _blocos(chaves):
        inseridas.update(
            (
                await session.scalars(
                    pg_insert(TransacaoRazao)
                    .values(
                        [
                            {
                                "id": ids[chave],
                                "tipo": unicas[chave].tipo,
                                "referencia": unicas[chave].referencia,
                                "chave_idempotencia": chave,
                            }
                            for chave in bloco
                        ]
                    )
                    .on_conflict_do_nothing(index_elements=["chave_idempotencia"])
                    .returning(TransacaoRazao.chave_idempotencia)
                )
            ).all()
        )
    ja_registadas = [chave for chave in chaves if chave not in inseridas]
    if ja_registadas:
        registadas = await _linhas_das_transacoes(session, ja_registadas)
        for chave in ja_registadas:
            if registadas.get(chave, {}) != _por_conta(unicas[chave]):
                raise TransacaoDivergente(f"a chave {chave} já existe com outros valores")
    lancamentos = [
        {
            "id": uuid7(),
            "transacao_id": ids[chave],
            "conta_id": contas[str(linha.conta)],
            "valor": linha.valor,
        }
        for chave in chaves
        if chave in inseridas
        for linha in unicas[chave].linhas
    ]
    for parte in _blocos(lancamentos):
        await session.execute(pg_insert(Lancamento), list(parte))
    return len(inseridas)


async def saldo(session: AsyncSession, conta: CodigoConta, em: date | None = None) -> int:
    """RF-RAZ-04: o saldo da conta no fim do dia `em` (ou agora). Débito > 0."""
    return (await saldos(session, [conta], em)).get(str(conta), 0)


async def saldos(
    session: AsyncSession, contas: list[CodigoConta], em: date | None = None
) -> dict[str, int]:
    codigos = [str(c) for c in contas]
    if not codigos:
        return {}
    consulta = (
        select(ContaRazao.codigo, func.sum(Lancamento.valor))
        .join(Lancamento, Lancamento.conta_id == ContaRazao.id)
        .join(TransacaoRazao, TransacaoRazao.id == Lancamento.transacao_id)
        .where(ContaRazao.codigo.in_(codigos))
        .group_by(ContaRazao.codigo)
    )
    if em is not None:
        consulta = consulta.where(TransacaoRazao.criada_em < fim_do_dia(em))
    linhas = await session.execute(consulta)
    resultado = dict.fromkeys(codigos, 0)
    resultado.update({codigo: int(valor) for codigo, valor in linhas.all()})
    return resultado


async def soma_creditos(
    session: AsyncSession,
    conta: CodigoConta,
    desde: datetime,
    ate: datetime,
    tipo_transacao: str | None = None,
) -> int:
    """Total creditado na conta no intervalo [desde, ate[, em valor absoluto (ex.: a
    comissão de um banco num mês, B07). Com `tipo_transacao`, só o dessas transações (ex.:
    o IVA das comissões separado do da taxa anual, O01)."""
    filtro = [] if tipo_transacao is None else [TransacaoRazao.tipo == tipo_transacao]
    total = await session.scalar(
        select(func.coalesce(func.sum(-Lancamento.valor), 0))
        .join(ContaRazao, ContaRazao.id == Lancamento.conta_id)
        .join(TransacaoRazao, TransacaoRazao.id == Lancamento.transacao_id)
        .where(
            ContaRazao.codigo == str(conta),
            Lancamento.valor < 0,
            TransacaoRazao.criada_em >= desde,
            TransacaoRazao.criada_em < ate,
            *filtro,
        )
    )
    return int(total or 0)


async def resumo_por_tipo(
    session: AsyncSession, tipo: str, desde: datetime, ate: datetime
) -> tuple[int, int]:
    """(n.º de transações, soma dos débitos) de um tipo no intervalo (ex.: cabeças pagas no
    mês, O01)."""
    linha = (
        await session.execute(
            select(
                func.count(func.distinct(TransacaoRazao.id)),
                func.coalesce(func.sum(Lancamento.valor), 0),
            )
            .join(Lancamento, Lancamento.transacao_id == TransacaoRazao.id)
            .where(
                TransacaoRazao.tipo == tipo,
                Lancamento.valor > 0,
                TransacaoRazao.criada_em >= desde,
                TransacaoRazao.criada_em < ate,
            )
        )
    ).one()
    return int(linha[0]), int(linha[1])


@dataclass(frozen=True, slots=True)
class SaldoConta:
    codigo: str
    tipo: str  # TipoConta (texto, para uma conta de tipo desconhecido não partir o balancete)
    dono: str | None
    saldo: int

    @property
    def natureza_certa(self) -> bool:
        try:
            return saldo_com_natureza_certa(TipoConta(self.tipo), self.saldo)
        except ValueError:
            return False


@dataclass(frozen=True, slots=True)
class Balancete:
    em: date | None
    contas: list[SaldoConta]

    @property
    def total(self) -> int:
        return sum(c.saldo for c in self.contas)


async def balancete(session: AsyncSession, em: date | None = None) -> Balancete:
    """RF-RAZ-05: todas as contas com movimentos até ao fim do dia `em`."""
    consulta = (
        select(ContaRazao.codigo, ContaRazao.tipo, ContaRazao.dono_id, func.sum(Lancamento.valor))
        .join(Lancamento, Lancamento.conta_id == ContaRazao.id)
        .join(TransacaoRazao, TransacaoRazao.id == Lancamento.transacao_id)
        .group_by(ContaRazao.codigo, ContaRazao.tipo, ContaRazao.dono_id)
        .order_by(ContaRazao.codigo)
    )
    if em is not None:
        consulta = consulta.where(TransacaoRazao.criada_em < fim_do_dia(em))
    linhas = (await session.execute(consulta)).all()
    return Balancete(
        em,
        [SaldoConta(codigo, tipo, dono, int(valor)) for codigo, tipo, dono, valor in linhas],
    )


@dataclass(frozen=True, slots=True)
class Verificacao:
    total: int  # soma de todos os lançamentos: tem de ser zero
    transacoes_desequilibradas: list[str] = field(default_factory=list)
    contas_com_natureza_errada: list[str] = field(default_factory=list)
    # Soma dos |saldos| das transações desequilibradas listadas (até 50): apanha também o
    # caso em que duas transações se anulam e o total dá zero (métrica de alerta, RNF-14).
    soma_desequilibradas: int = 0

    @property
    def desequilibrio(self) -> int:
        """Em cêntimos, 0 só quando equilibrado: |total|, ou a soma das transações
        desequilibradas quando o total dá zero (1 se nem isso: transação sem linhas)."""
        if self.equilibrado:
            return 0
        return abs(self.total) or self.soma_desequilibradas or 1

    @property
    def equilibrado(self) -> bool:
        return self.total == 0 and not self.transacoes_desequilibradas


async def verificar_equilibrio(session: AsyncSession, em: date | None = None) -> Verificacao:
    """RF-RAZ-05: o razão soma zero e cada transação tem 2 ou mais linhas e soma zero. A BD
    já o garante no COMMIT; esta verificação apanha o que a contorne (ex.: triggers
    desligados por quem é dono das tabelas, TC-14). Também lista as contas com o saldo do
    lado errado (ex.: um passivo devedor), sem as contar como desequilíbrio."""
    filtro = [] if em is None else [TransacaoRazao.criada_em < fim_do_dia(em)]
    total = await session.scalar(
        select(func.coalesce(func.sum(Lancamento.valor), 0))
        .join(TransacaoRazao, TransacaoRazao.id == Lancamento.transacao_id)
        .where(*filtro)
    )
    desequilibradas = await session.execute(
        select(TransacaoRazao.id, func.coalesce(func.sum(Lancamento.valor), 0))
        .outerjoin(Lancamento, Lancamento.transacao_id == TransacaoRazao.id)
        .where(*filtro)
        .group_by(TransacaoRazao.id)
        .having(
            (func.coalesce(func.sum(Lancamento.valor), 0) != 0)
            | (func.count(Lancamento.id) < literal_column("2"))
        )
        .limit(50)
    )
    linhas = desequilibradas.all()
    contas = await balancete(session, em)
    return Verificacao(
        total=int(total or 0),
        transacoes_desequilibradas=[str(t) for t, _ in linhas],
        soma_desequilibradas=sum(abs(int(soma)) for _, soma in linhas),
        contas_com_natureza_errada=[c.codigo for c in contas.contas if not c.natureza_certa],
    )
