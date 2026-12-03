"""Auditoria particionada por mês e selada por hash encadeado (RNF-12; revisão de segurança S0).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-03

1. **Partição mensal.** `auditoria` passa a tabela particionada por RANGE de `em` (meses em
   UTC: `auditoria_pAAAA_MM`), com uma partição DEFAULT (`auditoria_padrao`) que só apanha o
   imprevisto (o job alerta se ela tiver linhas). Os dados, os índices, os triggers só de
   acrescento (ENABLE ALWAYS) e os GRANTs de tabela passam para a nova tabela. A chave
   primária passa a `(id, em)` (o PostgreSQL exige a chave de partição); o id continua a ser
   um UUIDv7 gerado pela BD.
   - Os triggers de linha do pai clonam-se para cada partição (também as futuras); o de
     TRUNCATE é por instrução e não se clona, por isso `kixi_auditoria_particao` cria-o em
     cada partição.
   - `kixi_auditoria_garantir_particoes(meses)` (SECURITY DEFINER, do dono) cria as partições
     do mês atual e dos `meses` seguintes; o job `kixi.auditoria.manter` chama-a com
     `ParametrosAuditoria.meses_particoes_futuras`. As partições novas pertencem ao dono e
     não dão acesso a ninguém: a app só lê pelo pai (permissoes.sql).
   - Retenção de 10 anos (RNF-12): nada se apaga. Uma partição com mais de 10 anos sai com
     `ALTER TABLE auditoria DETACH PARTITION auditoria_pAAAA_MM` (só o dono), arquiva-se
     (pg_dump da partição, com os selos e a chave de verificação) e só depois se decide o
     DROP. Decisão operacional, com quatro olhos; o job só a lista.
   - Se a DEFAULT receber linhas, criar a partição desse mês falha (as linhas estão na
     DEFAULT): como dono, DETACH da DEFAULT, criar a partição, copiar as linhas, e voltar a
     ligar a DEFAULT vazia. Não deve acontecer com o job a correr (garante 3 meses à frente).
2. **Selagem.** `auditoria_selo` (só de acrescento) guarda a cadeia de selos: intervalo de
   ids, n.º de linhas, SHA-256 do bloco e HMAC encadeado (ver `auditoria/domain.py`). O
   trigger `kixi_auditoria_selo_encadear` só aceita o selo seguinte da cadeia (número + 1,
   `hash_anterior` igual ao último `hash_encadeado`, ids depois do último). O HMAC não se
   verifica na BD (a chave não está lá): `python -m kixi.cli verificar-auditoria`.
   `auditoria_selo` não tem trigger de auditoria: é ela própria parte da auditoria (cada
   selo seria uma linha nova por selar, a cada execução).

Bloqueio: a migração faz LOCK ACCESS EXCLUSIVE na `auditoria` e copia as linhas; com a
auditoria a crescer, correr numa janela sem tráfego (cada escrita de negócio escreve nela).
"""

from alembic import op

from kixi.modules.parametros.domain import PARAMETROS_AUDITORIA_PADRAO

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

_SP = "SET search_path = pg_catalog, public, pg_temp"
_COLUNAS = "id, ator, acao, entidade, entidade_id, antes, depois, ip, id_correlacao, em"
_DEFINICAO_COLUNAS = """
    ator varchar(80) NOT NULL,
    acao varchar(80) NOT NULL,
    entidade varchar(40) NOT NULL,
    entidade_id varchar(64) NOT NULL,
    antes jsonb,
    depois jsonb,
    ip inet,
    id_correlacao varchar(64),
    em timestamptz NOT NULL DEFAULT now(),
    id uuid NOT NULL
"""


def _copiar_grants(origem: str, destino: str) -> str:
    """GRANTs de tabela de `origem` (exceto os do dono) repetidos em `destino`."""
    return f"""
    DO $$
    DECLARE
        r record;
    BEGIN
        FOR r IN
            SELECT a.privilege_type, a.grantee
              FROM pg_class c, aclexplode(c.relacl) a
             WHERE c.oid = 'public.{origem}'::regclass AND a.grantee <> c.relowner
        LOOP
            EXECUTE format('GRANT %s ON public.{destino} TO %s', r.privilege_type,
                           CASE WHEN r.grantee = 0 THEN 'PUBLIC'
                                ELSE quote_ident(pg_get_userbyid(r.grantee)) END);
        END LOOP;
    END $$
    """


