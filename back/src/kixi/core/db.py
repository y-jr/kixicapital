import secrets
import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import BigInteger, DateTime, MetaData, func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from kixi.config import get_settings


class Base(DeclarativeBase):
    """Base declarativa. Valores monetários são inteiros em cêntimos (BIGINT)."""

    type_annotation_map: ClassVar[dict[Any, Any]] = {int: BigInteger}
    # Nomes de constraints determinísticos: as migrações e os downgrades não dependem dos
    # nomes gerados pelo PostgreSQL. Uma CheckConstraint(name="x") fica "ck_<tabela>_x".
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def uuid7() -> uuid.UUID:
    """UUID versão 7 (RFC 9562, secção 10 dos requisitos): 48 bits de milissegundos Unix
    seguidos de 74 bits aleatórios. Ordenável no tempo, o que mantém os índices B-tree
    compactos. O Python 3.12 ainda não tem `uuid.uuid7` (chega no 3.14)."""
    ms = time.time_ns() // 1_000_000
    aleatorio = int.from_bytes(secrets.token_bytes(10), "big")  # 80 bits, usamos 74
    valor = (
        (ms & ((1 << 48) - 1)) << 80
        | 0x7 << 76  # versão
        | (aleatorio >> 68) << 64  # rand_a, 12 bits
        | 0b10 << 62  # variante RFC 9562
        | aleatorio & ((1 << 62) - 1)  # rand_b, 62 bits
    )
    return uuid.UUID(int=valor)


class ComId:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)


class ComDatas:
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
