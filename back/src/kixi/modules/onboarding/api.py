"""Validação bancária do participante (RF-ONB-01 a 05)."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from kixi.core.security import Papel, exige_papel

router = APIRouter(tags=["onboarding"])
_banco = exige_papel(Papel.BANCO_ANALISTA, Papel.BANCO_SUPERVISOR)


class DecisaoValidacao(BaseModel):
    aprovado: bool
    salario_mensal_liquido: int | None = None  # cêntimos; obrigatório se aprovado
    motivo: str | None = None


@router.get("/banco/validacoes")
async def fila_validacoes(user: Annotated[dict[str, Any], Depends(_banco)]) -> list[dict[str, Any]]:
    """Só clientes do banco do operador (TC-17)."""
    raise NotImplementedError("RF-BKO-01")


@router.post("/banco/validacoes/{validacao_id}/decisao")
async def decidir_validacao(
    validacao_id: UUID,
    decisao: DecisaoValidacao,
    user: Annotated[dict[str, Any], Depends(_banco)],
) -> None:
    """RF-ONB-02/03: o salário validado é a única fonte de capacidade."""
    raise NotImplementedError("RF-ONB-02")
