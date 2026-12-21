import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Banco(ComId, ComDatas, Base):
    __tablename__ = "banco"

    codigo: Mapped[str] = mapped_column(String(10), unique=True)
    nome: Mapped[str] = mapped_column(String(120))
    dia_processamento_salarios: Mapped[int] = mapped_column(SmallInteger)
    custodia_flg: Mapped[bool] = mapped_column(default=False)  # banco de custódia do FLG
    ativo: Mapped[bool] = mapped_column(default=True)

    # Uma só custódia do FLG, também com aprovações em simultâneo (migração 0016).
    __table_args__ = (
        Index(
            "ux_banco_custodia_flg",
            text("(true)"),
            unique=True,
            postgresql_where=text("custodia_flg"),
        ),
    )


class ValidacaoBancaria(ComId, ComDatas, Base):
    """Validação do participante pelo seu banco (RF-ONB-01 a 05).

    pendente -> aprovada | rejeitada. Uma decisão tomada não se altera (trigger da
    migração 0004): a revalidação (RF-ONB-04) cria um pedido novo. Uma aprovada deixa de
    valer em `expira_em` (12 meses).
    """

    __tablename__ = "validacao_bancaria"
    __table_args__ = (
        CheckConstraint("estado IN ('pendente', 'aprovada', 'rejeitada')", name="estado_valido"),
        CheckConstraint(
            "estado <> 'aprovada' OR (salario_validado > 0 AND expira_em IS NOT NULL"
            " AND validado_por IS NOT NULL AND titularidade_confirmada"
            " AND credito_regular)",
            name="aprovada_completa",
        ),
        CheckConstraint(
            "estado <> 'rejeitada' OR (length(btrim(motivo)) > 0 AND validado_por IS NOT NULL)",
            name="rejeitada_com_motivo",
        ),
        # Um só pedido em aberto por participante.
        Index(
            "ux_validacao_bancaria_pendente",
            "utilizador_id",
            unique=True,
            postgresql_where=text("estado = 'pendente'"),
        ),
    )

    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"), index=True)
    banco_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"), index=True)
    conta_bancaria_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conta_bancaria.id"))
    estado: Mapped[str] = mapped_column(String(20), default="pendente")
    prazo_decisao: Mapped[date]  # dias úteis (mockups 06 e B03)
    # RF-ONB-02: o analista confirma no core bancário a titularidade, o salário e o crédito.
    titularidade_confirmada: Mapped[bool | None]
    credito_regular: Mapped[bool | None]
    salario_validado: Mapped[int | None]  # cêntimos; a única fonte da capacidade (RF-ONB-03)
    motivo: Mapped[str | None] = mapped_column(String(500))
    validado_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    validado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expira_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # RF-ONB-04
