"""Taxa anual (RF-FAT-01, RF-FAT-02).

O débito vai no lote de cobrança do banco (CLKC); aqui só se consultam os comprovativos.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.security import Papel, exige_papel
from kixi.modules.faturacao import service

router = APIRouter(tags=["faturacao"])

Participante = Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))]
Sessao = Annotated[AsyncSession, Depends(get_session)]


class ComprovativoTaxa(BaseModel):
    """Comprovativo da taxa anual (não é a fatura certificada pela AGT, fora do MVP)."""

    id: UUID
    ano: int
    valor: int  # cêntimos, IVA incluído
    base: int  # cêntimos, sem o IVA
    iva: int  # cêntimos
    estado: Literal["pendente", "paga", "falhou", "em_atraso"]
    vence_em: date  # aniversário da primeira ativação
    paga_em: datetime | None
    referencia: str | None  # a do débito no banco (última tentativa)
    conta_mascarada: str | None  # 0040 •••• 8901
    tentativas: int


@router.get("/me/taxas")
async def minhas_taxas(user: Participante, session: Sessao) -> list[ComprovativoTaxa]:
    """RF-FAT-02: as taxas anuais do próprio participante (só as suas), mais recentes
    primeiro, com o comprovativo do débito. Caminho novo (secção 11)."""
    taxas = await service.taxas_do_utilizador(session, uuid.UUID(user["sub"]))
    return [
        ComprovativoTaxa(
            id=t.id,
            ano=t.ano,
            valor=t.valor,
            base=t.base,
            iva=t.iva,
            estado=t.estado,  # type: ignore[arg-type]
            vence_em=t.vence_em,
            paga_em=t.paga_em,
            referencia=t.referencia,
            conta_mascarada=t.conta_mascarada,
            tentativas=t.tentativas,
        )
        for t in taxas
    ]
