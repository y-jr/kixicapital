"""Interface pública do módulo identidade.

Registo, login, 2FA, sessões e papéis (RF-AUT, RF-BKO-07).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

As escritas ficam auditadas pelo trigger da BD (RF-BKO-06); `com_acao` dá-lhes o nome
de negócio. Os códigos e ligações enviados nunca são registados.
"""

import hashlib
import logging
import secrets
import uuid
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.cifra import cifrar, hash_pesquisa
from kixi.core.errors import ErroNegocio
from kixi.core.security import hash_palavra_passe
from kixi.modules.auditoria.service import com_acao
from kixi.modules.identidade import domain, otp
from kixi.modules.identidade.models import ContaBancaria, Utilizador
from kixi.modules.identidade.schemas import RegistoPedido, RegistoResposta
from kixi.modules.notificacoes.service import Mensageiro, Mensagem
from kixi.modules.onboarding.service import banco_ativo
from kixi.modules.parametros.service import ParametrosAutenticacao, parametros_autenticacao

__all__ = ["reenviar_otp_telefone", "registar", "verificar_email", "verificar_telefone"]

_log = logging.getLogger("kixi.identidade")

OTP_TELEFONE = "verificar_telefone"


def _agora() -> datetime:
    return datetime.now(UTC)


def _hoje() -> date:
    return datetime.now(ZoneInfo(get_settings().fuso_horario)).date()


def _texto_otp(codigo: str, p: ParametrosAutenticacao) -> str:
    minutos = p.otp_validade_segundos // 60
    return (
        f"Kixi Capital: o seu código é {codigo}. Válido {minutos} minutos. "
        "Não o partilhe com ninguém."
    )


async def _enviar_sem_falhar(mensageiro: Mensageiro, mensagem: Mensagem) -> None:
    # A conta já está gravada: se o envio falhar, o participante pede outro código.
    try:
        await mensageiro.enviar(mensagem)
    except Exception:
        _log.warning("falha ao enviar mensagem", extra={"canal": mensagem.canal})


# --- RF-AUT-01, 02, 06: registo ----------------------------------------------------------


async def registar(
    session: AsyncSession,
    redis: Redis,
    mensageiro: Mensageiro,
    pedido: RegistoPedido,
) -> RegistoResposta:
    p = parametros_autenticacao()
    telefone = domain.normalizar_telefone(pedido.telefone)
    bi = domain.normalizar_bi(pedido.bilhete_identidade)
    conta = domain.normalizar_conta(pedido.numero_conta)
    email = domain.normalizar_email(str(pedido.email))
    nif = pedido.nif.strip().upper()
    palavra_passe = pedido.palavra_passe.get_secret_value()

    domain.validar_idade(pedido.data_nascimento, _hoje(), p.idade_minima)
    domain.validar_palavra_passe(
        palavra_passe, p.palavra_passe_min, p.palavra_passe_max, email, telefone, bi
    )
    if not (pedido.aceita_partilha_com_banco and pedido.aceita_debito_autorizado):
        raise ErroNegocio(
            "consentimento_obrigatorio",
            "É preciso aceitar a partilha de dados com o banco e o débito autorizado.",
        )
    if not await banco_ativo(session, pedido.banco_id):
        raise ErroNegocio("banco_invalido", "Escolha um banco da lista.")

    agora = _agora()
    utilizador = Utilizador(
        nome_completo=pedido.nome_completo.strip(),
        data_nascimento=pedido.data_nascimento,
        bi_cifrado=cifrar(bi, "utilizador.bi"),
        bi_hash=hash_pesquisa(bi, "bi"),
        nif_cifrado=cifrar(nif, "utilizador.nif"),
        telefone=telefone,
        email=email,
        hash_palavra_passe=hash_palavra_passe(palavra_passe),
        estado="pendente",
        tentativas_falhadas=0,
        termos_versao=pedido.aceita_termos_versao,
        termos_aceites_em=agora,
        consentimento_partilha_banco_em=agora,
        consentimento_debito_em=agora,
    )
    async with com_acao(session, "registar_participante"):
        session.add(utilizador)
        await session.flush()
        session.add(
            ContaBancaria(
                utilizador_id=utilizador.id,
                banco_id=pedido.banco_id,
                numero_cifrado=cifrar(conta, "conta_bancaria.numero"),
                numero_hash=hash_pesquisa(conta, "conta"),
                principal=True,
            )
        )
    # Telefone, e-mail ou BI repetidos dão IntegrityError -> 409 genérico (errors.py),
    # sem dizer qual dos campos já existe (não revela contas de outras pessoas).
    await session.commit()

    emitido = await otp.emitir(redis, OTP_TELEFONE, str(utilizador.id), p)
    await _enviar_sem_falhar(
        mensageiro, Mensagem("sms", telefone, "Código Kixi Capital", _texto_otp(emitido.codigo, p))
    )
    await _enviar_ligacao_email(redis, mensageiro, utilizador.id, email, p)
    return RegistoResposta(
        utilizador_id=utilizador.id,
        desafio_id=uuid.UUID(emitido.desafio_id),
        reenviar_em_segundos=p.otp_reenvio_segundos,
    )


