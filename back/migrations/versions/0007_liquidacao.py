"""Razão, CLKC e exceções (S4, RF-LIQ-01 a 07, RF-RAZ-04/05, regras 6.1, 6.2, 6.5).

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-30

- `kixikila.dia_liquidacao` passa a `dia_salario` (regra 6.2, questão 4): a cópia do
  D-salário do banco criador, feita na criação; o D0 de cada mês é este dia + 2 dias úteis.
  O trigger `kixikila_sorteio_imutavel` da 0006 passa a protegê-lo com o nome novo.
- Conta fixa `iva_a_pagar` (questão 10): o IVA contido na parte Kixi.
- `participacao`: UNIQUE (id, banco_id), alvo da FK composta da contribuição.
- Tabelas `ficheiro_bancario`, `lote`, `instrucao`, `contribuicao`, `excecao` e
  `excecao_evento`, com CHECKs por estado e os triggers:
  - `instrucao_proteger`: valor, conta, destino, referência e chave nunca mudam; o estado
    só avança (numa contribuição recusada pode ainda chegar o crédito); não se apaga;
  - `lote_proteger`: total, registos, banco, tipo, data e autor nunca mudam, nem a aprovação
    depois de dada; o estado só avança; não se apaga. Quatro olhos por CHECK
    (`ck_lote_quatro_olhos`);
  - `lote_total_confere` (diferido, no COMMIT): as instruções de cada lote somam o total e
    são tantas como os registos. Uma instrução acrescentada depois faz falhar o COMMIT;
  - `contribuicao_proteger`, `ciclo_estado_sem_recuo`, `excecao_proteger`: o estado só
    avança; os dados de origem não mudam;
  - `ficheiro_bancario` e `excecao_evento`: só de acrescento;
  - auditoria em todas (ver 0002), ENABLE ALWAYS.
"""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_CABECALHO = "LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$"
CONTA_IVA = ("01a22791-a3b2-7c40-9e1b-6b5a4f0c7d21", "iva_a_pagar")

# Tabela -> campos de texto livre a omitir na auditoria (notas dos operadores).
TABELAS: dict[str, tuple[str, ...]] = {
    "ficheiro_bancario": (),
    "lote": (),
    "instrucao": (),
    "contribuicao": (),
    "excecao": ("nota_resolucao",),
    "excecao_evento": ("nota",),
}


def _sorteio_imutavel(dia: str) -> str:
    """O trigger da 0006, com o nome da coluna do dia."""
    return f"""
        CREATE OR REPLACE FUNCTION kixikila_sorteio_imutavel() RETURNS trigger {_CABECALHO}
        BEGIN
            IF OLD.compromisso_sorteio IS NOT NULL AND
               (NEW.compromisso_sorteio, NEW.segredo_sorteio_cifrado)
                IS DISTINCT FROM (OLD.compromisso_sorteio, OLD.segredo_sorteio_cifrado) THEN
                RAISE EXCEPTION 'o compromisso do sorteio da kixikila % é imutável', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.semente_sorteio IS NOT NULL AND (
                NEW.semente_sorteio, NEW.fechada_em, NEW.ordem_sorteio, NEW.referencia,
                NEW.data_inicio, NEW.{dia}, NEW.participantes,
                NEW.contribuicao_mensal, NEW.ordem_definida_em, NEW.mandatos_ate
            ) IS DISTINCT FROM (
                OLD.semente_sorteio, OLD.fechada_em, OLD.ordem_sorteio, OLD.referencia,
                OLD.data_inicio, OLD.{dia}, OLD.participantes,
                OLD.contribuicao_mensal, OLD.ordem_definida_em, OLD.mandatos_ate
            ) THEN
                RAISE EXCEPTION 'a ordem da kixikila % já foi sorteada e é imutável', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.semente_sorteio IS NOT NULL AND NEW.estado NOT IN
               ('ordem_definida', 'ativa', 'suspensa', 'concluida', 'cancelada') THEN
                RAISE EXCEPTION 'a kixikila % já tem ordem: o estado não volta atrás', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            -- S4: concluída é final.
            IF OLD.estado = 'concluida' AND NEW.estado <> 'concluida' THEN
                RAISE EXCEPTION 'a kixikila % já está concluída', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END $$
    """


