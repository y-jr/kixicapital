import uuid
from datetime import date, datetime

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    DateTime,
    ForeignKey,
    SmallInteger,
    String,
    Uuid,
    text,
)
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
        # RF-ORD-01: a partir do sorteio, a semente, a data de fecho e a ordem ficam gravadas
        # (e imutáveis, por trigger da migração 0006).
        CheckConstraint(
            "estado NOT IN ('ordem_definida', 'ativa', 'suspensa', 'concluida')"
            " OR (semente_sorteio IS NOT NULL AND fechada_em IS NOT NULL"
            " AND ordem_sorteio IS NOT NULL AND ordem_definida_em IS NOT NULL)",
            name="ordem_com_sorteio",
        ),
        CheckConstraint(
            "estado NOT IN ('ativa', 'suspensa', 'concluida') OR ativada_em IS NOT NULL",
            name="ativa_com_data",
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
    # Regra 6.4: semente = SHA-256(referência | data de fecho). A data de fecho é o dia em
    # que a última vaga é aprovada (a confirmar).
    semente_sorteio: Mapped[str | None] = mapped_column(String(64))
    fechada_em: Mapped[date | None]
    # Ids das participações pela ordem do sorteio (O04, "Reproduzir sorteio").
    ordem_sorteio: Mapped[list[uuid.UUID] | None] = mapped_column(ARRAY(Uuid))
    ordem_definida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ativada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
