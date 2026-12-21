"""Consulta da auditoria no backoffice (O09, RF-BKO-06). Só o Compliance da Kixi."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core import cursor
from kixi.core.db import get_session
from kixi.core.errors import ErroNegocio
from kixi.core.redis_cliente import get_redis, limitar
from kixi.core.security import Papel, exige_papel
from kixi.modules.auditoria import service
from kixi.modules.identidade import service as identidade
from kixi.modules.onboarding import service as onboarding
from kixi.modules.parametros.domain import PARAMETROS_AUDITORIA_PADRAO

router = APIRouter(tags=["auditoria"])

_CONTEXTO_CURSOR = "auditoria"
_P = PARAMETROS_AUDITORIA_PADRAO
# Papéis cujo ator é "<papel>:<id do operador>" (os outros: participante, job:, cli:, anonimo).
_PAPEIS_OPERADOR = frozenset(
    p.value
    for p in (
        Papel.BANCO_ANALISTA,
        Papel.BANCO_SUPERVISOR,
        Papel.KIXI_OPERADOR,
        Papel.KIXI_FINANCEIRO,
        Papel.KIXI_COMPLIANCE,
    )
)


class AtorAuditoria(BaseModel):
    """Quem fez a ação. `nome` só para operadores (da Kixi ou de um banco); um participante
    aparece só pelo id (RNF-13), um job ou comando pelo nome do job."""

    tipo: str  # operador, participante, sistema
    papel: str | None
    nome: str | None
    banco: str | None  # código do banco, para operadores de banco
    ativo: bool | None


class LinhaAuditoria(BaseModel):
    id: uuid.UUID
    em: datetime
    ator: str
    quem: AtorAuditoria
    acao: str
    entidade: str
    entidade_id: str
    antes: dict[str, Any] | None
    depois: dict[str, Any] | None
    ip: str | None
    id_correlacao: str | None


class PaginaAuditoria(BaseModel):
    de: datetime
    ate: datetime
    itens: list[LinhaAuditoria]
    proximo_cursor: str | None


def _ler_cursor(texto: str) -> tuple[datetime, uuid.UUID]:
    em, ident = cursor.ler(_CONTEXTO_CURSOR, texto, 2)
    try:
        instante = datetime.fromisoformat(em)
        return instante, uuid.UUID(ident)
    except ValueError:
        raise ErroNegocio("cursor_invalido", "Cursor inválido.", status=400) from None


def _operador_do_ator(ator: str) -> uuid.UUID | None:
    papel, _, resto = ator.partition(":")
    if papel not in _PAPEIS_OPERADOR:
        return None
    try:
        return uuid.UUID(resto)
    except ValueError:
        return None


async def _quem(
    session: AsyncSession, linhas: list[service.LinhaAuditoria]
) -> dict[str, AtorAuditoria]:
    atores = {linha.ator for linha in linhas}
    ids = {i for a in atores if (i := _operador_do_ator(a)) is not None}
    operadores = await identidade.operadores_por_ids(session, ids)
    bancos = await onboarding.bancos_por_ids(
        session, {o.banco_id for o in operadores.values() if o.banco_id is not None}
    )
    resultado = {}
    for ator in atores:
        papel = ator.partition(":")[0]
        ident = _operador_do_ator(ator)
        if ident is not None:
            operador = operadores.get(ident)
            banco = bancos.get(operador.banco_id) if operador and operador.banco_id else None
            resultado[ator] = AtorAuditoria(
                tipo="operador",
                papel=papel,
                nome=operador.nome if operador else None,
                banco=banco.codigo if banco else None,
                ativo=operador.ativo if operador else None,
            )
        elif papel == Papel.PARTICIPANTE.value:
            resultado[ator] = AtorAuditoria(
                tipo="participante", papel=papel, nome=None, banco=None, ativo=None
            )
        else:
            resultado[ator] = AtorAuditoria(
                tipo="sistema", papel=None, nome=None, banco=None, ativo=None
            )
    return resultado


@router.get("/admin/auditoria")
async def pesquisar(
    user: Annotated[dict[str, Any], Depends(exige_papel(Papel.KIXI_COMPLIANCE))],
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
    de: datetime | None = None,
    ate: datetime | None = None,
    ator: Annotated[str | None, Query(max_length=80)] = None,
    acao: Annotated[str | None, Query(max_length=80)] = None,
    entidade: Annotated[str | None, Query(max_length=40)] = None,
    entidade_id: Annotated[str | None, Query(max_length=64)] = None,
    limite: Annotated[int, Query(ge=1, le=_P.consulta_max_por_pagina)] = _P.consulta_por_pagina,
    cursor_pagina: Annotated[str | None, Query(alias="cursor", max_length=300)] = None,
) -> PaginaAuditoria:
    """Mockup O09: a auditoria da mais recente para a mais antiga, por páginas. `de` e `ate`
    com fuso horário (por omissão, os últimos 7 dias; no máximo 92); `ator`
    (`<papel>:<id>` ou `job:<nome>`), `acao`, `entidade` (tabela) e `entidade_id` exatos.
    BI, NIF e n.º de conta nunca aparecem: o trigger omite-os na escrita. A consulta fica
    ela própria na auditoria (`consultar_auditoria`)."""
    await limitar(redis, f"auditoria:{user['sub']}", _P.consultas_por_minuto, 60)
    pagina = await service.pesquisar(
        session,
        service.FiltroAuditoria(
            de=de,
            ate=ate,
            ator=ator,
            acao=acao,
            entidade=entidade,
            entidade_id=entidade_id,
        ),
        limite=limite,
        depois_de=_ler_cursor(cursor_pagina) if cursor_pagina else None,
    )
    quem = await _quem(session, pagina.linhas)
    await session.commit()
    return PaginaAuditoria(
        de=pagina.de,
        ate=pagina.ate,
        itens=[
            LinhaAuditoria(
                id=linha.id,
                em=linha.em,
                ator=linha.ator,
                quem=quem[linha.ator],
                acao=linha.acao,
                entidade=linha.entidade,
                entidade_id=linha.entidade_id,
                antes=linha.antes,
                depois=linha.depois,
                ip=linha.ip,
                id_correlacao=linha.id_correlacao,
            )
            for linha in pagina.linhas
        ],
        proximo_cursor=None
        if pagina.seguinte is None
        else cursor.codificar(
            _CONTEXTO_CURSOR, [pagina.seguinte[0].isoformat(), str(pagina.seguinte[1])]
        ),
    )
