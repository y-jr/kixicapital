"""Credenciais, tokens e papéis (RF-AUT, RNF-08, secção 3)."""

import asyncio
import secrets
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from redis.asyncio import Redis

from kixi.config import get_settings
from kixi.core.contexto import definir_ator
from kixi.core.redis_cliente import get_redis

_hasher = PasswordHasher()  # Argon2id
_oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=True)


class Papel(StrEnum):
    PARTICIPANTE = "participante"
    BANCO_ANALISTA = "banco_analista"
    BANCO_SUPERVISOR = "banco_supervisor"
    KIXI_OPERADOR = "kixi_operador"
    KIXI_FINANCEIRO = "kixi_financeiro"
    KIXI_COMPLIANCE = "kixi_compliance"


_PAPEIS = frozenset(p.value for p in Papel)


def hash_palavra_passe(palavra_passe: str) -> str:
    return _hasher.hash(palavra_passe)


def verificar_palavra_passe(hash_guardado: str, palavra_passe: str) -> bool:
    try:
        return _hasher.verify(hash_guardado, palavra_passe)
    except VerifyMismatchError:
        return False


# O Argon2id gasta ~50 ms de CPU e memória de propósito: fora do event loop, para não parar
# os outros pedidos; o semáforo limita quantos correm ao mesmo tempo (memória).
_argon2_em_curso = asyncio.Semaphore(4)


async def hash_palavra_passe_async(palavra_passe: str) -> str:
    async with _argon2_em_curso:
        return await asyncio.to_thread(hash_palavra_passe, palavra_passe)


async def verificar_palavra_passe_async(hash_guardado: str, palavra_passe: str) -> bool:
    async with _argon2_em_curso:
        return await asyncio.to_thread(verificar_palavra_passe, hash_guardado, palavra_passe)


def emitir_token_acesso(
    sujeito: str, papel: Papel, banco_id: str | None = None, sessao_id: str | None = None
) -> str:
    """Token de acesso de 15 minutos (RNF-08). `sid` liga-o à família de sessões, para a
    revogação poder vir a ser verificada também nos tokens de acesso."""
    settings = get_settings()
    agora = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": sujeito,
        "typ": "acesso",
        "papel": papel.value,
        "banco": banco_id,
        "sid": sessao_id,
        "iss": settings.jwt_emissor,
        "aud": settings.jwt_audiencia,
        "jti": secrets.token_hex(8),
        "iat": agora,
        "exp": agora + timedelta(minutes=settings.jwt_minutos_acesso),
    }
    return jwt.encode(payload, settings.jwt_segredo.get_secret_value(), algorithm="HS256")


def decodificar(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            settings.jwt_segredo.get_secret_value(),
            algorithms=["HS256"],
            issuer=settings.jwt_emissor,
            audience=settings.jwt_audiencia,
            options={"require": ["exp", "iat", "sub", "typ", "iss", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token inválido") from exc
    if payload.get("typ") != "acesso" or payload.get("papel") not in _PAPEIS:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token inválido")
    return payload


def chave_sessao_revogada(familia_id: str) -> str:
    return f"sessao_revogada:{familia_id}"


async def marcar_sessao_revogada(redis: Redis, familia_id: str) -> None:
    """Depois do logout, da recuperação da palavra-passe ou da deteção de reutilização, os
    tokens de acesso dessa sessão deixam de valer já, e não só quando expiram (15 min)."""
    await redis.set(
        chave_sessao_revogada(familia_id), 1, ex=get_settings().jwt_minutos_acesso * 60 + 60
    )


async def utilizador_atual(
    token: Annotated[str, Depends(_oauth2)], redis: Annotated[Redis, Depends(get_redis)]
) -> dict[str, Any]:
    user = decodificar(token)
    sid = user.get("sid")
    if not sid or await redis.exists(chave_sessao_revogada(str(sid))):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "sessão terminada")
    # Auditoria (RF-BKO-06): o ator é "<papel>:<id>", nunca um dado pessoal (RNF-13).
    definir_ator(f"{user.get('papel', 'desconhecido')}:{user.get('sub', '?')}")
    return user


def exige_papel(*papeis: Papel):  # type: ignore[no-untyped-def]
    """Dependência RBAC. Utilizadores de banco só veem dados do seu banco (filtrar por `banco`)."""

    async def _verificar(
        user: Annotated[dict[str, Any], Depends(utilizador_atual)],
    ) -> dict[str, Any]:
        if user.get("papel") not in {p.value for p in papeis}:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "sem permissão")
        return user

    return _verificar


async def chave_idempotencia(
    idempotency_key: Annotated[str, Header(min_length=8, max_length=128)],
) -> str:
    """Obrigatória em todas as escritas financeiras (RNF-11)."""
    return idempotency_key
