"""Carteira (ecrãs 11 e 20, RF-CAR-01, 03) e movimentos (RF-CAR-02). Só o próprio."""

import uuid
from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.security import Papel, exige_papel
from kixi.modules.carteira import service
from kixi.modules.parametros.service import NivelMercado

router = APIRouter(tags=["carteira"])
Participante = Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))]
Sessao = Annotated[AsyncSession, Depends(get_session)]


class Proximo(BaseModel):
    tipo: Literal["debito", "recebimento", "taxa"]
    data: date  # débito: D−5 (o dia do débito); recebimento: D0; taxa: vencimento
    valor: int  # cêntimos; no recebimento, já sem a comissão
    referencia: str | None
    kixikila_id: UUID | None
    ciclo: int | None
    ciclos: int | None
    posicao: int | None
    condicional: bool  # "se o mandato for assinado" (ecrã 20)


class Carteira(BaseModel):
    comprometido_mes: int  # cêntimos
    reservado_em_analise: int
    salario_validado: int
    capacidade_disponivel: int
    disponivel_por_nivel: dict[NivelMercado, int]
    total_contribuido: int
    total_recebido: int
    proximo_debito: Proximo | None
    proximo_recebimento: Proximo | None


def _proximo(p: service.Proximo | None) -> Proximo | None:
    if p is None:
        return None
    return Proximo(
        tipo=p.tipo,
        data=p.data,
        valor=p.valor,
        referencia=p.referencia,
        kixikila_id=p.kixikila_id,
        ciclo=p.ciclo,
        ciclos=p.ciclos,
        posicao=p.posicao,
        condicional=p.condicional,
    )


@router.get("/me/carteira")
async def minha_carteira(user: Participante, session: Sessao) -> Carteira:
    """Ecrãs 11 e 20: o compromisso mensal, a capacidade (regra 6.3), o total contribuído e
    recebido e os próximos débito e recebimento. Caminho novo (não está na secção 11)."""
    c = await service.carteira(session, uuid.UUID(user["sub"]))
    return Carteira(
        comprometido_mes=c.comprometido_mes,
        reservado_em_analise=c.reservado_em_analise,
        salario_validado=c.salario_validado,
        capacidade_disponivel=c.capacidade_disponivel,
        disponivel_por_nivel=c.disponivel_por_nivel,
        total_contribuido=c.total_contribuido,
        total_recebido=c.total_recebido,
        proximo_debito=_proximo(c.proximo_debito),
        proximo_recebimento=_proximo(c.proximo_recebimento),
    )


class Movimento(BaseModel):
    id: str
    tipo: Literal["contribuicao", "recebimento", "taxa"]
    data: date
    valor: int  # cêntimos: negativo sai da conta, positivo entra
    descricao: str
    referencia: str | None
    kixikila_id: UUID | None
    banco: str | None
    ciclo: int | None
    ciclos: int | None
    cabeca: int | None  # recebimento
    comissao: int | None  # recebimento: "comissão 5.000,00 descontada"


class Movimentos(BaseModel):
    itens: list[Movimento]
    proximo_cursor: str | None
    proximos: list[Proximo]  # só na primeira página (sem cursor)


@router.get("/me/movimentos")
async def meus_movimentos(
    user: Participante,
    session: Sessao,
    tipo: service.TipoMovimento = "todos",
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> Movimentos:
    """RF-CAR-02: contribuições creditadas, recebimentos confirmados (com a comissão
    descontada) e taxas anuais pagas; mais recentes primeiro, com cursor."""
    pagina = await service.movimentos(session, uuid.UUID(user["sub"]), tipo, cursor)
    return Movimentos(
        itens=[
            Movimento(
                id=m.id,
                tipo=m.tipo,
                data=m.data,
                valor=m.valor,
                descricao=m.descricao,
                referencia=m.referencia,
                kixikila_id=m.kixikila_id,
                banco=m.banco,
                ciclo=m.ciclo,
                ciclos=m.ciclos,
                cabeca=m.cabeca,
                comissao=m.comissao,
            )
            for m in pagina.itens
        ],
        proximo_cursor=pagina.proximo_cursor,
        proximos=[p for x in pagina.proximos if (p := _proximo(x)) is not None],
    )
