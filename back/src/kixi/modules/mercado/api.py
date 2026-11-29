"""Mercado e kixikilas (RF-MKT-01 a 06)."""

import uuid
from dataclasses import asdict
from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.security import Papel, exige_papel
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.elegibilidade.service import verificar_candidatura
from kixi.modules.liquidacao.service import liquido_do_beneficiario, simular_ciclo
from kixi.modules.mercado import service
from kixi.modules.onboarding.service import nomes_dos_bancos, salario_validado_vigente
from kixi.modules.parametros.service import NivelMercado

router = APIRouter(tags=["mercado"])
Participante = Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))]
OperadorKixi = Annotated[dict[str, Any], Depends(exige_papel(Papel.KIXI_OPERADOR))]
Sessao = Annotated[AsyncSession, Depends(get_session)]


class KixikilaResumo(BaseModel):
    id: UUID
    referencia: str
    banco_criador: str
    nivel: NivelMercado
    contribuicao_mensal: int  # cêntimos
    participantes: int
    vagas: int
    duracao_meses: int
    data_inicio: date
    data_fim: date
    candidaturas_ate: date
    recebes: int  # cabeça − 1% (regra 6.1)
    compativel: bool
    motivo_bloqueio: str | None = None  # RF-MKT-05
    capacidade_disponivel: int  # no nível da kixikila, antes de te candidatares
    minha_candidatura: UUID | None = None
    minha_candidatura_estado: str | None = None


async def _resumos(
    session: AsyncSession, utilizador_id: uuid.UUID, kixikilas: list[service.Kixikila]
) -> list[KixikilaResumo]:
    """Junta as vagas (candidaturas) e a compatibilidade (elegibilidade) a cada kixikila."""
    ids = [k.id for k in kixikilas]
    ocupadas = await candidaturas.ocupacao(session, ids)
    minhas = await candidaturas.participacoes_vivas_de(session, utilizador_id, ids)
    bancos = await nomes_dos_bancos(session, {k.banco_criador_id for k in kixikilas})
    salario = await salario_validado_vigente(session, utilizador_id)
    compromisso = await candidaturas.compromisso_global(session, utilizador_id)
    resumos = []
    for k in kixikilas:
        resultado = verificar_candidatura(
            salario_validado=salario,
            compromisso_atual=compromisso,
            contribuicao=k.contribuicao_mensal,
            nivel=NivelMercado(k.nivel),
        )
        minha = minhas.get(k.id)
        resumos.append(
            KixikilaResumo(
                id=k.id,
                referencia=k.referencia,
                banco_criador=bancos.get(k.banco_criador_id, ""),
                nivel=NivelMercado(k.nivel),
                contribuicao_mensal=k.contribuicao_mensal,
                participantes=k.participantes,
                vagas=max(k.participantes - ocupadas.get(k.id, 0), 0),
                duracao_meses=k.participantes,
                data_inicio=k.data_inicio,
                data_fim=service.data_fim(k),
                candidaturas_ate=k.candidaturas_ate,
                recebes=liquido_do_beneficiario(k.contribuicao_mensal, k.participantes),
                compativel=resultado.elegivel,
                motivo_bloqueio=resultado.motivo.value if resultado.motivo else None,
                capacidade_disponivel=resultado.capacidade_disponivel,
                minha_candidatura=minha.id if minha else None,
                minha_candidatura_estado=minha.estado if minha else None,
            )
        )
    return resumos


@router.get("/kixikilas")
async def listar(
    user: Participante,
    session: Sessao,
    nivel: NivelMercado | None = None,
    banco: UUID | None = None,
    compativeis: bool = Query(False),
) -> list[KixikilaResumo]:
    """RF-MKT-03/04/05 (ecrãs 07 e 19): publicadas com vagas, com o motivo quando não é
    compatível. Sem validação, tudo aparece bloqueado (`sem_salario_validado`, a confirmar)."""
    kixikilas = await service.listar_no_mercado(session, nivel, banco)
    resumos = await _resumos(session, uuid.UUID(user["sub"]), kixikilas)
    return [
        r
        for r in resumos
        if (r.vagas > 0 or r.minha_candidatura) and (r.compativel or not compativeis)
    ]


@router.get("/kixikilas/{kixikila_id}")
async def detalhe(kixikila_id: UUID, user: Participante, session: Sessao) -> KixikilaResumo:
    """Ecrã 08. Só kixikilas visíveis no mercado (as outras dão 404)."""
    kixikila = await service.obter(session, kixikila_id)
    if kixikila.estado != "publicada":
        raise service.ErroNegocio("nao_encontrado", "Kixikila não encontrada.", status=404)
    [resumo] = await _resumos(session, uuid.UUID(user["sub"]), [kixikila])
    return resumo


# --- Backoffice (O02, O03) --------------------------------------------------------------------


