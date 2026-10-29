"""Movimentos e balancete (RF-CAR-02, RF-RAZ-04/05)."""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends

from kixi.core.security import Papel, exige_papel

router = APIRouter(tags=["razao"])


@router.get("/me/movimentos")
async def meus_movimentos(
    user: Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))],
) -> list[dict[str, Any]]:
    raise NotImplementedError("RF-CAR-02")


@router.get("/admin/razao/balancete")
async def balancete(
    data: date,
    user: Annotated[dict[str, Any],
                    Depends(exige_papel(Papel.KIXI_FINANCEIRO, Papel.KIXI_COMPLIANCE))],
) -> dict[str, int]:
    raise NotImplementedError("RF-RAZ-04")
