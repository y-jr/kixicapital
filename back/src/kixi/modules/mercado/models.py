import uuid
from datetime import date, datetime

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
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
        CheckConstraint("dia_salario BETWEEN 1 AND 31", name="dia_salario"),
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
            " AND ordem_sorteio IS NOT NULL AND ordem_definida_em IS NOT NULL"
            " AND mandatos_ate IS NOT NULL)",
            name="ordem_com_sorteio",
        ),
        # Publicada sempre com o compromisso do segredo do sorteio (regra 6.4).
        CheckConstraint(
            "estado IN ('rascunho', 'cancelada')"
            " OR (compromisso_sorteio IS NOT NULL AND segredo_sorteio_cifrado IS NOT NULL)",
            name="publicada_com_compromisso",
        ),
        CheckConstraint(
            "estado NOT IN ('ativa', 'suspensa', 'concluida') OR ativada_em IS NOT NULL",
            name="ativa_com_data",
        ),
        # RNF-16: páginas do mercado por (data_inicio, id) dentro do estado (migração 0013).
        Index("ix_kixikila_estado_inicio_id", "estado", "data_inicio", "id"),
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
    # D-salário do banco criador, copiado na criação (regra 6.2, questão 4): o D0 de cada mês
    # é este dia + 2 dias úteis. Até ao S3 era o dia de liquidação escolhido pelo operador.
    dia_salario: Mapped[int] = mapped_column(SmallInteger)
    estado: Mapped[str] = mapped_column(String(20), default="rascunho", index=True)
    # Versão dos parâmetros financeiros gravada na criação; a confirmar se deve ser a da
    # ativação (secção 6).
    parametros_versao: Mapped[int]
    criada_por: Mapped[uuid.UUID] = mapped_column(ForeignKey("operador.id"))
    publicada_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    cancelada_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    motivo_cancelamento: Mapped[str | None] = mapped_column(String(500))
    # Regra 6.4 com compromisso e revelação (revisão de segurança S3; a confirmar): na
    # publicação gera-se um segredo aleatório e publica-se o seu SHA-256 (o compromisso).
    # A semente é SHA-256(referência | data de fecho | segredo) e o segredo só é revelado
    # depois do sorteio, no O04. Assim ninguém prevê o sorteio, e todos o podem verificar.
    compromisso_sorteio: Mapped[str | None] = mapped_column(String(64))
    segredo_sorteio_cifrado: Mapped[bytes | None] = mapped_column(LargeBinary)
    semente_sorteio: Mapped[str | None] = mapped_column(String(64))
    fechada_em: Mapped[date | None]
    # Ids das participações pela ordem do sorteio (O04, "Reproduzir sorteio").
    ordem_sorteio: Mapped[list[uuid.UUID] | None] = mapped_column(ARRAY(Uuid))
    ordem_definida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Prazo para os mandatos (RF-CAN-07); passado, o operador pode cancelar.
    mandatos_ate: Mapped[date | None]
    motivo_adiamento: Mapped[str | None] = mapped_column(String(500))  # RF-ORD-04
    ativada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
