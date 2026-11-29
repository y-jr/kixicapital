"""Interface pública do módulo candidaturas.

Candidaturas, reservas de capacidade, mandato e ordem de recebimento (RF-CAN, RF-ORD).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

import uuid
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.excecoes import ErroNegocio
from kixi.core.money import formatar_kz
from kixi.modules.auditoria.service import com_acao
from kixi.modules.candidaturas.models import ESTADOS_VIVOS, Participacao, ReservaCapacidade
from kixi.modules.elegibilidade.service import MotivoRecusa, verificar_candidatura
from kixi.modules.liquidacao.service import somar_dias_uteis
from kixi.modules.mercado import service as mercado
from kixi.modules.onboarding.service import banco_que_validou, salario_validado_vigente
from kixi.modules.parametros.service import NivelMercado, parametros_financeiros

__all__ = [
    "ESTADOS_VIVOS",
    "Participacao",
    "candidatar",
    "compromisso_global",
    "desistir",
    "libertar_por_cancelamento",
    "minhas_participacoes",
    "ocupacao",
    "participacoes_vivas_de",
]

# Antes da ordem de recebimento a desistência é livre (secção 4); depois, não (TC-20).
_ESTADOS_DESISTIVEIS = ("em_analise", "aprovada")
_RESERVAS_QUE_CONTAM = ("reservada", "ativa")


def _agora() -> datetime:
    return datetime.now(UTC)


async def _bloquear_capacidade(session: AsyncSession, utilizador_id: uuid.UUID) -> None:
    """Advisory lock por participante, até ao fim da transação: duas candidaturas em
    simultâneo não contam o mesmo compromisso (TC-05). Sempre depois do bloqueio da
    kixikila, para a ordem dos bloqueios ser fixa."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:chave, 0))"),
        {"chave": f"capacidade:{utilizador_id}"},
    )


async def compromisso_global(session: AsyncSession, utilizador_id: uuid.UUID) -> int:
    """G da regra 6.3: participações ativas ou reservadas, em todos os bancos (TC-04)."""
    total = await session.scalar(
        select(func.coalesce(func.sum(ReservaCapacidade.valor), 0)).where(
            ReservaCapacidade.utilizador_id == utilizador_id,
            ReservaCapacidade.estado.in_(_RESERVAS_QUE_CONTAM),
        )
    )
    return int(total or 0)


