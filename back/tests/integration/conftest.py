"""PostgreSQL e Redis reais em contentores (Testcontainers); a BD é migrada com o Alembic.

Um contentor de cada por sessão de testes. As tabelas do razão e da auditoria são só de acrescento,
por isso os testes não limpam dados: cada um cria os seus registos com ids novos.
"""

import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool
from testcontainers.postgres import PostgresContainer
from testcontainers.redis import RedisContainer

from kixi.core.db import SessaoKixi, get_session, preparar_sessao, uuid7
from kixi.core.fila import FilaMemoria, get_fila
from kixi.core.redis_cliente import get_redis
from kixi.main import create_app
from kixi.modules.notificacoes.service import MensageiroMemoria, get_mensageiro

RAIZ_BACK = Path(__file__).resolve().parents[2]
IMAGEM_POSTGRES = "postgres:16-alpine"  # as mesmas do docker-compose.yml
IMAGEM_REDIS = "redis:7-alpine"


def config_alembic(url: str) -> Config:
    cfg = Config(str(RAIZ_BACK / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ_BACK / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture(scope="session")
def url_bd() -> Iterator[str]:
    with PostgresContainer(IMAGEM_POSTGRES, driver="asyncpg") as postgres:
        url = postgres.get_connection_url()
        command.upgrade(config_alembic(url), "head")
        yield url


def _url_da_bd(url: str, nome: str) -> str:
    return make_url(url).set(database=nome).render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def url_modelo(url_bd: str) -> str:
    """Uma BD migrada e vazia, que serve de modelo (CREATE DATABASE ... TEMPLATE)."""
    import asyncio

    async def criar() -> None:
        admin = create_async_engine(url_bd, poolclass=NullPool, isolation_level="AUTOCOMMIT")
        async with admin.connect() as conn:
            await conn.execute(text("CREATE DATABASE kixi_modelo"))
        await admin.dispose()

    asyncio.run(criar())
    url = _url_da_bd(url_bd, "kixi_modelo")
    command.upgrade(config_alembic(url), "head")
    return url


@pytest.fixture
async def engine_isolado(url_bd: str, url_modelo: str) -> AsyncIterator[AsyncEngine]:
    """Uma BD só para o teste (CLKC): os jobs tratam todos os ciclos devidos e o FLG é
    global, por isso os testes de liquidação não podem partilhar a BD com os outros."""
    nome = f"kixi_t{uuid7().hex[-12:]}"
    admin = create_async_engine(url_bd, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text(f'CREATE DATABASE "{nome}" TEMPLATE kixi_modelo'))
    await admin.dispose()
    eng = create_async_engine(_url_da_bd(url_bd, nome), poolclass=NullPool)
    yield eng
    await eng.dispose()


@pytest.fixture
def alembic_cfg(url_bd: str) -> Config:
    return config_alembic(url_bd)


@pytest.fixture
async def engine(url_bd: str) -> AsyncIterator[AsyncEngine]:
    # NullPool: cada teste corre no seu próprio event loop, não se partilham ligações.
    eng = create_async_engine(url_bd, poolclass=NullPool)
    yield eng
    await eng.dispose()


@pytest.fixture(scope="session")
def url_redis() -> Iterator[str]:
    with RedisContainer(IMAGEM_REDIS) as contentor:
        host = contentor.get_container_host_ip()
        yield f"redis://{host}:{contentor.get_exposed_port(6379)}/0"


@pytest.fixture
async def redis(url_redis: str) -> AsyncIterator[Redis]:
    cliente = Redis.from_url(url_redis, decode_responses=True)
    await cliente.flushdb()  # limites e códigos não passam de um teste para outro
    yield cliente
    await cliente.aclose()


@pytest.fixture(autouse=True)
def _parametros_sem_cache() -> Iterator[None]:
    """Cada teste tem a sua BD (ou o seu estado): as versões de parâmetros lidas num teste não
    passam para o seguinte (RF-BKO-03)."""
    from kixi.modules.parametros.service import limpar_cache

    limpar_cache()
    yield
    limpar_cache()


@pytest.fixture
def mensageiro() -> MensageiroMemoria:
    return MensageiroMemoria()


@pytest.fixture
def fila() -> FilaMemoria:
    """A fila do gateway (send_task falso): guarda o que seria publicado."""
    return FilaMemoria()


@pytest.fixture
def app_testes(
    engine: AsyncEngine, redis: Redis, mensageiro: MensageiroMemoria, fila: FilaMemoria
) -> FastAPI:
    """A app real, com a BD, o Redis, o mensageiro e a fila dos testes."""
    app = create_app()
    sessoes = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)

    async def _sessao() -> AsyncIterator[AsyncSession]:
        async with sessoes() as session:
            await preparar_sessao(session)  # como a app (parâmetros versionados)
            yield session

    async def _redis() -> Redis:
        return redis

    async def _mensageiro() -> MensageiroMemoria:
        return mensageiro

    app.dependency_overrides[get_session] = _sessao
    app.dependency_overrides[get_redis] = _redis
    app.dependency_overrides[get_mensageiro] = _mensageiro
    app.dependency_overrides[get_fila] = lambda: fila
    return app


def cliente_de(app: FastAPI, ip: str) -> httpx.AsyncClient:
    transporte = httpx.ASGITransport(app=app, client=(ip, 50000))
    return httpx.AsyncClient(transport=transporte, base_url="http://kixi.test")


@pytest.fixture
async def api(app_testes: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with cliente_de(app_testes, "10.9.8.7") as cliente:
        yield cliente


@pytest.fixture
async def api_outro_ip(app_testes: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """A mesma app, vista de outro IP (bloqueio por conta e IP, RNF-09)."""
    async with cliente_de(app_testes, "10.9.8.99") as cliente:
        yield cliente


@pytest.fixture
async def banco_id(engine: AsyncEngine) -> uuid.UUID:
    banco = uuid7()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO banco (id, codigo, nome, dia_processamento_salarios, custodia_flg,"
                " ativo) VALUES (:id, :codigo, 'Banco Teste', 25, false, true)"
            ),
            {"id": banco, "codigo": banco.hex[-8:]},
        )
    return banco
