import uuid
from datetime import date
from typing import Any

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Parametro(ComId, ComDatas, Base):
    """Taxas, limites, prazos, níveis e feriados, versionados (RF-BKO-03)."""

    __tablename__ = "parametro"
    __table_args__ = (UniqueConstraint("chave", "versao"),)

    chave: Mapped[str] = mapped_column(String(80))
    versao: Mapped[int]
    valor: Mapped[Any] = mapped_column(JSONB)
    vigente_desde: Mapped[date]
    proposto_por: Mapped[uuid.UUID] = mapped_column(ForeignKey("operador.id"))
    aprovado_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