def _triggers_so_acrescento(tabela: str) -> list[str]:
    return [
        f"CREATE TRIGGER trg_{tabela}_so_acrescento BEFORE UPDATE OR DELETE ON {tabela}"
        " FOR EACH ROW EXECUTE FUNCTION kixi_recusar_alteracao()",
        f"CREATE TRIGGER trg_{tabela}_sem_truncate BEFORE TRUNCATE ON {tabela}"
        " FOR EACH STATEMENT EXECUTE FUNCTION kixi_recusar_alteracao()",
        f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER trg_{tabela}_so_acrescento",
        f"ALTER TABLE {tabela} ENABLE ALWAYS TRIGGER trg_{tabela}_sem_truncate",
    ]


_FUNCOES_PARTICAO = [
    # Uma partição por mês, em UTC. Devolve true se a criou. Sem EXECUTE para PUBLIC:
    # só a chamam o dono e a garantir (SECURITY DEFINER).
    f"""
    CREATE FUNCTION kixi_auditoria_particao(p_mes date) RETURNS boolean
    LANGUAGE plpgsql {_SP} AS $$
    DECLARE
        v_inicio date := date_trunc('month', p_mes)::date;
        v_fim date := (date_trunc('month', p_mes) + interval '1 month')::date;
        v_nome text := 'auditoria_p' || to_char(v_inicio, 'YYYY_MM');
    BEGIN
        IF to_regclass('public.' || v_nome) IS NOT NULL THEN
            RETURN false;
        END IF;
        EXECUTE format(
            'CREATE TABLE public.%I PARTITION OF public.auditoria FOR VALUES FROM (%L) TO (%L)',
            v_nome, to_char(v_inicio, 'YYYY-MM-DD') || ' 00:00:00+00',
            to_char(v_fim, 'YYYY-MM-DD') || ' 00:00:00+00');
        -- O trigger de TRUNCATE é por instrução: não se clona do pai.
        EXECUTE format('CREATE TRIGGER trg_auditoria_sem_truncate BEFORE TRUNCATE ON public.%I'
                       ' FOR EACH STATEMENT EXECUTE FUNCTION kixi_recusar_alteracao()', v_nome);
        EXECUTE format('ALTER TABLE public.%I ENABLE ALWAYS TRIGGER trg_auditoria_sem_truncate',
                       v_nome);
        -- Sem acesso direto: a app lê e escreve (pelos triggers) só pelo pai.
        EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC', v_nome);
        RETURN true;
    END $$
    """,
    # O job (kixi_app, sem CREATE) chama esta: cria as que faltarem do mês atual até
    # `p_meses` à frente. lock_timeout curto: se a auditoria estiver ocupada, tenta na
    # execução seguinte em vez de bloquear as escritas.
    f"""
    CREATE FUNCTION kixi_auditoria_garantir_particoes(p_meses integer) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER {_SP} SET lock_timeout = '5s' AS $$
    DECLARE
        v_mes date := date_trunc('month', now() AT TIME ZONE 'UTC')::date;
        v_criadas integer := 0;
    BEGIN
        IF p_meses IS NULL OR p_meses < 0 OR p_meses > 24 THEN
            RAISE EXCEPTION 'meses à frente fora de 0..24: %', p_meses
                USING ERRCODE = 'invalid_parameter_value';
        END IF;
        PERFORM pg_advisory_xact_lock(hashtext('kixi_auditoria_particoes'));
        FOR i IN 0..p_meses LOOP
            IF kixi_auditoria_particao((v_mes + make_interval(months => i))::date) THEN
                v_criadas := v_criadas + 1;
            END IF;
        END LOOP;
        RETURN v_criadas;
    END $$
    """,
    # A partição DEFAULT devia estar vazia: o job alerta se não estiver.
    f"""
    CREATE FUNCTION kixi_auditoria_linhas_na_padrao() RETURNS bigint
    LANGUAGE sql STABLE SECURITY DEFINER {_SP} AS $$
        SELECT count(*) FROM public.auditoria_padrao
    $$
    """,
    "REVOKE EXECUTE ON FUNCTION kixi_auditoria_particao(date) FROM PUBLIC",
    "REVOKE EXECUTE ON FUNCTION kixi_auditoria_garantir_particoes(integer) FROM PUBLIC",
    "REVOKE EXECUTE ON FUNCTION kixi_auditoria_linhas_na_padrao() FROM PUBLIC",
]

