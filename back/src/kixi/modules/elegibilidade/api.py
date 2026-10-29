"""Capacidade do participante (regra 6.3)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from kixi.core.security import Papel, exige_papel
from kixi.modules.parametros.domain import NivelMercado

router = APIRouter(tags=["elegibilidade"])


class Capacidade(BaseModel):
    salario_validado: int
    compromisso_global: int
    capacidade_por_nivel: dict[NivelMercado, int]
    disponivel_por_nivel: dict[NivelMercado, int]


@router.get("/me/capacidade")
async def minha_capacidade(
    user: Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))],
) -> Capacidade:
    """Usa elegibilidade.domain.verificar com o compromisso global (todos os bancos)."""
    raise NotImplementedError("RF-CAR-01")
