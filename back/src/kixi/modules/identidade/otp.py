# mypy: disable-error-code="misc, no-any-return"
# (o redis-py tipa os comandos de redis.asyncio como "Awaitable[T] | T"; ver redis-py #3169)
"""Códigos de uso único (OTP) no Redis: verificação do telefone, 2FA por SMS e recuperação
da palavra-passe (RF-AUT-02, 03, 04, RNF-09).

Cada desafio é uma chave `otp:<desafio_id>` com a finalidade, o sujeito, o HMAC do código e
as tentativas, e expira sozinha. O código nunca é guardado em claro. Um código serve uma
vez. Contra força bruta (revisão de segurança S0, passo 3):

- tentativas por desafio, que não voltam a zero quando se reenvia o código;
- falhas por sujeito em 24 h, somando finalidades e desafios;
- quota de envios por hora separada por finalidade: esgotar a da recuperação não impede o
  login da vítima.

Desafios falsos (`emitir_falso`) têm o mesmo aspeto que os verdadeiros, para quem pede a
recuperação de uma conta que não existe não o perceber pelo comportamento da API.
"""

import secrets
from dataclasses import dataclass

from redis.asyncio import Redis

from kixi.core.cifra import comparar, hash_pesquisa
from kixi.core.excecoes import ErroNegocio
from kixi.core.ids import uuid7
from kixi.core.redis_cliente import limitar
from kixi.modules.parametros.service import ParametrosAutenticacao

SUJEITO_FALSO = "-"


def _codigo_invalido() -> ErroNegocio:
    return ErroNegocio("codigo_invalido", "Código inválido ou expirado.", status=400)


@dataclass(frozen=True, slots=True)
class CodigoEmitido:
    desafio_id: str
    sujeito: str
    codigo: str

    @property
    def falso(self) -> bool:
        return self.sujeito == SUJEITO_FALSO


def _chave(desafio_id: str) -> str:
    return f"otp:{desafio_id}"


def _hash(desafio_id: str, codigo: str) -> str:
    return hash_pesquisa(codigo, f"otp:{desafio_id}")


def _gerar(digitos: int) -> str:
    return f"{secrets.randbelow(10**digitos):0{digitos}d}"


async def _limitar_envios(
    redis: Redis, finalidade: str, sujeito: str, p: ParametrosAutenticacao
) -> None:
    await limitar(redis, f"otp_envios:{finalidade}:{sujeito}", p.otp_max_envios_por_hora, 3600)


def _quota_falsa(desafio_id: str) -> str:
    # Um desafio falso esgota a quota de envios como um verdadeiro (5 por hora).
    return f"falso:{desafio_id}"


async def _guardar(
    redis: Redis, desafio_id: str, campos: dict[str, str | int], p: ParametrosAutenticacao
) -> None:
    async with redis.pipeline(transaction=True) as pipe:
        pipe.hset(_chave(desafio_id), mapping=campos)
        pipe.expire(_chave(desafio_id), p.otp_validade_segundos)
        pipe.set(f"otp_reenvio:{desafio_id}", 1, ex=p.otp_reenvio_segundos)
        await pipe.execute()


async def emitir(
    redis: Redis, finalidade: str, sujeito: str, p: ParametrosAutenticacao
) -> CodigoEmitido:
    await _limitar_envios(redis, finalidade, sujeito, p)
    desafio_id = str(uuid7())
    codigo = _gerar(p.otp_digitos)
    campos: dict[str, str | int] = {
        "finalidade": finalidade,
        "sujeito": sujeito,
        "codigo": _hash(desafio_id, codigo),
        "tentativas": 0,
    }
    await _guardar(redis, desafio_id, campos, p)
    return CodigoEmitido(desafio_id, sujeito, codigo)


async def emitir_falso(redis: Redis, finalidade: str, p: ParametrosAutenticacao) -> str:
    """Desafio que se comporta como um verdadeiro (reenvio, espera, erros), mas nenhum
    código o resolve e nada é enviado."""
    desafio_id = str(uuid7())
    await _limitar_envios(redis, finalidade, _quota_falsa(desafio_id), p)
    campos: dict[str, str | int] = {
        "finalidade": finalidade,
        "sujeito": SUJEITO_FALSO,
        "codigo": secrets.token_hex(32),
        "tentativas": 0,
    }
    await _guardar(redis, desafio_id, campos, p)
    return desafio_id


async def reemitir(
    redis: Redis, desafio_id: str, finalidade: str, p: ParametrosAutenticacao
) -> CodigoEmitido:
    """Novo código para o mesmo desafio (botão "reenviar"); o anterior deixa de valer.
    As tentativas já gastas mantêm-se."""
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
    sujeito = dados["sujeito"]
    quota = sujeito if sujeito != SUJEITO_FALSO else _quota_falsa(desafio_id)
    await _limitar_envios(redis, finalidade, quota, p)
    codigo = _gerar(p.otp_digitos)
    codigo_guardado = _hash(desafio_id, codigo) if sujeito != SUJEITO_FALSO else dados["codigo"]
    async with redis.pipeline(transaction=True) as pipe:
        pipe.hset(chave, "codigo", codigo_guardado)
        pipe.expire(chave, p.otp_validade_segundos)
        await pipe.execute()
    return CodigoEmitido(desafio_id, sujeito, codigo)


async def finalidade_do_desafio(redis: Redis, desafio_id: str) -> str | None:
    return await redis.hget(_chave(desafio_id), "finalidade")


async def sujeito_do_desafio(redis: Redis, desafio_id: str, finalidade: str) -> str | None:
    """O sujeito real do desafio, ou None se não existir, for de outra finalidade ou falso."""
    dados = await redis.hgetall(_chave(desafio_id))
    if not dados or dados.get("finalidade") != finalidade:
        return None
    sujeito = dados["sujeito"]
    return None if sujeito == SUJEITO_FALSO else sujeito


async def verificar(
    redis: Redis, desafio_id: str, finalidade: str, codigo: str, p: ParametrosAutenticacao
) -> str:
    """Devolve o sujeito se o código estiver certo; consome o desafio."""
    chave = _chave(desafio_id)
    dados = await redis.hgetall(chave)
    if not dados or dados.get("finalidade") != finalidade:
        raise _codigo_invalido()
    sujeito = dados["sujeito"]
    falhas_chave = f"otp_falhas:{sujeito}"
    tentativas = await redis.hincrby(chave, "tentativas", 1)
    falhas = int(await redis.get(falhas_chave) or 0)
    if tentativas > p.otp_max_tentativas or falhas >= p.otp_max_falhas_por_dia:
        await redis.delete(chave)
        raise _codigo_invalido()
    if not comparar(dados["codigo"], _hash(desafio_id, codigo)):
        async with redis.pipeline(transaction=True) as pipe:
            pipe.incr(falhas_chave)
            pipe.expire(falhas_chave, 24 * 3600, nx=True)
            await pipe.execute()
        raise _codigo_invalido()
    # Uso único: só quem consegue apagar a chave ganha (dois pedidos em simultâneo).
    if not await redis.delete(chave):
        raise _codigo_invalido()
    return sujeito
