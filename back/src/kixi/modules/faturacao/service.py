"""Interface pública do módulo faturacao.

Taxa anual (RF-FAT-01, RF-FAT-02, regra 6.6).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

Duas camadas, como na liquidação: as consultas e as mudanças de estado da taxa estão aqui e
só dependem da identidade (contas mascaradas); o job que gera as taxas vencidas
(`taxa_anual.py`) usa as candidaturas e o mercado, que dependem deste ficheiro (a regra 6.6
na candidatura), por isso é importado tarde.

**O dinheiro não passa por aqui.** A taxa é debitada no lote de cobrança (D−5) do banco do
participante, pela CLKC (`liquidacao/clkc.py`), que lança no razão e chama `marcar_paga` ou
`registar_falha` na mesma transação da reconciliação.
"""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import em_blocos
from kixi.modules.auditoria.service import com_acao
from kixi.modules.faturacao.domain import (
    ESTADOS_COBRAVEIS,
    ESTADOS_QUE_BLOQUEIAM,
    EstadoTaxa,
    ValoresTaxa,
    chave_instrucao,
    estado_apos_falha,
    tentativa_a_instruir,
    valores,
)
from kixi.modules.faturacao.models import TaxaAnual
from kixi.modules.identidade import service as identidade
from kixi.modules.parametros.service import parametros_taxa_anual

if TYPE_CHECKING:
    from kixi.modules.faturacao.taxa_anual import ResultadoTaxas

__all__ = [
    "ComprovativoTaxa",
    "EstadoTaxa",
    "MovimentoTaxa",
    "TaxaAnual",
    "ValoresTaxa",
    "bloquear_cobraveis",
    "chave_instrucao",
    "gerar_taxas_vencidas",
    "marcar_paga",
    "movimentos_de_taxa",
    "registar_falha",
    "registar_tentativa",
    "taxa_anual_em_atraso",
    "taxa_da_instrucao",
    "taxas_do_utilizador",
    "taxas_por_ids",
    "taxas_por_instrucoes",
    "tentativa_a_instruir",
    "utilizadores_com_taxa_em_atraso",
    "valores",
]

_COBRAVEIS = tuple(e.value for e in ESTADOS_COBRAVEIS)
_QUE_BLOQUEIAM = tuple(e.value for e in ESTADOS_QUE_BLOQUEIAM)


# --- Regra 6.6: bloqueio de novas candidaturas -------------------------------------------------


async def utilizadores_com_taxa_em_atraso(
    session: AsyncSession, utilizador_ids: Collection[uuid.UUID]
) -> set[uuid.UUID]:
    """Quem tem uma taxa anual `falhou` ou `em_atraso`: não pode fazer novas candidaturas
    (as participações em curso continuam). Desbloqueia quando uma tentativa seguinte é
    executada (a taxa fica `paga`)."""
    if not utilizador_ids:
        return set()
    linhas = await session.scalars(
        select(TaxaAnual.utilizador_id)
        .where(
            TaxaAnual.utilizador_id.in_(set(utilizador_ids)),
            TaxaAnual.estado.in_(_QUE_BLOQUEIAM),
        )
        .distinct()
    )
    return set(linhas.all())


async def taxa_anual_em_atraso(session: AsyncSession, utilizador_id: uuid.UUID) -> bool:
    return bool(await utilizadores_com_taxa_em_atraso(session, {utilizador_id}))


# --- RF-FAT-02: comprovativo e carteira -------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ComprovativoTaxa:
    """O comprovativo da taxa (não é a fatura certificada pela AGT, que fica fora do MVP)."""

    id: uuid.UUID
    ano: int
    valor: int  # cêntimos, com o IVA
    base: int  # receita, sem o IVA
    iva: int
    estado: str
    vence_em: date
    paga_em: datetime | None
    referencia: str | None  # a da última tentativa (a que o banco mostra no extrato)
    conta_mascarada: str | None  # 0040 •••• 8901
    tentativas: int


async def taxas_do_utilizador(
    session: AsyncSession, utilizador_id: uuid.UUID
) -> list[ComprovativoTaxa]:
    """As taxas do próprio, mais recentes primeiro (`GET /me/taxas`). Só lê."""
    taxas = list(
        (
            await session.scalars(
                select(TaxaAnual)
                .where(TaxaAnual.utilizador_id == utilizador_id)
                .order_by(TaxaAnual.ano.desc())
                .limit(100)
            )
        ).all()
    )
    contas = await identidade.contas_mascaradas(
        session, {t.conta_bancaria_id for t in taxas if t.conta_bancaria_id}
    )
    return [
        ComprovativoTaxa(
            id=t.id,
            ano=t.ano,
            valor=t.valor,
            base=t.valor - t.iva,
            iva=t.iva,
            estado=t.estado,
            vence_em=t.vence_em,
            paga_em=t.paga_em,
            referencia=t.referencia,
            conta_mascarada=contas.get(t.conta_bancaria_id) if t.conta_bancaria_id else None,
            tentativas=t.tentativas,
        )
        for t in taxas
    ]


@dataclass(frozen=True, slots=True)
class MovimentoTaxa:
    """Uma taxa paga, como movimento da carteira (RF-CAR-02): saiu da conta do mandato."""

    taxa_id: uuid.UUID
    ano: int
    em: datetime  # quando o banco confirmou o débito
    valor: int  # cêntimos, positivo (o valor debitado, com o IVA)
    iva: int
    referencia: str | None
    descricao: str  # "Taxa anual 2027"


