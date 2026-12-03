"""Auditoria só de acrescento (RF-BKO-06, RNF-12). Sem dados pessoais em claro (RNF-13).

Desde a 0012, `auditoria` é particionada por mês (RANGE de `em`), por isso a chave primária
inclui `em`. `auditoria_selo` guarda a cadeia de selos (HMAC) dos blocos de linhas.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComId


class Auditoria(ComId, Base):
    __tablename__ = "auditoria"

    ator: Mapped[str] = mapped_column(String(80), index=True)  # utilizador, operador ou job
    acao: Mapped[str] = mapped_column(String(80))
    entidade: Mapped[str] = mapped_column(String(40))
    entidade_id: Mapped[str] = mapped_column(String(64), index=True)
    antes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    depois: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ip: Mapped[str | None] = mapped_column(INET)
    id_correlacao: Mapped[str | None] = mapped_column(String(64))
    # Chave de partição (0012): tem de estar na chave primária.
    em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True, server_default=func.now()
    )


class AuditoriaSelo(Base):
    """Um bloco selado de linhas de `auditoria` (só de acrescento; ver `domain.py`)."""

    __tablename__ = "auditoria_selo"
    __table_args__ = (
        UniqueConstraint("id_fim"),
        CheckConstraint("numero >= 1", name="numero_positivo"),
        CheckConstraint("id_inicio <= id_fim", name="intervalo"),
        CheckConstraint("n_linhas >= 1", name="n_linhas"),
        CheckConstraint(
            "octet_length(hash_bloco) = 32 AND octet_length(hash_anterior) = 32"
            " AND octet_length(hash_encadeado) = 32",
            name="hashes_sha256",
        ),
    )

    numero: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    id_inicio: Mapped[uuid.UUID] = mapped_column(Uuid)
    id_fim: Mapped[uuid.UUID] = mapped_column(Uuid)
    n_linhas: Mapped[int] = mapped_column(Integer)
    hash_bloco: Mapped[bytes] = mapped_column(LargeBinary)
    hash_anterior: Mapped[bytes] = mapped_column(LargeBinary)
    hash_encadeado: Mapped[bytes] = mapped_column(LargeBinary)
    chave_id: Mapped[str] = mapped_column(String(16))
    versao_formato: Mapped[int] = mapped_column(SmallInteger)
    selado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
