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
        'SELECT kixi_uuid7()'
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
SELECT has_function_privilege('kixi_registar_evento(text,text,text,text,jsonb,inet,text)',
                              'EXECUTE') AS regista_evento;
SELECT NOT has_database_privilege(current_database(), 'TEMP') AS sem_temp,
       NOT has_schema_privilege('public', 'CREATE') AS sem_create,
       NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner
                   WHERE r.rolname = current_user) AS nao_e_dono;