async def movimentos_de_taxa(
    session: AsyncSession, utilizador_id: uuid.UUID
) -> list[MovimentoTaxa]:
    """Só as taxas pagas (dinheiro que de facto saiu), mais recentes primeiro. As pendentes e
    as falhadas aparecem em `taxas_do_utilizador`."""
    taxas = await session.scalars(
        select(TaxaAnual)
        .where(TaxaAnual.utilizador_id == utilizador_id, TaxaAnual.estado == EstadoTaxa.PAGA.value)
        .order_by(TaxaAnual.paga_em.desc())
        .limit(100)
    )
    return [
        MovimentoTaxa(
            taxa_id=t.id,
            ano=t.ano,
            em=t.paga_em,
            valor=t.valor,
            iva=t.iva,
            referencia=t.referencia,
            descricao=f"Taxa anual {t.ano}",
        )
        for t in taxas
        if t.paga_em is not None
    ]


# --- Para a CLKC: cobrança (D−5) e reconciliação ------------------------------------------------


async def bloquear_cobraveis(
    session: AsyncSession, utilizador_ids: Collection[uuid.UUID]
) -> list[TaxaAnual]:
    """As taxas `pendente` ou `falhou` (com tentativas por fazer) destes utilizadores, FOR
    UPDATE, por id: o que a cobrança pode pôr no lote. Uma `falhou` cuja última falha já foi
    a última tentativa não aparece (fica `em_atraso` na própria falha)."""
    taxas: list[TaxaAnual] = []
    for bloco in em_blocos(set(utilizador_ids)):  # limite de parâmetros do asyncpg
        taxas.extend(
            await session.scalars(
                select(TaxaAnual)
                .where(
                    TaxaAnual.utilizador_id.in_(bloco),
                    TaxaAnual.estado.in_(_COBRAVEIS),
                    TaxaAnual.falhas < parametros_taxa_anual().max_tentativas,
                )
                .order_by(TaxaAnual.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
    return sorted(taxas, key=lambda t: t.id)


async def taxas_por_ids(
    session: AsyncSession, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, TaxaAnual]:
    if not ids:
        return {}
    return {
        t.id: t for t in await session.scalars(select(TaxaAnual).where(TaxaAnual.id.in_(set(ids))))
    }


async def taxas_por_instrucoes(
    session: AsyncSession, instrucao_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, TaxaAnual]:
    """A taxa de cada instrução, quando é a da última tentativa (O05)."""
    if not instrucao_ids:
        return {}
    return {
        t.instrucao_id: t
        for t in await session.scalars(
            select(TaxaAnual).where(TaxaAnual.instrucao_id.in_(set(instrucao_ids)))
        )
        if t.instrucao_id is not None
    }


async def taxa_da_instrucao(session: AsyncSession, instrucao_id: uuid.UUID) -> TaxaAnual | None:
    """A taxa cuja última tentativa é esta instrução, FOR UPDATE (retorno do banco)."""
    return await session.scalar(
        select(TaxaAnual)
        .where(TaxaAnual.instrucao_id == instrucao_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def registar_tentativa(
    session: AsyncSession,
    taxa: TaxaAnual,
    *,
    tentativa: int,
    instrucao_id: uuid.UUID,
    referencia: str,
    conta_bancaria_id: uuid.UUID,
) -> None:
    """A tentativa `tentativa` entrou num lote (a mesma, se a anterior foi revogada sem
    resposta). O estado não muda: uma taxa `falhou` continua a bloquear até ser paga.
    **Sem commit.**"""
    if tentativa != tentativa_a_instruir(taxa.tentativas, taxa.falhas):
        raise ValueError("tentativa fora de ordem")
    async with com_acao(session, "instruir_taxa_anual"):
        taxa.tentativas = tentativa
        taxa.instrucao_id = instrucao_id
        taxa.referencia = referencia
        taxa.conta_bancaria_id = conta_bancaria_id
        await session.flush()


async def marcar_paga(session: AsyncSession, taxa: TaxaAnual, em: datetime) -> None:
    """O banco executou o débito (o lançamento no razão é de quem chama, na mesma transação).
    Repetir não muda nada. **Sem commit.**"""
    if taxa.estado == EstadoTaxa.PAGA.value:
        return
    async with com_acao(session, "taxa_anual_paga"):
        taxa.estado = EstadoTaxa.PAGA.value
        taxa.paga_em = em
        await session.flush()


async def registar_falha(session: AsyncSession, taxa: TaxaAnual) -> EstadoTaxa:
    """O banco recusou o débito da última tentativa: `falhou` (nova tentativa no lote
    seguinte) ou, na última, `em_atraso`. Repetir para a mesma tentativa não muda nada.
    **Sem commit.**"""
    if taxa.estado == EstadoTaxa.PAGA.value or taxa.falhas >= taxa.tentativas:
        return EstadoTaxa(taxa.estado)
    estado = estado_apos_falha(taxa.tentativas, parametros_taxa_anual().max_tentativas)
    async with com_acao(session, "taxa_anual_falhou"):
        taxa.falhas = taxa.tentativas
        taxa.estado = estado.value
        await session.flush()
    return estado


# --- RF-FAT-01: o job das taxas vencidas (taxa_anual.py) ----------------------------------------


async def gerar_taxas_vencidas(session: AsyncSession, hoje: date | None = None) -> "ResultadoTaxas":
    """Job `kixi.faturacao.taxa_anual` (05:30): ver `taxa_anual.gerar_taxas_vencidas`."""
    from kixi.modules.faturacao import taxa_anual

    return await taxa_anual.gerar_taxas_vencidas(session, hoje)
