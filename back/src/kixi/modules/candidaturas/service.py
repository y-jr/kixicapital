"""Interface pública do módulo candidaturas.

Candidaturas, reservas de capacidade, mandato e ordem de recebimento (RF-CAN, RF-ORD).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

import hashlib
import uuid
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.excecoes import ErroNegocio
from kixi.core.money import formatar_kz
from kixi.modules.auditoria.service import com_acao
from kixi.modules.candidaturas.models import ESTADOS_VIVOS, Participacao, ReservaCapacidade
from kixi.modules.elegibilidade.service import MotivoRecusa, verificar_candidatura
from kixi.modules.liquidacao.service import somar_dias_uteis
from kixi.modules.mercado import service as mercado
from kixi.modules.onboarding.service import validacao_vigente
from kixi.modules.parametros.service import NivelMercado, parametros_financeiros

__all__ = [
    "ESTADOS_VIVOS",
    "Participacao",
    "cancelar_kixikila",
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
    """G da regra 6.3: participações vivas com reserva por libertar, em todos os bancos
    (TC-04). Conta pelo estado das duas: um caminho que liberte só uma delas não baixa G."""
    total = await session.scalar(
        select(func.coalesce(func.sum(ReservaCapacidade.valor), 0))
        .join(Participacao, Participacao.id == ReservaCapacidade.participacao_id)
        .where(
            Participacao.utilizador_id == utilizador_id,
            or_(
                Participacao.estado.in_(ESTADOS_VIVOS),
                ReservaCapacidade.estado.in_(_RESERVAS_QUE_CONTAM),
            ),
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


async def _repetida(
    session: AsyncSession, chave: str, kixikila_id: uuid.UUID
) -> Participacao | None:
    """RNF-11: o mesmo pedido outra vez devolve o mesmo resultado."""
    repetida = await session.scalar(
        select(Participacao).where(Participacao.chave_idempotencia == chave)
    )
    if repetida is not None and repetida.kixikila_id != kixikila_id:
        raise ErroNegocio("chave_reutilizada", "Chave de idempotência já usada.", 409)
    return repetida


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
    chave = hashlib.sha256(f"{utilizador_id}:{chave_idempotencia}".encode()).hexdigest()
    if (repetida := await _repetida(session, chave, kixikila_id)) is not None:
        return repetida

    # Sem validação, nem chega a bloquear a kixikila (um não validado não a serializa).
    vigente = await validacao_vigente(session, utilizador_id)
    if vigente is None:
        raise _erro_capacidade(MotivoRecusa.SEM_SALARIO_VALIDADO, 0, 0, 0)
    salario, banco = vigente

    kixikila = await mercado.obter_para_candidatura(session, kixikila_id)
    preferencias = _validar_preferencias(preferencias, kixikila.participantes)
    await _bloquear_capacidade(session, utilizador_id)
    # Outra vez, já com os bloqueios: dois pedidos simultâneos com a mesma chave recebem a
    # mesma candidatura (o segundo espera pelo primeiro no advisory lock).
    if (repetida := await _repetida(session, chave, kixikila_id)) is not None:
        return repetida

    if await participacoes_vivas_de(session, utilizador_id, [kixikila_id]):
        raise ErroNegocio("ja_candidato", "Já tens uma candidatura a esta kixikila.", 409)
    ocupadas = (await ocupacao(session, [kixikila_id])).get(kixikila_id, 0)
    if ocupadas >= kixikila.participantes:
        raise ErroNegocio("sem_vagas", "Esta kixikila já não tem vagas.", status=409)

    compromisso = await compromisso_global(session, utilizador_id)
    nivel = NivelMercado(kixikila.nivel)
    resultado = verificar_candidatura(
        salario_validado=salario,
        compromisso_atual=compromisso,
        contribuicao=kixikila.contribuicao_mensal,
        nivel=nivel,
    )
    if not resultado.elegivel:
        raise _erro_capacidade(
            resultado.motivo,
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
    alvo = await session.scalar(
        select(Participacao.kixikila_id).where(
            Participacao.id == participacao_id, Participacao.utilizador_id == utilizador_id
        )
    )
    if alvo is None:
        raise ErroNegocio("nao_encontrado", "Candidatura não encontrada.", status=404)
    # Ordem dos bloqueios igual à da candidatura e do cancelamento: kixikila, depois a
    # participação (sem ciclos; protege o TC-20 contra a atribuição da ordem no S3).
    await mercado.bloquear(session, alvo)
    participacao = await session.scalar(
        select(Participacao).where(Participacao.id == participacao_id).with_for_update()
    )
    if participacao is None:
        raise ErroNegocio("nao_encontrado", "Candidatura não encontrada.", status=404)
    if participacao.estado in ("desistencia", "cancelada", "rejeitada", "expirada"):
        raise ErroNegocio("ja_terminada", "Esta candidatura já não está ativa.", status=409)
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


async def cancelar_kixikila(
    session: AsyncSession, kixikila_id: uuid.UUID, operador_id: uuid.UUID, motivo: str
) -> mercado.Kixikila:
    """RF-MKT-06: cancela a kixikila e liberta as candidaturas e as reservas numa só
    transação (um job futuro não o pode fazer só a meio). Faz commit."""
    kixikila = await mercado.cancelar(session, kixikila_id, operador_id, motivo)
    await libertar_por_cancelamento(session, kixikila_id)
    await session.commit()
    return kixikila


async def libertar_por_cancelamento(session: AsyncSession, kixikila_id: uuid.UUID) -> int:
    """As candidaturas vivas passam a canceladas e as reservas são libertadas. **Sem
    commit** (na transação do cancelamento). Devolve quantas."""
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
