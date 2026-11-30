"""Decisão do banco, ordem de recebimento e mandato (S3, RF-CAN-04, 05, 07, RF-ORD-01 a 04).

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-30

- `participacao`: quem decidiu e quando, código do motivo (B06), versão e SHA-256 do texto
  do mandato aceite; CHECKs de coerência por estado. Preferências, dono e (depois do sorteio) a
  posição são imutáveis por trigger (RF-ORD-03).
- `kixikila`: compromisso e segredo (cifrado) do sorteio, criados na publicação; data de
  fecho, ordem do sorteio, prazo dos mandatos e datas da ordem e da ativação; motivo do
  adiamento. A partir do sorteio, a semente e os dados que definem o calendário são
  imutáveis e o estado não volta atrás (trigger).
- `ciclo`: o calendário (RF-ORD-02), gerado com a ordem. Datas e beneficiário imutáveis;
  só o estado muda (S4, ou `cancelado` com a kixikila). Não se apaga.
- Auditoria no `ciclo` (ver 0002).
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_CABECALHO = "LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$"

_CHECKS_KIXIKILA = {
    "ordem_com_sorteio": (
        "estado NOT IN ('ordem_definida', 'ativa', 'suspensa', 'concluida')"
        " OR (semente_sorteio IS NOT NULL AND fechada_em IS NOT NULL"
        " AND ordem_sorteio IS NOT NULL AND ordem_definida_em IS NOT NULL"
        " AND mandatos_ate IS NOT NULL)"
    ),
    "publicada_com_compromisso": (
        "estado IN ('rascunho', 'cancelada')"
        " OR (compromisso_sorteio IS NOT NULL AND segredo_sorteio_cifrado IS NOT NULL)"
    ),
    "ativa_com_data": (
        "estado NOT IN ('ativa', 'suspensa', 'concluida') OR ativada_em IS NOT NULL"
    ),
}

_CHECKS_PARTICIPACAO = {
    "posicao": "posicao IS NULL OR posicao BETWEEN 1 AND 12",
    "rejeitada_com_motivo": (
        "estado <> 'rejeitada' OR (motivo_codigo IS NOT NULL AND decidido_por IS NOT NULL)"
    ),
    "aprovada_com_autor": (
        "estado NOT IN ('aprovada', 'mandato_aceite', 'ativa', 'concluida')"
        " OR (decidido_por IS NOT NULL AND decidido_em IS NOT NULL)"
    ),
    "mandato_completo": (
        "estado NOT IN ('mandato_aceite', 'ativa', 'concluida')"
        " OR (mandato_aceite_em IS NOT NULL AND mandato_versao IS NOT NULL"
        " AND mandato_texto_sha256 IS NOT NULL AND posicao IS NOT NULL)"
    ),
}


def _colunas() -> list[tuple[str, sa.Column]]:  # type: ignore[type-arg]
    # Objetos novos a cada chamada: um Column só pode pertencer a uma tabela.
    return [
        ("kixikila", sa.Column("compromisso_sorteio", sa.String(length=64), nullable=True)),
        ("kixikila", sa.Column("segredo_sorteio_cifrado", sa.LargeBinary(), nullable=True)),
        ("kixikila", sa.Column("fechada_em", sa.Date(), nullable=True)),
        ("kixikila", sa.Column("ordem_sorteio", sa.ARRAY(sa.Uuid()), nullable=True)),
        ("kixikila", sa.Column("ordem_definida_em", sa.DateTime(timezone=True), nullable=True)),
        ("kixikila", sa.Column("mandatos_ate", sa.Date(), nullable=True)),
        ("kixikila", sa.Column("motivo_adiamento", sa.String(length=500), nullable=True)),
        ("kixikila", sa.Column("ativada_em", sa.DateTime(timezone=True), nullable=True)),
        ("participacao", sa.Column("decidido_em", sa.DateTime(timezone=True), nullable=True)),
        ("participacao", sa.Column("motivo_codigo", sa.String(length=40), nullable=True)),
        ("participacao", sa.Column("mandato_versao", sa.String(length=20), nullable=True)),
        ("participacao", sa.Column("mandato_texto_sha256", sa.String(length=64), nullable=True)),
    ]


def upgrade() -> None:
    op.create_table(
        "ciclo",
        sa.Column("kixikila_id", sa.Uuid(), nullable=False),
        sa.Column("numero", sa.SmallInteger(), nullable=False),
        sa.Column("data_instrucao", sa.Date(), nullable=False),
        sa.Column("data_liquidacao", sa.Date(), nullable=False),
        sa.Column("beneficiario_id", sa.Uuid(), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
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
            "estado IN ('agendado', 'em_cobranca', 'reconciliado', 'suspenso', 'pago',"
            " 'fechado', 'cancelado')",
            name=op.f("ck_ciclo_estado_valido"),
        ),
        sa.CheckConstraint("data_instrucao < data_liquidacao", name=op.f("ck_ciclo_datas")),
        sa.CheckConstraint("numero BETWEEN 1 AND 12", name=op.f("ck_ciclo_numero")),
        sa.ForeignKeyConstraint(
            ["beneficiario_id"],
            ["participacao.id"],
            name=op.f("fk_ciclo_beneficiario_id_participacao"),
        ),
        sa.ForeignKeyConstraint(
            ["kixikila_id"], ["kixikila.id"], name=op.f("fk_ciclo_kixikila_id_kixikila")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ciclo")),
        sa.UniqueConstraint(
            "kixikila_id", "beneficiario_id", name=op.f("uq_ciclo_kixikila_id_beneficiario_id")
        ),
        sa.UniqueConstraint("kixikila_id", "numero", name=op.f("uq_ciclo_kixikila_id_numero")),
    )
    op.create_index(op.f("ix_ciclo_kixikila_id"), "ciclo", ["kixikila_id"], unique=False)

    for tabela, coluna in _colunas():
        op.add_column(tabela, coluna)
    for nome, condicao in _CHECKS_KIXIKILA.items():
        op.create_check_constraint(op.f(f"ck_kixikila_{nome}"), "kixikila", condicao)
    for nome, condicao in _CHECKS_PARTICIPACAO.items():
        op.create_check_constraint(op.f(f"ck_participacao_{nome}"), "participacao", condicao)

    # RF-ORD-03: depois do sorteio, nada do que define a ordem ou o calendário muda.
    op.execute(f"""
        CREATE FUNCTION kixikila_sorteio_imutavel() RETURNS trigger {_CABECALHO}
        BEGIN
            -- O compromisso do sorteio, uma vez publicado, não muda (regra 6.4).
            IF OLD.compromisso_sorteio IS NOT NULL AND
               (NEW.compromisso_sorteio, NEW.segredo_sorteio_cifrado)
                IS DISTINCT FROM (OLD.compromisso_sorteio, OLD.segredo_sorteio_cifrado) THEN
                RAISE EXCEPTION 'o compromisso do sorteio da kixikila % é imutável', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.semente_sorteio IS NOT NULL AND (
                NEW.semente_sorteio, NEW.fechada_em, NEW.ordem_sorteio, NEW.referencia,
                NEW.data_inicio, NEW.dia_liquidacao, NEW.participantes,
                NEW.contribuicao_mensal, NEW.ordem_definida_em, NEW.mandatos_ate
            ) IS DISTINCT FROM (
                OLD.semente_sorteio, OLD.fechada_em, OLD.ordem_sorteio, OLD.referencia,
                OLD.data_inicio, OLD.dia_liquidacao, OLD.participantes,
                OLD.contribuicao_mensal, OLD.ordem_definida_em, OLD.mandatos_ate
            ) THEN
                RAISE EXCEPTION 'a ordem da kixikila % já foi sorteada e é imutável', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            -- Depois do sorteio, o estado não volta atrás (revisão de segurança S3).
            IF OLD.semente_sorteio IS NOT NULL AND NEW.estado NOT IN
               ('ordem_definida', 'ativa', 'suspensa', 'concluida', 'cancelada') THEN
                RAISE EXCEPTION 'a kixikila % já tem ordem: o estado não volta atrás', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute(f"""
        CREATE FUNCTION participacao_ordem_imutavel() RETURNS trigger {_CABECALHO}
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
            IF OLD.mandato_aceite_em IS NOT NULL AND
               (NEW.mandato_aceite_em, NEW.mandato_versao, NEW.mandato_texto_sha256)
                IS DISTINCT FROM
               (OLD.mandato_aceite_em, OLD.mandato_versao, OLD.mandato_texto_sha256) THEN
                RAISE EXCEPTION 'o mandato da participação % já foi aceite', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute(f"""
        CREATE FUNCTION ciclo_imutavel() RETURNS trigger {_CABECALHO}
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'o ciclo % não se apaga', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF (NEW.kixikila_id, NEW.numero, NEW.data_instrucao, NEW.data_liquidacao,
                NEW.beneficiario_id)
                IS DISTINCT FROM
               (OLD.kixikila_id, OLD.numero, OLD.data_instrucao, OLD.data_liquidacao,
                OLD.beneficiario_id) THEN
                RAISE EXCEPTION 'o calendário do ciclo % é imutável', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    gatilhos = [
        ("kixikila", "trg_kixikila_sorteio", "BEFORE UPDATE", "kixikila_sorteio_imutavel"),
        (
            "participacao",
            "trg_participacao_ordem",
            "BEFORE UPDATE",
            "participacao_ordem_imutavel",
        ),
        ("ciclo", "trg_ciclo_imutavel", "BEFORE UPDATE OR DELETE", "ciclo_imutavel"),
        ("ciclo", "trg_ciclo_auditoria", "AFTER INSERT OR UPDATE OR DELETE", "kixi_auditar"),
    ]
    for tabela, nome, quando, funcao in gatilhos:
        op.execute(
            f"CREATE TRIGGER {nome} {quando} ON {tabela} FOR EACH ROW EXECUTE FUNCTION {funcao}()"
        )
        op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER {nome}")
    op.execute(
        "CREATE TRIGGER trg_ciclo_auditoria_truncate AFTER TRUNCATE"
        " ON ciclo FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()"
    )
    op.execute("ALTER TABLE ciclo ENABLE ALWAYS TRIGGER trg_ciclo_auditoria_truncate")
    for funcao in ("kixikila_sorteio_imutavel", "participacao_ordem_imutavel", "ciclo_imutavel"):
        op.execute(f"REVOKE ALL ON FUNCTION {funcao}() FROM PUBLIC")


def downgrade() -> None:
    op.drop_table("ciclo")  # leva os triggers do ciclo
    op.execute("DROP TRIGGER trg_participacao_ordem ON participacao")
    op.execute("DROP TRIGGER trg_kixikila_sorteio ON kixikila")
    for funcao in ("kixikila_sorteio_imutavel", "participacao_ordem_imutavel", "ciclo_imutavel"):
        op.execute(f"DROP FUNCTION {funcao}()")
    for nome in _CHECKS_PARTICIPACAO:
        op.drop_constraint(op.f(f"ck_participacao_{nome}"), "participacao", type_="check")
    for nome in _CHECKS_KIXIKILA:
        op.drop_constraint(op.f(f"ck_kixikila_{nome}"), "kixikila", type_="check")
    for tabela, coluna in reversed(_colunas()):
        op.drop_column(tabela, coluna.name)