_SELO = [
    """
    CREATE TABLE auditoria_selo (
        numero bigint NOT NULL,
        id_inicio uuid NOT NULL,
        id_fim uuid NOT NULL,
        n_linhas integer NOT NULL,
        hash_bloco bytea NOT NULL,
        hash_anterior bytea NOT NULL,
        hash_encadeado bytea NOT NULL,
        chave_id varchar(16) NOT NULL,
        versao_formato smallint NOT NULL,
        selado_em timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_auditoria_selo PRIMARY KEY (numero),
        CONSTRAINT uq_auditoria_selo_id_fim UNIQUE (id_fim),
        CONSTRAINT ck_auditoria_selo_numero_positivo CHECK (numero >= 1),
        CONSTRAINT ck_auditoria_selo_intervalo CHECK (id_inicio <= id_fim),
        CONSTRAINT ck_auditoria_selo_n_linhas CHECK (n_linhas >= 1),
        CONSTRAINT ck_auditoria_selo_hashes_sha256 CHECK (
            octet_length(hash_bloco) = 32 AND octet_length(hash_anterior) = 32
            AND octet_length(hash_encadeado) = 32)
    )
    """,
    # A cadeia não se bifurca nem salta: só entra o selo seguinte ao último.
    f"""
    CREATE FUNCTION kixi_auditoria_selo_encadear() RETURNS trigger
    LANGUAGE plpgsql {_SP} AS $$
    DECLARE
        v_ultimo auditoria_selo%ROWTYPE;
    BEGIN
        SELECT * INTO v_ultimo FROM auditoria_selo ORDER BY numero DESC LIMIT 1;
        IF NOT FOUND THEN
            IF NEW.numero <> 1 OR NEW.hash_anterior <> decode(repeat('00', 32), 'hex') THEN
                RAISE EXCEPTION 'o primeiro selo tem o número 1 e o hash anterior a zeros'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
        ELSIF NEW.numero <> v_ultimo.numero + 1
              OR NEW.hash_anterior <> v_ultimo.hash_encadeado
              OR NEW.id_inicio <= v_ultimo.id_fim THEN
            RAISE EXCEPTION 'o selo % não continua a cadeia (último: %)',
                NEW.numero, v_ultimo.numero
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        NEW.selado_em := now();
        RETURN NEW;
    END $$
    """,
    "REVOKE EXECUTE ON FUNCTION kixi_auditoria_selo_encadear() FROM PUBLIC",
    "CREATE TRIGGER trg_auditoria_selo_encadear BEFORE INSERT ON auditoria_selo"
    " FOR EACH ROW EXECUTE FUNCTION kixi_auditoria_selo_encadear()",
    "ALTER TABLE auditoria_selo ENABLE ALWAYS TRIGGER trg_auditoria_selo_encadear",
    *_triggers_so_acrescento("auditoria_selo"),
]


