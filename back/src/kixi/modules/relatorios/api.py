from typing import Annotated, Any

from fastapi import APIRouter, Depends

from kixi.core.security import Papel, exige_papel

router = APIRouter(tags=["relatorios"])


@router.get("/admin/relatorios/{tipo}")
async def relatorio(
    tipo: str,
    user: Annotated[dict[str, Any],
                    Depends(exige_papel(Papel.KIXI_OPERADOR, Papel.KIXI_FINANCEIRO))],
) -> list[dict[str, Any]]:
    """Volume, comissão por banco, kixikilas ativas, participantes, exceções (RF-BKO-05)."""
    raise NotImplementedError("RF-BKO-05")
