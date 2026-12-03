-- Prova que kixi_leitura (relatórios/BI) não lê credenciais, segredos nem dados pessoais
-- (revisão de segurança S6, M2). Correr COMO kixi_leitura, depois do permissoes.sql:
--   psql "postgresql://kixi_leitura@postgres/kixi" -v ON_ERROR_STOP=1 -f verificar-leitura.sql
\set ON_ERROR_STOP on

DO $$
DECLARE
    tentativas text[] := ARRAY[
        'SELECT * FROM utilizador LIMIT 1',
        'SELECT hash_palavra_passe FROM utilizador LIMIT 1',
        'SELECT totp_segredo_cifrado FROM utilizador LIMIT 1',
        'SELECT email, telefone, nome_completo, data_nascimento FROM utilizador LIMIT 1',
        'SELECT bi_cifrado, bi_hash, nif_cifrado FROM utilizador LIMIT 1',
        'SELECT * FROM operador LIMIT 1',
        'SELECT hash_palavra_passe, totp_segredo_cifrado, email, nome FROM operador LIMIT 1',
        'SELECT numero_cifrado, numero_hash FROM conta_bancaria LIMIT 1',
        'SELECT salario_validado, motivo FROM validacao_bancaria LIMIT 1',
        'SELECT destinatario, parametros, erro FROM notificacao LIMIT 1',
        'SELECT * FROM auditoria LIMIT 1',
        'SELECT * FROM auditoria_padrao LIMIT 1',
        'SELECT * FROM auditoria_selo LIMIT 1',
        'SELECT kixi_auditoria_garantir_particoes(3)',
        'SELECT * FROM sessao LIMIT 1',
        'SELECT * FROM dispositivo LIMIT 1',
        'SELECT segredo_sorteio_cifrado FROM kixikila LIMIT 1',
        'SELECT kixi_registar_evento(NULL, NULL, NULL, NULL, NULL, NULL, NULL)'
    ];
    t text;
    padrao text := '(hash|cifrad|segredo|senha|palavra|token|totp|email|telefone|telemovel|'
        || 'nome_completo|nascimento|morada|nif|iban|numero_conta|salario|^nota|_nota|nota_|'
        || '^motivo|_motivo|^erro$|parametros|destinatario|^ip$|^antes$|^depois$|semente)';
    legiveis text;
BEGIN
    IF current_user <> 'kixi_leitura' THEN
        RAISE EXCEPTION 'correr como kixi_leitura (atual: %)', current_user;
    END IF;
    FOREACH t IN ARRAY tentativas LOOP
        BEGIN
            EXECUTE t;
            RAISE EXCEPTION 'FALHA: kixi_leitura conseguiu: %', t USING ERRCODE = 'P0001';
        EXCEPTION
            WHEN insufficient_privilege THEN
                RAISE NOTICE 'ok, recusado: %', t;
        END;
    END LOOP;

    -- Nenhuma coluna sensível legível, em NENHUMA tabela do esquema.
    SELECT string_agg(table_name || '.' || column_name, ', ') INTO legiveis
    FROM information_schema.columns
    WHERE table_schema = 'public' AND column_name ~* padrao
      -- %I.%I com o esquema da linha: o planner pode avaliar isto antes do filtro de esquema.
      AND has_column_privilege(format('%I.%I', table_schema, table_name), column_name, 'SELECT');
    IF legiveis IS NOT NULL THEN
        RAISE EXCEPTION 'FALHA: kixi_leitura lê colunas sensíveis: %', legiveis;
    END IF;

    -- Nenhum SELECT de tabela inteira nas tabelas com dados pessoais ou credenciais.
    SELECT string_agg(tabela, ', ') INTO legiveis
    FROM unnest(ARRAY['utilizador', 'operador', 'conta_bancaria', 'validacao_bancaria',
                      'notificacao', 'auditoria', 'auditoria_selo', 'sessao',
                      'dispositivo']) tabela
    WHERE has_table_privilege(format('public.%I', tabela), 'SELECT');
    IF legiveis IS NOT NULL THEN
        RAISE EXCEPTION 'FALHA: kixi_leitura tem SELECT de tabela em: %', legiveis;
    END IF;
    -- Nem as partições da auditoria (também as criadas depois do permissoes.sql).
    SELECT string_agg(c.relname, ', ') INTO legiveis
    FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
    WHERE i.inhparent = 'public.auditoria'::regclass
      AND has_table_privilege(c.oid, 'SELECT');
    IF legiveis IS NOT NULL THEN
        RAISE EXCEPTION 'FALHA: kixi_leitura lê partições da auditoria: %', legiveis;
    END IF;
    IF has_database_privilege(current_database(), 'TEMP')
       OR has_schema_privilege('public', 'CREATE') THEN
        RAISE EXCEPTION 'FALHA: kixi_leitura tem TEMP ou CREATE';
    END IF;
    RAISE NOTICE 'ok: kixi_leitura sem colunas sensíveis';
END $$;

-- O que os relatórios precisam continua legível.
SELECT count(*) >= 0 AS le_estado_utilizador FROM (SELECT id, estado, criado_em FROM utilizador) u;
SELECT count(*) >= 0 AS le_lancamentos FROM lancamento;
SELECT count(*) >= 0 AS le_kixikila FROM (SELECT id, estado FROM kixikila) k;
