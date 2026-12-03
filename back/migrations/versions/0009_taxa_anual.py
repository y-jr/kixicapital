"""Taxa anual (S5: RF-FAT-01, RF-FAT-02, regra 6.6, TC-15).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-01

- Tabela `taxa_anual`: uma por utilizador e por ano, com o valor e o IVA do parâmetro em
  vigor no vencimento, as tentativas e falhas do débito, e a instrução, a referência e a
  conta da última tentativa (comprovativo, RF-FAT-02). CHECKs por estado.
- Trigger `taxa_anual_proteger`: o utilizador, o ano, os valores, o vencimento e a versão
  dos parâmetros nunca mudam; o estado só avança (`pendente → paga | falhou`,
  `falhou → paga | em_atraso`, `em_atraso → paga`); as tentativas e as falhas nunca descem;
  uma taxa paga não muda; não se apaga nem se trunca.
- Auditoria (ver 0002), ENABLE ALWAYS.

A taxa é debitada no lote de cobrança (D−5) do banco do participante, com a finalidade
`taxa_anual` que a 0007 já previa (`ck_instrucao_finalidade`, `ck_instrucao_finalidade_
coerente`): não há tipo de lote nem contrato da fila novos.
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

_CABECALHO = "LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$"

_PROTEGER = f"""
    CREATE FUNCTION taxa_anual_proteger() RETURNS trigger {_CABECALHO}
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'a tabela taxa_anual não se apaga (%)', OLD.id
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        IF (NEW.id, NEW.utilizador_id, NEW.ano, NEW.valor, NEW.iva, NEW.vence_em,
            NEW.parametros_versao, NEW.criado_em)
            IS DISTINCT FROM
           (OLD.id, OLD.utilizador_id, OLD.ano, OLD.valor, OLD.iva, OLD.vence_em,
            OLD.parametros_versao, OLD.criado_em) THEN
            RAISE EXCEPTION 'taxa_anual %: os dados de origem são imutáveis', OLD.id
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        IF NEW.estado IS DISTINCT FROM OLD.estado AND NOT (
            (OLD.estado = 'pendente' AND NEW.estado IN ('paga', 'falhou'))
            OR (OLD.estado = 'falhou' AND NEW.estado IN ('paga', 'em_atraso'))
            OR (OLD.estado = 'em_atraso' AND NEW.estado = 'paga')
        ) THEN
            RAISE EXCEPTION 'taxa_anual %: o estado não passa de % a %',
                OLD.id, OLD.estado, NEW.estado
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        IF NEW.tentativas < OLD.tentativas OR NEW.falhas < OLD.falhas THEN
            RAISE EXCEPTION 'taxa_anual %: as tentativas e as falhas não descem', OLD.id
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        IF OLD.estado = 'paga' AND
           (NEW.tentativas, NEW.falhas, NEW.instrucao_id, NEW.referencia,
            NEW.conta_bancaria_id, NEW.paga_em)
            IS DISTINCT FROM
           (OLD.tentativas, OLD.falhas, OLD.instrucao_id, OLD.referencia,
            OLD.conta_bancaria_id, OLD.paga_em) THEN
            RAISE EXCEPTION 'taxa_anual %: uma taxa paga não muda', OLD.id
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        RETURN NEW;
    END $$
