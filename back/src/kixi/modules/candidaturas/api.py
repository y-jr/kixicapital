"""Candidaturas, mandato e ordem de recebimento (RF-CAN, RF-ORD)."""

import uuid
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.security import Papel, chave_idempotencia, exige_papel
from kixi.modules.candidaturas import service
from kixi.modules.onboarding.service import nome_do_banco

router = APIRouter(tags=["candidaturas"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
_participante = exige_papel(Papel.PARTICIPANTE)
_banco = exige_papel(Papel.BANCO_ANALISTA, Papel.BANCO_SUPERVISOR)


class NovaCandidatura(BaseModel):
    preferencias: list[int] = Field(min_length=1, max_length=12)  # posições por ordem


class DecisaoCandidatura(BaseModel):
    aprovado: bool
    motivo: str | None = None


class Candidatura(BaseModel):
    id: UUID
    kixikila_id: UUID
    estado: str
    preferencias: list[int]
    analise_ate: datetime  # o banco responde até aqui (RF-CAN-05)
    banco: str  # o banco do participante, que analisa (ecrã 10)


async def _candidatura(session: AsyncSession, p: service.Participacao) -> Candidatura:
    return Candidatura(
        id=p.id,
        kixikila_id=p.kixikila_id,
        estado=p.estado,
        preferencias=list(p.preferencias),
        analise_ate=p.analise_ate,
        banco=await nome_do_banco(session, p.banco_id),
    )


@router.post("/kixikilas/{kixikila_id}/candidaturas", status_code=status.HTTP_201_CREATED)
async def candidatar(
    kixikila_id: UUID,
    pedido: NovaCandidatura,
    user: Annotated[dict[str, Any], Depends(_participante)],
    chave: Annotated[str, Depends(chave_idempotencia)],
    session: Sessao,
) -> Candidatura:
    """RF-CAN-01/02/03 (ecrãs 09, 10 e 17): verifica o compromisso global e reserva vaga e
    capacidade numa transação com bloqueios (TC-05, TC-06). Idempotente (RNF-11)."""
    participacao = await service.candidatar(
        session,
        utilizador_id=uuid.UUID(user["sub"]),
        kixikila_id=kixikila_id,
        preferencias=pedido.preferencias,
        chave_idempotencia=chave,
    )
    return await _candidatura(session, participacao)


@router.delete("/candidaturas/{candidatura_id}", status_code=status.HTTP_204_NO_CONTENT)
async def desistir(
    candidatura_id: UUID,
    user: Annotated[dict[str, Any], Depends(_participante)],
    session: Sessao,
) -> Response:
    """RF-CAN-06: liberta a vaga e a capacidade; recusada depois da ordem (TC-20)."""
    await service.desistir(session, uuid.UUID(user["sub"]), candidatura_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/candidaturas/{candidatura_id}/mandato")
async def aceitar_mandato(
    candidatura_id: UUID, user: Annotated[dict[str, Any], Depends(_participante)]
) -> None:
    raise NotImplementedError("RF-CAN-07 (S3)")


@router.get("/me/participacoes")
async def minhas_participacoes(
    user: Annotated[dict[str, Any], Depends(_participante)], session: Sessao
) -> list[Candidatura]:
    """As candidaturas e participações do próprio (ecrã 10; a carteira completa é RF-CAR-03)."""
    return [
        await _candidatura(session, p)
        for p in await service.minhas_participacoes(session, uuid.UUID(user["sub"]))
    ]


@router.get("/banco/candidaturas")
async def fila_candidaturas(
    user: Annotated[dict[str, Any], Depends(_banco)],
) -> list[dict[str, Any]]:
    raise NotImplementedError("RF-BKO-01")


@router.post("/banco/candidaturas/{candidatura_id}/decisao")
async def decidir_candidatura(
    candidatura_id: UUID,
    decisao: DecisaoCandidatura,
    user: Annotated[dict[str, Any], Depends(_banco)],
) -> None:
    """RF-CAN-04 (S3). Com as vagas aprovadas, dispara candidaturas.ordem.atribuir_posicoes."""
    raise NotImplementedError("RF-CAN-04 (S3)")
