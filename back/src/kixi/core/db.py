import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import BigInteger, DateTime, func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from kixi.config import get_settings


class Base(DeclarativeBase):
    """Base declarativa. Valores monetários são inteiros em cêntimos (BIGINT)."""

    type_annotation_map: ClassVar[dict[Any, Any]] = {int: BigInteger}


class ComId:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)  # TODO: UUIDv7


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
