"""PostgreSQL real em contentor (Testcontainers), migrado com o Alembic.

Um contentor por sessão de testes. As tabelas do razão e da auditoria são só de acrescento,
por isso os testes não limpam dados: cada um cria os seus registos com ids novos.
"""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool
from testcontainers.postgres import PostgresContainer

RAIZ_BACK = Path(__file__).resolve().parents[2]
IMAGEM_POSTGRES = "postgres:16-alpine"  # a mesma do docker-compose.yml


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


@pytest.fixture
def alembic_cfg(url_bd: str) -> Config:
    return config_alembic(url_bd)


@pytest.fixture
async def engine(url_bd: str) -> AsyncIterator[AsyncEngine]:
    # NullPool: cada teste corre no seu próprio event loop, não se partilham ligações.
    eng = create_async_engine(url_bd, poolclass=NullPool)
    yield eng
    await eng.dispose()
