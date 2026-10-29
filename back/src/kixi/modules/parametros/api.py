from typing import Annotated, Any

from fastapi import APIRouter, Depends

from kixi.core.security import Papel, exige_papel

router = APIRouter(tags=["parametros"])
_operador = exige_papel(Papel.KIXI_OPERADOR)


@router.get("/admin/parametros")
async def consultar(user: Annotated[dict[str, Any], Depends(_operador)]) -> dict[str, Any]:
    raise NotImplementedError("RF-BKO-03")


@router.put("/admin/parametros")
async def propor_versao(novos: dict[str, Any],
                        user: Annotated[dict[str, Any], Depends(_operador)]) -> None:
    """Cria nova versão; entra em vigor só depois de aprovada por outro operador."""
    raise NotImplementedError("RF-BKO-03")
