"""Auditoria só de acrescento (RF-BKO-06, RNF-12). Sem dados pessoais em claro (RNF-13)."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, String, func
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
    em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