async def verificar_telefone(
    session: AsyncSession, redis: Redis, desafio_id: uuid.UUID, codigo: str
) -> None:
    sujeito = await otp.verificar(
        redis, str(desafio_id), OTP_TELEFONE, codigo, parametros_autenticacao()
    )
    utilizador = await session.get(Utilizador, uuid.UUID(sujeito), with_for_update=True)
    if utilizador is None:
        raise ErroNegocio("codigo_invalido", "Código inválido ou expirado.", status=400)
    async with com_acao(session, "verificar_telefone"):
        utilizador.telefone_verificado_em = _agora()
        if utilizador.estado == "pendente":
            utilizador.estado = "ativo"
    await session.commit()


async def reenviar_otp_telefone(
    session: AsyncSession, redis: Redis, mensageiro: Mensageiro, desafio_id: uuid.UUID
) -> int:
    p = parametros_autenticacao()
    emitido = await otp.reemitir(redis, str(desafio_id), OTP_TELEFONE, p)
    utilizador = await session.get(Utilizador, uuid.UUID(emitido.sujeito))
    if utilizador is not None:
        await _enviar_sem_falhar(
            mensageiro,
            Mensagem(
                "sms", utilizador.telefone, "Código Kixi Capital", _texto_otp(emitido.codigo, p)
            ),
        )
    return p.otp_reenvio_segundos


# --- RF-AUT-02: e-mail verificado por ligação --------------------------------------------


def _chave_email(token: str) -> str:
    # O token tem 256 bits aleatórios: SHA-256 chega e o token nunca fica em claro.
    return f"verificar_email:{hashlib.sha256(token.encode()).hexdigest()}"


async def _enviar_ligacao_email(
    redis: Redis,
    mensageiro: Mensageiro,
    utilizador_id: uuid.UUID,
    email: str,
    p: ParametrosAutenticacao,
) -> None:
    token = secrets.token_urlsafe(32)
    await redis.set(_chave_email(token), str(utilizador_id), ex=p.email_ligacao_validade_segundos)
    # No fragmento (#): o token não chega aos logs do servidor web; a app lê-o e chama a API.
    ligacao = f"{get_settings().url_app}/verificar-email#token={token}"
    horas = p.email_ligacao_validade_segundos // 3600
    await _enviar_sem_falhar(
        mensageiro,
        Mensagem(
            "email",
            email,
            "Confirme o seu e-mail na Kixi Capital",
            f"Olá,\n\nPara confirmar o seu e-mail, abra esta ligação (válida {horas} horas):\n"
            f"{ligacao}\n\nSe não criou uma conta na Kixi Capital, ignore esta mensagem.",
        ),
    )


async def verificar_email(session: AsyncSession, redis: Redis, token: str) -> None:
    sujeito = await redis.getdel(_chave_email(token))
    if sujeito is None:
        raise ErroNegocio("ligacao_invalida", "Ligação inválida ou expirada.", status=400)
    utilizador = await session.scalar(
        select(Utilizador).where(Utilizador.id == uuid.UUID(sujeito)).with_for_update()
    )
    if utilizador is None:
        raise ErroNegocio("ligacao_invalida", "Ligação inválida ou expirada.", status=400)
    async with com_acao(session, "verificar_email"):
        utilizador.email_verificado_em = _agora()
    await session.commit()
