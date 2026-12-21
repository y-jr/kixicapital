"""Parâmetros versionados no backoffice (O10, RF-BKO-03). Só o Operador da Kixi.

Uma versão nova é proposta por um operador e aprovada por outro (quatro olhos, com um código
TOTP novo); entra em vigor numa data futura. As kixikilas guardam a versão com que foram
criadas.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.excecoes import ErroNegocio
from kixi.core.redis_cliente import get_redis
from kixi.core.security import Papel, exige_papel
from kixi.modules.identidade import service as identidade
from kixi.modules.parametros import service
from kixi.modules.parametros.domain import valores_editaveis

router = APIRouter(tags=["parametros"])
OperadorKixi = Annotated[dict[str, Any], Depends(exige_papel(Papel.KIXI_OPERADOR))]
Sessao = Annotated[AsyncSession, Depends(get_session)]


class Operador(BaseModel):
    id: uuid.UUID
    nome: str | None


class Versao(BaseModel):
    id: uuid.UUID | None  # None: a versão 1 (valor por omissão do código)
    chave: str
    versao: int
    vigente_desde: date | None
    valores: dict[str, Any]  # decimais em texto, cêntimos inteiros
    justificacao: str
    proposto_por: Operador | None
    aprovado_por: Operador | None


class Alteracao(BaseModel):
    campo: str
    atual: Any
    proposto: Any


class Proposta(BaseModel):
    versao: Versao
    criado_em: datetime
    alteracoes: list[Alteracao]


class EstadoParametros(BaseModel):
    campos: dict[str, list[str]]  # por grupo, os campos editáveis
    em_vigor: dict[str, Versao]
    agendadas: list[Versao]
    propostas: list[Proposta]


async def _nomes(
    session: AsyncSession, versoes: list[service.VersaoParametros]
) -> dict[uuid.UUID, str]:
    ids = {i for v in versoes for i in (v.proposto_por, v.aprovado_por) if i is not None}
    return {i: o.nome for i, o in (await identidade.operadores_por_ids(session, ids)).items()}


def _operador(ident: uuid.UUID | None, nomes: dict[uuid.UUID, str]) -> Operador | None:
    return None if ident is None else Operador(id=ident, nome=nomes.get(ident))


def _versao(v: service.VersaoParametros, nomes: dict[uuid.UUID, str]) -> Versao:
    return Versao(
        id=v.id,
        chave=v.chave,
        versao=v.versao,
        vigente_desde=v.vigente_desde,
        valores=valores_editaveis(v.chave, v.parametros),
        justificacao=v.justificacao,
        proposto_por=_operador(v.proposto_por, nomes),
        aprovado_por=_operador(v.aprovado_por, nomes),
    )


@router.get("/admin/parametros")
async def consultar(user: OperadorKixi, session: Sessao) -> EstadoParametros:
    """Mockup O10: a versão em vigor de cada grupo editável (financeiros e limites de
    cobrança), as aprovadas que entram em vigor mais tarde e as propostas por aprovar, com o
    que cada uma muda."""
    e = await service.estado(session)
    todas = [*e.em_vigor.values(), *e.agendadas, *(p.versao for p in e.propostas)]
    nomes = await _nomes(session, todas)
    return EstadoParametros(
        campos={g: list(c) for g, c in service.CAMPOS_EDITAVEIS.items()},
        em_vigor={c: _versao(v, nomes) for c, v in e.em_vigor.items()},
        agendadas=[_versao(v, nomes) for v in e.agendadas],
        propostas=[
            Proposta(
                versao=_versao(p.versao, nomes),
                criado_em=p.criado_em,
                alteracoes=[Alteracao(campo=c, atual=a, proposto=n) for c, a, n in p.alteracoes],
            )
            for p in e.propostas
        ],
    )


class NovaVersao(BaseModel):
    chave: str = Field(max_length=40)
    # Só os campos que mudam (decimais em texto, cêntimos inteiros).
    valores: dict[str, Any] = Field(max_length=40)
    vigente_desde: date
    justificacao: str = Field(min_length=3, max_length=500)


class PropostaCriada(BaseModel):
    id: uuid.UUID


@router.put("/admin/parametros", status_code=status.HTTP_201_CREATED)
async def propor_versao(novos: NovaVersao, user: OperadorKixi, session: Sessao) -> PropostaCriada:
    """Cria uma versão nova por aprovar. Entra em vigor só depois de aprovada por outro
    operador, na data indicada (a partir de amanhã)."""
    proposta_id = await service.propor(
        session,
        uuid.UUID(user["sub"]),
        chave=novos.chave,
        valores=novos.valores,
        vigente_desde=novos.vigente_desde,
        justificacao=novos.justificacao,
    )
    return PropostaCriada(id=proposta_id)


class Aprovacao(BaseModel):
    # Step-up (ASVS V4.3): um código TOTP novo, que não pode ser o do login.
    codigo_totp: str = Field(min_length=6, max_length=8, pattern=r"^\d+$")


@router.post("/admin/parametros/{proposta_id}/aprovar", status_code=status.HTTP_204_NO_CONTENT)
async def aprovar(
    proposta_id: uuid.UUID,
    pedido: Aprovacao,
    user: OperadorKixi,
    session: Sessao,
    redis: Annotated[Redis, Depends(get_redis)],
) -> None:
    operador = uuid.UUID(user["sub"])
    await identidade.confirmar_totp_operador(session, redis, operador, pedido.codigo_totp)
    # Quem propôs tem de continuar Operador Kixi ativo (revisão B2).
    if autor := await service.autor_da_proposta(session, proposta_id):
        proponente = (await identidade.operadores_por_ids(session, {autor})).get(autor)
        if proponente is None or not proponente.ativo or proponente.papel != Papel.KIXI_OPERADOR:
            raise ErroNegocio(
                "proponente_inativo",
                "Quem propôs já não é Operador Kixi ativo. Rejeite a proposta.",
                status=409,
            )
    await service.aprovar(session, operador, proposta_id)


class Rejeicao(BaseModel):
    nota: str = Field(min_length=3, max_length=500)


@router.post("/admin/parametros/{proposta_id}/rejeitar", status_code=status.HTTP_204_NO_CONTENT)
async def rejeitar(
    proposta_id: uuid.UUID, pedido: Rejeicao, user: OperadorKixi, session: Sessao
) -> None:
    """Outro operador rejeita; quem propôs pode retirar a sua proposta."""
    await service.rejeitar(session, uuid.UUID(user["sub"]), proposta_id, pedido.nota)
