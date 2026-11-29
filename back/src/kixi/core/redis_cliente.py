# mypy: disable-error-code="misc, no-any-return"
# (o redis-py tipa os comandos de redis.asyncio como "Awaitable[T] | T"; ver redis-py #3169)
"""Redis: códigos OTP, ligações de verificação e limites de pedidos (secção 9.1, RNF-09)."""

from functools import lru_cache

from redis.asyncio import Redis

from kixi.config import get_settings
from kixi.core.excecoes import ErroNegocio


@lru_cache
def _cliente() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


async def get_redis() -> Redis:
    return _cliente()


async def limitar(redis: Redis, chave: str, maximo: int, janela_segundos: int) -> None:
    """Janela fixa: no máximo `maximo` pedidos por `janela_segundos` para `chave`.
    Acima disso, 429 (RNF-09, TC-18). A chave não deve conter dados pessoais em claro."""
    total = await redis.incr(f"limite:{chave}")
    if total == 1:
        await redis.expire(f"limite:{chave}", janela_segundos)
    if total > maximo:
        tempo = await redis.ttl(f"limite:{chave}")
        raise ErroNegocio(
            "demasiados_pedidos",
            "Demasiados pedidos. Tente novamente mais tarde.",
            status=429,
            cabecalhos={"Retry-After": str(max(tempo, 1))},
        )
