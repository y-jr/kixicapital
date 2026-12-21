import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class PropostaAdmin(ComId, ComDatas, Base):
    """Uma alteração a operadores ou bancos à espera de um segundo operador Kixi (0016).

    Os dados nunca mudam; só a decisão (pendente -> aprovada | rejeitada | cancelada), uma
    vez. O trigger `proposta_admin_proteger` e os CHECKs garantem-no na BD.
    """

    __tablename__ = "proposta_admin"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('pendente', 'cancelada') OR decidido_por <> proposto_por",
            name="quatro_olhos",
        ),
        CheckConstraint(
            "estado IN ('pendente', 'cancelada') OR alvo_id IS NULL OR decidido_por <> alvo_id",
            name="alvo_nao_decide",
        ),
        # Uma só proposta pendente por operador ou banco, por e-mail de operador novo e por
        # código de banco novo.
        Index(
            "ux_proposta_admin_alvo_pendente",
            "alvo_id",
            unique=True,
            postgresql_where=text("estado = 'pendente' AND alvo_id IS NOT NULL"),
        ),
        Index(
            "ux_proposta_admin_email_pendente",
            text("lower(dados->>'email')"),
            unique=True,
            postgresql_where=text("estado = 'pendente' AND tipo = 'criar_operador'"),
        ),
        Index(
            "ux_proposta_admin_codigo_pendente",
            text("upper(dados->>'codigo')"),
            unique=True,
            postgresql_where=text("estado = 'pendente' AND tipo = 'criar_banco'"),
        ),
        Index("ix_proposta_admin_estado_criado", "estado", "criado_em"),
    )

    tipo: Mapped[str] = mapped_column(String(30))
    alvo_id: Mapped[uuid.UUID | None]
    dados: Mapped[dict[str, Any]] = mapped_column(JSONB)
    motivo: Mapped[str] = mapped_column(String(500))
    estado: Mapped[str] = mapped_column(String(12), default="pendente", server_default="pendente")
    proposto_por: Mapped[uuid.UUID] = mapped_column(ForeignKey("operador.id"))
    decidido_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    decidido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    nota_decisao: Mapped[str | None] = mapped_column(String(500))