def upgrade() -> None:
    meses = PARAMETROS_AUDITORIA_PADRAO.meses_particoes_futuras
    op.execute("LOCK TABLE auditoria IN ACCESS EXCLUSIVE MODE")
    op.execute("ALTER TABLE auditoria RENAME TO auditoria_antiga")
    op.execute("ALTER TABLE auditoria_antiga RENAME CONSTRAINT pk_auditoria TO pk_auditoria_antiga")
    op.execute("ALTER INDEX ix_auditoria_ator RENAME TO ix_auditoria_antiga_ator")
    op.execute("ALTER INDEX ix_auditoria_entidade_id RENAME TO ix_auditoria_antiga_entidade_id")

    op.execute(
        f"CREATE TABLE auditoria ({_DEFINICAO_COLUNAS},"
        " CONSTRAINT pk_auditoria PRIMARY KEY (id, em)) PARTITION BY RANGE (em)"
    )
    op.execute("CREATE INDEX ix_auditoria_ator ON auditoria (ator)")
    op.execute("CREATE INDEX ix_auditoria_entidade_id ON auditoria (entidade_id)")
    # A DEFAULT antes das funções: `kixi_auditoria_linhas_na_padrao` refere-a.
    op.execute("CREATE TABLE auditoria_padrao PARTITION OF auditoria DEFAULT")
    op.execute(
        "CREATE TRIGGER trg_auditoria_sem_truncate BEFORE TRUNCATE ON auditoria_padrao"
        " FOR EACH STATEMENT EXECUTE FUNCTION kixi_recusar_alteracao()"
    )
    op.execute("ALTER TABLE auditoria_padrao ENABLE ALWAYS TRIGGER trg_auditoria_sem_truncate")
    for comando in _FUNCOES_PARTICAO:
        op.execute(comando)

    # Partições do mês da linha mais antiga até `meses` à frente.
    op.execute(
        f"""
        DO $$
        DECLARE
            v_agora date := date_trunc('month', now() AT TIME ZONE 'UTC')::date;
            v_de date;
            v_ate date;
            v_mes date;
        BEGIN
            SELECT date_trunc('month', min(em) AT TIME ZONE 'UTC')::date,
                   date_trunc('month', max(em) AT TIME ZONE 'UTC')::date
              INTO v_de, v_ate FROM auditoria_antiga;
            v_de := least(coalesce(v_de, v_agora), v_agora);
            v_ate := greatest(coalesce(v_ate, v_agora),
                              (v_agora + make_interval(months => {meses}))::date);
            v_mes := v_de;
            WHILE v_mes <= v_ate LOOP
                PERFORM kixi_auditoria_particao(v_mes);
                v_mes := (v_mes + interval '1 month')::date;
            END LOOP;
        END $$
        """
    )
    op.execute(f"INSERT INTO auditoria ({_COLUNAS}) SELECT {_COLUNAS} FROM auditoria_antiga")
    op.execute(_copiar_grants("auditoria_antiga", "auditoria"))
    op.execute("DROP TABLE auditoria_antiga")  # leva os triggers antigos
    for comando in _triggers_so_acrescento("auditoria"):  # clonam-se para as partições
        op.execute(comando)

    for comando in _SELO:
        op.execute(comando)


def downgrade() -> None:
    # Volta a uma tabela simples. Como na 0001, só em desenvolvimento e testes.
    from kixi.config import get_settings

    if get_settings().ambiente != "dev":
        raise RuntimeError("downgrade da 0012 só é permitido com KIXI_AMBIENTE=dev")
    op.execute("DROP TABLE auditoria_selo")
    op.execute("DROP FUNCTION kixi_auditoria_selo_encadear()")

    op.execute("LOCK TABLE auditoria IN ACCESS EXCLUSIVE MODE")
    op.execute("ALTER TABLE auditoria RENAME TO auditoria_particionada")
    op.execute(
        "ALTER TABLE auditoria_particionada RENAME CONSTRAINT pk_auditoria"
        " TO pk_auditoria_particionada"
    )
    op.execute("ALTER INDEX ix_auditoria_ator RENAME TO ix_auditoria_particionada_ator")
    op.execute(
        "ALTER INDEX ix_auditoria_entidade_id RENAME TO ix_auditoria_particionada_entidade_id"
    )
    op.execute(
        f"CREATE TABLE auditoria ({_DEFINICAO_COLUNAS}, CONSTRAINT pk_auditoria PRIMARY KEY (id))"
    )
    op.execute("CREATE INDEX ix_auditoria_ator ON auditoria (ator)")
    op.execute("CREATE INDEX ix_auditoria_entidade_id ON auditoria (entidade_id)")
    op.execute(f"INSERT INTO auditoria ({_COLUNAS}) SELECT {_COLUNAS} FROM auditoria_particionada")
    op.execute(_copiar_grants("auditoria_particionada", "auditoria"))
    op.execute("DROP TABLE auditoria_particionada")  # leva as partições
    for comando in _triggers_so_acrescento("auditoria"):
        op.execute(comando)

    op.execute("DROP FUNCTION kixi_auditoria_linhas_na_padrao()")
    op.execute("DROP FUNCTION kixi_auditoria_garantir_particoes(integer)")
    op.execute("DROP FUNCTION kixi_auditoria_particao(date)")
