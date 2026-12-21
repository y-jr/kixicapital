"""Operadores, bancos e propostas com quatro olhos no backoffice (RF-BKO-03, RF-BKO-07).

Propor: só o Operador da Kixi. Aprovar (com um código TOTP novo): outro Operador Kixi, ou o
Compliance se a proposta criar, promover ou reativar uma conta da Kixi (revisão A2); o
serviço decide qual. Consultar: Operador e Compliance.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.excecoes import ErroNegocio
from kixi.core.redis_cliente import get_redis
from kixi.core.security import Papel, exige_papel
from kixi.modules.administracao import service
from kixi.modules.administracao.service import TipoProposta
from kixi.modules.auditoria.service import registar_evento
from kixi.modules.identidade import service as identidade
from kixi.modules.notificacoes.service import Mensageiro, get_mensageiro
from kixi.modules.onboarding import service as onboarding

router = APIRouter(tags=["administracao"])

OperadorKixi = Annotated[dict[str, Any], Depends(exige_papel(Papel.KIXI_OPERADOR))]
Consulta = Annotated[
    dict[str, Any], Depends(exige_papel(Papel.KIXI_OPERADOR, Papel.KIXI_COMPLIANCE))
]
# Aprovar e rejeitar: o serviço vê, proposta a proposta, se cabe ao Operador ou ao Compliance.
Decisor = Consulta
Sessao = Annotated[AsyncSession, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]

EstadoOperador = Literal["ativo", "convidado", "inativo"]


class OperadorResumo(BaseModel):
    id: uuid.UUID
    nome: str
    email: str
    papel: str
    banco_id: uuid.UUID | None
    banco: str | None  # código
    estado: EstadoOperador
    bloqueado_ate: datetime | None
    convite_expira_em: datetime | None


def _estado(o: identidade.ResumoOperador) -> EstadoOperador:
    if not o.ativo:
        return "inativo"
    return "convidado" if o.ativado_em is None else "ativo"


@router.get("/admin/operadores")
async def listar_operadores(user: Consulta, session: Sessao) -> list[OperadorResumo]:
    """Os operadores da Kixi e dos bancos (sem mockup; segue o O10). Um convidado ainda não
    definiu a palavra-passe e não consegue entrar."""
    operadores = await identidade.listar_operadores(session)
    bancos = await onboarding.bancos_por_ids(
        session, {o.banco_id for o in operadores if o.banco_id is not None}
    )
    # A lista tem os e-mails de todos os operadores: quem a vê fica registado (revisão B8).
    await registar_evento(session, "consultar_operadores", "operador", "lista")
    await session.commit()
    return [
        OperadorResumo(
            id=o.id,
            nome=o.nome,
            email=o.email,
            papel=o.papel,
            banco_id=o.banco_id,
            banco=bancos[o.banco_id].codigo if o.banco_id in bancos else None,
            estado=_estado(o),
            bloqueado_ate=o.bloqueado_ate,
            convite_expira_em=o.convite_expira_em,
        )
        for o in operadores
    ]


class BancoResumo(BaseModel):
    id: uuid.UUID
    codigo: str
    nome: str
    dia_processamento_salarios: int
    custodia_flg: bool
    ativo: bool


@router.get("/admin/bancos")
async def listar_bancos(user: Consulta, session: Sessao) -> list[BancoResumo]:
    """Todos os bancos, ativos ou não."""
    return [
        BancoResumo(
            id=b.id,
            codigo=b.codigo,
            nome=b.nome,
            dia_processamento_salarios=b.dia_processamento_salarios,
            custodia_flg=b.custodia_flg,
            ativo=b.ativo,
        )
        for b in await onboarding.listar_bancos(session)
    ]


class Pessoa(BaseModel):
    id: uuid.UUID
    nome: str | None


class PropostaResumo(BaseModel):
    id: uuid.UUID
    tipo: TipoProposta
    alvo_id: uuid.UUID | None
    alvo: str | None  # nome do operador ou código do banco
    dados: dict[str, Any]
    motivo: str
    estado: str
    proposto_por: Pessoa
    decidido_por: Pessoa | None
    decidido_em: datetime | None
    nota_decisao: str | None
    criado_em: datetime
    exige_compliance: bool  # aprova-a o Compliance (criar, promover ou reativar conta Kixi)


@router.get("/admin/propostas")
async def listar_propostas(
    user: Consulta,
    session: Sessao,
    estado: Annotated[
        Literal["pendente", "aprovada", "rejeitada", "cancelada"] | None, Query()
    ] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[PropostaResumo]:
    """As propostas de operadores e bancos, mais recentes primeiro."""
    propostas = await service.listar(session, estado=estado, limite=limite)
    await registar_evento(
        session, "consultar_propostas", "proposta_admin", "lista", {"estado": estado}
    )
    await session.commit()
    pessoas = {
        i for p in propostas for i in (p.proposto_por, p.decidido_por, p.alvo_id) if i is not None
    }
    operadores = await identidade.operadores_por_ids(session, pessoas)
    bancos = await onboarding.bancos_por_ids(
        session, {p.alvo_id for p in propostas if p.alvo_id and p.tipo.endswith("_banco")}
    )

    def pessoa(ident: uuid.UUID | None) -> Pessoa | None:
        if ident is None:
            return None
        o = operadores.get(ident)
        return Pessoa(id=ident, nome=o.nome if o else None)

    def alvo(p: service.ResumoProposta) -> str | None:
        if p.alvo_id is None:
            return p.dados.get("nome_operador") or p.dados.get("codigo")
        if p.tipo.endswith("_banco"):
            b = bancos.get(p.alvo_id)
            return b.codigo if b else None
        o = operadores.get(p.alvo_id)
        return o.nome if o else None

    return [
        PropostaResumo(
            id=p.id,
            tipo=TipoProposta(p.tipo),
            alvo_id=p.alvo_id,
            alvo=alvo(p),
            dados=p.dados,
            motivo=p.motivo,
            estado=p.estado,
            proposto_por=pessoa(p.proposto_por),  # type: ignore[arg-type]
            decidido_por=pessoa(p.decidido_por),
            decidido_em=p.decidido_em,
            nota_decisao=p.nota_decisao,
            criado_em=p.criado_em,
            exige_compliance=p.exige_compliance,
        )
        for p in propostas
    ]


class NovaProposta(BaseModel):
    tipo: TipoProposta
    alvo_id: uuid.UUID | None = None
    # Por tipo: criar_operador {nome_operador, email, papel, banco_id}; mudar_papel_operador
    # {papel}; criar_banco e alterar_banco {codigo, nome, dia_processamento_salarios,
    # custodia_flg, ativo}; os outros {}.
    dados: dict[str, Any] = Field(default_factory=dict, max_length=10)
    motivo: str = Field(min_length=3, max_length=500)


class PropostaCriada(BaseModel):
    id: uuid.UUID


@router.post("/admin/propostas", status_code=status.HTTP_201_CREATED)
async def propor(pedido: NovaProposta, user: OperadorKixi, session: Sessao) -> PropostaCriada:
    """Propõe uma alteração; outro operador Kixi tem de a aprovar. Ninguém propõe alterações
    à própria conta."""
    proposta_id = await service.propor(
        session,
        uuid.UUID(user["sub"]),
        tipo=pedido.tipo,
        alvo_id=pedido.alvo_id,
        dados=pedido.dados,
        motivo=pedido.motivo,
    )
    return PropostaCriada(id=proposta_id)


def _sqlstate(erro: DBAPIError) -> str | None:
    original = erro.orig
    return getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)


class Aprovacao(BaseModel):
    # Step-up (ASVS V4.3): um código TOTP novo, que não pode ser o do login.
    codigo_totp: str = Field(min_length=6, max_length=8, pattern=r"^\d+$")


@router.post("/admin/propostas/{proposta_id}/aprovar", status_code=status.HTTP_204_NO_CONTENT)
async def aprovar(
    proposta_id: uuid.UUID,
    pedido: Aprovacao,
    user: Decisor,
    session: Sessao,
    redis: RedisDep,
    mensageiro: Annotated[Mensageiro, Depends(get_mensageiro)],
) -> None:
    """Executa a proposta. Um operador novo (ou com o acesso reposto) recebe por e-mail a
    ligação do convite, depois do commit."""
    operador = uuid.UUID(user["sub"])
    try:
        await identidade.confirmar_totp_operador(session, redis, operador, pedido.codigo_totp)
        convite = await service.aprovar(session, redis, operador, proposta_id)
    except DBAPIError as erro:
        # Aprovações cruzadas (A sobre B e B sobre A ao mesmo tempo) podem dar um deadlock;
        # o PostgreSQL desfaz uma: 409 para tentar de novo, não 500 (revisão B6).
        if _sqlstate(erro) != "40P01":
            raise
        await session.rollback()
        raise ErroNegocio(
            "conflito", "Outra aprovação decorria ao mesmo tempo. Tente de novo.", status=409
        ) from None
    if convite is not None:
        await identidade.enviar_convite(mensageiro, convite)


class Rejeicao(BaseModel):
    nota: str = Field(min_length=3, max_length=500)


@router.post("/admin/propostas/{proposta_id}/rejeitar", status_code=status.HTTP_204_NO_CONTENT)
async def rejeitar(
    proposta_id: uuid.UUID, pedido: Rejeicao, user: Decisor, session: Sessao
) -> None:
    """Outro operador rejeita; quem propôs cancela a sua. O Compliance rejeita as que lhe
    cabe aprovar."""
    await service.rejeitar(session, uuid.UUID(user["sub"]), proposta_id, pedido.nota)
