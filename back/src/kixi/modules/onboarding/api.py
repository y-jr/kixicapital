"""Validação bancária do participante (RF-ONB-01 a 05)."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.cifra import hash_pesquisa
from kixi.core.contexto import contexto_atual
from kixi.core.db import get_session
from kixi.core.redis_cliente import get_redis, limitar
from kixi.core.security import Papel, exige_papel
from kixi.modules.onboarding import service

router = APIRouter(tags=["onboarding"])
_banco = exige_papel(Papel.BANCO_ANALISTA, Papel.BANCO_SUPERVISOR)


class BancoPublico(BaseModel):
    id: UUID
    codigo: str
    nome: str


@router.get("/bancos")
async def listar_bancos(
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
    resposta: Response,
) -> list[BancoPublico]:
    """Bancos ativos para o registo (ecrã 05). Público e só com dados públicos. Caminho
    novo (não está na secção 11). Limitado por IP (RNF-09) e guardável em cache 5 min."""
    contexto = contexto_atual()
    ip = hash_pesquisa(contexto.ip if contexto and contexto.ip else "?", "ip")[:32]
    await limitar(redis, f"bancos:{ip}", 60, 60)
    resposta.headers["Cache-Control"] = "public, max-age=300"
    return [
        BancoPublico(id=b.id, codigo=b.codigo, nome=b.nome)
        for b in await service.listar_bancos_ativos(session)
    ]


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
