-- Verifica o papel da selagem da auditoria (revisão de segurança pós-S6, M2 e I1). Correr COMO
-- kixi_selador, depois do permissoes.sql:
--   psql "postgresql://kixi_selador@postgres/kixi" -v ON_ERROR_STOP=1 -f verificar-selador.sql
-- Cada tentativa tem de falhar com falta de privilégio; se alguma passar, o script aborta.
\set ON_ERROR_STOP on

DO $$
DECLARE
    tentativas text[] := ARRAY[
        'CREATE TEMP TABLE kixi_falso (x int)',
        'CREATE TABLE public.kixi_falso (x int)',
        'SELECT * FROM utilizador LIMIT 1',
        'SELECT * FROM lancamento LIMIT 1',
        'SELECT * FROM auditoria_padrao LIMIT 1',
        'INSERT INTO auditoria (id) VALUES (NULL)',
        'UPDATE auditoria_selo SET n_linhas = n_linhas WHERE false',
        'DELETE FROM auditoria_selo WHERE false',
        'TRUNCATE auditoria_selo',
        'ALTER TABLE auditoria_selo DISABLE TRIGGER ALL',
        'SELECT kixi_registar_evento(NULL, NULL, NULL, NULL, NULL, NULL, NULL)',
        'SELECT kixi_auditoria_garantir_particoes(3)',
        'SET session_replication_role = replica'
    ];
    t text;
BEGIN
    IF current_user <> 'kixi_selador' THEN
        RAISE EXCEPTION 'correr como kixi_selador (atual: %)', current_user;
    END IF;
    FOREACH t IN ARRAY tentativas LOOP
        BEGIN
            EXECUTE t;
            RAISE EXCEPTION 'FALHA: kixi_selador conseguiu: %', t USING ERRCODE = 'P0001';
        EXCEPTION
            WHEN insufficient_privilege THEN
                RAISE NOTICE 'ok, recusado: %', t;
        END;
    END LOOP;

    -- M2 (a): mesmo com INSERT, um selo que não corresponde aos dados é recusado pelo trigger
    -- (o ataque da revisão: id_fim no fim do espaço dos UUID para parar a selagem).
    BEGIN
        INSERT INTO auditoria_selo (numero, id_inicio, id_fim, n_linhas, hash_bloco,
                                    hash_anterior, hash_encadeado, chave_id, versao_formato)
        SELECT coalesce(max(numero), 0) + 1, '00000000-0000-7000-8000-000000000001',
               'ffffffff-ffff-7fff-bfff-ffffffffffff', 1, sha256('x'),
               coalesce((SELECT hash_encadeado FROM auditoria_selo ORDER BY numero DESC LIMIT 1),
                        decode(repeat('00', 32), 'hex')),
               sha256('y'), 'falso', 1
          FROM auditoria_selo;
        RAISE EXCEPTION 'FALHA: o trigger aceitou um selo forjado' USING ERRCODE = 'P0001';
    EXCEPTION
        WHEN integrity_constraint_violation THEN
            RAISE NOTICE 'ok, selo forjado recusado pelo trigger';
    END;
END $$;

-- O que a selagem precisa tem de funcionar.
SELECT count(*) >= 0 AS le_auditoria FROM auditoria;
SELECT count(*) >= 0 AS le_selos FROM auditoria_selo;
SELECT has_table_privilege('auditoria_selo', 'INSERT') AS sela;
-- I1: o dono vê as transações de todos os papéis (pg_read_all_stats). Aviso, não erro: sem
-- isso a selagem continua, protegida só pela margem.
SELECT ve_todas AS ve_transacoes_de_todos FROM kixi_auditoria_transacoes_abertas();
SELECT NOT has_database_privilege(current_database(), 'TEMP') AS sem_temp,
       NOT has_schema_privilege('public', 'CREATE') AS sem_create,
       NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner
                   WHERE r.rolname = current_user) AS nao_e_dono;
