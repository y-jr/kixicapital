"""Interface pública do módulo mercado.

Kixikilas: criação, publicação, mercado e cancelamento (RF-MKT-01 a 06).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

Este módulo não conhece as candidaturas (é o módulo candidaturas que depende dele): as vagas
e a compatibilidade são juntadas na API.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.excecoes import ErroNegocio
from kixi.modules.auditoria.service import com_acao
from kixi.modules.mercado.models import Kixikila
from kixi.modules.onboarding.service import banco_ativo
from kixi.modules.parametros.service import NivelMercado, parametros_financeiros

__all__ = [
    "DadosKixikila",
    "ErroNegocio",
    "Kixikila",
    "bloquear",
    "cancelar",
    "criar",
    "data_fim",
    "listar_admin",
    "listar_no_mercado",
    "obter",
    "obter_para_candidatura",
    "publicar",
]

# Antes da ordem de recebimento, a kixikila ainda pode ser cancelada (RF-MKT-06, secção 4).
ESTADOS_CANCELAVEIS = ("rascunho", "publicada", "completa")


def _hoje() -> date:
    return datetime.now(ZoneInfo(get_settings().fuso_horario)).date()


def _nao_encontrada() -> ErroNegocio:
    return ErroNegocio("nao_encontrado", "Kixikila não encontrada.", status=404)


def data_fim(kixikila: Kixikila) -> date:
    """Último mês de recebimento: n contribuições mensais desde o início (regra 6.2)."""
    mes = kixikila.data_inicio.month - 1 + kixikila.participantes - 1
    return kixikila.data_inicio.replace(
        year=kixikila.data_inicio.year + mes // 12, month=mes % 12 + 1, day=1
    )


@dataclass(frozen=True, slots=True)
class DadosKixikila:
    banco_criador_id: uuid.UUID
    nivel: NivelMercado
    contribuicao_mensal: int  # cêntimos
    participantes: int
    data_inicio: date
    candidaturas_ate: date
    dia_liquidacao: int


# --- RF-MKT-01, 02, 06: backoffice ----------------------------------------------------------


async def criar(session: AsyncSession, operador_id: uuid.UUID, dados: DadosKixikila) -> Kixikila:
    """Rascunho. A versão dos parâmetros fica gravada (secção 6; a confirmar se deve ser a
    da ativação). Faixas de contribuição por nível: a confirmar com a equipa Kixi (não há
    valores nos requisitos), por isso só se exige contribuição > 0."""
    p = parametros_financeiros()
    if not p.min_participantes <= dados.participantes <= p.max_participantes:
        raise ErroNegocio(
            "participantes_invalidos",
            f"Uma kixikila tem de {p.min_participantes} a {p.max_participantes} participantes.",
        )
    if dados.contribuicao_mensal <= 0:
        raise ErroNegocio("contribuicao_invalida", "A contribuição tem de ser positiva.")
    if not 1 <= dados.dia_liquidacao <= 28:
        raise ErroNegocio("dia_invalido", "O dia de liquidação tem de ser de 1 a 28.")
    if not _hoje() <= dados.candidaturas_ate < dados.data_inicio:
        raise ErroNegocio(
            "datas_invalidas",
            "O prazo das candidaturas tem de ser a partir de hoje e antes do início.",
        )
    if not await banco_ativo(session, dados.banco_criador_id):
        raise ErroNegocio("banco_invalido", "Escolha um banco ativo.")

    kixikila = Kixikila(
        banco_criador_id=dados.banco_criador_id,
        nivel=dados.nivel.value,
        contribuicao_mensal=dados.contribuicao_mensal,
        participantes=dados.participantes,
        data_inicio=dados.data_inicio,
        candidaturas_ate=dados.candidaturas_ate,
        dia_liquidacao=dados.dia_liquidacao,
        estado="rascunho",
        parametros_versao=p.versao,
        criada_por=operador_id,
    )
    async with com_acao(session, "criar_kixikila"):
        session.add(kixikila)
    await session.commit()
    await session.refresh(kixikila)  # a referência vem da BD
    return kixikila


async def obter(session: AsyncSession, kixikila_id: uuid.UUID) -> Kixikila:
    kixikila = await session.get(Kixikila, kixikila_id)
    if kixikila is None:
        raise _nao_encontrada()
    return kixikila


async def publicar(
    session: AsyncSession, kixikila_id: uuid.UUID, operador_id: uuid.UUID
) -> Kixikila:
    """RF-MKT-02: quem cria não publica (quatro olhos; também garantido por CHECK)."""
    kixikila = await session.scalar(
        select(Kixikila).where(Kixikila.id == kixikila_id).with_for_update()
    )
    if kixikila is None:
        raise _nao_encontrada()
    if kixikila.estado != "rascunho":
        raise ErroNegocio("estado_invalido", "Só um rascunho pode ser publicado.", status=409)
    if kixikila.criada_por == operador_id:
        raise ErroNegocio(
            "quatro_olhos",
            "A publicação tem de ser feita por outro operador (quatro olhos).",
            status=403,
        )
    if kixikila.candidaturas_ate < _hoje():
        raise ErroNegocio("prazo_passado", "O prazo das candidaturas já passou.", status=409)
    async with com_acao(session, "publicar_kixikila"):
        kixikila.estado = "publicada"
        kixikila.publicada_por = operador_id
    await session.commit()
    return kixikila


async def cancelar(
    session: AsyncSession, kixikila_id: uuid.UUID, operador_id: uuid.UUID, motivo: str
) -> Kixikila:
    """RF-MKT-06: antes de a ordem estar definida. **Não faz commit**: quem chama liberta as
    candidaturas na mesma transação (candidaturas.service) e só depois confirma."""
    motivo = motivo.strip()
    if not motivo:
        raise ErroNegocio("motivo_obrigatorio", "Indique o motivo do cancelamento.")
    kixikila = await session.scalar(
        select(Kixikila).where(Kixikila.id == kixikila_id).with_for_update()
    )
    if kixikila is None:
        raise _nao_encontrada()
    if kixikila.estado not in ESTADOS_CANCELAVEIS:
        raise ErroNegocio(
            "estado_invalido",
            "Depois de definida a ordem, a kixikila já não se cancela.",
            status=409,
        )
    async with com_acao(session, "cancelar_kixikila"):
        kixikila.estado = "cancelada"
        kixikila.cancelada_por = operador_id
        kixikila.motivo_cancelamento = motivo[:500]
    return kixikila


async def listar_admin(session: AsyncSession, estado: str | None = None) -> list[Kixikila]:
    """O02: todas as kixikilas, mais recentes primeiro."""
    consulta = select(Kixikila).order_by(Kixikila.criado_em.desc()).limit(500)
    if estado:
        consulta = consulta.where(Kixikila.estado == estado)
    return list((await session.scalars(consulta)).all())


# --- RF-MKT-03 a 05: mercado do participante ------------------------------------------------


async def listar_no_mercado(
    session: AsyncSession,
    nivel: NivelMercado | None = None,
    banco_id: uuid.UUID | None = None,
) -> list[Kixikila]:
    """Publicadas e ainda dentro do prazo das candidaturas, pela data de início."""
    consulta = select(Kixikila).where(
        Kixikila.estado == "publicada", Kixikila.candidaturas_ate >= _hoje()
    )
    if nivel is not None:
        consulta = consulta.where(Kixikila.nivel == nivel.value)
    if banco_id is not None:
        consulta = consulta.where(Kixikila.banco_criador_id == banco_id)
    consulta = consulta.order_by(Kixikila.data_inicio, Kixikila.referencia).limit(200)
    return list((await session.scalars(consulta)).all())


async def bloquear(session: AsyncSession, kixikila_id: uuid.UUID) -> Kixikila:
    """SELECT ... FOR UPDATE da kixikila: o primeiro bloqueio de qualquer escrita sobre as
    suas candidaturas (ordem fixa: kixikila, depois participante ou participação)."""
    kixikila = await session.scalar(
        select(Kixikila).where(Kixikila.id == kixikila_id).with_for_update()
    )
    if kixikila is None:
        raise _nao_encontrada()
    return kixikila


async def obter_para_candidatura(session: AsyncSession, kixikila_id: uuid.UUID) -> Kixikila:
    """Bloqueia a kixikila (FOR UPDATE) para contar as vagas sem corridas (TC-06). Recusa se
    já não aceitar candidaturas."""
    kixikila = await session.scalar(
        select(Kixikila).where(Kixikila.id == kixikila_id).with_for_update()
    )
    if kixikila is None:
        raise _nao_encontrada()
    if kixikila.estado != "publicada" or kixikila.candidaturas_ate < _hoje():
        raise ErroNegocio(
            "candidaturas_fechadas", "Esta kixikila já não aceita candidaturas.", status=409
        )
    return kixikila
