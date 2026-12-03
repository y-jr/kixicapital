-- Verifica que kixi_app não consegue contornar as regras da BD (correr COMO kixi_app):
--   psql "postgresql://kixi_app@postgres/kixi" -v ON_ERROR_STOP=1 -f verificar-papeis.sql
-- Cada bloco tem de falhar com falta de privilégio; se alguma coisa passar, o script aborta.
\set ON_ERROR_STOP on

DO $$
DECLARE
    tentativas text[] := ARRAY[
        'CREATE TEMP TABLE kixi_falso (x int)',
        'CREATE TABLE public.kixi_falso (x int)',
        'ALTER TABLE lancamento DISABLE TRIGGER ALL',
        'ALTER TABLE auditoria DISABLE TRIGGER ALL',
        'DROP TABLE lancamento',
        'UPDATE lancamento SET id = id WHERE false',
        'DELETE FROM transacao_razao WHERE false',
        'UPDATE ficheiro_bancario SET id = id WHERE false',
        'INSERT INTO auditoria (id) VALUES (NULL)',
        'TRUNCATE lancamento',
        'TRUNCATE utilizador',
        'SET session_replication_role = replica',
        'DELETE FROM alembic_version WHERE false',
        'SELECT kixi_uuid7()',
        -- Auditoria particionada e selos (0012).
        'SELECT count(*) FROM auditoria_padrao',
        'INSERT INTO auditoria_padrao (id) VALUES (NULL)',
        'ALTER TABLE auditoria DETACH PARTITION auditoria_padrao',
        'DROP TABLE auditoria_padrao',
        'SELECT kixi_auditoria_particao(current_date)',
        'UPDATE auditoria_selo SET n_linhas = n_linhas WHERE false',
        'DELETE FROM auditoria_selo WHERE false',
        'TRUNCATE auditoria_selo',
        -- M2 (revisão pós-S6): só o kixi_selador sela.
        'INSERT INTO auditoria_selo (numero) VALUES (NULL)',
        'SELECT kixi_auditoria_transacoes_abertas()'
    ];
    t text;
BEGIN
    IF current_user <> 'kixi_app' THEN
        RAISE EXCEPTION 'correr como kixi_app (atual: %)', current_user;
    END IF;
    FOREACH t IN ARRAY tentativas LOOP
        BEGIN
            EXECUTE t;
            RAISE EXCEPTION 'FALHA: kixi_app conseguiu: %', t USING ERRCODE = 'P0001';
        EXCEPTION
            WHEN insufficient_privilege THEN
                RAISE NOTICE 'ok, recusado: %', t;
        END;
    END LOOP;
END $$;

-- O que a app precisa tem de funcionar.
SELECT count(*) >= 0 AS le_utilizador FROM utilizador;
SELECT count(*) >= 0 AS le_auditoria FROM auditoria;
SELECT count(*) >= 0 AS le_selos FROM auditoria_selo;
SELECT NOT has_table_privilege('auditoria_selo', 'INSERT') AS nao_sela;
SELECT kixi_auditoria_garantir_particoes(3) >= 0 AS garante_particoes,
       kixi_auditoria_linhas_na_padrao() >= 0 AS conta_a_padrao;
-- Nenhuma partição da auditoria (nem as criadas agora pela função) dá acesso direto.
DO $$
DECLARE
    com_acesso text;
BEGIN
    SELECT string_agg(c.relname, ', ') INTO com_acesso
    FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
    WHERE i.inhparent = 'public.auditoria'::regclass
      AND (has_table_privilege(c.oid, 'SELECT') OR has_table_privilege(c.oid, 'INSERT')
           OR has_table_privilege(c.oid, 'UPDATE') OR has_table_privilege(c.oid, 'DELETE')
           OR has_table_privilege(c.oid, 'TRUNCATE'));
    IF com_acesso IS NOT NULL THEN
        RAISE EXCEPTION 'FALHA: kixi_app tem acesso direto às partições: %', com_acesso;
    END IF;
    RAISE NOTICE 'ok: partições da auditoria sem acesso direto';
END $$;
SELECT has_function_privilege('kixi_registar_evento(text,text,text,text,jsonb,inet,text)',
                              'EXECUTE') AS regista_evento;
SELECT NOT has_database_privilege(current_database(), 'TEMP') AS sem_temp,
       NOT has_schema_privilege('public', 'CREATE') AS sem_create,
       NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner
                   WHERE r.rolname = current_user) AS nao_e_dono;
