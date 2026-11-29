"""Credenciais, tokens e papéis (RF-AUT, RNF-08, secção 3)."""

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from kixi.config import get_settings
from kixi.core.contexto import definir_ator

_hasher = PasswordHasher()  # Argon2id
_oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=True)


class Papel(StrEnum):
    PARTICIPANTE = "participante"
    BANCO_ANALISTA = "banco_analista"
    BANCO_SUPERVISOR = "banco_supervisor"
    KIXI_OPERADOR = "kixi_operador"
    KIXI_FINANCEIRO = "kixi_financeiro"
    KIXI_COMPLIANCE = "kixi_compliance"


def hash_palavra_passe(palavra_passe: str) -> str:
    return _hasher.hash(palavra_passe)


def verificar_palavra_passe(hash_guardado: str, palavra_passe: str) -> bool:
    try:
        return _hasher.verify(hash_guardado, palavra_passe)
    except VerifyMismatchError:
        return False


def emitir_token_acesso(sujeito: str, papel: Papel, banco_id: str | None = None) -> str:
    settings = get_settings()
    agora = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": sujeito,
        "papel": papel.value,
        "banco": banco_id,
        "iat": agora,
        "exp": agora + timedelta(minutes=settings.jwt_minutos_acesso),
    }
    return jwt.encode(payload, settings.jwt_segredo.get_secret_value(), algorithm="HS256")


def decodificar(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(token, get_settings().jwt_segredo.get_secret_value(),
                          algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token inválido") from exc


async def utilizador_atual(token: Annotated[str, Depends(_oauth2)]) -> dict[str, Any]:
    user = decodificar(token)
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
