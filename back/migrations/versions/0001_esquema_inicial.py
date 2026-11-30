"""Esquema inicial: identidade, parâmetros, auditoria e razão (S0, persistência base).

Revision ID: 0001
Revises:
Create Date: 2026-11-29

Além das tabelas, cria as regras que a BD garante sozinha, mesmo que o código falhe:

1. Só de acrescento (RF-RAZ-02, TC-13, RNF-12): `conta_razao`, `transacao_razao`,
   `lancamento` e `auditoria` recusam UPDATE, DELETE e TRUNCATE. Correções só por estorno.
2. Razão equilibrado (RF-RAZ-01): no COMMIT, cada transação tem pelo menos 2 lançamentos
   e soma zero (constraint trigger diferido, para se poderem inserir as linhas uma a uma).
   Os lançamentos só podem entrar na mesma transação de BD que criou a transação do razão,
   senão bastaria acrescentar um par equilibrado a uma transação antiga.
3. Parâmetros versionados (RF-BKO-03, regra 8): uma versão nasce por aprovar, a única
   alteração é a aprovação e depois é imutável; quem propõe não aprova (regra 6).
4. Contas fixas do razão (secção 10.2).

Nota de operação: o papel de BD da aplicação não pode ser dono das tabelas nem
superutilizador (senão anula tudo com DISABLE TRIGGER ou session_replication_role), nem ter
TEMP. Ver back/migrations/versions/README.md.
"""

import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

CONTAS_FIXAS = (
    ("01a22791-a3a9-7375-beaf-f284792e65fe", "flg_custodia"),
    ("01a22791-a3ab-74ca-a37e-26752f23619d", "receita_comissoes"),
    ("01a22791-a3ae-76fb-9ce7-0246c15a1fec", "receita_taxa_anual"),
    ("01a22791-a3b0-74eb-811f-079a298e9d36", "operacional_kixi"),
)

TABELAS_SO_DE_ACRESCENTO = ("conta_razao", "transacao_razao", "lancamento", "auditoria")

# Todas as funções fixam o search_path, com pg_temp em último: sem isto, uma tabela
# temporária com o mesmo nome (CREATE TEMP TABLE lancamento ...) substituía a verdadeira
# dentro das verificações (revisão de segurança S0).
_CABECALHO = "LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS"

# ERRCODE 23000/23514: o asyncpg e o SQLAlchemy tratam-nos como IntegrityError.
_SO_DE_ACRESCENTO = [
    f"""
    CREATE FUNCTION kixi_recusar_alteracao() RETURNS trigger {_CABECALHO} $$
    BEGIN
        RAISE EXCEPTION 'a tabela % é só de acrescento: % recusado', TG_TABLE_NAME, TG_OP
            USING ERRCODE = 'integrity_constraint_violation',
                  HINT = 'corrigir com um estorno ou um registo novo';
    END $$
    """,
    *(
        comando
        for tabela in TABELAS_SO_DE_ACRESCENTO
        for comando in (
            f"""
            CREATE TRIGGER trg_{tabela}_so_acrescento
                BEFORE UPDATE OR DELETE ON {tabela}
                FOR EACH ROW EXECUTE FUNCTION kixi_recusar_alteracao()
            """,
            f"""
            CREATE TRIGGER trg_{tabela}_sem_truncate
                BEFORE TRUNCATE ON {tabela}
                FOR EACH STATEMENT EXECUTE FUNCTION kixi_recusar_alteracao()
            """,
        )
    ),
]

# Id da transação de BD de topo (xid8: 64 bits, não dá a volta e é o mesmo dentro de
# savepoints). Guardado em bigint para o SQLAlchemy o mapear sem tipo próprio.
_XID_ATUAL = "pg_current_xact_id()::text::bigint"

