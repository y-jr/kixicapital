import uuid
from datetime import date

from sqlalchemy import CheckConstraint, ForeignKey, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId


class Kixikila(ComId, ComDatas, Base):
    """Grupo de poupança rotativa (RF-MKT-01). O limite de participantes (2 a 6) vem dos
    parâmetros e é verificado no serviço (regra 8); a BD só garante o mínimo estrutural."""

    __tablename__ = "kixikila"
    __table_args__ = (
        CheckConstraint("participantes >= 2", name="participantes"),
        CheckConstraint("contribuicao_mensal > 0", name="contribuicao"),
        CheckConstraint("candidaturas_ate < data_inicio", name="prazo_antes_do_inicio"),
        CheckConstraint("dia_liquidacao BETWEEN 1 AND 28", name="dia_liquidacao"),
        # RF-MKT-02 e regra 6: quem cria não publica.
        CheckConstraint(
            "publicada_por IS NULL OR publicada_por <> criada_por", name="quatro_olhos"
        ),
        # Publicada (ou depois) sempre com quem publicou; cancelada sempre com quem cancelou.
        CheckConstraint(
            "estado IN ('rascunho', 'cancelada') OR publicada_por IS NOT NULL",
            name="publicada_com_autor",
        ),
        CheckConstraint(
            "(estado = 'cancelada') = (cancelada_por IS NOT NULL)", name="cancelada_com_autor"
        ),
        CheckConstraint(
            "estado IN ('rascunho', 'publicada', 'completa', 'ordem_definida', 'ativa',"
            " 'suspensa', 'concluida', 'cancelada')",
            name="estado_valido",
        ),
    )

    # K-1029: gerada pela BD (sequência da migração 0005).
    referencia: Mapped[str] = mapped_column(
        String(12),
        unique=True,
        server_default=text("'K-' || nextval('kixikila_referencia_seq')"),
    )
    banco_criador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"))
    nivel: Mapped[str] = mapped_column(String(12))
    contribuicao_mensal: Mapped[int]  # cêntimos
    participantes: Mapped[int] = mapped_column(SmallInteger)
    data_inicio: Mapped[date]
    candidaturas_ate: Mapped[date]
    dia_liquidacao: Mapped[int] = mapped_column(SmallInteger)  # D0 do mês (regra 6.2)
    estado: Mapped[str] = mapped_column(String(20), default="rascunho", index=True)
    # Versão dos parâmetros financeiros gravada na criação; a confirmar se deve ser a da
    # ativação (secção 6).
    parametros_versao: Mapped[int]
    criada_por: Mapped[uuid.UUID] = mapped_column(ForeignKey("operador.id"))
    publicada_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    cancelada_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    motivo_cancelamento: Mapped[str | None] = mapped_column(String(500))
    semente_sorteio: Mapped[str | None] = mapped_column(String(64))
