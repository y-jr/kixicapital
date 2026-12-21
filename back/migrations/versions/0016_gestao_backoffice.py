"""Gestão no backoffice: operadores, bancos e parâmetros com quatro olhos (RF-BKO-03, 07).

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-20

- `proposta_admin`: pedidos de criar, desativar, reativar, mudar o papel ou repor o acesso
  de um operador, e de criar ou alterar um banco. Um operador Kixi propõe, outro aprova
  (`ck_proposta_admin_quatro_olhos`); criar, promover ou reativar uma conta da Kixi aprova-o
  o Compliance (revisão A2, no trigger `proposta_admin_proteger`). Os dados da proposta nunca mudam; só a decisão
  (pendente -> aprovada | rejeitada | cancelada), e uma vez decidida a linha é imutável
  (trigger `proposta_admin_proteger`). Uma só proposta pendente por alvo (operador ou
  banco), por e-mail de operador novo e por código de banco novo.
- `convite_operador`: ligação de uso único (hash SHA-256 do token) com que um operador novo,
  ou com o acesso reposto, define a palavra-passe e lê o segredo TOTP. Expira; conta as
  tentativas falhadas.
- `operador.ativado_em`: quando aceitou o convite (os operadores criados pela CLI contam
  como ativados na criação).
- `parametro.justificacao`: o motivo da proposta (mockup O10), imutável como o resto.

Auditoria nas tabelas novas (`kixi_auditar`, ENABLE ALWAYS); o nome do operador proposto
(`nome_operador`) e o e-mail ficam omitidos.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

_CABECALHO = "LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$"

TIPOS_PROPOSTA = (
    "criar_operador",
    "desativar_operador",
    "reativar_operador",
    "mudar_papel_operador",
    "repor_acesso_operador",
    "criar_banco",
    "alterar_banco",
)


_PAPEIS_KIXI = "'kixi_operador', 'kixi_financeiro', 'kixi_compliance'"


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


def _auditar(tabela: str, extra: str = "") -> None:
    op.execute(
        f"CREATE TRIGGER trg_{tabela}_auditoria AFTER INSERT OR UPDATE OR DELETE ON {tabela}"
        f" FOR EACH ROW EXECUTE FUNCTION kixi_auditar({extra})"
    )
    op.execute(
        f"CREATE TRIGGER trg_{tabela}_auditoria_truncate AFTER TRUNCATE ON {tabela}"
        " FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()"
    )
    op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER trg_{tabela}_auditoria")
    op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER trg_{tabela}_auditoria_truncate")


_PROPOSTA_PROTEGER = f"""
CREATE FUNCTION proposta_admin_proteger() RETURNS trigger {_CABECALHO}
DECLARE
    papel_decisor text;
    papel_exigido text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.estado <> 'pendente' OR NEW.decidido_por IS NOT NULL
           OR NEW.decidido_em IS NOT NULL THEN
            RAISE EXCEPTION 'uma proposta nasce pendente'
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'as propostas não se apagam (cancelar ou rejeitar)'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF OLD.estado <> 'pendente' THEN
        RAISE EXCEPTION 'a proposta % já foi decidida e é imutável', OLD.id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF (NEW.id, NEW.tipo, NEW.alvo_id, NEW.dados, NEW.motivo, NEW.proposto_por, NEW.criado_em)
       IS DISTINCT FROM
       (OLD.id, OLD.tipo, OLD.alvo_id, OLD.dados, OLD.motivo, OLD.proposto_por, OLD.criado_em)
    THEN
        RAISE EXCEPTION 'a proposta % só pode ser decidida, sem outras alterações', OLD.id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    -- Quem aprova (revisão A2): o Compliance se a proposta criar, promover ou reativar uma
    -- conta da Kixi; senão, um Operador Kixi.
    IF NEW.estado = 'aprovada' THEN
        papel_exigido := CASE WHEN (NEW.tipo IN ('criar_operador', 'mudar_papel_operador')
                     AND NEW.dados->>'papel' IN ({_PAPEIS_KIXI}))
                    OR (NEW.tipo = 'reativar_operador'
                        AND EXISTS (SELECT 1 FROM operador
                                    WHERE id = NEW.alvo_id AND papel IN ({_PAPEIS_KIXI})))
            THEN 'kixi_compliance' ELSE 'kixi_operador' END;
        SELECT papel INTO papel_decisor FROM operador WHERE id = NEW.decidido_por;
        IF papel_decisor IS DISTINCT FROM papel_exigido THEN
            RAISE EXCEPTION 'a proposta % não pode ser aprovada por %', OLD.id, papel_decisor
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
    END IF;
    RETURN NEW;
