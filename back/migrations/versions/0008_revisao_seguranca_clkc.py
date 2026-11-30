"""Correções da revisão de segurança do S4 (contrato da fila v1.1).

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-30

- `lote`: estado `envio_incerto` (não se sabe se o banco tem o ficheiro; A1), com as
  transições `aprovado → envio_incerto → enviado | rejeitado`; `recusa_chave` (RNF-11).
- `excecao`: tipos novos (`envio_incerto`, `envio_inesperado`, `mensagem_recusada`,
  `cobranca_fora_do_padrao`, `conta_destino_em_falta`, `retorno_divergente`); `aberta_por`,
  `escalada_chave`, `resolucao_chave`; quatro olhos para desbloquear um incumprimento
  (`ck_excecao_quatro_olhos`, L3).
- `participacao.conta_bancaria_id`: a conta que o mandato autoriza (M2), preenchida para os
  mandatos já aceites com a conta principal; obrigatória com o mandato aceite e imutável.
- `extrato_flg` (A2) e `verificacao_razao` (L6): só de acrescento, com auditoria.
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_CABECALHO = "LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$"

_TIPOS_0007 = (
    "contribuicao_em_falta",
    "incumprimento_reportado",
    "envio_falhado",
    "ficheiro_rejeitado",
    "referencia_desconhecida",
    "valor_divergente",
    "pagamento_falhado",
    "balancete_desequilibrado",
)
_TIPOS_0008 = (
    *_TIPOS_0007,
    "envio_incerto",
    "envio_inesperado",
    "mensagem_recusada",
    "cobranca_fora_do_padrao",
    "conta_destino_em_falta",
    "retorno_divergente",
)
_ESTADOS_0007 = ("gerado", "aprovado", "enviado", "concluido", "recusado", "rejeitado")
_ESTADOS_0008 = (
    "gerado",
    "aprovado",
    "enviado",
    "envio_incerto",
    "concluido",
    "recusado",
    "rejeitado",
)
_TRANSICOES_0007 = (
    "(OLD.estado = 'gerado' AND NEW.estado IN ('aprovado', 'recusado'))"
    " OR (OLD.estado = 'aprovado' AND NEW.estado IN ('enviado', 'rejeitado'))"
    " OR (OLD.estado = 'enviado' AND NEW.estado = 'concluido')"
)
_TRANSICOES_0008 = (
    "(OLD.estado = 'gerado' AND NEW.estado IN ('aprovado', 'recusado'))"
    " OR (OLD.estado = 'aprovado' AND NEW.estado IN ('enviado', 'rejeitado', 'envio_incerto'))"
    " OR (OLD.estado = 'envio_incerto' AND NEW.estado IN ('enviado', 'rejeitado'))"
    " OR (OLD.estado = 'enviado' AND NEW.estado = 'concluido')"
)
_MANDATO_0006 = (
    "estado NOT IN ('mandato_aceite', 'ativa', 'concluida')"
    " OR (mandato_aceite_em IS NOT NULL AND mandato_versao IS NOT NULL"
    " AND mandato_texto_sha256 IS NOT NULL AND posicao IS NOT NULL)"
)
_MANDATO_0008 = (
    "estado NOT IN ('mandato_aceite', 'ativa', 'concluida')"
    " OR (mandato_aceite_em IS NOT NULL AND mandato_versao IS NOT NULL"
    " AND mandato_texto_sha256 IS NOT NULL AND posicao IS NOT NULL"
    " AND conta_bancaria_id IS NOT NULL)"
)
_QUATRO_OLHOS = (
    "tipo <> 'incumprimento_reportado' OR resolvida_por IS NULL"
    " OR (resolvida_por IS DISTINCT FROM aberta_por"
    "     AND resolvida_por IS DISTINCT FROM escalada_por)"
)


def _lista(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def _lote_proteger(transicoes: str) -> str:
    """O mesmo corpo da 0007, com as transições dadas."""
    return f"""
        CREATE OR REPLACE FUNCTION lote_proteger() RETURNS trigger {_CABECALHO}
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'a tabela lote não se apaga (%)', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF (NEW.id, NEW.banco_id, NEW.tipo, NEW.data_valor, NEW.total, NEW.registos,
                NEW.gerado_por_operador_id, NEW.gerado_por_job, NEW.criado_em)
               IS DISTINCT FROM
               (OLD.id, OLD.banco_id, OLD.tipo, OLD.data_valor, OLD.total, OLD.registos,
                OLD.gerado_por_operador_id, OLD.gerado_por_job, OLD.criado_em) THEN
                RAISE EXCEPTION 'lote %: os dados de origem são imutáveis', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF (OLD.aprovado_por IS NOT NULL OR OLD.aprovado_em IS NOT NULL) AND
               (NEW.aprovado_por, NEW.aprovado_em, NEW.aprovacao_chave)
                IS DISTINCT FROM (OLD.aprovado_por, OLD.aprovado_em, OLD.aprovacao_chave) THEN
                RAISE EXCEPTION 'lote %: a aprovação é imutável', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.ficheiro_id IS NOT NULL AND NEW.ficheiro_id IS DISTINCT FROM OLD.ficheiro_id
            THEN
                RAISE EXCEPTION 'lote %: o ficheiro enviado é imutável', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF NEW.estado IS DISTINCT FROM OLD.estado AND NOT ({transicoes}) THEN
                RAISE EXCEPTION 'lote %: o estado não passa de % a %',
                    OLD.id, OLD.estado, NEW.estado
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END $$
    """


def _participacao_imutavel(com_conta: bool) -> str:
    """O trigger da 0006; com o mandato aceite, a conta autorizada também é imutável."""
    novos = "NEW.mandato_aceite_em, NEW.mandato_versao, NEW.mandato_texto_sha256"
    velhos = "OLD.mandato_aceite_em, OLD.mandato_versao, OLD.mandato_texto_sha256"
    if com_conta:
        novos += ", NEW.conta_bancaria_id"
        velhos += ", OLD.conta_bancaria_id"
    return f"""
        CREATE OR REPLACE FUNCTION participacao_ordem_imutavel() RETURNS trigger {_CABECALHO}
        BEGIN
            IF (NEW.kixikila_id, NEW.utilizador_id, NEW.banco_id, NEW.preferencias)
                IS DISTINCT FROM
               (OLD.kixikila_id, OLD.utilizador_id, OLD.banco_id, OLD.preferencias) THEN
                RAISE EXCEPTION 'a candidatura % não muda de dono nem de preferências', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.posicao IS NOT NULL AND NEW.posicao IS DISTINCT FROM OLD.posicao THEN
                RAISE EXCEPTION 'a posição da participação % é imutável', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.mandato_aceite_em IS NOT NULL AND ({novos}) IS DISTINCT FROM ({velhos}) THEN
                RAISE EXCEPTION 'o mandato da participação % já foi aceite', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END $$
    """


def _datas() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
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
    ]


def _so_de_acrescento(tabela: str) -> None:
    for nome, quando, funcao in (
        (f"trg_{tabela}_auditoria", "AFTER INSERT OR UPDATE OR DELETE", "kixi_auditar()"),
        (f"trg_{tabela}_so_acrescento", "BEFORE UPDATE OR DELETE", "kixi_recusar_alteracao()"),
    ):
        op.execute(
            f"CREATE TRIGGER {nome} {quando} ON {tabela} FOR EACH ROW EXECUTE FUNCTION {funcao}"
        )
        op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER {nome}")
    for nome, funcao in (
        (f"trg_{tabela}_auditoria_truncate", "kixi_auditar()"),
        (f"trg_{tabela}_sem_truncate", "kixi_recusar_alteracao()"),
    ):
        quando = "AFTER" if "auditoria" in nome else "BEFORE"
        op.execute(
            f"CREATE TRIGGER {nome} {quando} TRUNCATE ON {tabela}"
            f" FOR EACH STATEMENT EXECUTE FUNCTION {funcao}"
        )
        op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER {nome}")


def upgrade() -> None:
    # --- lote: envio incerto e chave da recusa (A1, L3) ---
    op.add_column("lote", sa.Column("recusa_chave", sa.String(length=64), nullable=True))
    op.drop_constraint(op.f("ck_lote_estado_valido"), "lote", type_="check")
    op.create_check_constraint(
        op.f("ck_lote_estado_valido"), "lote", f"estado IN ({_lista(_ESTADOS_0008)})"
    )
    op.execute(_lote_proteger(_TRANSICOES_0008))

    # --- excecao: tipos novos, autor, chaves e quatro olhos (L3) ---
    for coluna in (
        sa.Column("aberta_por", sa.Uuid(), nullable=True),
        sa.Column("escalada_chave", sa.String(length=64), nullable=True),
        sa.Column("resolucao_chave", sa.String(length=64), nullable=True),
    ):
        op.add_column("excecao", coluna)
    op.create_foreign_key(
        op.f("fk_excecao_aberta_por_operador"), "excecao", "operador", ["aberta_por"], ["id"]
    )
    op.drop_constraint(op.f("ck_excecao_tipo"), "excecao", type_="check")
    op.create_check_constraint(
        op.f("ck_excecao_tipo"), "excecao", f"tipo IN ({_lista(_TIPOS_0008)})"
    )
    op.create_check_constraint(op.f("ck_excecao_quatro_olhos"), "excecao", _QUATRO_OLHOS)

    # --- participacao: a conta do mandato (M2) ---
    op.add_column("participacao", sa.Column("conta_bancaria_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_participacao_conta_bancaria_id_conta_bancaria"),
        "participacao",
        "conta_bancaria",
        ["conta_bancaria_id"],
        ["id"],
    )
    # Os mandatos já aceites ficam com a conta principal (a que aparecia no texto).
    op.execute(
        """
        UPDATE participacao p SET conta_bancaria_id = (
            SELECT c.id FROM conta_bancaria c
            WHERE c.utilizador_id = p.utilizador_id
            ORDER BY c.principal DESC, c.criado_em LIMIT 1)
        WHERE p.mandato_aceite_em IS NOT NULL AND p.conta_bancaria_id IS NULL
        """
    )
    op.drop_constraint(op.f("ck_participacao_mandato_completo"), "participacao", type_="check")
    op.create_check_constraint(
        op.f("ck_participacao_mandato_completo"), "participacao", _MANDATO_0008
    )
    op.execute(_participacao_imutavel(com_conta=True))

    # --- extrato da conta FLG (A2) e verificações do razão (L6) ---
    op.create_table(
        "extrato_flg",
        sa.Column("banco_id", sa.Uuid(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("nome", sa.String(length=200), nullable=True),
        sa.Column("caminho_objeto", sa.String(length=500), nullable=True),
        sa.Column("valido", sa.Boolean(), nullable=False),
        sa.Column("erro", sa.String(length=60), nullable=True),
        sa.Column("data", sa.Date(), nullable=True),
        sa.Column("saldo_inicial", sa.BigInteger(), nullable=True),
        sa.Column("saldo_final", sa.BigInteger(), nullable=True),
        sa.Column("movimentos", sa.BigInteger(), nullable=False),
        sa.Column("recebido_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("saldo_razao_na_importacao", sa.BigInteger(), nullable=True),
        *_datas(),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_extrato_flg_sha256")),
        sa.CheckConstraint(
            "valido OR erro IS NOT NULL", name=op.f("ck_extrato_flg_invalido_com_erro")
        ),
        sa.CheckConstraint(
            "NOT valido OR (data IS NOT NULL AND saldo_final IS NOT NULL)",
            name=op.f("ck_extrato_flg_valido_completo"),
        ),
        sa.ForeignKeyConstraint(
            ["banco_id"], ["banco.id"], name=op.f("fk_extrato_flg_banco_id_banco")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_extrato_flg")),
        sa.UniqueConstraint("sha256", name=op.f("uq_extrato_flg_sha256")),
    )
    op.create_index(op.f("ix_extrato_flg_banco_id"), "extrato_flg", ["banco_id"], unique=False)
    op.create_index(op.f("ix_extrato_flg_data"), "extrato_flg", ["data"], unique=False)
    op.create_table(
        "verificacao_razao",
        sa.Column(
            "em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("equilibrado", sa.Boolean(), nullable=False),
        sa.Column("total", sa.BigInteger(), nullable=False),
        sa.Column("transacoes_desequilibradas", sa.BigInteger(), nullable=False),
        sa.Column("contas_com_natureza_errada", sa.BigInteger(), nullable=False),
        sa.Column("flg_confere", sa.Boolean(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_verificacao_razao")),
    )
    op.create_index(op.f("ix_verificacao_razao_em"), "verificacao_razao", ["em"], unique=False)
    for tabela in ("extrato_flg", "verificacao_razao"):
        _so_de_acrescento(tabela)


def downgrade() -> None:
    op.drop_table("verificacao_razao")
    op.drop_table("extrato_flg")
    op.execute(_participacao_imutavel(com_conta=False))
    op.drop_constraint(op.f("ck_participacao_mandato_completo"), "participacao", type_="check")
    op.create_check_constraint(
        op.f("ck_participacao_mandato_completo"), "participacao", _MANDATO_0006
    )
    op.drop_constraint(
        op.f("fk_participacao_conta_bancaria_id_conta_bancaria"), "participacao", type_="foreignkey"
    )
    op.drop_column("participacao", "conta_bancaria_id")
    op.drop_constraint(op.f("ck_excecao_quatro_olhos"), "excecao", type_="check")
    op.drop_constraint(op.f("ck_excecao_tipo"), "excecao", type_="check")
    # NOT VALID: as exceções dos tipos novos (só de dev) ficam, mas não entram outras.
    op.execute(
        f"ALTER TABLE excecao ADD CONSTRAINT ck_excecao_tipo"
        f" CHECK (tipo IN ({_lista(_TIPOS_0007)})) NOT VALID"
    )
    op.drop_constraint(op.f("fk_excecao_aberta_por_operador"), "excecao", type_="foreignkey")
    for coluna in ("resolucao_chave", "escalada_chave", "aberta_por"):
        op.drop_column("excecao", coluna)
    op.execute(_lote_proteger(_TRANSICOES_0007))
    op.drop_constraint(op.f("ck_lote_estado_valido"), "lote", type_="check")
    op.execute(
        f"ALTER TABLE lote ADD CONSTRAINT ck_lote_estado_valido CHECK"
        f" (estado IN ({_lista(_ESTADOS_0007)})) NOT VALID"
    )
    op.drop_column("lote", "recusa_chave")
