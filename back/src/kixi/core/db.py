import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Iterator
from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import BigInteger, Connection, DateTime, MetaData, event, func, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, SessionTransaction, mapped_column

from kixi.config import get_settings
from kixi.core.contexto import contexto_atual
from kixi.core.ids import uuid7

__all__ = [
    "Base",
    "ComDatas",
    "ComId",
    "SessaoKixi",
    "SessionLocal",
    "criar_motor",
    "get_session",
    "sincronizar_contexto",
    "uuid7",
]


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


class ComId:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)


class ComDatas:
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SessaoKixi(Session):
    """Sessão que, no início de cada transação de BD, passa o contexto do pedido (ator, IP,
    id de correlação) aos triggers de auditoria (RF-BKO-06), com `set_config(..., true)`:
    vale só para essa transação, por isso não passa de um pedido para outro no pool."""


def passar_contexto_a_bd(connection: Connection) -> None:
    contexto = contexto_atual()
    if contexto is None:
        return  # sem contexto, o trigger regista o papel de BD (bd:<utilizador>)
    connection.execute(
        text(
            "SELECT set_config('kixi.ator', :ator, true), set_config('kixi.ip', :ip, true), "
            "set_config('kixi.id_correlacao', :correlacao, true)"
        ),
        {
            "ator": contexto.ator,
            "ip": contexto.ip or "",
            "correlacao": contexto.id_correlacao,
        },
    )


async def sincronizar_contexto(session: AsyncSession) -> None:
    """Volta a passar o contexto à transação em curso. Usar quando o ator muda a meio
    (ex.: no fim do login, de "anonimo" para "participante:<id>")."""
    await session.run_sync(lambda s: passar_contexto_a_bd(s.connection()))


@event.listens_for(SessaoKixi, "after_begin")
def _ao_comecar(session: Session, transaction: SessionTransaction, connection: Connection) -> None:
    passar_contexto_a_bd(connection)


def criar_motor(url: str, **opcoes: Any) -> AsyncEngine:
    """Todos os motores do backend passam por aqui. `hide_parameters`: as exceções do
    SQLAlchemy (e os logs que as mostram) não levam `[parameters: ...]`, que teriam nomes,
    telefones, e-mails ou cifrados (revisão de segurança pós-S6, M2.2; RNF-13)."""
    return create_async_engine(url, hide_parameters=True, **opcoes)


_cfg = get_settings()
engine = criar_motor(
    _cfg.database_url,
    pool_pre_ping=True,
    pool_size=_cfg.db_pool_size,
    max_overflow=_cfg.db_max_overflow,
    pool_recycle=1800,
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)


# Preparação de cada sessão de um pedido HTTP, registada pelos módulos sem que o core os
# importe (ex.: parâmetros versionados, que se releem da BD de 30 em 30 s).
_GANCHOS_SESSAO: list[Callable[[AsyncSession], Awaitable[None]]] = []


def ao_abrir_sessao[F: Callable[[AsyncSession], Awaitable[None]]](gancho: F) -> F:
    _GANCHOS_SESSAO.append(gancho)
    return gancho


async def preparar_sessao(session: AsyncSession) -> None:
    for gancho in _GANCHOS_SESSAO:
        await gancho(session)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        await preparar_sessao(session)
        yield session


# O asyncpg recusa mais de 32.767 parâmetros por consulta: as listas IN grandes (20.000
# contribuições num D−5, RNF-02) vão em blocos.
BLOCO_IN = 5_000


def em_blocos[T](itens: Iterable[T], tamanho: int = BLOCO_IN) -> Iterator[list[T]]:
    """Os itens em listas de até `tamanho`, pela ordem (ordenados, se for um conjunto)."""
    lista = sorted(itens) if isinstance(itens, set | frozenset) else list(itens)  # type: ignore[type-var]
    for inicio in range(0, len(lista), tamanho):
        yield lista[inicio : inicio + tamanho]