def _transicoes(funcao: str, tabela: str, permitidas: str, extra: str = "") -> str:
    """Uma função que recusa DELETE e as transições de estado fora de `permitidas` (uma
    expressão SQL sobre OLD.estado e NEW.estado)."""
    return f"""
        CREATE FUNCTION {funcao}() RETURNS trigger {_CABECALHO}
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'a tabela {tabela} não se apaga (%)', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            {extra}
            IF NEW.estado IS DISTINCT FROM OLD.estado AND NOT ({permitidas}) THEN
                RAISE EXCEPTION '{tabela} %: o estado não passa de % a %',
                    OLD.id, OLD.estado, NEW.estado
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END $$
    """


def _imutaveis(tabela: str, campos: str) -> str:
    novos = ", ".join(f"NEW.{c.strip()}" for c in campos.split(","))
    velhos = ", ".join(f"OLD.{c.strip()}" for c in campos.split(","))
    return f"""
            IF ({novos}) IS DISTINCT FROM ({velhos}) THEN
                RAISE EXCEPTION '{tabela} %: os dados de origem são imutáveis', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
    """


_FUNCOES = {
    "ciclo_estado_sem_recuo": _transicoes(
        "ciclo_estado_sem_recuo",
        "ciclo",
        "(OLD.estado = 'agendado' AND NEW.estado IN ('em_cobranca', 'cancelado'))"
        " OR (OLD.estado = 'em_cobranca' AND NEW.estado IN ('reconciliado', 'suspenso'))"
        " OR (OLD.estado = 'suspenso' AND NEW.estado = 'reconciliado')"
        " OR (OLD.estado = 'reconciliado' AND NEW.estado = 'pago')"
        " OR (OLD.estado = 'pago' AND NEW.estado = 'fechado')",
    ),
    "contribuicao_proteger": _transicoes(
        "contribuicao_proteger",
        "contribuicao",
        "(OLD.estado = 'pendente' AND NEW.estado IN ('creditada', 'falha'))"
        " OR (OLD.estado = 'falha' AND NEW.estado = 'creditada')",
        _imutaveis(
            "contribuicao",
            "id, ciclo_id, participacao_id, utilizador_id, banco_id, valor, criado_em",
        ),
    ),
    "instrucao_proteger": _transicoes(
        "instrucao_proteger",
        "instrucao",
        "(OLD.estado = 'pendente'"
        "  AND NEW.estado IN ('enviada', 'executada', 'recusada', 'revogada'))"
        " OR (OLD.estado = 'enviada' AND NEW.estado IN ('executada', 'recusada'))"
        " OR (OLD.estado = 'recusada' AND NEW.estado = 'revogada')"
        " OR (OLD.estado = 'recusada' AND NEW.estado = 'executada'"
        "     AND OLD.finalidade = 'contribuicao')",
        _imutaveis(
            "instrucao",
            "id, lote_id, tipo, finalidade, valor, destino, conta_bancaria_id,"
            " banco_destino_id, ciclo_id, contribuicao_id, referencia, chave, criado_em",
        ),
    ),
    "lote_proteger": _transicoes(
        "lote_proteger",
        "lote",
        "(OLD.estado = 'gerado' AND NEW.estado IN ('aprovado', 'recusado'))"
        " OR (OLD.estado = 'aprovado' AND NEW.estado IN ('enviado', 'rejeitado'))"
        " OR (OLD.estado = 'enviado' AND NEW.estado = 'concluido')",
        _imutaveis(
            "lote",
            "id, banco_id, tipo, data_valor, total, registos, gerado_por_operador_id,"
            " gerado_por_job, criado_em",
        )
        + """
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
        """,
    ),
    "excecao_proteger": _transicoes(
        "excecao_proteger",
        "excecao",
        "(OLD.estado = 'aberta' AND NEW.estado IN ('escalada', 'resolvida'))"
        " OR (OLD.estado = 'escalada' AND NEW.estado = 'resolvida')",
        _imutaveis(
            "excecao",
            "id, tipo, chave, banco_id, ciclo_id, contribuicao_id, lote_id, ficheiro_id,"
            " instrucao_id, utilizador_id, criado_em",
        ),
    ),
    # No COMMIT: as instruções de cada lote somam o total e são tantas como os registos.
    "lote_total_confere": f"""
        CREATE FUNCTION lote_total_confere() RETURNS trigger {_CABECALHO}
        DECLARE
            v_lote uuid;
            v_total bigint;
            v_registos bigint;
            v_soma numeric;
            v_n bigint;
        BEGIN
            IF TG_TABLE_NAME = 'lote' THEN
                v_lote := NEW.id;
            ELSE
                v_lote := NEW.lote_id;
            END IF;
            SELECT total, registos INTO v_total, v_registos FROM lote WHERE id = v_lote;
            SELECT count(*), coalesce(sum(valor), 0) INTO v_n, v_soma
                FROM instrucao WHERE lote_id = v_lote;
            IF v_n <> v_registos OR v_soma <> v_total THEN
                RAISE EXCEPTION 'o lote % tem % instruções que somam %; esperado % e %',
                    v_lote, v_n, v_soma, v_registos, v_total
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NULL;
        END $$
    """,
}

