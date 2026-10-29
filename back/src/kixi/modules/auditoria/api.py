from typing import Annotated, Any

from fastapi import APIRouter, Depends

from kixi.core.security import Papel, exige_papel

router = APIRouter(tags=["auditoria"])


@router.get("/admin/auditoria")
async def pesquisar(
    user: Annotated[dict[str, Any], Depends(exige_papel(Papel.KIXI_COMPLIANCE))],
    entidade: str | None = None,
    entidade_id: str | None = None,
) -> list[dict[str, Any]]:
    raise NotImplementedError("RF-BKO-06")
