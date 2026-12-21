"""Interface pública do módulo administracao.

Propostas com quatro olhos para operadores (RF-BKO-07) e bancos (RF-BKO-03): um operador
Kixi propõe, outro aprova (com um código TOTP novo, na API). A alteração executa-se pelos
serviços dos módulos donos (identidade, onboarding), na mesma transação da decisão.

Regras além do CHECK da BD:
- ninguém propõe nem aprova uma alteração sobre a própria conta;
- os dados validam-se ao propor (falha cedo) e outra vez ao aprovar (o mundo pode ter
  mudado entretanto);
- uma proposta pendente por operador ou banco (índices únicos da 0016).

Outros módulos importam apenas este ficheiro.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.excecoes import ErroNegocio
from kixi.core.security import Papel
from kixi.modules.administracao.domain import (
    TIPOS_BANCO,
    TIPOS_CRIAR,
    TIPOS_OPERADOR,
    DadosInvalidos,
    TipoProposta,
    verificar_campos,
)
from kixi.modules.administracao.models import PropostaAdmin
from kixi.modules.auditoria.service import com_acao
from kixi.modules.identidade import service as identidade
from kixi.modules.onboarding import service as onboarding

__all__ = [
    "ResumoProposta",
    "TipoProposta",
    "aprovar",
    "listar",
    "propor",
    "rejeitar",
]


@dataclass(frozen=True, slots=True)
class ResumoProposta:
    id: uuid.UUID
    tipo: str
    alvo_id: uuid.UUID | None
    dados: dict[str, Any]
    motivo: str
    estado: str
    proposto_por: uuid.UUID
    decidido_por: uuid.UUID | None
    decidido_em: datetime | None
    nota_decisao: str | None
    criado_em: datetime


def _resumo(p: PropostaAdmin) -> ResumoProposta:
    return ResumoProposta(
        p.id,
        p.tipo,
        p.alvo_id,
        dict(p.dados),
        p.motivo,
        p.estado,
        p.proposto_por,
        p.decidido_por,
        p.decidido_em,
        p.nota_decisao,
        p.criado_em,
    )


def _papel(valor: object) -> Papel:
    try:
        return Papel(str(valor))
    except ValueError:
        raise ErroNegocio("papel_invalido", "Papel de operador inválido.") from None


def _uuid_ou_nada(valor: object) -> uuid.UUID | None:
    if valor is None:
        return None
    try:
        return uuid.UUID(str(valor))
    except ValueError:
        raise ErroNegocio("dados_invalidos", "Identificador inválido.") from None


def _dados_banco(dados: dict[str, Any]) -> onboarding.DadosBanco:
    dia, custodia, ativo = (
        dados["dia_processamento_salarios"],
        dados["custodia_flg"],
        dados["ativo"],
    )
    if (
        not isinstance(dados["codigo"], str)
        or not isinstance(dados["nome"], str)
        or isinstance(dia, bool)
        or not isinstance(dia, int)
        or not isinstance(custodia, bool)
        or not isinstance(ativo, bool)
    ):
        raise ErroNegocio("dados_invalidos", "Dados do banco inválidos.")
    return onboarding.DadosBanco(dados["codigo"], dados["nome"], dia, custodia, ativo)


def _exigir_alvo(alvo_id: uuid.UUID | None) -> uuid.UUID:
    """O alvo de uma proposta que não cria nada (a BD já o garante: CHECK alvo_coerente)."""
    if alvo_id is None:
        raise ErroNegocio("alvo_invalido", "Esta proposta precisa de um alvo.")
    return alvo_id


async def _validar(
    session: AsyncSession,
    operador_id: uuid.UUID,
    tipo: TipoProposta,
    alvo_id: uuid.UUID | None,
    dados: dict[str, Any],
) -> dict[str, Any]:
    """Os dados normalizados, se a alteração se puder fazer agora; senão, ErroNegocio."""
    try:
        verificar_campos(tipo, dados)
    except DadosInvalidos as erro:
        raise ErroNegocio("dados_invalidos", f"Dados da proposta: {erro}.") from None
    if (tipo in TIPOS_CRIAR) != (alvo_id is None):
        raise ErroNegocio("alvo_invalido", "Indique o operador ou banco (exceto ao criar).")
    if tipo == TipoProposta.CRIAR_OPERADOR:
        if not isinstance(dados["nome_operador"], str) or not isinstance(dados["email"], str):
            raise ErroNegocio("dados_invalidos", "Nome e e-mail são texto.")
        banco_id = _uuid_ou_nada(dados["banco_id"])
        papel = _papel(dados["papel"])
        nome, email = await identidade.validar_operador_novo(
            session,
            nome=dados["nome_operador"],
            email=dados["email"],
            papel=papel,
            banco_id=banco_id,
        )
        return {
            "nome_operador": nome,
            "email": email,
            "papel": papel.value,
            "banco_id": str(banco_id) if banco_id else None,
        }
    if tipo in TIPOS_OPERADOR:
        alvo_id = _exigir_alvo(alvo_id)
        if alvo_id == operador_id:
            raise ErroNegocio(
                "propria_conta",
                "Uma alteração à sua conta tem de ser feita por outros.",
                status=403,
            )
        alvo = await identidade.resumo_operador(session, alvo_id)
        if alvo is None:
            raise ErroNegocio("nao_encontrado", "Operador não encontrado.", status=404)
        if tipo == TipoProposta.DESATIVAR_OPERADOR and not alvo.ativo:
            raise ErroNegocio("ja_inativo", "O operador já está inativo.", status=409)
        if tipo == TipoProposta.REATIVAR_OPERADOR and alvo.ativo:
            raise ErroNegocio("ja_ativo", "O operador já está ativo.", status=409)
        if tipo == TipoProposta.REPOR_ACESSO_OPERADOR and not alvo.ativo:
            raise ErroNegocio("operador_inativo", "Reative o operador primeiro.", status=409)
        if tipo == TipoProposta.MUDAR_PAPEL_OPERADOR:
            papel = _papel(dados["papel"])
            identidade.validar_papel_do_operador(papel, alvo.banco_id)
            if papel.value == alvo.papel:
                raise ErroNegocio("sem_alteracoes", "O operador já tem este papel.", status=409)
            return {"papel": papel.value}
        return {}
    if tipo not in TIPOS_BANCO:
        raise ErroNegocio("dados_invalidos", "Tipo de proposta desconhecido.")
    normalizados = await onboarding.validar_banco(session, _dados_banco(dados), alvo_id)
    if tipo == TipoProposta.ALTERAR_BANCO:
        alvo_id = _exigir_alvo(alvo_id)
        atual = (await onboarding.bancos_por_ids(session, {alvo_id})).get(alvo_id)
        if atual is None:
            raise ErroNegocio("nao_encontrado", "Banco não encontrado.", status=404)
        if normalizados.codigo != atual.codigo:
            raise ErroNegocio("codigo_imutavel", "O código de um banco não muda.")
    return {
        "codigo": normalizados.codigo,
        "nome": normalizados.nome,
        "dia_processamento_salarios": normalizados.dia_processamento_salarios,
        "custodia_flg": normalizados.custodia_flg,
        "ativo": normalizados.ativo,
    }


async def propor(
    session: AsyncSession,
    operador_id: uuid.UUID,
    *,
    tipo: TipoProposta,
    alvo_id: uuid.UUID | None,
    dados: dict[str, Any],
    motivo: str,
) -> uuid.UUID:
    motivo = motivo.strip()
    if not motivo:
        raise ErroNegocio("motivo_obrigatorio", "Indique o motivo.")
    normalizados = await _validar(session, operador_id, tipo, alvo_id, dados)
    proposta = PropostaAdmin(
        tipo=tipo.value,
        alvo_id=alvo_id,
        dados=normalizados,
        motivo=motivo,
        estado="pendente",
        proposto_por=operador_id,
    )
    try:
        async with com_acao(session, f"propor_{tipo.value}"):
            session.add(proposta)
    except IntegrityError:
        await session.rollback()
        raise ErroNegocio(
            "proposta_pendente",
            "Já há uma proposta por decidir para este operador ou banco.",
            status=409,
        ) from None
    await session.commit()
    return proposta.id


async def _pendente(session: AsyncSession, proposta_id: uuid.UUID) -> PropostaAdmin:
    proposta = await session.scalar(
        select(PropostaAdmin).where(PropostaAdmin.id == proposta_id).with_for_update()
    )
    if proposta is None:
        raise ErroNegocio("nao_encontrado", "Proposta não encontrada.", status=404)
    if proposta.estado != "pendente":
        raise ErroNegocio("ja_decidida", "A proposta já foi decidida.", status=409)
    return proposta


async def _executar(
    session: AsyncSession, redis: Redis, proposta: PropostaAdmin
) -> identidade.ConviteGerado | None:
    tipo, dados, alvo = TipoProposta(proposta.tipo), proposta.dados, proposta.alvo_id
    if tipo == TipoProposta.CRIAR_OPERADOR:
        _, convite = await identidade.criar_operador_convidado(
            session,
            nome=dados["nome_operador"],
            email=dados["email"],
            papel=Papel(dados["papel"]),
            banco_id=_uuid_ou_nada(dados["banco_id"]),
        )
        return convite
    if tipo == TipoProposta.CRIAR_BANCO:
        await onboarding.criar_banco(session, _dados_banco(dados))
        return None
    alvo = _exigir_alvo(alvo)
    if tipo == TipoProposta.DESATIVAR_OPERADOR:
        await identidade.desativar_operador(session, redis, alvo)
    elif tipo == TipoProposta.REATIVAR_OPERADOR:
        return await identidade.reativar_operador(session, alvo)
    elif tipo == TipoProposta.MUDAR_PAPEL_OPERADOR:
        await identidade.mudar_papel_operador(session, redis, alvo, Papel(dados["papel"]))
    elif tipo == TipoProposta.REPOR_ACESSO_OPERADOR:
        return await identidade.repor_acesso_operador(session, redis, alvo)
    elif tipo == TipoProposta.ALTERAR_BANCO:
        antes = (await onboarding.bancos_por_ids(session, {alvo})).get(alvo)
        estava_ativo = antes is not None and antes.ativo  # antes de o alterar (mesmo objeto)
        await onboarding.alterar_banco(session, alvo, _dados_banco(dados))
        if estava_ativo and not dados["ativo"]:
            await identidade.revogar_sessoes_do_banco(session, redis, alvo)
    return None


async def aprovar(
    session: AsyncSession, redis: Redis, operador_id: uuid.UUID, proposta_id: uuid.UUID
) -> identidade.ConviteGerado | None:
    """Executa a proposta e regista a decisão na mesma transação. Devolve o convite a enviar
    por e-mail (depois do commit), se a proposta criar um operador ou repuser o acesso. O
    step-up TOTP faz-se na API antes de chamar."""
    proposta = await _pendente(session, proposta_id)
    if proposta.proposto_por == operador_id:
        raise ErroNegocio("quatro_olhos", "A aprovação tem de ser de outro operador.", status=403)
    if proposta.alvo_id == operador_id:
        raise ErroNegocio(
            "propria_conta",
            "Uma alteração à sua conta tem de ser aprovada por outros.",
            status=403,
        )
    proponente = (await identidade.operadores_por_ids(session, {proposta.proposto_por})).get(
        proposta.proposto_por
    )
    if proponente is None or not proponente.ativo or proponente.papel != Papel.KIXI_OPERADOR.value:
        raise ErroNegocio(
            "proponente_inativo",
            "Quem propôs já não é Operador Kixi ativo. Rejeite a proposta.",
            status=409,
        )
    tipo = TipoProposta(proposta.tipo)
    # Revalidar: o operador ou o banco podem ter mudado desde a proposta.
    await _validar(session, proposta.proposto_por, tipo, proposta.alvo_id, dict(proposta.dados))
    async with com_acao(session, f"aprovar_{tipo.value}"):
        convite = await _executar(session, redis, proposta)
        proposta.estado = "aprovada"
        proposta.decidido_por = operador_id
        proposta.decidido_em = datetime.now(UTC)
    await session.commit()
    return convite


async def rejeitar(
    session: AsyncSession, operador_id: uuid.UUID, proposta_id: uuid.UUID, nota: str
) -> None:
    """Outro operador rejeita; quem propôs cancela a sua. O alvo não decide (revisão A1):
    senão vetava a própria desativação."""
    proposta = await _pendente(session, proposta_id)
    if proposta.alvo_id == operador_id:
        raise ErroNegocio(
            "propria_conta",
            "Uma alteração à sua conta tem de ser decidida por outros.",
            status=403,
        )
    nota = nota.strip()
    if not nota:
        raise ErroNegocio("nota_obrigatoria", "Indique o motivo.")
    estado = "cancelada" if proposta.proposto_por == operador_id else "rejeitada"
    async with com_acao(session, f"{'cancelar' if estado == 'cancelada' else 'rejeitar'}_proposta"):
        proposta.estado = estado
        proposta.decidido_por = operador_id
        proposta.decidido_em = datetime.now(UTC)
        proposta.nota_decisao = nota
    await session.commit()


async def listar(
    session: AsyncSession, *, estado: str | None = None, limite: int = 100
) -> list[ResumoProposta]:
    """As propostas mais recentes primeiro (por omissão, todas)."""
    consulta = select(PropostaAdmin).order_by(PropostaAdmin.criado_em.desc()).limit(limite)
    if estado is not None:
        consulta = consulta.where(PropostaAdmin.estado == estado)
    return [_resumo(p) for p in await session.scalars(consulta)]
