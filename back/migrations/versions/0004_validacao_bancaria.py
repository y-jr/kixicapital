"""Validação bancária do participante (S1, RF-ONB-01 a 05, RF-BKO-01).

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29

- `validacao_bancaria`: um pedido por participante e banco; pendente -> aprovada |
  rejeitada. Uma só pendente por participante (índice parcial único).
- CHECKs: a aprovada tem salário > 0, validade, titularidade e crédito confirmados e quem
  decidiu; a rejeitada tem motivo (RF-BKO-01, RF-ONB-05).
- Trigger: a decisão é imutável; auditoria como nas outras tabelas (0002).
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "validacao_bancaria",
        sa.Column("utilizador_id", sa.Uuid(), nullable=False),
        sa.Column("banco_id", sa.Uuid(), nullable=False),
        sa.Column("conta_bancaria_id", sa.Uuid(), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("prazo_decisao", sa.Date(), nullable=False),
        sa.Column("titularidade_confirmada", sa.Boolean(), nullable=True),
        sa.Column("credito_regular", sa.Boolean(), nullable=True),
        sa.Column("salario_validado", sa.BigInteger(), nullable=True),
        sa.Column("motivo", sa.String(length=500), nullable=True),
        sa.Column("validado_por", sa.Uuid(), nullable=True),
        sa.Column("validado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=True),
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
            "estado <> 'aprovada' OR (salario_validado > 0 AND expira_em IS NOT NULL"
            " AND validado_por IS NOT NULL AND titularidade_confirmada"
            " AND credito_regular)",
            name=op.f("ck_validacao_bancaria_aprovada_completa"),
        ),
        sa.CheckConstraint(
            "estado <> 'rejeitada' OR (length(btrim(motivo)) > 0 AND validado_por IS NOT NULL)",
            name=op.f("ck_validacao_bancaria_rejeitada_com_motivo"),
        ),
        sa.CheckConstraint(
            "estado IN ('pendente', 'aprovada', 'rejeitada')",
            name=op.f("ck_validacao_bancaria_estado_valido"),
        ),
        sa.ForeignKeyConstraint(
            ["banco_id"], ["banco.id"], name=op.f("fk_validacao_bancaria_banco_id_banco")
        ),
        sa.ForeignKeyConstraint(
            ["conta_bancaria_id"],
            ["conta_bancaria.id"],
            name=op.f("fk_validacao_bancaria_conta_bancaria_id_conta_bancaria"),
        ),
        sa.ForeignKeyConstraint(
            ["utilizador_id"],
            ["utilizador.id"],
            name=op.f("fk_validacao_bancaria_utilizador_id_utilizador"),
        ),
        sa.ForeignKeyConstraint(
            ["validado_por"],
            ["operador.id"],
            name=op.f("fk_validacao_bancaria_validado_por_operador"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_validacao_bancaria")),
    )
    op.create_index(
        op.f("ix_validacao_bancaria_banco_id"), "validacao_bancaria", ["banco_id"], unique=False
    )
    op.create_index(
        op.f("ix_validacao_bancaria_utilizador_id"),
        "validacao_bancaria",
        ["utilizador_id"],
        unique=False,
    )
    op.create_index(
        "ux_validacao_bancaria_pendente",
        "validacao_bancaria",
        ["utilizador_id"],
        unique=True,
        postgresql_where=sa.text("estado = 'pendente'"),
    )

    # Uma decisão tomada é definitiva: a revalidação cria um pedido novo (RF-ONB-04).
    op.execute(
        """
        CREATE FUNCTION validacao_decidida_imutavel() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, public, pg_temp AS $$
        BEGIN
            IF OLD.estado <> 'pendente' THEN
                RAISE EXCEPTION 'a validação % já foi decidida (%) e é imutável',
                    OLD.id, OLD.estado
                    USING ERRCODE = 'integrity_constraint_violation',
                          HINT = 'pedir uma revalidação';
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER trg_validacao_bancaria_decidida BEFORE UPDATE OR DELETE"
        " ON validacao_bancaria FOR EACH ROW EXECUTE FUNCTION validacao_decidida_imutavel()"
    )
    # Auditoria (ver 0002).
    op.execute(
        "CREATE TRIGGER trg_validacao_bancaria_auditoria AFTER INSERT OR UPDATE OR DELETE"
        " ON validacao_bancaria FOR EACH ROW EXECUTE FUNCTION kixi_auditar()"
    )
    op.execute(
        "CREATE TRIGGER trg_validacao_bancaria_auditoria_truncate AFTER TRUNCATE"
        " ON validacao_bancaria FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()"
    )
    for trigger in (
        "trg_validacao_bancaria_decidida",
        "trg_validacao_bancaria_auditoria",
        "trg_validacao_bancaria_auditoria_truncate",
    ):
        op.execute(f"ALTER TABLE validacao_bancaria ENABLE ALWAYS TRIGGER {trigger}")


def downgrade() -> None:
    op.drop_index(
        "ux_validacao_bancaria_pendente",
        table_name="validacao_bancaria",
        postgresql_where=sa.text("estado = 'pendente'"),
    )
    op.drop_index(op.f("ix_validacao_bancaria_utilizador_id"), table_name="validacao_bancaria")
    op.drop_index(op.f("ix_validacao_bancaria_banco_id"), table_name="validacao_bancaria")
    op.drop_table("validacao_bancaria")
    op.execute("DROP FUNCTION validacao_decidida_imutavel()")
