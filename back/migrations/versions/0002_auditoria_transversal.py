"""Auditoria transversal: um trigger em cada tabela (RF-BKO-06, RNF-12, RNF-13).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29

Cada INSERT, UPDATE, DELETE ou TRUNCATE numa tabela de negócio escreve uma linha em
`auditoria`, na mesma transação de BD (se a escrita for desfeita, a auditoria também é):

- ator, IP e id de correlação vêm de `set_config('kixi.*', ..., true)`, que a `SessaoKixi`
  preenche no início de cada transação; sem eles (psql, scripts), o ator é `bd:<papel>`;
- ação: a dada por `com_acao(...)` (`kixi.acao`) ou criar / alterar / apagar / truncar;
- antes/depois: a linha inteira no INSERT e no DELETE; no UPDATE, só os campos que mudaram;
- dados pessoais e segredos ficam "[omitido]" (`kixi_campo_pessoal`): por nome e padrão,
  sem distinguir maiúsculas, a qualquer profundidade do JSON; todas as colunas `bytea`;
  e os campos extra dados ao trigger. Vê-se que o campo mudou, mas não o valor.

Segurança (revisão S0, passo 2):
- funções SECURITY DEFINER com search_path fixo; EXECUTE retirado a PUBLIC. Em produção,
  só `kixi_app` recebe EXECUTE em `kixi_registar_evento` (tarefa de devops). Os triggers
  disparam sem precisar de EXECUTE;
- `kixi_auditar` só aceita tabelas do esquema `public` (uma tabela temporária com um
  trigger próprio não consegue escrever registos falsos);
- os triggers de auditoria e os de imutabilidade da 0001 ficam ENABLE ALWAYS: disparam
  mesmo com `session_replication_role = replica`;
- limite: o papel da aplicação escolhe o ator (`set_config`, `p_ator`). Tornar o histórico
  à prova de quem controla a aplicação exige encadeamento por hash/HMAC (recomendação).

Tabelas novas: criar os dois triggers (ver back/migrations/versions/README.md);
`tests/integration/test_auditoria_transversal.py` falha se alguma tabela ficar sem eles.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_CABECALHO = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
_SEM_DEFINER = "SET search_path = pg_catalog, public, pg_temp"

# Tabela -> campos pessoais extra a omitir, além de `kixi_campo_pessoal` e das colunas bytea.
TABELAS_AUDITADAS: dict[str, tuple[str, ...]] = {
    "banco": (),
    "utilizador": (),
    "conta_bancaria": (),
    "operador": ("nome",),
    "parametro": (),
    "conta_razao": (),
    "transacao_razao": (),
    "lancamento": (),
}

# Triggers da 0001 que também passam a ENABLE ALWAYS.
TRIGGERS_0001 = (
    *(
        (tabela, f"trg_{tabela}_{sufixo}")
        for tabela in ("conta_razao", "transacao_razao", "lancamento", "auditoria")
        for sufixo in ("so_acrescento", "sem_truncate")
    ),
    ("transacao_razao", "trg_transacao_razao_carimbo"),
    ("lancamento", "trg_lancamento_mesma_transacao"),
    ("transacao_razao", "trg_transacao_razao_equilibrada"),
    ("lancamento", "trg_lancamento_equilibrado"),
    ("parametro", "trg_parametro_proteger_versao"),
    ("parametro", "trg_parametro_sem_truncate"),
)

_FUNCOES = [
    # UUIDv7 na BD (o PostgreSQL 16 ainda não o tem; chega no 18): os 48 primeiros bits de
    # um UUIDv4 passam a ser os milissegundos Unix, e os bits de versão passam de 4 a 7.
    f"""
    CREATE FUNCTION kixi_uuid7() RETURNS uuid LANGUAGE sql VOLATILE {_SEM_DEFINER} AS $$
        SELECT encode(
            set_bit(set_bit(
                overlay(uuid_send(gen_random_uuid())
                        PLACING substring(int8send(
                            floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint
                        ) FROM 3)
                        FROM 1 FOR 6),
                52, 1), 53, 1),
            'hex')::uuid
    $$
    """,
    # Lista negra por nome (RNF-13). Tokens separados por "_": apanha `nif_cliente`,
    # `iban_destino`, `data_nascimento`... `nome` sozinho não entra (banco.nome não é
    # pessoal); vai como campo extra onde for (operador, eventos).
    f"""
    CREATE FUNCTION kixi_campo_pessoal(chave text, extra text[]) RETURNS boolean
    LANGUAGE sql IMMUTABLE {_SEM_DEFINER} AS $$
        SELECT k = ANY(coalesce(extra, '{{}}'::text[]))
            OR k ~ ('(^|_)(bi|nif|iban|email|telefone|telemovel|morada|nascimento'
                    '|nome_completo)(_|$)')
            OR k ~ ('(_cifrado$|_hash$|^hash_|segredo|palavra_passe|password'
                    '|numero_conta|token)')
        FROM lower(chave) AS k
    $$
    """,
    # Recursiva: objetos e listas a qualquer profundidade (ex.: {"cliente": {"bi": ...}}).
    f"""
    CREATE FUNCTION kixi_auditoria_omitir(dados jsonb, extra text[]) RETURNS jsonb
    LANGUAGE plpgsql IMMUTABLE {_SEM_DEFINER} AS $$
    DECLARE
        v_resultado jsonb;
    BEGIN
        IF dados IS NULL THEN
            RETURN NULL;
        ELSIF jsonb_typeof(dados) = 'object' THEN
            SELECT coalesce(jsonb_object_agg(
                       chave,
                       CASE WHEN kixi_campo_pessoal(chave, extra) THEN '"[omitido]"'::jsonb
                            ELSE kixi_auditoria_omitir(valor, extra) END),
                   '{{}}'::jsonb)
              INTO v_resultado
              FROM jsonb_each(dados) AS campo(chave, valor);
            RETURN v_resultado;
        ELSIF jsonb_typeof(dados) = 'array' THEN
            SELECT coalesce(jsonb_agg(kixi_auditoria_omitir(elemento, extra) ORDER BY i),
                            '[]'::jsonb)
              INTO v_resultado
              FROM jsonb_array_elements(dados) WITH ORDINALITY AS lista(elemento, i);
            RETURN v_resultado;
        END IF;
        RETURN dados;
    END $$
    """,
    f"""
    CREATE FUNCTION kixi_auditar() RETURNS trigger LANGUAGE plpgsql {_CABECALHO} AS $$
    DECLARE
        v_velha jsonb;
        v_nova jsonb;
        v_antes jsonb;
        v_depois jsonb;
        v_id text;
        v_omitir text[];
    BEGIN
        IF TG_TABLE_SCHEMA <> 'public' THEN
            RAISE EXCEPTION 'kixi_auditar só audita tabelas do esquema public'
                USING ERRCODE = 'insufficient_privilege';
        END IF;

        IF TG_LEVEL = 'STATEMENT' THEN
            v_id := '*';  -- TRUNCATE
        ELSIF TG_OP = 'INSERT' THEN
            v_depois := to_jsonb(NEW);
            v_id := NEW.id::text;
        ELSIF TG_OP = 'DELETE' THEN
            v_antes := to_jsonb(OLD);
            v_id := OLD.id::text;
        ELSE
            v_id := NEW.id::text;
            v_velha := to_jsonb(OLD);
            v_nova := to_jsonb(NEW);
            -- Só os campos que mudaram.
            SELECT jsonb_object_agg(chave, v_velha -> chave),
                   jsonb_object_agg(chave, v_nova -> chave)
              INTO v_antes, v_depois
              FROM jsonb_object_keys(v_nova) AS chave
             WHERE v_velha -> chave IS DISTINCT FROM v_nova -> chave;
            IF v_depois IS NULL THEN
                RETURN NULL;  -- UPDATE sem alterações
            END IF;
        END IF;

        -- Campos extra do trigger + todas as colunas bytea (cifradas ou binárias).
        SELECT coalesce(array_agg(attname::text), '{{}}') || coalesce(TG_ARGV, '{{}}')
          INTO v_omitir
          FROM pg_attribute
         WHERE attrelid = TG_RELID AND attnum > 0 AND NOT attisdropped
           AND atttypid = 'bytea'::regtype;

        INSERT INTO auditoria
            (id, ator, acao, entidade, entidade_id, antes, depois, ip, id_correlacao)
        VALUES (
            kixi_uuid7(),
            coalesce(nullif(current_setting('kixi.ator', true), ''), 'bd:' || session_user),
            coalesce(
                nullif(current_setting('kixi.acao', true), ''),
                CASE TG_OP WHEN 'INSERT' THEN 'criar' WHEN 'UPDATE' THEN 'alterar'
                           WHEN 'DELETE' THEN 'apagar' ELSE 'truncar' END),
            TG_TABLE_NAME,
            v_id,
            kixi_auditoria_omitir(v_antes, v_omitir),
            kixi_auditoria_omitir(v_depois, v_omitir),
            nullif(current_setting('kixi.ip', true), '')::inet,
            nullif(current_setting('kixi.id_correlacao', true), '')
        );
        RETURN NULL;
    END $$
    """,
    # Eventos sem escrita de negócio (consultas a dados completos, logins...). No detalhe
    # livre, `nome` também se omite.
    f"""
    CREATE FUNCTION kixi_registar_evento(
        p_ator text, p_acao text, p_entidade text, p_entidade_id text,
        p_detalhe jsonb, p_ip inet, p_id_correlacao text
    ) RETURNS void LANGUAGE sql {_CABECALHO} AS $$
        INSERT INTO auditoria
            (id, ator, acao, entidade, entidade_id, antes, depois, ip, id_correlacao)
        VALUES (kixi_uuid7(), p_ator, p_acao, p_entidade, p_entidade_id, NULL,
                kixi_auditoria_omitir(p_detalhe, ARRAY['nome']), p_ip, p_id_correlacao)
    $$
    """,
    "REVOKE EXECUTE ON FUNCTION kixi_uuid7() FROM PUBLIC",
    "REVOKE EXECUTE ON FUNCTION kixi_auditar() FROM PUBLIC",
    "REVOKE EXECUTE ON FUNCTION "
    "kixi_registar_evento(text, text, text, text, jsonb, inet, text) FROM PUBLIC",
]


def _argumentos(extra: tuple[str, ...]) -> str:
    return ", ".join(f"'{campo}'" for campo in extra)


def upgrade() -> None:
    for comando in _FUNCOES:
        op.execute(comando)
    for tabela, extra in TABELAS_AUDITADAS.items():
        op.execute(
            f"CREATE TRIGGER trg_{tabela}_auditoria "
            f"AFTER INSERT OR UPDATE OR DELETE ON {tabela} "
            f"FOR EACH ROW EXECUTE FUNCTION kixi_auditar({_argumentos(extra)})"
        )
        op.execute(
            f"CREATE TRIGGER trg_{tabela}_auditoria_truncate "
            f"AFTER TRUNCATE ON {tabela} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()"
        )
        for trigger in (f"trg_{tabela}_auditoria", f"trg_{tabela}_auditoria_truncate"):
            op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER {trigger}")
    for tabela, trigger in TRIGGERS_0001:
        op.execute(f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER {trigger}")


def downgrade() -> None:
    for tabela, trigger in TRIGGERS_0001:
        op.execute(f"ALTER TABLE {tabela} ENABLE TRIGGER {trigger}")
    for tabela in TABELAS_AUDITADAS:
        op.execute(f"DROP TRIGGER trg_{tabela}_auditoria_truncate ON {tabela}")
        op.execute(f"DROP TRIGGER trg_{tabela}_auditoria ON {tabela}")
    op.execute("DROP FUNCTION kixi_registar_evento(text, text, text, text, jsonb, inet, text)")
    op.execute("DROP FUNCTION kixi_auditar()")
    op.execute("DROP FUNCTION kixi_auditoria_omitir(jsonb, text[])")
    op.execute("DROP FUNCTION kixi_campo_pessoal(text, text[])")
    op.execute("DROP FUNCTION kixi_uuid7()")
