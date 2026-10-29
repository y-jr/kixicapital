"""Candidaturas, mandato e ordem de recebimento (RF-CAN, RF-ORD)."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from kixi.core.security import Papel, chave_idempotencia, exige_papel

router = APIRouter(tags=["candidaturas"])
_participante = exige_papel(Papel.PARTICIPANTE)
_banco = exige_papel(Papel.BANCO_ANALISTA, Papel.BANCO_SUPERVISOR)


class NovaCandidatura(BaseModel):
    preferencias: list[int] = Field(min_length=1, max_length=6)  # posições por ordem


class DecisaoCandidatura(BaseModel):
    aprovado: bool
    motivo: str | None = None


@router.post("/kixikilas/{kixikila_id}/candidaturas", status_code=status.HTTP_201_CREATED)
async def candidatar(
    kixikila_id: UUID,
    pedido: NovaCandidatura,
    user: Annotated[dict[str, Any], Depends(_participante)],
    chave: Annotated[str, Depends(chave_idempotencia)],
) -> dict[str, Any]:
    """RF-CAN-01/02/03: verifica compromisso global e reserva vaga + capacidade numa transação
    com bloqueio (SELECT ... FOR UPDATE) — TC-05 e TC-06."""
    raise NotImplementedError("RF-CAN-01")


@router.delete("/candidaturas/{candidatura_id}", status_code=status.HTTP_204_NO_CONTENT)
async def desistir(candidatura_id: UUID,
                   user: Annotated[dict[str, Any], Depends(_participante)]) -> None:
    raise NotImplementedError("RF-CAN-06")


@router.post("/candidaturas/{candidatura_id}/mandato")
async def aceitar_mandato(candidatura_id: UUID,
                          user: Annotated[dict[str, Any], Depends(_participante)]) -> None:
    raise NotImplementedError("RF-CAN-07")


@router.get("/me/participacoes")
async def minhas_participacoes(
    user: Annotated[dict[str, Any], Depends(_participante)],
) -> list[dict[str, Any]]:
    raise NotImplementedError("RF-CAR-03")


@router.get("/banco/candidaturas")
async def fila_candidaturas(
    user: Annotated[dict[str, Any], Depends(_banco)],
) -> list[dict[str, Any]]:
    raise NotImplementedError("RF-BKO-01")


@router.post("/banco/candidaturas/{candidatura_id}/decisao")
async def decidir_candidatura(candidatura_id: UUID, decisao: DecisaoCandidatura,
                              user: Annotated[dict[str, Any], Depends(_banco)]) -> None:
    """RF-CAN-04. Com todas as vagas aprovadas, dispara candidaturas.ordem.atribuir_posicoes."""
    raise NotImplementedError("RF-CAN-04")