async def ocupacao(session: AsyncSession, kixikila_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Vagas ocupadas por kixikila (participações vivas)."""
    if not kixikila_ids:
        return {}
    linhas = await session.execute(
        select(Participacao.kixikila_id, func.count())
        .where(Participacao.kixikila_id.in_(kixikila_ids), Participacao.estado.in_(ESTADOS_VIVOS))
        .group_by(Participacao.kixikila_id)
    )
    return {kixikila: int(n) for kixikila, n in linhas.all()}


async def participacoes_vivas_de(
    session: AsyncSession, utilizador_id: uuid.UUID, kixikila_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Participacao]:
    if not kixikila_ids:
        return {}
    resultado = await session.scalars(
        select(Participacao).where(
            Participacao.utilizador_id == utilizador_id,
            Participacao.kixikila_id.in_(kixikila_ids),
            Participacao.estado.in_(ESTADOS_VIVOS),
        )
    )
    return {p.kixikila_id: p for p in resultado}


def _validar_preferencias(preferencias: list[int], participantes: int) -> list[int]:
    """Regra 6.4.1: pelo menos uma posição, todas de 1 a n e sem repetidas (ecrã 09)."""
    if not preferencias:
        raise ErroNegocio("preferencias_invalidas", "Escolha pelo menos um mês.")
    if len(set(preferencias)) != len(preferencias) or any(
        not 1 <= p <= participantes for p in preferencias
    ):
        raise ErroNegocio(
            "preferencias_invalidas", f"Escolha meses de 1 a {participantes}, sem repetir."
        )
    return preferencias


def _erro_capacidade(
    motivo: MotivoRecusa | None, compromisso: int, contribuicao: int, limite: int
) -> ErroNegocio:
    if motivo == MotivoRecusa.SEM_SALARIO_VALIDADO:
        return ErroNegocio(
            "sem_salario_validado",
            "Só te podes candidatar depois de o teu banco validar a conta e o salário.",
            status=403,
        )
    # Ecrã 17: os valores vão no problema para a app os mostrar.
    return ErroNegocio(
        "fora_da_capacidade",
        f"Esta kixikila excede a tua capacidade: já tens {formatar_kz(compromisso)} por mês "
        f"e o limite deste nível é {formatar_kz(limite)}.",
        extra={
            "compromisso_atual": compromisso,
            "contribuicao": contribuicao,
            "total": compromisso + contribuicao,
            "limite": limite,
        },
    )


# --- RF-CAN-01 a 03 ---------------------------------------------------------------------------


async def candidatar(
    session: AsyncSession,
    *,
    utilizador_id: uuid.UUID,
    kixikila_id: uuid.UUID,
    preferencias: list[int],
    chave_idempotencia: str,
) -> Participacao:
    """Uma só transação, com bloqueios por ordem fixa (kixikila, depois o participante):
    verifica a vaga (TC-06) e a capacidade global (TC-05, TC-04), reserva as duas e marca
    o prazo de análise do banco (RF-CAN-05). Faz commit."""
    chave = f"{utilizador_id}:{chave_idempotencia}"
    repetida = await session.scalar(
        select(Participacao).where(Participacao.chave_idempotencia == chave)
    )
    if repetida is not None:
        if repetida.kixikila_id != kixikila_id:
            raise ErroNegocio("chave_reutilizada", "Chave de idempotência já usada.", 409)
        return repetida  # RNF-11: o mesmo pedido outra vez devolve o mesmo resultado

    kixikila = await mercado.obter_para_candidatura(session, kixikila_id)
    preferencias = _validar_preferencias(preferencias, kixikila.participantes)
    await _bloquear_capacidade(session, utilizador_id)

    if await participacoes_vivas_de(session, utilizador_id, [kixikila_id]):
        raise ErroNegocio("ja_candidato", "Já tens uma candidatura a esta kixikila.", 409)
    ocupadas = (await ocupacao(session, [kixikila_id])).get(kixikila_id, 0)
    if ocupadas >= kixikila.participantes:
        raise ErroNegocio("sem_vagas", "Esta kixikila já não tem vagas.", status=409)

    salario = await salario_validado_vigente(session, utilizador_id)
    banco = await banco_que_validou(session, utilizador_id)
    compromisso = await compromisso_global(session, utilizador_id)
    nivel = NivelMercado(kixikila.nivel)
    resultado = verificar_candidatura(
        salario_validado=salario,
        compromisso_atual=compromisso,
        contribuicao=kixikila.contribuicao_mensal,
        nivel=nivel,
    )
    if not resultado.elegivel or banco is None:
        raise _erro_capacidade(
            resultado.motivo if banco else MotivoRecusa.SEM_SALARIO_VALIDADO,
            compromisso,
            kixikila.contribuicao_mensal,
            resultado.capacidade_total,
        )

    zona = ZoneInfo(get_settings().fuso_horario)
    prazo = somar_dias_uteis(
        datetime.now(zona).date(), parametros_financeiros().prazo_resposta_banco_dias_uteis
    )
    participacao = Participacao(
        kixikila_id=kixikila_id,
        utilizador_id=utilizador_id,
        banco_id=banco,
        estado="em_analise",
        preferencias=preferencias,
        analise_ate=datetime.combine(prazo, time(23, 59, 59), tzinfo=zona),
        chave_idempotencia=chave,
    )
    async with com_acao(session, "candidatar"):
        session.add(participacao)
        await session.flush()
        session.add(
            ReservaCapacidade(
                participacao_id=participacao.id,
                utilizador_id=utilizador_id,
                valor=kixikila.contribuicao_mensal,
                estado="reservada",
            )
        )
    await session.commit()
    return participacao


# --- RF-CAN-06: desistência -------------------------------------------------------------------


async def _libertar(session: AsyncSession, participacao_ids: list[uuid.UUID]) -> None:
    if participacao_ids:
        await session.execute(
            update(ReservaCapacidade)
            .where(
                ReservaCapacidade.participacao_id.in_(participacao_ids),
                ReservaCapacidade.estado != "libertada",
            )
            .values(estado="libertada")
        )


async def desistir(
    session: AsyncSession, utilizador_id: uuid.UUID, participacao_id: uuid.UUID
) -> None:
    """Liberta a vaga e a capacidade (regra 6.3). Depois da ordem definida, recusada (TC-20).
    Uma participação de outra pessoa dá 404. Faz commit."""
    participacao = await session.scalar(
        select(Participacao)
        .where(Participacao.id == participacao_id, Participacao.utilizador_id == utilizador_id)
        .with_for_update()
    )
    if participacao is None:
        raise ErroNegocio("nao_encontrado", "Candidatura não encontrada.", status=404)
    if participacao.estado not in _ESTADOS_DESISTIVEIS or participacao.posicao is not None:
        raise ErroNegocio(
            "desistencia_recusada",
            "Já não é possível desistir: a ordem de recebimento está definida.",
            status=409,
        )
    async with com_acao(session, "desistir"):
        participacao.estado = "desistencia"
        await _libertar(session, [participacao.id])
    await session.commit()


async def libertar_por_cancelamento(session: AsyncSession, kixikila_id: uuid.UUID) -> int:
    """RF-MKT-06: a kixikila foi cancelada; as candidaturas vivas passam a canceladas e as
    reservas são libertadas. **Sem commit** (na transação do cancelamento). Devolve quantas."""
    vivas = list(
        (
            await session.scalars(
                select(Participacao)
                .where(
                    Participacao.kixikila_id == kixikila_id,
                    Participacao.estado.in_(ESTADOS_VIVOS),
                )
                .with_for_update()
            )
        ).all()
    )
    async with com_acao(session, "cancelar_kixikila"):
        for participacao in vivas:
            participacao.estado = "cancelada"
        await _libertar(session, [p.id for p in vivas])
    return len(vivas)


async def minhas_participacoes(
    session: AsyncSession, utilizador_id: uuid.UUID
) -> list[Participacao]:
    return list(
        (
            await session.scalars(
                select(Participacao)
                .where(Participacao.utilizador_id == utilizador_id)
                .order_by(Participacao.criado_em.desc())
                .limit(100)
            )
        ).all()
    )
