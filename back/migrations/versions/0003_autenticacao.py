"""Conta e autenticação (S0 passo 3, RF-AUT-01 a 06, RNF-08).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29

- `utilizador`: data de nascimento (RF-AUT-01), verificação de telefone e e-mail
  (RF-AUT-02), bloqueio temporário (RF-AUT-05), data de cada consentimento (RF-AUT-06).
- `operador`: contador de falhas e bloqueio (RF-AUT-05, RF-BKO-07).
- `sessao`: refresh tokens com rotação e deteção de reutilização (RNF-08).

As colunas NOT NULL de `utilizador` não têm valor por omissão: ainda não há participantes
reais (pré-produção). Se houver, a migração falha em vez de inventar consentimentos.
"""

import sqlalchemy as sa
from alembic import op


def _campo_pessoal(*, com_excecoes: bool) -> str:
    excecao = "AND k !~ '_(em|id)$'" if com_excecoes else ""
    return f"""
    CREATE OR REPLACE FUNCTION kixi_campo_pessoal(chave text, extra text[]) RETURNS boolean
    LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT k = ANY(coalesce(extra, '{{}}'::text[]))
            OR ((k ~ ('(^|_)(bi|nif|iban|email|telefone|telemovel|morada|nascimento'
                      '|nome_completo)(_|$)')
                 OR k ~ ('(_cifrado$|_hash$|^hash_|segredo|palavra_passe|password'
                         '|numero_conta|token)'))
                {excecao})
        FROM lower(chave) AS k
    $$
    """


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sessao",
        sa.Column("utilizador_id", sa.Uuid(), nullable=True),
        sa.Column("operador_id", sa.Uuid(), nullable=True),
        sa.Column("familia_id", sa.Uuid(), nullable=False),
        sa.Column("refresh_hash", sa.String(length=64), nullable=False),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revogada_em", sa.DateTime(timezone=True), nullable=True),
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
            "(utilizador_id IS NULL) <> (operador_id IS NULL)", name=op.f("ck_sessao_um_sujeito")
        ),
        sa.ForeignKeyConstraint(
            ["operador_id"], ["operador.id"], name=op.f("fk_sessao_operador_id_operador")
        ),
        sa.ForeignKeyConstraint(
            ["utilizador_id"], ["utilizador.id"], name=op.f("fk_sessao_utilizador_id_utilizador")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessao")),
        sa.UniqueConstraint("refresh_hash", name=op.f("uq_sessao_refresh_hash")),
    )
    op.create_index(op.f("ix_sessao_familia_id"), "sessao", ["familia_id"], unique=False)
    op.create_index(op.f("ix_sessao_operador_id"), "sessao", ["operador_id"], unique=False)
    op.create_index(op.f("ix_sessao_utilizador_id"), "sessao", ["utilizador_id"], unique=False)
    op.add_column(
        "operador",
        sa.Column("tentativas_falhadas", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.add_column("operador", sa.Column("bloqueado_ate", sa.DateTime(timezone=True), nullable=True))
    op.add_column("utilizador", sa.Column("data_nascimento", sa.Date(), nullable=False))
    op.add_column(
        "utilizador", sa.Column("telefone_verificado_em", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "utilizador", sa.Column("email_verificado_em", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "utilizador", sa.Column("bloqueado_ate", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "utilizador", sa.Column("termos_aceites_em", sa.DateTime(timezone=True), nullable=False)
    )
    op.add_column(
        "utilizador",
        sa.Column("consentimento_partilha_banco_em", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column(
        "utilizador",
        sa.Column("consentimento_debito_em", sa.DateTime(timezone=True), nullable=False),
    )

    # Filtro de dados pessoais: datas (`*_em`) e ids (`*_id`) não são pessoais, mesmo com um
    # token como "telefone" no nome (ex.: telefone_verificado_em), salvo se vierem em `extra`.
    op.execute(_campo_pessoal(com_excecoes=True))

    # Auditoria da tabela nova (ver 0002 e migrations/versions/README.md).
    op.execute(
        "CREATE TRIGGER trg_sessao_auditoria AFTER INSERT OR UPDATE OR DELETE ON sessao "
        "FOR EACH ROW EXECUTE FUNCTION kixi_auditar()"
    )
    op.execute(
        "CREATE TRIGGER trg_sessao_auditoria_truncate AFTER TRUNCATE ON sessao "
        "FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()"
    )
    op.execute("ALTER TABLE sessao ENABLE ALWAYS TRIGGER trg_sessao_auditoria")
    op.execute("ALTER TABLE sessao ENABLE ALWAYS TRIGGER trg_sessao_auditoria_truncate")


def downgrade() -> None:
    op.execute(_campo_pessoal(com_excecoes=False))
    op.drop_column("utilizador", "consentimento_debito_em")
    op.drop_column("utilizador", "consentimento_partilha_banco_em")
    op.drop_column("utilizador", "termos_aceites_em")
    op.drop_column("utilizador", "bloqueado_ate")
    op.drop_column("utilizador", "email_verificado_em")
    op.drop_column("utilizador", "telefone_verificado_em")
    op.drop_column("utilizador", "data_nascimento")
    op.drop_column("operador", "bloqueado_ate")
    op.drop_column("operador", "tentativas_falhadas")
    op.drop_index(op.f("ix_sessao_utilizador_id"), table_name="sessao")
    op.drop_index(op.f("ix_sessao_operador_id"), table_name="sessao")
    op.drop_index(op.f("ix_sessao_familia_id"), table_name="sessao")
    op.drop_table("sessao")
