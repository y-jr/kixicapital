import uuid
from datetime import datetime

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from kixi.core.db import Base, ComDatas, ComId

# Estados em que a participação ocupa vaga e capacidade (regra 6.3).
ESTADOS_VIVOS = ("em_analise", "aprovada", "mandato_aceite", "ativa")


class Participacao(ComId, ComDatas, Base):
    """Candidatura e, depois de aprovada, participação na kixikila (RF-CAN, secção 4).

    em_analise -> aprovada | rejeitada | expirada | desistencia | cancelada;
    aprovada -> mandato_aceite -> ativa -> concluida (S3 e seguintes).
    """

    __tablename__ = "participacao"
    __table_args__ = (
        UniqueConstraint("kixikila_id", "posicao"),
        # Alvo da FK composta da reserva: a reserva é sempre do dono da participação.
        UniqueConstraint("id", "utilizador_id", name="uq_participacao_id_utilizador_id"),
        # Alvo da FK composta da contribuição (S4): o banco da contribuição é o da participação.
        UniqueConstraint("id", "banco_id", name="uq_participacao_id_banco_id"),
        # Uma só participação viva por pessoa e kixikila; depois de rejeitada ou desistida
        # pode candidatar-se outra vez.
        Index(
            "ux_participacao_viva",
            "kixikila_id",
            "utilizador_id",
            unique=True,
            postgresql_where=text(
                "estado IN ('em_analise', 'aprovada', 'mandato_aceite', 'ativa')"
            ),
        ),
        CheckConstraint("cardinality(preferencias) >= 1", name="preferencias"),
        CheckConstraint("posicao IS NULL OR posicao BETWEEN 1 AND 12", name="posicao"),
        # RF-CAN-04: rejeitada sempre com motivo e com quem decidiu.
        CheckConstraint(
            "estado <> 'rejeitada' OR (motivo_codigo IS NOT NULL AND decidido_por IS NOT NULL)",
            name="rejeitada_com_motivo",
        ),
        CheckConstraint(
            "estado NOT IN ('aprovada', 'mandato_aceite', 'ativa', 'concluida')"
            " OR (decidido_por IS NOT NULL AND decidido_em IS NOT NULL)",
            name="aprovada_com_autor",
        ),
        # RF-CAN-07: o mandato fica com a data, a versão do texto e a posição que aceitou.
        CheckConstraint(
            "estado NOT IN ('mandato_aceite', 'ativa', 'concluida')"
            " OR (mandato_aceite_em IS NOT NULL AND mandato_versao IS NOT NULL"
            " AND mandato_texto_sha256 IS NOT NULL AND posicao IS NOT NULL"
            " AND conta_bancaria_id IS NOT NULL)",
            name="mandato_completo",
        ),
        CheckConstraint(
            "estado IN ('em_analise', 'aprovada', 'rejeitada', 'expirada', 'desistencia',"
            " 'cancelada', 'mandato_aceite', 'ativa', 'concluida')",
            name="estado_valido",
        ),
    )

    kixikila_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("kixikila.id"), index=True)
    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"), index=True)
    # O banco do participante, que analisa a candidatura (RF-CAN-04), não o banco criador.
    banco_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("banco.id"), index=True)
    estado: Mapped[str] = mapped_column(String(20), default="em_analise")
    preferencias: Mapped[list[int]] = mapped_column(ARRAY(SmallInteger))
    posicao: Mapped[int | None] = mapped_column(SmallInteger)
    analise_ate: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # RF-CAN-05
    decidido_por: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operador.id"))
    decidido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # B06: motivo da rejeição (parametros_ordem().motivos_rejeicao) e mensagem para o cliente.
    motivo_codigo: Mapped[str | None] = mapped_column(String(40))
    motivo: Mapped[str | None] = mapped_column(String(500))
    mandato_aceite_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mandato_versao: Mapped[str | None] = mapped_column(String(20))
    # SHA-256 do texto exato que foi mostrado e aceite (prova do que se autorizou).
    mandato_texto_sha256: Mapped[str | None] = mapped_column(String(64))
    # M2 (S4): a conta que o mandato autoriza a debitar (a principal no momento da aceitação,
    # a mesma que aparece no texto). A cobrança e o pagamento usam esta, não a principal atual.
    conta_bancaria_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conta_bancaria.id"))
    # RNF-11: repetir o pedido com a mesma chave devolve a mesma candidatura. Guarda-se o
    # SHA-256 de "<utilizador>:<chave>" (tamanho fixo; a chave do cliente não fica em claro).
    chave_idempotencia: Mapped[str] = mapped_column(String(64), unique=True)


class ReservaCapacidade(ComId, ComDatas, Base):
    """Capacidade reservada ao submeter (RF-CAN-03); libertada se rejeitada/expirada/desistência."""

    __tablename__ = "reserva_capacidade"
    __table_args__ = (
        ForeignKeyConstraint(
            ["participacao_id", "utilizador_id"],
            ["participacao.id", "participacao.utilizador_id"],
            name="fk_reserva_capacidade_participacao_dono",
        ),
        CheckConstraint("valor > 0", name="valor"),
        CheckConstraint("estado IN ('reservada', 'ativa', 'libertada')", name="estado_valido"),
    )

    participacao_id: Mapped[uuid.UUID] = mapped_column(unique=True)
    utilizador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("utilizador.id"), index=True)
    valor: Mapped[int]  # cêntimos por mês
    estado: Mapped[str] = mapped_column(String(12), default="reservada")