class NovaKixikila(BaseModel):
    banco_criador_id: UUID
    nivel: NivelMercado
    contribuicao_mensal: int = Field(gt=0, le=10**12)  # cêntimos
    participantes: int = Field(ge=2, le=12)  # o limite real vem dos parâmetros
    data_inicio: date
    candidaturas_ate: date
    dia_liquidacao: int = Field(ge=1, le=28)


class KixikilaAdmin(BaseModel):
    id: UUID
    referencia: str
    banco_criador_id: UUID
    banco_criador: str
    nivel: NivelMercado
    contribuicao_mensal: int
    participantes: int
    candidaturas: int  # vivas
    data_inicio: date
    candidaturas_ate: date
    dia_liquidacao: int
    estado: str
    criada_por: UUID
    publicada_por: UUID | None
    criado_em: datetime
    motivo_cancelamento: str | None


async def _admin(session: AsyncSession, kixikilas: list[service.Kixikila]) -> list[KixikilaAdmin]:
    ocupadas = await candidaturas.ocupacao(session, [k.id for k in kixikilas])
    bancos = await nomes_dos_bancos(session, {k.banco_criador_id for k in kixikilas})
    return [
        KixikilaAdmin(
            id=k.id,
            referencia=k.referencia,
            banco_criador_id=k.banco_criador_id,
            banco_criador=bancos.get(k.banco_criador_id, ""),
            nivel=NivelMercado(k.nivel),
            contribuicao_mensal=k.contribuicao_mensal,
            participantes=k.participantes,
            candidaturas=ocupadas.get(k.id, 0),
            data_inicio=k.data_inicio,
            candidaturas_ate=k.candidaturas_ate,
            dia_liquidacao=k.dia_liquidacao,
            estado=k.estado,
            criada_por=k.criada_por,
            publicada_por=k.publicada_por,
            criado_em=k.criado_em,
            motivo_cancelamento=k.motivo_cancelamento,
        )
        for k in kixikilas
    ]


@router.get("/admin/kixikilas")
async def listar_admin(
    user: OperadorKixi, session: Sessao, estado: str | None = None
) -> list[KixikilaAdmin]:
    """O02 · Kixikilas. Caminho novo (não está na secção 11)."""
    return await _admin(session, await service.listar_admin(session, estado))


class Simulacao(BaseModel):
    cabeca: int
    comissao: int
    parte_kixi: int
    parte_bancos: int
    liquido_beneficiario: int


@router.get("/admin/kixikilas/simulacao")
async def simular(
    user: OperadorKixi,
    contribuicao_mensal: Annotated[int, Query(gt=0, le=10**12)],
    participantes: Annotated[int, Query(ge=2, le=12)],
) -> Simulacao:
    """O03 · pré-visualização do ciclo (regra 6.1), com as percentagens dos parâmetros
    (regra 8: não ficam escritas na app). Caminho novo."""
    return Simulacao(**asdict(simular_ciclo(contribuicao_mensal, participantes)))


@router.post("/admin/kixikilas", status_code=status.HTTP_201_CREATED)
async def criar(nova: NovaKixikila, user: OperadorKixi, session: Sessao) -> KixikilaAdmin:
    """RF-MKT-01, O03: cria em rascunho. Sem dinheiro envolvido: sem Idempotency-Key."""
    kixikila = await service.criar(
        session,
        uuid.UUID(user["sub"]),
        service.DadosKixikila(
            banco_criador_id=nova.banco_criador_id,
            nivel=nova.nivel,
            contribuicao_mensal=nova.contribuicao_mensal,
            participantes=nova.participantes,
            data_inicio=nova.data_inicio,
            candidaturas_ate=nova.candidaturas_ate,
            dia_liquidacao=nova.dia_liquidacao,
        ),
    )
    [admin] = await _admin(session, [kixikila])
    return admin


@router.post("/admin/kixikilas/{kixikila_id}/publicar")
async def publicar(kixikila_id: UUID, user: OperadorKixi, session: Sessao) -> KixikilaAdmin:
    """RF-MKT-02: quem cria não pode publicar (quatro olhos)."""
    kixikila = await service.publicar(session, kixikila_id, uuid.UUID(user["sub"]))
    [admin] = await _admin(session, [kixikila])
    return admin


class Cancelamento(BaseModel):
    motivo: str = Field(min_length=3, max_length=500)


@router.post("/admin/kixikilas/{kixikila_id}/cancelar")
async def cancelar(
    kixikila_id: UUID, pedido: Cancelamento, user: OperadorKixi, session: Sessao
) -> KixikilaAdmin:
    """RF-MKT-06: liberta as candidaturas e as reservas na mesma transação. O aviso aos
    candidatos é do RF-NOT (S5)."""
    kixikila = await candidaturas.cancelar_kixikila(
        session, kixikila_id, uuid.UUID(user["sub"]), pedido.motivo
    )
    [admin] = await _admin(session, [kixikila])
    return admin
