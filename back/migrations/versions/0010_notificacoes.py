"""Notificações (RF-NOT-01 a 03, Lei 22/11).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-01

- `notificacao`: outbox transacional (gravada na transação do evento, enviada pelo worker
  depois do commit) e caixa da app (`inapp`). Chave única (evento, referência,
  destinatário, canal): repetir um evento ou um job não duplica. Só o modelo, ids e
  parâmetros não pessoais; o texto compõe-se no envio. Um destinatário só (participante
  ou operador), coerente com `destinatario`; `lida_em` só na caixa.
- `preferencias_notificacao` (ecrã 16): uma linha por participante, só com o que se pode
  desligar.
- `dispositivo`: token de push cifrado (AES-256-GCM) e o seu HMAC, único.
- Auditoria em todas (trigger `kixi_auditar`, ENABLE ALWAYS); o token cifrado e o hash
  ficam omitidos pelo filtro de dados pessoais.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_TABELAS = ("notificacao", "preferencias_notificacao", "dispositivo")


def _datas() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    ]


def _auditar(tabela: str) -> None:
    op.execute(
        f"CREATE TRIGGER trg_{tabela}_auditoria AFTER INSERT OR UPDATE OR DELETE ON {tabela}"
        " FOR EACH ROW EXECUTE FUNCTION kixi_auditar()"
    )
    op.execute(
        f"CREATE TRIGGER trg_{tabela}_auditoria_truncate AFTER TRUNCATE ON {tabela}"
        " FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()"
    )
    op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER trg_{tabela}_auditoria")
    op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER trg_{tabela}_auditoria_truncate")


def upgrade() -> None:
    op.create_table(
        "notificacao",
        sa.Column("utilizador_id", sa.Uuid(), nullable=True),
        sa.Column("operador_id", sa.Uuid(), nullable=True),
        sa.Column("destinatario", sa.String(length=40), nullable=False),
        sa.Column("canal", sa.String(length=10), nullable=False),
        sa.Column("evento", sa.String(length=60), nullable=False),
        sa.Column("referencia", sa.String(length=120), nullable=False),
        sa.Column("categoria", sa.String(length=20), nullable=False),
        sa.Column("obrigatoria", sa.Boolean(), nullable=False),
        sa.Column("parametros", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("estado", sa.String(length=12), nullable=False),
        sa.Column("tentativas", sa.SmallInteger(), nullable=False),
        sa.Column("proxima_tentativa_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("enviada_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("erro", sa.String(length=60), nullable=True),
        sa.Column("lida_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_datas(),
        sa.CheckConstraint(
            "canal IN ('sms', 'email', 'push', 'inapp')", name=op.f("ck_notificacao_canal")
        ),
        sa.CheckConstraint(
            "estado IN ('pendente', 'enviada', 'falhou')",
            name=op.f("ck_notificacao_estado_valido"),
        ),
        sa.CheckConstraint(
            "(utilizador_id IS NULL) <> (operador_id IS NULL)",
            name=op.f("ck_notificacao_um_destinatario"),
        ),
        sa.CheckConstraint(
            "destinatario = CASE WHEN utilizador_id IS NOT NULL"
            " THEN 'u:' || utilizador_id::text ELSE 'o:' || operador_id::text END",
            name=op.f("ck_notificacao_destinatario_coerente"),
        ),
        sa.CheckConstraint(
            "canal = 'inapp' OR lida_em IS NULL", name=op.f("ck_notificacao_lida_so_na_caixa")
        ),
        sa.CheckConstraint(
            "canal <> 'inapp' OR utilizador_id IS NOT NULL",
            name=op.f("ck_notificacao_caixa_do_participante"),
        ),
        sa.CheckConstraint("tentativas BETWEEN 0 AND 20", name=op.f("ck_notificacao_tentativas")),
        sa.CheckConstraint(
            "estado <> 'enviada' OR enviada_em IS NOT NULL",
            name=op.f("ck_notificacao_enviada_com_data"),
        ),
        sa.ForeignKeyConstraint(
            ["operador_id"], ["operador.id"], name=op.f("fk_notificacao_operador_id_operador")
        ),
        sa.ForeignKeyConstraint(
            ["utilizador_id"],
            ["utilizador.id"],
            name=op.f("fk_notificacao_utilizador_id_utilizador"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notificacao")),
        sa.UniqueConstraint(
            "evento",
            "referencia",
            "destinatario",
            "canal",
            name=op.f("uq_notificacao_evento_referencia_destinatario_canal"),
        ),
    )
    op.create_index(
        "ix_notificacao_por_enviar",
        "notificacao",
        ["proxima_tentativa_em"],
        unique=False,
        postgresql_where=sa.text("estado = 'pendente'"),
    )
    op.create_index(
        "ix_notificacao_caixa",
        "notificacao",
        ["utilizador_id", "id"],
        unique=False,
        postgresql_where=sa.text("canal = 'inapp'"),
    )
    op.create_index("ix_notificacao_criado_em", "notificacao", ["criado_em"], unique=False)

    op.create_table(
        "preferencias_notificacao",
        sa.Column("utilizador_id", sa.Uuid(), nullable=False),
        sa.Column("sms_debitos_recebimentos", sa.Boolean(), nullable=False),
        sa.Column("novas_kixikilas", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_datas(),
        sa.ForeignKeyConstraint(
            ["utilizador_id"],
            ["utilizador.id"],
            name=op.f("fk_preferencias_notificacao_utilizador_id_utilizador"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_preferencias_notificacao")),
        sa.UniqueConstraint(
            "utilizador_id", name=op.f("uq_preferencias_notificacao_utilizador_id")
        ),
    )

    op.create_table(
        "dispositivo",
        sa.Column("utilizador_id", sa.Uuid(), nullable=False),
        sa.Column("plataforma", sa.String(length=10), nullable=False),
        sa.Column("token_cifrado", sa.LargeBinary(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_datas(),
        sa.CheckConstraint(
            "plataforma IN ('android', 'ios')", name=op.f("ck_dispositivo_plataforma")
        ),
        sa.ForeignKeyConstraint(
            ["utilizador_id"],
            ["utilizador.id"],
            name=op.f("fk_dispositivo_utilizador_id_utilizador"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dispositivo")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_dispositivo_token_hash")),
    )
    op.create_index(
        op.f("ix_dispositivo_utilizador_id"), "dispositivo", ["utilizador_id"], unique=False
    )

    for tabela in _TABELAS:
        _auditar(tabela)


def downgrade() -> None:
    for tabela in reversed(_TABELAS):
        op.drop_table(tabela)
