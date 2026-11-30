"""Interface pública do módulo liquidacao.

CLKC: calendário, lotes, reconciliação, exceções e pagamentos (RF-LIQ).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.money import Centimos, percentagem
from kixi.modules.liquidacao.calendario import datas_dos_ciclos, dias_uteis_depois
from kixi.modules.liquidacao.models import Ciclo
from kixi.modules.parametros.service import feriados_entre, parametros_financeiros

__all__ = [
    "Ciclo",
    "DatasCiclo",
    "SimulacaoCiclo",
    "calendario",
    "cancelar_ciclos",
    "ciclos_da_kixikila",
    "ciclos_dos_beneficiarios",
    "gerar_ciclos",
    "liquido_do_beneficiario",
    "simular_ciclo",
    "somar_dias_uteis",
]


def somar_dias_uteis(inicio: date, dias: int) -> date:
    """`dias` dias úteis depois de `inicio`, com os feriados de Angola (regra 6.2)."""
    return dias_uteis_depois(
        inicio, dias, feriados_entre(inicio, inicio + timedelta(days=dias * 3 + 30))
    )


def liquido_do_beneficiario(contribuicao: int, participantes: int) -> Centimos:
    """O que se recebe na sua vez: cabeça − 1% de comissão (regra 6.1; mercado 07 e 08)."""
    cabeca = contribuicao * participantes
    return Centimos(cabeca - percentagem(cabeca, parametros_financeiros().comissao_sobre_cabeca))


@dataclass(frozen=True, slots=True)
class SimulacaoCiclo:
    cabeca: int
    comissao: int
    parte_kixi: int
    parte_bancos: int
    liquido_beneficiario: int


def simular_ciclo(contribuicao: int, participantes: int) -> SimulacaoCiclo:
    """Pré-visualização do ciclo no backoffice (O03), com as percentagens dos parâmetros."""
    p = parametros_financeiros()
    cabeca = contribuicao * participantes
    comissao = percentagem(cabeca, p.comissao_sobre_cabeca)
    kixi = percentagem(comissao, p.parte_kixi_da_comissao)
    return SimulacaoCiclo(cabeca, comissao, kixi, comissao - kixi, cabeca - comissao)


# --- RF-ORD-02: calendário ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DatasCiclo:
    numero: int
    data_instrucao: date  # D−5
    data_liquidacao: date  # D0, já em dia útil


def calendario(data_inicio: date, dia_liquidacao: int, ciclos: int) -> list[DatasCiclo]:
    """As datas de cada ciclo, com os feriados de Angola (regra 6.2, TC-21)."""
    p = parametros_financeiros()
    feriados = feriados_entre(
        data_inicio - timedelta(days=40), data_inicio + timedelta(days=31 * (ciclos + 1))
    )
    return [
        DatasCiclo(numero, instrucao, liquidacao)
        for numero, (instrucao, liquidacao) in enumerate(
            datas_dos_ciclos(data_inicio, dia_liquidacao, ciclos, p.dias_antes_instrucao, feriados),
            start=1,
        )
    ]


async def gerar_ciclos(
    session: AsyncSession,
    kixikila_id: uuid.UUID,
    data_inicio: date,
    dia_liquidacao: int,
    beneficiarios: Sequence[uuid.UUID],
) -> list[Ciclo]:
    """Um ciclo por posição: `beneficiarios[k - 1]` recebe no ciclo k. **Sem commit** (na
    transação do sorteio). As datas e o beneficiário ficam imutáveis (migração 0006)."""
    ciclos = [
        Ciclo(
            kixikila_id=kixikila_id,
            numero=datas.numero,
            data_instrucao=datas.data_instrucao,
            data_liquidacao=datas.data_liquidacao,
            beneficiario_id=beneficiario,
            estado="agendado",
        )
        for datas, beneficiario in zip(
            calendario(data_inicio, dia_liquidacao, len(beneficiarios)),
            beneficiarios,
            strict=True,
        )
    ]
    session.add_all(ciclos)
    await session.flush()
    return ciclos


async def ciclos_da_kixikila(session: AsyncSession, kixikila_id: uuid.UUID) -> list[Ciclo]:
    return list(
        (
            await session.scalars(
                select(Ciclo).where(Ciclo.kixikila_id == kixikila_id).order_by(Ciclo.numero)
            )
        ).all()
    )


async def ciclos_dos_beneficiarios(
    session: AsyncSession, participacao_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, Ciclo]:
    """O ciclo em que cada participação recebe."""
    if not participacao_ids:
        return {}
    ciclos = await session.scalars(
        select(Ciclo).where(Ciclo.beneficiario_id.in_(list(participacao_ids)))
    )
    return {c.beneficiario_id: c for c in ciclos}


async def cancelar_ciclos(session: AsyncSession, kixikila_id: uuid.UUID) -> None:
    """A kixikila foi cancelada antes de ativar: os ciclos agendados ficam cancelados (as
    datas e o beneficiário não mudam). **Sem commit**."""
    await session.execute(
        update(Ciclo)
        .where(Ciclo.kixikila_id == kixikila_id, Ciclo.estado == "agendado")
        .values(estado="cancelado")
    )
