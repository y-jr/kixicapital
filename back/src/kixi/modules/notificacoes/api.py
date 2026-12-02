"""Caixa de notificações (ecrã 15), preferências (ecrã 16, RF-NOT-03) e dispositivos de push
(RF-NOT-02). Caminhos novos (não estão na secção 11). Só o próprio participante."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.redis_cliente import get_redis, limitar
from kixi.core.security import Papel, exige_papel
from kixi.modules.notificacoes import service
from kixi.modules.notificacoes.domain import (
    CATEGORIAS_OBRIGATORIAS,
    CATEGORIAS_SMS_DESLIGAVEL,
)
from kixi.modules.parametros.service import parametros_notificacoes

router = APIRouter(tags=["notificacoes"])
Participante = Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))]
Sessao = Annotated[AsyncSession, Depends(get_session)]


def _eu(user: dict[str, Any]) -> uuid.UUID:
    return uuid.UUID(user["sub"])


# --- Caixa (ecrã 15) ---------------------------------------------------------------------------


class Notificacao(BaseModel):
    id: UUID
    evento: str  # o modelo (ex.: "sorteio_feito"): a app escolhe o ícone
    categoria: str
    titulo: str
    detalhe: str
    criado_em: datetime  # a app agrupa em "Hoje", "Esta semana", "Anteriores"
    lida: bool
    kixikila_id: UUID | None  # para abrir o ecrã da kixikila
    participacao_id: UUID | None  # para abrir o mandato ou a candidatura


class Caixa(BaseModel):
    itens: list[Notificacao]
    proximo_cursor: str | None  # None: não há mais
    nao_lidas: int


@router.get("/me/notificacoes")
async def minhas_notificacoes(
    user: Participante,
    session: Sessao,
    cursor: Annotated[str | None, Query(max_length=40)] = None,
) -> Caixa:
    """Só as do próprio, das mais recentes para as mais antigas, com cursor."""
    pagina = await service.caixa(session, _eu(user), cursor)
    return Caixa(
        itens=[
            Notificacao(
                id=i.id,
                evento=i.evento,
                categoria=i.categoria,
                titulo=i.titulo,
                detalhe=i.detalhe,
                criado_em=i.criado_em,
                lida=i.lida,
                kixikila_id=UUID(i.kixikila_id) if i.kixikila_id else None,
                participacao_id=UUID(i.participacao_id) if i.participacao_id else None,
            )
            for i in pagina.itens
        ],
        proximo_cursor=pagina.proximo_cursor,
        nao_lidas=pagina.nao_lidas,
    )


class NaoLidas(BaseModel):
    nao_lidas: int


@router.get("/me/notificacoes/nao-lidas")
async def contagem_nao_lidas(user: Participante, session: Sessao) -> NaoLidas:
    """O número do sino (barra da app)."""
    return NaoLidas(nao_lidas=await service.nao_lidas(session, _eu(user)))


@router.post("/me/notificacoes/{notificacao_id}/lida", status_code=status.HTTP_204_NO_CONTENT)
async def marcar_lida(notificacao_id: UUID, user: Participante, session: Sessao) -> Response:
    """A de outra pessoa dá 404."""
    await service.marcar_lida(session, _eu(user), notificacao_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class Marcadas(BaseModel):
    marcadas: int


@router.post("/me/notificacoes/lidas")
async def marcar_todas_lidas(user: Participante, session: Sessao) -> Marcadas:
    """ "Marcar lidas" (ecrã 15)."""
    return Marcadas(marcadas=await service.marcar_todas_lidas(session, _eu(user)))


# --- Preferências (ecrã 16) --------------------------------------------------------------------


class Preferencias(BaseModel):
    sms_debitos_recebimentos: bool  # só o SMS: os avisos continuam por e-mail e na app
    novas_kixikilas: bool  # opt-in; desligado por omissão


class PreferenciasVer(Preferencias):
    # Para a app explicar o que não se desliga (sem interruptor).
    obrigatorias: list[str]
    sms_desligavel: list[str]


def _ver(p: service.Preferencias) -> PreferenciasVer:
    return PreferenciasVer(
        sms_debitos_recebimentos=p.sms_debitos_recebimentos,
        novas_kixikilas=p.novas_kixikilas,
        obrigatorias=sorted(c.value for c in CATEGORIAS_OBRIGATORIAS),
        sms_desligavel=sorted(c.value for c in CATEGORIAS_SMS_DESLIGAVEL),
    )


@router.get("/me/notificacoes/preferencias")
async def ver_preferencias(user: Participante, session: Sessao) -> PreferenciasVer:
    return _ver(await service.preferencias_de(session, _eu(user)))


@router.put("/me/notificacoes/preferencias")
async def guardar_preferencias(
    pedido: Preferencias, user: Participante, session: Sessao
) -> PreferenciasVer:
    """Os avisos obrigatórios (segurança, aviso prévio de débito, mandato, falhas e
    suspensão, cancelamento) não têm interruptor."""
    guardadas = await service.guardar_preferencias(
        session,
        _eu(user),
        service.Preferencias(
            sms_debitos_recebimentos=pedido.sms_debitos_recebimentos,
            novas_kixikilas=pedido.novas_kixikilas,
        ),
    )
    return _ver(guardadas)


# --- Dispositivos (RF-NOT-02) ------------------------------------------------------------------


class NovoDispositivo(BaseModel):
    token: str = Field(min_length=20, max_length=4096)  # FCM; guardado cifrado
    plataforma: Literal["android", "ios"]


class Dispositivo(BaseModel):
    id: UUID
    plataforma: str
    criado_em: datetime


@router.post("/me/dispositivos", status_code=status.HTTP_201_CREATED)
async def registar_dispositivo(
    pedido: NovoDispositivo,
    user: Participante,
    session: Sessao,
    redis: Annotated[Redis, Depends(get_redis)],
) -> Dispositivo:
    """Regista o token de push do telemóvel (depois do login), ligado a esta sessão: o
    logout apaga-o. O mesmo token outra vez devolve o mesmo registo; o de outra conta dá
    409. O token nunca volta na resposta."""
    await limitar(
        redis, f"dispositivos:{user['sub']}", parametros_notificacoes().dispositivos_por_hora, 3600
    )
    sid = user.get("sid")
    d = await service.registar_dispositivo(
        session,
        _eu(user),
        pedido.token,
        pedido.plataforma,
        uuid.UUID(sid) if sid else None,
    )
    return Dispositivo(id=d.id, plataforma=d.plataforma, criado_em=d.criado_em)


@router.delete("/me/dispositivos/{dispositivo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remover_dispositivo(
    dispositivo_id: UUID, user: Participante, session: Sessao
) -> Response:
    """Ao terminar sessão no telemóvel. O de outra pessoa dá 404."""
    await service.remover_dispositivo(session, _eu(user), dispositivo_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
