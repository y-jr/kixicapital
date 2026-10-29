"""Mercado e kixikilas (RF-MKT-01 a 06)."""

from datetime import date
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from kixi.core.security import Papel, chave_idempotencia, exige_papel
from kixi.modules.parametros.domain import NivelMercado

router = APIRouter(tags=["mercado"])
_participante = exige_papel(Papel.PARTICIPANTE)
_operador = exige_papel(Papel.KIXI_OPERADOR)


class NovaKixikila(BaseModel):
    banco_criador_id: UUID
    nivel: NivelMercado
    contribuicao_mensal: int = Field(gt=0)  # cêntimos
    participantes: int = Field(ge=2, le=6)
    data_inicio: date
    candidaturas_ate: date


class KixikilaResumo(BaseModel):
    id: UUID
    referencia: str
    banco_criador: str
    nivel: NivelMercado
    contribuicao_mensal: int
    participantes: int
    vagas: int
    duracao_meses: int
    data_inicio: date
    data_fim: date
    compativel: bool
    motivo_bloqueio: str | None = None


@router.get("/kixikilas")
async def listar(
    user: Annotated[dict[str, Any], Depends(_participante)],
    nivel: NivelMercado | None = None,
    compativeis: bool = Query(False),
) -> list[KixikilaResumo]:
    raise NotImplementedError("RF-MKT-03/04/05")


@router.get("/kixikilas/{kixikila_id}")
async def detalhe(kixikila_id: UUID,
                  user: Annotated[dict[str, Any], Depends(_participante)]) -> KixikilaResumo:
    raise NotImplementedError("RF-MKT-03")


@router.post("/admin/kixikilas", status_code=status.HTTP_201_CREATED)
async def criar(nova: NovaKixikila, user: Annotated[dict[str, Any], Depends(_operador)],
                chave: Annotated[str, Depends(chave_idempotencia)]) -> KixikilaResumo:
    raise NotImplementedError("RF-MKT-01")


@router.post("/admin/kixikilas/{kixikila_id}/publicar")
async def publicar(kixikila_id: UUID, user: Annotated[dict[str, Any], Depends(_operador)]) -> None:
    """RF-MKT-02: quem cria não pode publicar (quatro olhos)."""
    raise NotImplementedError("RF-MKT-02")


@router.post("/admin/kixikilas/{kixikila_id}/cancelar")
async def cancelar(kixikila_id: UUID, user: Annotated[dict[str, Any], Depends(_operador)]) -> None:
    raise NotImplementedError("RF-MKT-06")
