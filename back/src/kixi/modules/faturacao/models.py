import uuid

from sqlalchemy import ForeignKey, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class TaxaAnual(ComId, ComDatas, Base):
    __tablename__ = "taxa_anual"
    __table_args__ = (UniqueConstraint("utilizador_id", "ano"),)

    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"))
    ano: Mapped[int] = mapped_column(SmallInteger)
    valor: Mapped[int]  # cêntimos
    estado: Mapped[str] = mapped_column(String(20), default="pendente")  # pendente|paga|falhou
    instrucao_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("instrucao.id"))