_GATILHOS = [
    ("ciclo", "trg_ciclo_estado", "BEFORE UPDATE", "ciclo_estado_sem_recuo"),
    (
        "contribuicao",
        "trg_contribuicao_proteger",
        "BEFORE UPDATE OR DELETE",
        "contribuicao_proteger",
    ),
    ("instrucao", "trg_instrucao_proteger", "BEFORE UPDATE OR DELETE", "instrucao_proteger"),
    ("lote", "trg_lote_proteger", "BEFORE UPDATE OR DELETE", "lote_proteger"),
    ("excecao", "trg_excecao_proteger", "BEFORE UPDATE OR DELETE", "excecao_proteger"),
    (
        "ficheiro_bancario",
        "trg_ficheiro_bancario_so_acrescento",
        "BEFORE UPDATE OR DELETE",
        "kixi_recusar_alteracao",
    ),
    (
        "excecao_evento",
        "trg_excecao_evento_so_acrescento",
        "BEFORE UPDATE OR DELETE",
        "kixi_recusar_alteracao",
    ),
]
_SEM_TRUNCATE = (
    "ficheiro_bancario",
    "lote",
    "instrucao",
    "contribuicao",
    "excecao",
    "excecao_evento",
)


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


def upgrade() -> None:
    # --- regra 6.2: o dia é o D-salário do banco criador ---
    op.drop_constraint(op.f("ck_kixikila_dia_liquidacao"), "kixikila", type_="check")
    op.alter_column("kixikila", "dia_liquidacao", new_column_name="dia_salario")
    op.create_check_constraint(
        op.f("ck_kixikila_dia_salario"), "kixikila", "dia_salario BETWEEN 1 AND 31"
    )
    op.execute(_sorteio_imutavel("dia_salario"))

    op.create_unique_constraint(
        op.f("uq_participacao_id_banco_id"), "participacao", ["id", "banco_id"]
    )

    # --- conta fixa do IVA (questão 10) ---
    op.execute(
        sa.text(
            "INSERT INTO conta_razao (id, codigo, tipo) VALUES (:id, :codigo, :codigo)"
            " ON CONFLICT (codigo) DO NOTHING"
        ).bindparams(id=uuid.UUID(CONTA_IVA[0]), codigo=CONTA_IVA[1])
    )

    # --- tabelas (autogenerate, revisto) ---
    op.create_table(
        "ficheiro_bancario",
        sa.Column("banco_id", sa.Uuid(), nullable=True),
        sa.Column("lote_id", sa.Uuid(), nullable=True),
        sa.Column("direcao", sa.String(length=10), nullable=False),
        sa.Column("nome", sa.String(length=200), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("valido", sa.Boolean(), nullable=False),
        sa.Column("erro", sa.String(length=60), nullable=True),
        sa.Column("caminho_objeto", sa.String(length=500), nullable=True),
        sa.Column("registos", sa.BigInteger(), nullable=False),
        sa.Column("em", sa.DateTime(timezone=True), nullable=True),
        *_datas(),
        sa.CheckConstraint(
            "direcao IN ('envio', 'retorno')", name=op.f("ck_ficheiro_bancario_direcao")
        ),
        sa.CheckConstraint(
            "sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_ficheiro_bancario_sha256")
        ),
        sa.CheckConstraint(
            "direcao = 'envio' OR sha256 IS NOT NULL",
            name=op.f("ck_ficheiro_bancario_retorno_com_sha256"),
        ),
        sa.CheckConstraint(
            "valido OR erro IS NOT NULL", name=op.f("ck_ficheiro_bancario_invalido_com_erro")
        ),
        sa.ForeignKeyConstraint(
            ["banco_id"], ["banco.id"], name=op.f("fk_ficheiro_bancario_banco_id_banco")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ficheiro_bancario")),
        sa.UniqueConstraint("sha256", name=op.f("uq_ficheiro_bancario_sha256")),
    )
    op.create_index(
        op.f("ix_ficheiro_bancario_banco_id"), "ficheiro_bancario", ["banco_id"], unique=False
    )
    op.create_index(
        op.f("ix_ficheiro_bancario_lote_id"), "ficheiro_bancario", ["lote_id"], unique=False
    )
    op.create_table(
        "lote",
        sa.Column("banco_id", sa.Uuid(), nullable=False),
        sa.Column("tipo", sa.String(length=20), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("data_valor", sa.Date(), nullable=False),
        sa.Column("total", sa.BigInteger(), nullable=False),
        sa.Column("registos", sa.BigInteger(), nullable=False),
        sa.Column("gerado_por_operador_id", sa.Uuid(), nullable=True),
        sa.Column("gerado_por_job", sa.String(length=60), nullable=True),
        sa.Column("aprovado_por", sa.Uuid(), nullable=True),
        sa.Column("aprovado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("aprovacao_chave", sa.String(length=64), nullable=True),
        sa.Column("recusado_por", sa.Uuid(), nullable=True),
        sa.Column("recusado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("motivo_recusa", sa.String(length=500), nullable=True),
        sa.Column("enviado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ficheiro_id", sa.Uuid(), nullable=True),
        sa.Column("erro_envio", sa.String(length=60), nullable=True),
        *_datas(),
        sa.CheckConstraint(
            "tipo IN ('contribuicoes', 'pagamentos', 'comissoes', 'receita', 'taxas')",
            name=op.f("ck_lote_tipo"),
        ),
        sa.CheckConstraint(
            "estado IN ('gerado', 'aprovado', 'enviado', 'concluido', 'recusado', 'rejeitado')",
            name=op.f("ck_lote_estado_valido"),
        ),
        sa.CheckConstraint("total > 0 AND registos > 0", name=op.f("ck_lote_total")),
        sa.CheckConstraint(
            "(gerado_por_operador_id IS NULL) <> (gerado_por_job IS NULL)",
            name=op.f("ck_lote_gerado_por"),
        ),
        sa.CheckConstraint(
            "aprovado_por IS NULL OR gerado_por_operador_id IS NULL"
            " OR aprovado_por <> gerado_por_operador_id",
            name=op.f("ck_lote_quatro_olhos"),
        ),
        sa.CheckConstraint(
            "estado IN ('gerado', 'recusado') OR (aprovado_em IS NOT NULL"
            " AND (aprovado_por IS NOT NULL OR tipo = 'contribuicoes'))",
            name=op.f("ck_lote_aprovado_com_autor"),
        ),
        sa.CheckConstraint(
            "(estado = 'recusado') = (recusado_por IS NOT NULL AND motivo_recusa IS NOT NULL)",
            name=op.f("ck_lote_recusado_com_motivo"),
        ),
        sa.CheckConstraint(
            "estado NOT IN ('enviado', 'concluido')"
            " OR (enviado_em IS NOT NULL AND ficheiro_id IS NOT NULL)",
            name=op.f("ck_lote_enviado_com_ficheiro"),
        ),
        sa.CheckConstraint(
            "estado <> 'rejeitado' OR erro_envio IS NOT NULL", name=op.f("ck_lote_rejeitado")
        ),
        sa.ForeignKeyConstraint(
            ["aprovado_por"], ["operador.id"], name=op.f("fk_lote_aprovado_por_operador")
        ),
        sa.ForeignKeyConstraint(["banco_id"], ["banco.id"], name=op.f("fk_lote_banco_id_banco")),
        sa.ForeignKeyConstraint(
            ["ficheiro_id"],
            ["ficheiro_bancario.id"],
            name=op.f("fk_lote_ficheiro_id_ficheiro_bancario"),
        ),
        sa.ForeignKeyConstraint(
            ["gerado_por_operador_id"],
            ["operador.id"],
            name=op.f("fk_lote_gerado_por_operador_id_operador"),
        ),
        sa.ForeignKeyConstraint(
            ["recusado_por"], ["operador.id"], name=op.f("fk_lote_recusado_por_operador")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lote")),
    )
    op.create_index(op.f("ix_lote_banco_id"), "lote", ["banco_id"], unique=False)
    op.create_index(op.f("ix_lote_estado"), "lote", ["estado"], unique=False)
    op.create_foreign_key(
        op.f("fk_ficheiro_bancario_lote_id_lote"), "ficheiro_bancario", "lote", ["lote_id"], ["id"]
    )
    op.create_table(
        "contribuicao",
        sa.Column("ciclo_id", sa.Uuid(), nullable=False),
        sa.Column("participacao_id", sa.Uuid(), nullable=False),
        sa.Column("utilizador_id", sa.Uuid(), nullable=False),
        sa.Column("banco_id", sa.Uuid(), nullable=False),
        sa.Column("valor", sa.BigInteger(), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("creditada_em", sa.DateTime(timezone=True), nullable=True),
        *_datas(),
        sa.CheckConstraint("valor > 0", name=op.f("ck_contribuicao_valor")),
        sa.CheckConstraint(
            "estado IN ('pendente', 'creditada', 'falha')",
            name=op.f("ck_contribuicao_estado_valido"),
        ),
        sa.CheckConstraint(
            "(estado = 'creditada') = (creditada_em IS NOT NULL)",
            name=op.f("ck_contribuicao_creditada_com_data"),
        ),
        sa.ForeignKeyConstraint(
            ["banco_id"], ["banco.id"], name=op.f("fk_contribuicao_banco_id_banco")
        ),
        sa.ForeignKeyConstraint(
            ["ciclo_id"], ["ciclo.id"], name=op.f("fk_contribuicao_ciclo_id_ciclo")
        ),
        sa.ForeignKeyConstraint(
            ["participacao_id", "banco_id"],
            ["participacao.id", "participacao.banco_id"],
            name="fk_contribuicao_participacao_banco",
        ),
        sa.ForeignKeyConstraint(
            ["participacao_id", "utilizador_id"],
            ["participacao.id", "participacao.utilizador_id"],
            name="fk_contribuicao_participacao_dono",
        ),
        sa.ForeignKeyConstraint(
            ["utilizador_id"],
            ["utilizador.id"],
            name=op.f("fk_contribuicao_utilizador_id_utilizador"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contribuicao")),
        sa.UniqueConstraint(
            "ciclo_id", "participacao_id", name=op.f("uq_contribuicao_ciclo_id_participacao_id")
        ),
    )
    op.create_index(op.f("ix_contribuicao_banco_id"), "contribuicao", ["banco_id"], unique=False)
    op.create_index(
        op.f("ix_contribuicao_utilizador_id"), "contribuicao", ["utilizador_id"], unique=False
    )
    op.create_table(
        "instrucao",
        sa.Column("lote_id", sa.Uuid(), nullable=False),
        sa.Column("tipo", sa.String(length=10), nullable=False),
        sa.Column("finalidade", sa.String(length=20), nullable=False),
        sa.Column("valor", sa.BigInteger(), nullable=False),
        sa.Column("destino", sa.String(length=20), nullable=False),
        sa.Column("conta_bancaria_id", sa.Uuid(), nullable=True),
        sa.Column("banco_destino_id", sa.Uuid(), nullable=True),
        sa.Column("ciclo_id", sa.Uuid(), nullable=True),
        sa.Column("contribuicao_id", sa.Uuid(), nullable=True),
        sa.Column("referencia", sa.String(length=35), nullable=False),
        sa.Column("chave", sa.String(length=128), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("motivo_retorno", sa.String(length=40), nullable=True),
        sa.Column("retorno_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ficheiro_retorno_id", sa.Uuid(), nullable=True),
        *_datas(),
        sa.CheckConstraint("referencia ~ '^[A-Z0-9]{1,35}$'", name=op.f("ck_instrucao_referencia")),
        sa.CheckConstraint("valor > 0", name=op.f("ck_instrucao_valor")),
        sa.CheckConstraint("tipo IN ('debito', 'credito')", name=op.f("ck_instrucao_tipo")),
        sa.CheckConstraint(
            "finalidade IN ('contribuicao', 'pagamento', 'comissao', 'receita', 'taxa_anual')",
            name=op.f("ck_instrucao_finalidade"),
        ),
        sa.CheckConstraint(
            "estado IN ('pendente', 'enviada', 'executada', 'recusada', 'revogada')",
            name=op.f("ck_instrucao_estado_valido"),
        ),
        sa.CheckConstraint(
            "destino IN ('participante', 'banco', 'kixi')", name=op.f("ck_instrucao_destino")
        ),
        sa.CheckConstraint(
            "(destino = 'participante') = (conta_bancaria_id IS NOT NULL)"
            " AND (destino = 'banco') = (banco_destino_id IS NOT NULL)",
            name=op.f("ck_instrucao_destino_completo"),
        ),
        sa.CheckConstraint(
            "(tipo = 'debito') = (finalidade IN ('contribuicao', 'taxa_anual'))"
            " AND (finalidade NOT IN ('contribuicao', 'taxa_anual', 'pagamento')"
            "      OR destino = 'participante')"
            " AND (finalidade <> 'comissao' OR destino = 'banco')"
            " AND (finalidade <> 'receita' OR destino = 'kixi')"
            " AND (finalidade <> 'contribuicao' OR contribuicao_id IS NOT NULL)"
            " AND (finalidade NOT IN ('contribuicao', 'pagamento') OR ciclo_id IS NOT NULL)",
            name=op.f("ck_instrucao_finalidade_coerente"),
        ),
        sa.CheckConstraint(
            "estado NOT IN ('executada', 'recusada') OR retorno_em IS NOT NULL",
            name=op.f("ck_instrucao_retorno_com_data"),
        ),
        sa.ForeignKeyConstraint(
            ["banco_destino_id"], ["banco.id"], name=op.f("fk_instrucao_banco_destino_id_banco")
        ),
        sa.ForeignKeyConstraint(
            ["ciclo_id"], ["ciclo.id"], name=op.f("fk_instrucao_ciclo_id_ciclo")
        ),
        sa.ForeignKeyConstraint(
            ["conta_bancaria_id"],
            ["conta_bancaria.id"],
            name=op.f("fk_instrucao_conta_bancaria_id_conta_bancaria"),
        ),
        sa.ForeignKeyConstraint(
            ["contribuicao_id"],
            ["contribuicao.id"],
            name=op.f("fk_instrucao_contribuicao_id_contribuicao"),
        ),
        sa.ForeignKeyConstraint(
            ["ficheiro_retorno_id"],
            ["ficheiro_bancario.id"],
            name=op.f("fk_instrucao_ficheiro_retorno_id_ficheiro_bancario"),
        ),
        sa.ForeignKeyConstraint(["lote_id"], ["lote.id"], name=op.f("fk_instrucao_lote_id_lote")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instrucao")),
        sa.UniqueConstraint("referencia", name=op.f("uq_instrucao_referencia")),
    )
    op.create_index(op.f("ix_instrucao_ciclo_id"), "instrucao", ["ciclo_id"], unique=False)
    op.create_index(
        op.f("ix_instrucao_contribuicao_id"), "instrucao", ["contribuicao_id"], unique=False
    )
    op.create_index(op.f("ix_instrucao_lote_id"), "instrucao", ["lote_id"], unique=False)
    op.create_index(
        "ux_instrucao_chave_ativa",
        "instrucao",
        ["chave"],
        unique=True,
        postgresql_where=sa.text("estado <> 'revogada'"),
    )
    op.create_table(
        "excecao",
        sa.Column("tipo", sa.String(length=40), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("chave", sa.String(length=160), nullable=False),
        sa.Column("banco_id", sa.Uuid(), nullable=True),
        sa.Column("ciclo_id", sa.Uuid(), nullable=True),
        sa.Column("contribuicao_id", sa.Uuid(), nullable=True),
        sa.Column("lote_id", sa.Uuid(), nullable=True),
        sa.Column("ficheiro_id", sa.Uuid(), nullable=True),
        sa.Column("instrucao_id", sa.Uuid(), nullable=True),
        sa.Column("utilizador_id", sa.Uuid(), nullable=True),
        sa.Column("detalhe", sa.String(length=200), nullable=True),
        sa.Column("escalada_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("escalada_por", sa.Uuid(), nullable=True),
        sa.Column("resolvida_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolvida_por", sa.Uuid(), nullable=True),
        sa.Column("resolucao_automatica", sa.Boolean(), nullable=False),
        sa.Column("nota_resolucao", sa.String(length=500), nullable=True),
        *_datas(),
        sa.CheckConstraint(
            "tipo IN ('contribuicao_em_falta', 'incumprimento_reportado', 'envio_falhado',"
            " 'ficheiro_rejeitado', 'referencia_desconhecida', 'valor_divergente',"
            " 'pagamento_falhado', 'balancete_desequilibrado')",
            name=op.f("ck_excecao_tipo"),
        ),
        sa.CheckConstraint(
            "estado IN ('aberta', 'escalada', 'resolvida')", name=op.f("ck_excecao_estado_valido")
        ),
        sa.CheckConstraint(
            "estado <> 'escalada' OR escalada_em IS NOT NULL",
            name=op.f("ck_excecao_escalada_com_data"),
        ),
        sa.CheckConstraint(
            "(estado = 'resolvida') = (resolvida_em IS NOT NULL)"
            " AND (estado <> 'resolvida' OR resolucao_automatica"
            "      OR (resolvida_por IS NOT NULL AND nota_resolucao IS NOT NULL))",
            name=op.f("ck_excecao_resolvida_completa"),
        ),
        sa.CheckConstraint(
            "tipo <> 'incumprimento_reportado' OR utilizador_id IS NOT NULL",
            name=op.f("ck_excecao_incumprimento_com_cliente"),
        ),
        sa.ForeignKeyConstraint(["banco_id"], ["banco.id"], name=op.f("fk_excecao_banco_id_banco")),
        sa.ForeignKeyConstraint(["ciclo_id"], ["ciclo.id"], name=op.f("fk_excecao_ciclo_id_ciclo")),
        sa.ForeignKeyConstraint(
            ["contribuicao_id"],
            ["contribuicao.id"],
            name=op.f("fk_excecao_contribuicao_id_contribuicao"),
        ),
        sa.ForeignKeyConstraint(
            ["escalada_por"], ["operador.id"], name=op.f("fk_excecao_escalada_por_operador")
        ),
        sa.ForeignKeyConstraint(
            ["ficheiro_id"],
            ["ficheiro_bancario.id"],
            name=op.f("fk_excecao_ficheiro_id_ficheiro_bancario"),
        ),
        sa.ForeignKeyConstraint(
            ["instrucao_id"], ["instrucao.id"], name=op.f("fk_excecao_instrucao_id_instrucao")
        ),
        sa.ForeignKeyConstraint(["lote_id"], ["lote.id"], name=op.f("fk_excecao_lote_id_lote")),
        sa.ForeignKeyConstraint(
            ["resolvida_por"], ["operador.id"], name=op.f("fk_excecao_resolvida_por_operador")
        ),
        sa.ForeignKeyConstraint(
            ["utilizador_id"], ["utilizador.id"], name=op.f("fk_excecao_utilizador_id_utilizador")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_excecao")),
    )
    op.create_index(op.f("ix_excecao_banco_id"), "excecao", ["banco_id"], unique=False)
    op.create_index(op.f("ix_excecao_ciclo_id"), "excecao", ["ciclo_id"], unique=False)
    op.create_index(op.f("ix_excecao_estado"), "excecao", ["estado"], unique=False)
    op.create_index(op.f("ix_excecao_utilizador_id"), "excecao", ["utilizador_id"], unique=False)
    op.create_index(
        "ux_excecao_chave_aberta",
        "excecao",
        ["chave"],
        unique=True,
        postgresql_where=sa.text("estado <> 'resolvida'"),
    )
    op.create_table(
        "excecao_evento",
        sa.Column("excecao_id", sa.Uuid(), nullable=False),
        sa.Column("evento", sa.String(length=20), nullable=False),
        sa.Column("ator", sa.String(length=80), nullable=False),
        sa.Column("nota", sa.String(length=500), nullable=True),
        sa.Column(
            "em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "evento IN ('aberta', 'escalada', 'resolvida', 'resolvida_auto', 'reaberta')",
            name=op.f("ck_excecao_evento_evento"),
        ),
        sa.ForeignKeyConstraint(
            ["excecao_id"], ["excecao.id"], name=op.f("fk_excecao_evento_excecao_id_excecao")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_excecao_evento")),
    )
    op.create_index(
        op.f("ix_excecao_evento_excecao_id"), "excecao_evento", ["excecao_id"], unique=False
    )

    # --- regras que só a BD garante ---
    for funcao, corpo in _FUNCOES.items():
        op.execute(corpo)
        op.execute(f"REVOKE ALL ON FUNCTION {funcao}() FROM PUBLIC")
    gatilhos = list(_GATILHOS)
    for tabela, extra in TABELAS.items():
        argumentos = ", ".join(f"'{campo}'" for campo in extra)
        gatilhos.append(
            (
                tabela,
                f"trg_{tabela}_auditoria",
                "AFTER INSERT OR UPDATE OR DELETE",
                f"kixi_auditar({argumentos})",
            )
        )
    for tabela, nome, quando, funcao in gatilhos:
        chamada = funcao if "(" in funcao else f"{funcao}()"
        op.execute(
            f"CREATE TRIGGER {nome} {quando} ON {tabela} FOR EACH ROW EXECUTE FUNCTION {chamada}"
        )
        op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER {nome}")
    for tabela in TABELAS:
        op.execute(
            f"CREATE TRIGGER trg_{tabela}_auditoria_truncate AFTER TRUNCATE ON {tabela}"
            " FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()"
        )
        op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER trg_{tabela}_auditoria_truncate")
    for tabela in _SEM_TRUNCATE:
        op.execute(
            f"CREATE TRIGGER trg_{tabela}_sem_truncate BEFORE TRUNCATE ON {tabela}"
            " FOR EACH STATEMENT EXECUTE FUNCTION kixi_recusar_alteracao()"
        )
        op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER trg_{tabela}_sem_truncate")
    for tabela in ("lote", "instrucao"):
        op.execute(
            f"CREATE CONSTRAINT TRIGGER trg_{tabela}_total_confere AFTER INSERT ON {tabela}"
            " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION lote_total_confere()"
        )
        op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER trg_{tabela}_total_confere")


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_ciclo_estado ON ciclo")
    for tabela in ("excecao_evento", "excecao", "instrucao", "contribuicao"):
        op.drop_table(tabela)
    op.drop_constraint(
        op.f("fk_ficheiro_bancario_lote_id_lote"), "ficheiro_bancario", type_="foreignkey"
    )
    op.drop_table("lote")
    op.drop_table("ficheiro_bancario")
    for funcao in _FUNCOES:
        op.execute(f"DROP FUNCTION {funcao}()")
    # A conta do IVA só sai se não tiver lançamentos (o razão é só de acrescento).
    op.execute("ALTER TABLE conta_razao DISABLE TRIGGER trg_conta_razao_so_acrescento")
    op.execute(
        sa.text(
            "DELETE FROM conta_razao c WHERE c.codigo = :codigo"
            " AND NOT EXISTS (SELECT 1 FROM lancamento l WHERE l.conta_id = c.id)"
        ).bindparams(codigo=CONTA_IVA[1])
    )
    op.execute("ALTER TABLE conta_razao ENABLE ALWAYS TRIGGER trg_conta_razao_so_acrescento")
    op.drop_constraint(op.f("uq_participacao_id_banco_id"), "participacao", type_="unique")
    op.drop_constraint(op.f("ck_kixikila_dia_salario"), "kixikila", type_="check")
    op.alter_column("kixikila", "dia_salario", new_column_name="dia_liquidacao")
    op.create_check_constraint(
        op.f("ck_kixikila_dia_liquidacao"), "kixikila", "dia_liquidacao BETWEEN 1 AND 28"
    )
    op.execute(
        _sorteio_imutavel("dia_liquidacao").replace(
            """            -- S4: concluída é final.
            IF OLD.estado = 'concluida' AND NEW.estado <> 'concluida' THEN
                RAISE EXCEPTION 'a kixikila % já está concluída', OLD.id
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
""",
            "",
        )
    )
