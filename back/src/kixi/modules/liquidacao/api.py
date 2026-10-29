"""CLKC: ciclos, lotes e exceções (RF-LIQ, RF-BKO-02/04)."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends

from kixi.core.security import Papel, chave_idempotencia, exige_papel

router = APIRouter(tags=["liquidacao"])
_banco = exige_papel(Papel.BANCO_ANALISTA, Papel.BANCO_SUPERVISOR)
_financeiro = exige_papel(Papel.KIXI_FINANCEIRO)


@router.get("/banco/ciclos")
async def obrigacoes_do_banco(
    user: Annotated[dict[str, Any], Depends(_banco)],
) -> list[dict[str, Any]]:
    raise NotImplementedError("RF-BKO-02")


@router.get("/admin/lotes")
async def lotes(user: Annotated[dict[str, Any], Depends(_financeiro)]) -> list[dict[str, Any]]:
    raise NotImplementedError("RF-BKO-04")


@router.post("/admin/lotes/{lote_id}/aprovar")
async def aprovar_lote(
    lote_id: UUID,
    user: Annotated[dict[str, Any], Depends(_financeiro)],
    chave: Annotated[str, Depends(chave_idempotencia)],
) -> None:
    """RF-LIQ-04 / TC-12: quem gerou ou criou o lote não o pode aprovar."""
    raise NotImplementedError("RF-LIQ-04")


@router.get("/admin/excecoes")
async def excecoes(user: Annotated[dict[str, Any], Depends(_financeiro)]) -> list[dict[str, Any]]:
    raise NotImplementedError("RF-LIQ-05")


@router.post("/admin/excecoes/{excecao_id}/resolver")
async def resolver_excecao(excecao_id: UUID,
                           user: Annotated[dict[str, Any], Depends(_financeiro)]) -> None:
    raise NotImplementedError("RF-LIQ-05")
