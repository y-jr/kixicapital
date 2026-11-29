# mypy: disable-error-code="misc, no-any-return"
# (o redis-py tipa os comandos de redis.asyncio como "Awaitable[T] | T"; ver redis-py #3169)
"""Códigos de uso único (OTP) no Redis: verificação do telefone, 2FA por SMS e recuperação
da palavra-passe (RF-AUT-02, 03, 04, RNF-09).

Cada desafio é uma chave `otp:<desafio_id>` com a finalidade, o sujeito, o HMAC do código e
as tentativas, e expira sozinha. O código nunca é guardado em claro. Um código serve uma
vez; ao fim de `otp_max_tentativas` erros, o desafio é apagado.
"""

import secrets
from dataclasses import dataclass

from redis.asyncio import Redis

from kixi.core.cifra import comparar, hash_pesquisa
from kixi.core.errors import ErroNegocio
from kixi.core.ids import uuid7
from kixi.core.redis_cliente import limitar
from kixi.modules.parametros.service import ParametrosAutenticacao


def _codigo_invalido() -> ErroNegocio:
    return ErroNegocio("codigo_invalido", "Código inválido ou expirado.", status=400)


@dataclass(frozen=True, slots=True)
class CodigoEmitido:
    desafio_id: str
    sujeito: str
    codigo: str


def _chave(desafio_id: str) -> str:
    return f"otp:{desafio_id}"


def _hash(desafio_id: str, codigo: str) -> str:
    return hash_pesquisa(codigo, f"otp:{desafio_id}")


def _gerar(digitos: int) -> str:
    return f"{secrets.randbelow(10**digitos):0{digitos}d}"


async def _limitar_envios(redis: Redis, sujeito: str, p: ParametrosAutenticacao) -> None:
    await limitar(redis, f"otp_envios:{sujeito}", p.otp_max_envios_por_hora, 3600)


async def emitir(
    redis: Redis, finalidade: str, sujeito: str, p: ParametrosAutenticacao
) -> CodigoEmitido:
    await _limitar_envios(redis, sujeito, p)
    desafio_id = str(uuid7())
    codigo = _gerar(p.otp_digitos)
    chave = _chave(desafio_id)
    await redis.hset(
        chave,
        mapping={
            "finalidade": finalidade,
            "sujeito": sujeito,
            "codigo": _hash(desafio_id, codigo),
            "tentativas": 0,
        },
    )
    await redis.expire(chave, p.otp_validade_segundos)
    await redis.set(f"otp_reenvio:{desafio_id}", 1, ex=p.otp_reenvio_segundos)
    return CodigoEmitido(desafio_id, sujeito, codigo)


async def reemitir(
    redis: Redis, desafio_id: str, finalidade: str, p: ParametrosAutenticacao
) -> CodigoEmitido:
    """Novo código para o mesmo desafio (botão "reenviar"); o anterior deixa de valer."""
    chave = _chave(desafio_id)
    dados = await redis.hgetall(chave)
    if not dados or dados.get("finalidade") != finalidade:
        raise _codigo_invalido()
    if not await redis.set(f"otp_reenvio:{desafio_id}", 1, ex=p.otp_reenvio_segundos, nx=True):
        tempo = await redis.ttl(f"otp_reenvio:{desafio_id}")
        raise ErroNegocio(
            "reenvio_cedo",
            "Aguarde antes de pedir outro código.",
            status=429,
            cabecalhos={"Retry-After": str(max(tempo, 1))},
        )
    await _limitar_envios(redis, dados["sujeito"], p)
    codigo = _gerar(p.otp_digitos)
    await redis.hset(chave, mapping={"codigo": _hash(desafio_id, codigo), "tentativas": 0})
    await redis.expire(chave, p.otp_validade_segundos)
    return CodigoEmitido(desafio_id, dados["sujeito"], codigo)


async def sujeito_do_desafio(redis: Redis, desafio_id: str, finalidade: str) -> str | None:
    dados = await redis.hgetall(_chave(desafio_id))
    if not dados or dados.get("finalidade") != finalidade:
        return None
    return dados["sujeito"]


async def verificar(
    redis: Redis, desafio_id: str, finalidade: str, codigo: str, p: ParametrosAutenticacao
) -> str:
    """Devolve o sujeito se o código estiver certo; consome o desafio."""
    chave = _chave(desafio_id)
    dados = await redis.hgetall(chave)
    if not dados or dados.get("finalidade") != finalidade:
        raise _codigo_invalido()
    tentativas = await redis.hincrby(chave, "tentativas", 1)
    if tentativas > p.otp_max_tentativas:
        await redis.delete(chave)
        raise _codigo_invalido()
    if not comparar(dados["codigo"], _hash(desafio_id, codigo)):
        raise _codigo_invalido()
    # Uso único: só quem consegue apagar a chave ganha (dois pedidos em simultâneo).
    if not await redis.delete(chave):
        raise _codigo_invalido()
    return dados["sujeito"]
