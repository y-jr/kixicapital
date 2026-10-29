import uuid

from sqlalchemy import ForeignKey, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Notificacao(ComId, ComDatas, Base):
    __tablename__ = "notificacao"

    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"), index=True)
    canal: Mapped[str] = mapped_column(String(10))  # sms | email | push
    modelo: Mapped[str] = mapped_column(String(60))
    estado: Mapped[str] = mapped_column(String(12), default="pendente")
    tentativas: Mapped[int] = mapped_column(SmallInteger, default=0)
