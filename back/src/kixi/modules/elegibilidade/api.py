"""Capacidade do participante (regra 6.3)."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.security import Papel, exige_papel
from kixi.modules.candidaturas.service import compromisso_global
from kixi.modules.elegibilidade.service import capacidade_por_nivel
from kixi.modules.onboarding.service import salario_validado_vigente
from kixi.modules.parametros.service import NivelMercado

router = APIRouter(tags=["elegibilidade"])


class Capacidade(BaseModel):
    salario_validado: int
    compromisso_global: int
    # Regra 6.3: min(L) × S, com L o mais restritivo entre o nível e os níveis em que já
    # participa (`niveis_comprometidos`).
    capacidade_por_nivel: dict[NivelMercado, int]
    disponivel_por_nivel: dict[NivelMercado, int]
    niveis_comprometidos: list[NivelMercado]


@router.get("/me/capacidade")
async def minha_capacidade(
    user: Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Capacidade:
    """Cartão de capacidade do mercado (ecrãs 07 e 19, regra 6.3): o compromisso é global
    (todos os bancos). Sem salário validado, tudo a zero."""
    utilizador_id = uuid.UUID(user["sub"])
    salario = await salario_validado_vigente(session, utilizador_id) or 0
    compromisso = await compromisso_global(session, utilizador_id)
    por_nivel = (
        {n: int(c) for n, c in capacidade_por_nivel(salario, compromisso.niveis).items()}
        if salario
        else {}
    )
    return Capacidade(
        salario_validado=salario,
        compromisso_global=compromisso.total,
        capacidade_por_nivel=por_nivel,
        disponivel_por_nivel={n: max(c - compromisso.total, 0) for n, c in por_nivel.items()},
        niveis_comprometidos=sorted(compromisso.niveis),
    )