_RAZAO_EQUILIBRADO = [
    # A data e a transação de BD de origem são sempre as da BD, nunca as enviadas pelo código.
    f"""
    CREATE FUNCTION razao_carimbar_transacao() RETURNS trigger {_CABECALHO} $$
    BEGIN
        NEW.criada_em := now();
        NEW.criada_xid := {_XID_ATUAL};
        RETURN NEW;
    END $$
    """,
    """
    CREATE TRIGGER trg_transacao_razao_carimbo
        BEFORE INSERT ON transacao_razao
        FOR EACH ROW EXECUTE FUNCTION razao_carimbar_transacao()
    """,
    # Um lançamento só entra na transação de BD que criou a transação do razão. Depois do
    # COMMIT, a transação do razão está fechada: nem um par equilibrado se lhe acrescenta.
    f"""
    CREATE FUNCTION razao_lancamento_na_mesma_transacao() RETURNS trigger {_CABECALHO} $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM transacao_razao
            WHERE id = NEW.transacao_id AND criada_xid = {_XID_ATUAL}
        ) THEN
            RAISE EXCEPTION 'a transação % do razão está fechada ou não existe',
                NEW.transacao_id
                USING ERRCODE = 'integrity_constraint_violation',
                      HINT = 'os lançamentos entram na mesma transação de BD que a cria';
        END IF;
        RETURN NEW;
    END $$
    """,
    """
    CREATE TRIGGER trg_lancamento_mesma_transacao
        BEFORE INSERT ON lancamento
        FOR EACH ROW EXECUTE FUNCTION razao_lancamento_na_mesma_transacao()
    """,
    f"""
    CREATE FUNCTION razao_verificar_transacao() RETURNS trigger {_CABECALHO} $$
    DECLARE
        v_transacao uuid;
        v_linhas integer;
        v_soma numeric;
    BEGIN
        IF TG_TABLE_NAME = 'transacao_razao' THEN
            v_transacao := NEW.id;
        ELSE
            v_transacao := NEW.transacao_id;
        END IF;
        SELECT count(*), coalesce(sum(valor), 0) INTO v_linhas, v_soma
            FROM lancamento WHERE transacao_id = v_transacao;
        IF v_linhas < 2 THEN
            RAISE EXCEPTION 'a transação % do razão tem % lançamento(s); são precisos 2 ou mais',
                v_transacao, v_linhas USING ERRCODE = 'check_violation';
        END IF;
        IF v_soma <> 0 THEN
            RAISE EXCEPTION 'a transação % do razão não soma zero (soma = % cêntimos)',
                v_transacao, v_soma USING ERRCODE = 'check_violation';
        END IF;
        RETURN NULL;
    END $$
    """,
    # Também na transação: sem isto, uma transação sem lançamentos passava.
    """
    CREATE CONSTRAINT TRIGGER trg_transacao_razao_equilibrada
        AFTER INSERT ON transacao_razao
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION razao_verificar_transacao()
    """,
    """
    CREATE CONSTRAINT TRIGGER trg_lancamento_equilibrado
        AFTER INSERT ON lancamento
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION razao_verificar_transacao()
    """,
]

# Ciclo de vida de uma versão de parâmetro: nasce por aprovar; a única alteração possível
# é a aprovação (só `aprovado_por` muda); depois de aprovada é imutável. Para mudar uma
# proposta pendente, retira-se (DELETE) e propõe-se outra. Assim o aprovador não pode
# trocar o valor nem o proponente (o CHECK de quatro olhos sozinho não chegava).
_PARAMETRO_IMUTAVEL = [
    f"""
    CREATE FUNCTION parametro_proteger_versao() RETURNS trigger {_CABECALHO} $$
    BEGIN
        IF TG_OP = 'INSERT' THEN
            IF NEW.aprovado_por IS NOT NULL THEN
                RAISE EXCEPTION 'a versão % do parâmetro % tem de nascer por aprovar',
                    NEW.versao, NEW.chave
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END IF;
        IF OLD.aprovado_por IS NOT NULL THEN
            RAISE EXCEPTION 'a versão % do parâmetro % já foi aprovada e é imutável',
                OLD.versao, OLD.chave
                USING ERRCODE = 'integrity_constraint_violation',
                      HINT = 'criar uma versão nova';
        END IF;
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        IF NEW.aprovado_por IS NULL
           OR (NEW.id, NEW.chave, NEW.versao, NEW.valor, NEW.vigente_desde,
               NEW.proposto_por, NEW.criado_em)
              IS DISTINCT FROM
              (OLD.id, OLD.chave, OLD.versao, OLD.valor, OLD.vigente_desde,
               OLD.proposto_por, OLD.criado_em)
        THEN
            RAISE EXCEPTION 'a versão % do parâmetro % só pode ser aprovada, sem outras alterações',
                OLD.versao, OLD.chave
                USING ERRCODE = 'integrity_constraint_violation',
                      HINT = 'para mudar, retirar a proposta e propor de novo';
        END IF;
        RETURN NEW;
    END $$
    """,
    """
    CREATE TRIGGER trg_parametro_proteger_versao
        BEFORE INSERT OR UPDATE OR DELETE ON parametro
        FOR EACH ROW EXECUTE FUNCTION parametro_proteger_versao()
    """,
    """
    CREATE TRIGGER trg_parametro_sem_truncate
        BEFORE TRUNCATE ON parametro
        FOR EACH STATEMENT EXECUTE FUNCTION kixi_recusar_alteracao()
    """,
]