"""


def upgrade() -> None:
    op.create_table(
        "taxa_anual",
        sa.Column("utilizador_id", sa.Uuid(), nullable=False),
        sa.Column("ano", sa.SmallInteger(), nullable=False),
        sa.Column("valor", sa.BigInteger(), nullable=False),
        sa.Column("iva", sa.BigInteger(), nullable=False),
        sa.Column("vence_em", sa.Date(), nullable=False),
        sa.Column("parametros_versao", sa.BigInteger(), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("tentativas", sa.SmallInteger(), nullable=False),
        sa.Column("falhas", sa.SmallInteger(), nullable=False),
        sa.Column("instrucao_id", sa.Uuid(), nullable=True),
        sa.Column("referencia", sa.String(length=35), nullable=True),
        sa.Column("conta_bancaria_id", sa.Uuid(), nullable=True),
        sa.Column("paga_em", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("ano BETWEEN 2000 AND 2200", name=op.f("ck_taxa_anual_ano")),
        sa.CheckConstraint(
            "valor > 0 AND iva >= 0 AND iva < valor", name=op.f("ck_taxa_anual_valores")
        ),
        sa.CheckConstraint(
            "estado IN ('pendente', 'paga', 'falhou', 'em_atraso')",
            name=op.f("ck_taxa_anual_estado_valido"),
        ),
        sa.CheckConstraint(
            "falhas >= 0 AND tentativas >= falhas", name=op.f("ck_taxa_anual_tentativas")
        ),
        sa.CheckConstraint(
            "(estado = 'pendente') = (falhas = 0 AND paga_em IS NULL)"
            " AND (estado = 'paga') = (paga_em IS NOT NULL)",
            name=op.f("ck_taxa_anual_estado_coerente"),
        ),
        sa.CheckConstraint(
            "(instrucao_id IS NULL) = (tentativas = 0)"
            " AND (instrucao_id IS NULL) = (referencia IS NULL)"
            " AND (instrucao_id IS NULL) = (conta_bancaria_id IS NULL)",
            name=op.f("ck_taxa_anual_instrucao_completa"),
        ),
        sa.CheckConstraint(
            "estado <> 'paga' OR instrucao_id IS NOT NULL",
            name=op.f("ck_taxa_anual_paga_com_instrucao"),
        ),
        sa.ForeignKeyConstraint(
            ["conta_bancaria_id"],
            ["conta_bancaria.id"],
            name=op.f("fk_taxa_anual_conta_bancaria_id_conta_bancaria"),
        ),
        sa.ForeignKeyConstraint(
            ["instrucao_id"], ["instrucao.id"], name=op.f("fk_taxa_anual_instrucao_id_instrucao")
        ),
        sa.ForeignKeyConstraint(
            ["utilizador_id"],
            ["utilizador.id"],
            name=op.f("fk_taxa_anual_utilizador_id_utilizador"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_taxa_anual")),
        sa.UniqueConstraint("utilizador_id", "ano", name=op.f("uq_taxa_anual_utilizador_id_ano")),
    )
    op.create_index(op.f("ix_taxa_anual_estado"), "taxa_anual", ["estado"], unique=False)

    # --- regras que só a BD garante ---
    op.execute(_PROTEGER)
    op.execute("REVOKE ALL ON FUNCTION taxa_anual_proteger() FROM PUBLIC")
    comandos = [
        (
            "trg_taxa_anual_proteger",
            "CREATE TRIGGER trg_taxa_anual_proteger BEFORE UPDATE OR DELETE ON taxa_anual"
            " FOR EACH ROW EXECUTE FUNCTION taxa_anual_proteger()",
        ),
        (
            "trg_taxa_anual_sem_truncate",
            "CREATE TRIGGER trg_taxa_anual_sem_truncate BEFORE TRUNCATE ON taxa_anual"
            " FOR EACH STATEMENT EXECUTE FUNCTION kixi_recusar_alteracao()",
        ),
        (
            "trg_taxa_anual_auditoria",
            "CREATE TRIGGER trg_taxa_anual_auditoria AFTER INSERT OR UPDATE OR DELETE"
            " ON taxa_anual FOR EACH ROW EXECUTE FUNCTION kixi_auditar()",
        ),
        (
            "trg_taxa_anual_auditoria_truncate",
            "CREATE TRIGGER trg_taxa_anual_auditoria_truncate AFTER TRUNCATE ON taxa_anual"
            " FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()",
        ),
    ]
    for nome, comando in comandos:
        op.execute(comando)
        op.execute(f"ALTER TABLE taxa_anual ENABLE ALWAYS TRIGGER {nome}")


def downgrade() -> None:
    op.drop_index(op.f("ix_taxa_anual_estado"), table_name="taxa_anual")
    op.drop_table("taxa_anual")
    op.execute("DROP FUNCTION taxa_anual_proteger()")