END $$
"""

# Como em 0001, com a justificação entre as colunas que a aprovação não pode mudar.
_PARAMETRO_PROTEGER = f"""
CREATE OR REPLACE FUNCTION parametro_proteger_versao() RETURNS trigger {_CABECALHO}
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
           NEW.proposto_por, NEW.criado_em, NEW.justificacao)
          IS DISTINCT FROM
          (OLD.id, OLD.chave, OLD.versao, OLD.valor, OLD.vigente_desde,
           OLD.proposto_por, OLD.criado_em, OLD.justificacao)
    THEN
        RAISE EXCEPTION 'a versão % do parâmetro % só pode ser aprovada, sem outras alterações',
            OLD.versao, OLD.chave
            USING ERRCODE = 'integrity_constraint_violation',
                  HINT = 'para mudar, retirar a proposta e propor de novo';
    END IF;
    RETURN NEW;
END $$
"""


def upgrade() -> None:
    # --- operador.ativado_em -------------------------------------------------------------
    op.add_column("operador", sa.Column("ativado_em", sa.DateTime(timezone=True)))
    op.execute("UPDATE operador SET ativado_em = criado_em")

    # --- banco: uma só custódia do FLG (revisão B4: duas aprovações em simultâneo) -------
    op.create_index(
        "ux_banco_custodia_flg",
        "banco",
        [sa.text("(true)")],
        unique=True,
        postgresql_where=sa.text("custodia_flg"),
    )

    # --- proposta_admin ------------------------------------------------------------------
    tipos = ", ".join(f"'{t}'" for t in TIPOS_PROPOSTA)
    op.create_table(
        "proposta_admin",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tipo", sa.String(30), nullable=False),
        sa.Column("alvo_id", sa.Uuid(), nullable=True),
        sa.Column("dados", postgresql.JSONB(), nullable=False),
        sa.Column("motivo", sa.String(500), nullable=False),
        sa.Column("estado", sa.String(12), nullable=False, server_default="pendente"),
        sa.Column("proposto_por", sa.Uuid(), nullable=False),
        sa.Column("decidido_por", sa.Uuid(), nullable=True),
        sa.Column("decidido_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("nota_decisao", sa.String(500), nullable=True),
        *_datas(),
        sa.CheckConstraint(f"tipo IN ({tipos})", name=op.f("ck_proposta_admin_tipo_valido")),
        sa.CheckConstraint(
            "estado IN ('pendente', 'aprovada', 'rejeitada', 'cancelada')",
            name=op.f("ck_proposta_admin_estado_valido"),
        ),
        # Quatro olhos: quem propõe não aprova nem rejeita (cancelar é do próprio).
        sa.CheckConstraint(
            "estado IN ('pendente', 'cancelada') OR decidido_por <> proposto_por",
            name=op.f("ck_proposta_admin_quatro_olhos"),
        ),
        # O alvo não decide uma proposta sobre si próprio (nem a rejeita: veto à própria
        # desativação; revisão de segurança A1).
        sa.CheckConstraint(
            "estado IN ('pendente', 'cancelada') OR alvo_id IS NULL OR decidido_por <> alvo_id",
            name=op.f("ck_proposta_admin_alvo_nao_decide"),
        ),
        sa.CheckConstraint(
            "(estado = 'pendente') = (decidido_por IS NULL AND decidido_em IS NULL)",
            name=op.f("ck_proposta_admin_decisao_coerente"),
        ),
        sa.CheckConstraint(
            "(tipo IN ('criar_operador', 'criar_banco')) = (alvo_id IS NULL)",
            name=op.f("ck_proposta_admin_alvo_coerente"),
        ),
        sa.CheckConstraint("length(btrim(motivo)) > 0", name=op.f("ck_proposta_admin_motivo")),
        sa.ForeignKeyConstraint(
            ["proposto_por"], ["operador.id"], name=op.f("fk_proposta_admin_proposto_por_operador")
        ),
        sa.ForeignKeyConstraint(
            ["decidido_por"], ["operador.id"], name=op.f("fk_proposta_admin_decidido_por_operador")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proposta_admin")),
    )
    op.create_index(
        "ux_proposta_admin_alvo_pendente",
        "proposta_admin",
        ["alvo_id"],
        unique=True,
        postgresql_where=sa.text("estado = 'pendente' AND alvo_id IS NOT NULL"),
    )
    op.execute(
        "CREATE UNIQUE INDEX ux_proposta_admin_email_pendente ON proposta_admin "
        "(lower(dados->>'email')) WHERE estado = 'pendente' AND tipo = 'criar_operador'"
    )
    op.execute(
        "CREATE UNIQUE INDEX ux_proposta_admin_codigo_pendente ON proposta_admin "
        "(upper(dados->>'codigo')) WHERE estado = 'pendente' AND tipo = 'criar_banco'"
    )
    op.create_index("ix_proposta_admin_estado_criado", "proposta_admin", ["estado", "criado_em"])
    op.execute(_PROPOSTA_PROTEGER)
    op.execute(
        "CREATE TRIGGER trg_proposta_admin_proteger BEFORE INSERT OR UPDATE OR DELETE"
        " ON proposta_admin FOR EACH ROW EXECUTE FUNCTION proposta_admin_proteger()"
    )
    op.execute("ALTER TABLE proposta_admin ENABLE ALWAYS TRIGGER trg_proposta_admin_proteger")
    op.execute("REVOKE ALL ON FUNCTION proposta_admin_proteger() FROM PUBLIC")
    _auditar("proposta_admin", "'nome_operador'")

    # --- convite_operador ----------------------------------------------------------------
    op.create_table(
        "convite_operador",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("operador_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("usado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("anulado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tentativas_falhadas", sa.SmallInteger(), nullable=False, server_default="0"),
        *_datas(),
        sa.CheckConstraint(
            "usado_em IS NULL OR anulado_em IS NULL", name=op.f("ck_convite_operador_um_fim")
        ),
        sa.ForeignKeyConstraint(
            ["operador_id"], ["operador.id"], name=op.f("fk_convite_operador_operador_id_operador")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_convite_operador")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_convite_operador_token_hash")),
    )
    # Um convite aberto por operador: um novo anula o anterior.
    op.create_index(
        "ux_convite_operador_aberto",
        "convite_operador",
        ["operador_id"],
        unique=True,
        postgresql_where=sa.text("usado_em IS NULL AND anulado_em IS NULL"),
    )
    _auditar("convite_operador")

    # --- parametro.justificacao ----------------------------------------------------------
    op.add_column(
        "parametro",
        sa.Column("justificacao", sa.String(500), nullable=False, server_default=""),
    )
    op.execute(_PARAMETRO_PROTEGER)


def downgrade() -> None:
    op.drop_column("parametro", "justificacao")
    op.execute(
        _PARAMETRO_PROTEGER.replace(", NEW.justificacao", "").replace(", OLD.justificacao", "")
    )
    op.drop_table("convite_operador")
    op.drop_table("proposta_admin")
    op.execute("DROP FUNCTION proposta_admin_proteger()")
    op.drop_index("ux_banco_custodia_flg", table_name="banco")
    op.drop_column("operador", "ativado_em")