_FUNCOES = (
    "parametro_proteger_versao",
    "razao_verificar_transacao",
    "razao_lancamento_na_mesma_transacao",
    "razao_carimbar_transacao",
    "kixi_recusar_alteracao",
)


def upgrade() -> None:
    # --- tabelas (autogenerate) ---
    op.create_table(
        "auditoria",
        sa.Column("ator", sa.String(length=80), nullable=False),
        sa.Column("acao", sa.String(length=80), nullable=False),
        sa.Column("entidade", sa.String(length=40), nullable=False),
        sa.Column("entidade_id", sa.String(length=64), nullable=False),
        sa.Column("antes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("depois", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("id_correlacao", sa.String(length=64), nullable=True),
        sa.Column(
            "em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auditoria")),
    )
    op.create_index(op.f("ix_auditoria_ator"), "auditoria", ["ator"], unique=False)
    op.create_index(op.f("ix_auditoria_entidade_id"), "auditoria", ["entidade_id"], unique=False)
    op.create_table(
        "banco",
        sa.Column("codigo", sa.String(length=10), nullable=False),
        sa.Column("nome", sa.String(length=120), nullable=False),
        sa.Column("dia_processamento_salarios", sa.SmallInteger(), nullable=False),
        sa.Column("custodia_flg", sa.Boolean(), nullable=False),
        sa.Column("ativo", sa.Boolean(), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banco")),
        sa.UniqueConstraint("codigo", name=op.f("uq_banco_codigo")),
    )
    op.create_table(
        "conta_razao",
        sa.Column("codigo", sa.String(length=120), nullable=False),
        sa.Column("tipo", sa.String(length=40), nullable=False),
        sa.Column("dono_id", sa.String(length=64), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conta_razao")),
        sa.UniqueConstraint("codigo", name=op.f("uq_conta_razao_codigo")),
    )
    op.create_table(
        "transacao_razao",
        sa.Column("tipo", sa.String(length=40), nullable=False),
        sa.Column("referencia", sa.String(length=120), nullable=False),
        sa.Column("chave_idempotencia", sa.String(length=128), nullable=False),
        sa.Column(
            "criada_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "criada_xid",
            sa.BigInteger(),
            server_default=sa.text(_XID_ATUAL),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transacao_razao")),
        sa.UniqueConstraint(
            "chave_idempotencia", name=op.f("uq_transacao_razao_chave_idempotencia")
        ),
    )
    op.create_index(
        op.f("ix_transacao_razao_referencia"), "transacao_razao", ["referencia"], unique=False
    )
    op.create_table(
        "utilizador",
        sa.Column("nome_completo", sa.String(length=200), nullable=False),
        sa.Column("bi_cifrado", sa.LargeBinary(), nullable=False),
        sa.Column("bi_hash", sa.String(length=64), nullable=False),
        sa.Column("nif_cifrado", sa.LargeBinary(), nullable=False),
        sa.Column("telefone", sa.String(length=20), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("hash_palavra_passe", sa.String(length=200), nullable=False),
        sa.Column("totp_segredo_cifrado", sa.LargeBinary(), nullable=True),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("tentativas_falhadas", sa.BigInteger(), nullable=False),
        sa.Column("termos_versao", sa.String(length=20), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_utilizador")),
        sa.UniqueConstraint("bi_hash", name=op.f("uq_utilizador_bi_hash")),
        sa.UniqueConstraint("email", name=op.f("uq_utilizador_email")),
        sa.UniqueConstraint("telefone", name=op.f("uq_utilizador_telefone")),
    )
    op.create_table(
        "conta_bancaria",
        sa.Column("utilizador_id", sa.Uuid(), nullable=False),
        sa.Column("banco_id", sa.Uuid(), nullable=False),
        sa.Column("numero_cifrado", sa.LargeBinary(), nullable=False),
        sa.Column("numero_hash", sa.String(length=64), nullable=False),
        sa.Column("principal", sa.Boolean(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["banco_id"], ["banco.id"], name=op.f("fk_conta_bancaria_banco_id_banco")
        ),
        sa.ForeignKeyConstraint(
            ["utilizador_id"],
            ["utilizador.id"],
            name=op.f("fk_conta_bancaria_utilizador_id_utilizador"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conta_bancaria")),
        sa.UniqueConstraint(
            "banco_id", "numero_hash", name=op.f("uq_conta_bancaria_banco_id_numero_hash")
        ),
    )
    op.create_table(
        "lancamento",
        sa.Column("transacao_id", sa.Uuid(), nullable=False),
        sa.Column("conta_id", sa.Uuid(), nullable=False),
        sa.Column("valor", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("valor <> 0", name=op.f("ck_lancamento_nao_zero")),
        sa.ForeignKeyConstraint(
            ["conta_id"], ["conta_razao.id"], name=op.f("fk_lancamento_conta_id_conta_razao")
        ),
        sa.ForeignKeyConstraint(
            ["transacao_id"],
            ["transacao_razao.id"],
            name=op.f("fk_lancamento_transacao_id_transacao_razao"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lancamento")),
    )
    op.create_index(op.f("ix_lancamento_conta_id"), "lancamento", ["conta_id"], unique=False)
    op.create_index(
        op.f("ix_lancamento_transacao_id"), "lancamento", ["transacao_id"], unique=False
    )
    op.create_table(
        "operador",
        sa.Column("nome", sa.String(length=200), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("papel", sa.String(length=30), nullable=False),
        sa.Column("banco_id", sa.Uuid(), nullable=True),
        sa.Column("hash_palavra_passe", sa.String(length=200), nullable=False),
        sa.Column("totp_segredo_cifrado", sa.LargeBinary(), nullable=False),
        sa.Column("ativo", sa.Boolean(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["banco_id"], ["banco.id"], name=op.f("fk_operador_banco_id_banco")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operador")),
        sa.UniqueConstraint("email", name=op.f("uq_operador_email")),
    )
    op.create_table(
        "parametro",
        sa.Column("chave", sa.String(length=80), nullable=False),
        sa.Column("versao", sa.BigInteger(), nullable=False),
        sa.Column("valor", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("vigente_desde", sa.Date(), nullable=False),
        sa.Column("proposto_por", sa.Uuid(), nullable=False),
        sa.Column("aprovado_por", sa.Uuid(), nullable=True),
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
            "aprovado_por IS NULL OR aprovado_por <> proposto_por",
            name=op.f("ck_parametro_quatro_olhos"),
        ),
        sa.ForeignKeyConstraint(
            ["aprovado_por"], ["operador.id"], name=op.f("fk_parametro_aprovado_por_operador")
        ),
        sa.ForeignKeyConstraint(
            ["proposto_por"], ["operador.id"], name=op.f("fk_parametro_proposto_por_operador")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_parametro")),
        sa.UniqueConstraint("chave", "versao", name=op.f("uq_parametro_chave_versao")),
    )

    # --- regras que só a BD pode garantir (escritas à mão) ---
    for comando in _SO_DE_ACRESCENTO + _RAZAO_EQUILIBRADO + _PARAMETRO_IMUTAVEL:
        op.execute(comando)

    # --- contas fixas do razão, uma por sistema (secção 10.2) ---
    # Ids fixos para serem iguais em todos os ambientes. As contas por kixikila,
    # participante e banco são criadas quando são precisas.
    conta_razao = sa.table(
        "conta_razao",
        sa.column("id", sa.Uuid()),
        sa.column("codigo", sa.String()),
        sa.column("tipo", sa.String()),
    )
    op.bulk_insert(
        conta_razao,
        [{"id": uuid.UUID(i), "codigo": t, "tipo": t} for i, t in CONTAS_FIXAS],
    )


def downgrade() -> None:
    # Desfazer apaga o razão e a auditoria: só em desenvolvimento e testes.
    from kixi.config import get_settings

    if get_settings().ambiente != "dev":
        raise RuntimeError("downgrade da 0001 só é permitido com KIXI_AMBIENTE=dev")
    # DROP TABLE leva os triggers; as funções saem no fim.
    op.drop_table("parametro")
    op.drop_table("operador")
    op.drop_index(op.f("ix_lancamento_transacao_id"), table_name="lancamento")
    op.drop_index(op.f("ix_lancamento_conta_id"), table_name="lancamento")
    op.drop_table("lancamento")
    op.drop_table("conta_bancaria")
    op.drop_table("utilizador")
    op.drop_index(op.f("ix_transacao_razao_referencia"), table_name="transacao_razao")
    op.drop_table("transacao_razao")
    op.drop_table("conta_razao")
    op.drop_table("banco")
    op.drop_index(op.f("ix_auditoria_entidade_id"), table_name="auditoria")
    op.drop_index(op.f("ix_auditoria_ator"), table_name="auditoria")
    op.drop_table("auditoria")
    for funcao in _FUNCOES:
        op.execute(f"DROP FUNCTION {funcao}()")
