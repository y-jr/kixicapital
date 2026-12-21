import uuid
from datetime import date
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Parametro(ComId, ComDatas, Base):
    """Taxas, limites, prazos, níveis e feriados, versionados (RF-BKO-03).

    Uma versão aprovada é imutável: a migração inicial cria um trigger que recusa UPDATE
    e DELETE quando `aprovado_por` está preenchido. Mudar um valor é criar uma versão nova.
    """

    __tablename__ = "parametro"
    __table_args__ = (
        UniqueConstraint("chave", "versao"),
        # Quatro olhos (regra 6): quem propõe não aprova.
        CheckConstraint(
            "aprovado_por IS NULL OR aprovado_por <> proposto_por",
            name="quatro_olhos",
        ),
    )

    chave: Mapped[str] = mapped_column(String(80))
    versao: Mapped[int]
    valor: Mapped[Any] = mapped_column(JSONB)
    vigente_desde: Mapped[date]
    proposto_por: Mapped[uuid.UUID] = mapped_column(ForeignKey("operador.id"))
    aprovado_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    # O motivo da proposta (mockup O10, 0016); imutável como o resto da versão.
    justificacao: Mapped[str] = mapped_column(String(500), default="", server_default="")
