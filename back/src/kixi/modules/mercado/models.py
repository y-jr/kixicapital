import uuid
from datetime import date

from sqlalchemy import CheckConstraint, ForeignKey, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Kixikila(ComId, ComDatas, Base):
    __tablename__ = "kixikila"
    __table_args__ = (
        CheckConstraint("participantes BETWEEN 2 AND 6", name="ck_kixikila_participantes"),
        CheckConstraint("contribuicao_mensal > 0", name="ck_kixikila_contribuicao"),
    )

    referencia: Mapped[str] = mapped_column(String(12), unique=True)  # ex.: K-1029
    banco_criador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"))
    nivel: Mapped[str] = mapped_column(String(12))
    contribuicao_mensal: Mapped[int]  # cêntimos
    participantes: Mapped[int] = mapped_column(SmallInteger)
    data_inicio: Mapped[date]
    candidaturas_ate: Mapped[date]
    dia_liquidacao: Mapped[int] = mapped_column(SmallInteger)  # D0 do mês
    # rascunho | publicada | completa | ordem_definida | ativa | suspensa | concluida | cancelada
    estado: Mapped[str] = mapped_column(String(20), default="rascunho")
    parametros_versao: Mapped[int]
    criada_por: Mapped[uuid.UUID] = mapped_column(ForeignKey("operador.id"))
    publicada_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    semente_sorteio: Mapped[str | None] = mapped_column(String(64))
