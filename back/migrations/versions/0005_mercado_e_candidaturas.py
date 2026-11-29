"""Mercado e candidaturas (S2, RF-MKT-01 a 06, RF-CAN-01 a 03 e 06).

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29

- `kixikila`: referência gerada por sequência; quatro olhos na publicação (CHECK);
  prazo de candidaturas antes do início; dia de liquidação 1–28.
- `participacao`: uma só participação viva por pessoa e kixikila (índice parcial), para
  se poder voltar a candidatar depois de rejeitado ou de desistir; chave de idempotência.
- `reserva_capacidade`: a capacidade reservada ao submeter (regra 6.3), sempre do dono da
  participação (FK composta).
- Auditoria nas três tabelas (ver 0002).
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABELAS = ("kixikila", "participacao", "reserva_capacidade")


def upgrade() -> None:
    # Referências K-1001, K-1002... (RF-MKT-01).
    op.execute("CREATE SEQUENCE kixikila_referencia_seq START 1001")
    op.create_table(
        "kixikila",
        sa.Column(
            "referencia",
            sa.String(length=12),
            server_default=sa.text("'K-' || nextval('kixikila_referencia_seq')"),
            nullable=False,
        ),
        sa.Column("banco_criador_id", sa.Uuid(), nullable=False),
        sa.Column("nivel", sa.String(length=12), nullable=False),
        sa.Column("contribuicao_mensal", sa.BigInteger(), nullable=False),
        sa.Column("participantes", sa.SmallInteger(), nullable=False),
        sa.Column("data_inicio", sa.Date(), nullable=False),
        sa.Column("candidaturas_ate", sa.Date(), nullable=False),
        sa.Column("dia_liquidacao", sa.SmallInteger(), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("parametros_versao", sa.BigInteger(), nullable=False),
        sa.Column("criada_por", sa.Uuid(), nullable=False),
        sa.Column("publicada_por", sa.Uuid(), nullable=True),
        sa.Column("cancelada_por", sa.Uuid(), nullable=True),
        sa.Column("motivo_cancelamento", sa.String(length=500), nullable=True),
        sa.Column("semente_sorteio", sa.String(length=64), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(estado = 'cancelada') = (cancelada_por IS NOT NULL)",
            name=op.f("ck_kixikila_cancelada_com_autor"),
        ),
        sa.CheckConstraint(
            "estado IN ('rascunho', 'cancelada') OR publicada_por IS NOT NULL",
            name=op.f("ck_kixikila_publicada_com_autor"),
        ),
        sa.CheckConstraint(
            "estado IN ('rascunho', 'publicada', 'completa', 'ordem_definida', 'ativa',"
            " 'suspensa', 'concluida', 'cancelada')",
            name=op.f("ck_kixikila_estado_valido"),
        ),
        sa.CheckConstraint(
            "candidaturas_ate < data_inicio", name=op.f("ck_kixikila_prazo_antes_do_inicio")
        ),
        sa.CheckConstraint("contribuicao_mensal > 0", name=op.f("ck_kixikila_contribuicao")),
        sa.CheckConstraint(
            "dia_liquidacao BETWEEN 1 AND 28", name=op.f("ck_kixikila_dia_liquidacao")
        ),
        sa.CheckConstraint("participantes >= 2", name=op.f("ck_kixikila_participantes")),
        sa.CheckConstraint(
            "publicada_por IS NULL OR publicada_por <> criada_por",
            name=op.f("ck_kixikila_quatro_olhos"),
        ),
        sa.ForeignKeyConstraint(
            ["banco_criador_id"], ["banco.id"], name=op.f("fk_kixikila_banco_criador_id_banco")
        ),
        sa.ForeignKeyConstraint(
            ["cancelada_por"], ["operador.id"], name=op.f("fk_kixikila_cancelada_por_operador")
        ),
        sa.ForeignKeyConstraint(
            ["criada_por"], ["operador.id"], name=op.f("fk_kixikila_criada_por_operador")
        ),
        sa.ForeignKeyConstraint(
            ["publicada_por"], ["operador.id"], name=op.f("fk_kixikila_publicada_por_operador")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kixikila")),
        sa.UniqueConstraint("referencia", name=op.f("uq_kixikila_referencia")),
    )
    op.create_index(op.f("ix_kixikila_estado"), "kixikila", ["estado"], unique=False)
    op.create_table(
        "participacao",
        sa.Column("kixikila_id", sa.Uuid(), nullable=False),
        sa.Column("utilizador_id", sa.Uuid(), nullable=False),
        sa.Column("banco_id", sa.Uuid(), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("preferencias", sa.ARRAY(sa.SmallInteger()), nullable=False),
        sa.Column("posicao", sa.SmallInteger(), nullable=True),
        sa.Column("analise_ate", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decidido_por", sa.Uuid(), nullable=True),
        sa.Column("motivo", sa.String(length=500), nullable=True),
        sa.Column("mandato_aceite_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("chave_idempotencia", sa.String(length=64), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "estado IN ('em_analise', 'aprovada', 'rejeitada', 'expirada', 'desistencia',"
            " 'cancelada', 'mandato_aceite', 'ativa', 'concluida')",
            name=op.f("ck_participacao_estado_valido"),
        ),
        sa.CheckConstraint(
            "cardinality(preferencias) >= 1", name=op.f("ck_participacao_preferencias")
        ),
        sa.ForeignKeyConstraint(
            ["banco_id"], ["banco.id"], name=op.f("fk_participacao_banco_id_banco")
        ),
        sa.ForeignKeyConstraint(
            ["decidido_por"], ["operador.id"], name=op.f("fk_participacao_decidido_por_operador")
        ),
        sa.ForeignKeyConstraint(
            ["kixikila_id"], ["kixikila.id"], name=op.f("fk_participacao_kixikila_id_kixikila")
        ),
        sa.ForeignKeyConstraint(
            ["utilizador_id"],
            ["utilizador.id"],
            name=op.f("fk_participacao_utilizador_id_utilizador"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_participacao")),
        sa.UniqueConstraint("chave_idempotencia", name=op.f("uq_participacao_chave_idempotencia")),
        sa.UniqueConstraint("id", "utilizador_id", name="uq_participacao_id_utilizador_id"),
        sa.UniqueConstraint(
            "kixikila_id", "posicao", name=op.f("uq_participacao_kixikila_id_posicao")
        ),
    )
    op.create_index(op.f("ix_participacao_banco_id"), "participacao", ["banco_id"], unique=False)
    op.create_index(
        op.f("ix_participacao_kixikila_id"), "participacao", ["kixikila_id"], unique=False
    )
    op.create_index(
        op.f("ix_participacao_utilizador_id"), "participacao", ["utilizador_id"], unique=False
    )
    op.create_index(
        "ux_participacao_viva",
        "participacao",
        ["kixikila_id", "utilizador_id"],
        unique=True,
        postgresql_where=sa.text("estado IN ('em_analise', 'aprovada', 'mandato_aceite', 'ativa')"),
    )
    op.create_table(
        "reserva_capacidade",
        sa.Column("participacao_id", sa.Uuid(), nullable=False),
        sa.Column("utilizador_id", sa.Uuid(), nullable=False),
        sa.Column("valor", sa.BigInteger(), nullable=False),
        sa.Column("estado", sa.String(length=12), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "estado IN ('reservada', 'ativa', 'libertada')",
            name=op.f("ck_reserva_capacidade_estado_valido"),
        ),
        sa.CheckConstraint("valor > 0", name=op.f("ck_reserva_capacidade_valor")),
        sa.ForeignKeyConstraint(
            ["participacao_id", "utilizador_id"],
            ["participacao.id", "participacao.utilizador_id"],
            name="fk_reserva_capacidade_participacao_dono",
        ),
        sa.ForeignKeyConstraint(
            ["utilizador_id"],
            ["utilizador.id"],
            name=op.f("fk_reserva_capacidade_utilizador_id_utilizador"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reserva_capacidade")),
        sa.UniqueConstraint("participacao_id", name=op.f("uq_reserva_capacidade_participacao_id")),
    )
    op.create_index(
        op.f("ix_reserva_capacidade_utilizador_id"),
        "reserva_capacidade",
        ["utilizador_id"],
        unique=False,
    )

    for tabela in TABELAS:
        op.execute(
            f"CREATE TRIGGER trg_{tabela}_auditoria AFTER INSERT OR UPDATE OR DELETE"
            f" ON {tabela} FOR EACH ROW EXECUTE FUNCTION kixi_auditar()"
        )
        op.execute(
            f"CREATE TRIGGER trg_{tabela}_auditoria_truncate AFTER TRUNCATE"
            f" ON {tabela} FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()"
        )
        for trigger in (f"trg_{tabela}_auditoria", f"trg_{tabela}_auditoria_truncate"):
            op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER {trigger}")


def downgrade() -> None:
    op.drop_index(op.f("ix_reserva_capacidade_utilizador_id"), table_name="reserva_capacidade")
    op.drop_table("reserva_capacidade")
    op.drop_index(
        "ux_participacao_viva",
        table_name="participacao",
        postgresql_where=sa.text("estado IN ('em_analise', 'aprovada', 'mandato_aceite', 'ativa')"),
    )
    op.drop_index(op.f("ix_participacao_utilizador_id"), table_name="participacao")
    op.drop_index(op.f("ix_participacao_kixikila_id"), table_name="participacao")
    op.drop_index(op.f("ix_participacao_banco_id"), table_name="participacao")
    op.drop_table("participacao")
    op.drop_index(op.f("ix_kixikila_estado"), table_name="kixikila")
    op.drop_table("kixikila")
    op.execute("DROP SEQUENCE kixikila_referencia_seq")
