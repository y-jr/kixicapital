import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Banco(ComId, ComDatas, Base):
    __tablename__ = "banco"

    codigo: Mapped[str] = mapped_column(String(10), unique=True)
    nome: Mapped[str] = mapped_column(String(120))
    dia_processamento_salarios: Mapped[int] = mapped_column(SmallInteger)
    custodia_flg: Mapped[bool] = mapped_column(default=False)  # banco de custódia do FLG
    ativo: Mapped[bool] = mapped_column(default=True)


class ValidacaoBancaria(ComId, ComDatas, Base):
    __tablename__ = "validacao_bancaria"

    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"))
    banco_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"))
    estado: Mapped[str] = mapped_column(String(20), default="pendente")
    salario_validado: Mapped[int | None]  # cêntimos
    motivo: Mapped[str | None] = mapped_column(String(500))
    validado_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    validado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expira_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # RF-ONB-04
