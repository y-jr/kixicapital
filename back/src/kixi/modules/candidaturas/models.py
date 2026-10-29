import uuid
from datetime import datetime

from sqlalchemy import ARRAY, DateTime, ForeignKey, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Participacao(ComId, ComDatas, Base):
    __tablename__ = "participacao"
    __table_args__ = (
        UniqueConstraint("kixikila_id", "utilizador_id"),
        UniqueConstraint("kixikila_id", "posicao"),
    )

    kixikila_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("kixikila.id"))
    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"))
    banco_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"))
    # submetida | em_analise | aprovada | rejeitada | expirada | desistencia
    # | mandato_aceite | ativa | concluida
    estado: Mapped[str] = mapped_column(String(20), default="submetida")
    preferencias: Mapped[list[int]] = mapped_column(ARRAY(SmallInteger))
    posicao: Mapped[int | None] = mapped_column(SmallInteger)
    analise_ate: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # RF-CAN-05
    decidido_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    motivo: Mapped[str | None] = mapped_column(String(500))
    mandato_aceite_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReservaCapacidade(ComId, ComDatas, Base):
    """Capacidade reservada ao submeter (RF-CAN-03); libertada se rejeitada/expirada/desistência."""

    __tablename__ = "reserva_capacidade"

    participacao_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("participacao.id"), unique=True)
    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"), index=True)
    valor: Mapped[int]  # cêntimos por mês
    # reservada | ativa | libertada
    estado: Mapped[str] = mapped_column(String(12), default="reservada")
