-- Permissões de kixi_app e kixi_leitura (secção 6 do docs/contexto-desenvolvimento.md).
--
-- Idempotente. O job `permissoes` corre-o depois de cada `alembic upgrade head`, como
-- kixi_migracao (que entra como kixi_owner, o dono das tabelas):
--   psql "postgresql://kixi_migracao@postgres/kixi" -v ON_ERROR_STOP=1 -f permissoes.sql
--
-- Regra: cada tabela do esquema tem de estar numa das listas abaixo. Uma tabela nova sem
-- classificação faz falhar o job (e o deploy), em vez de ficar com permissões a mais ou a
-- menos sem ninguém decidir. Ao criar uma migração com tabelas novas, acrescentá-las aqui.
--
-- Os triggers e CHECKs continuam a ser a defesa principal; isto garante que a app não os
-- consegue desligar (não é dona) e que as tabelas de acrescento nem sequer aceitam UPDATE.
\set ON_ERROR_STOP on
BEGIN;

CREATE TEMP TABLE _politica (tabela text PRIMARY KEY, app text NOT NULL, leitura text NOT NULL)
    ON COMMIT DROP;
-- app: 'acrescento' = SELECT, INSERT
--      'mutavel'    = SELECT, INSERT, UPDATE
--      'apagavel'   = SELECT, INSERT, UPDATE, DELETE (só onde o código apaga, com motivo)
--      'auditoria'  = SELECT (os triggers SECURITY DEFINER escrevem como kixi_owner; os
--                     eventos sem escrita passam por kixi_registar_evento)
--      'leitura'    = SELECT (outro papel escreve; ex.: auditoria_selo, só o kixi_selador)
--      'nenhum'     = sem acesso
-- leitura (kixi_leitura, relatórios/BI; revisão de segurança S6, M2). SEMPRE por coluna:
--      'filtrado'   = todas as colunas EXCETO as que batem em _sensivel (abaixo)
--      'a,b,c'      = só estas colunas (tabelas com dados pessoais ou credenciais)
--      'nenhum'     = sem acesso
-- Uma coluna nova numa tabela 'filtrado' entra para o kixi_leitura se não bater no padrão:
-- ao acrescentar colunas pessoais ou secretas, rever o padrão ou a tabela.
INSERT INTO _politica VALUES
    -- Só de acrescento (RF-RAZ-02, TC-09, TC-13; README das migrações)
    ('conta_razao',              'acrescento', 'filtrado'),
    ('transacao_razao',          'acrescento', 'filtrado'),
    ('lancamento',               'acrescento', 'filtrado'),
    ('ficheiro_bancario',        'acrescento', 'filtrado'),
    ('excecao_evento',           'acrescento', 'filtrado'),
    ('extrato_flg',              'acrescento', 'filtrado'),
    ('verificacao_razao',        'acrescento', 'filtrado'),
    -- A auditoria guarda antes/depois, IP e ator: só a Compliance, pela app (GET /admin/auditoria).
    -- Desde a 0012 é particionada por mês: as partições (auditoria_pAAAA_MM, auditoria_padrao)
    -- não têm política própria nem privilégios; a app lê-as só pelo pai (ver abaixo).
    ('auditoria',                'auditoria',  'nenhum'),
    -- Selos da auditoria (0012/0014): só o kixi_selador insere (bloco no fim); a app só lê
    -- (a CLI verifica). Revisão pós-S6, M2: uma RCE na API não consegue forjar nem parar a
    -- cadeia.
    ('auditoria_selo',           'leitura',    'nenhum'),
    -- Estado que o domínio altera (os triggers limitam o quê e para onde)
    ('banco',                    'mutavel',    'filtrado'),
    -- Credenciais (hash, TOTP), nome e e-mail fora.
    ('operador',                 'mutavel',    'id,papel,banco_id,ativo,criado_em,atualizado_em'),
    ('parametro',                'mutavel',    'filtrado'),   -- só a aprovação; retirar
                                                               -- proposta (DELETE) não existe
    ('sessao',                   'mutavel',    'nenhum'),     -- hash do refresh token
    ('kixikila',                 'mutavel',    'filtrado'),   -- sem segredo_sorteio_cifrado
    ('participacao',             'mutavel',    'filtrado'),
    ('reserva_capacidade',       'mutavel',    'filtrado'),
    ('ciclo',                    'mutavel',    'filtrado'),
    ('contribuicao',             'mutavel',    'filtrado'),
    ('lote',                     'mutavel',    'filtrado'),
    ('instrucao',                'mutavel',    'filtrado'),
    ('excecao',                  'mutavel',    'filtrado'),
    ('taxa_anual',               'mutavel',    'filtrado'),
    ('preferencias_notificacao', 'mutavel',    'filtrado'),
    -- DELETE necessário (identidade/service.py: registo pendente expirado;
    -- onboarding/service.py: pedido pendente; notificacoes: retenção de 12 meses e logout).
    -- Leitura só de estado e datas: sem nome, BI, NIF, contactos, nascimento, credenciais,
    -- número de conta, salário, motivos (texto livre), destinatário nem parâmetros.
    ('utilizador',               'apagavel',   'id,estado,termos_versao,criado_em,atualizado_em,'
                                               'termos_aceites_em,consentimento_partilha_banco_em,'
                                               'consentimento_debito_em'),
    ('conta_bancaria',           'apagavel',   'id,utilizador_id,banco_id,principal,criado_em,'
                                               'atualizado_em'),
    ('validacao_bancaria',       'apagavel',   'id,utilizador_id,banco_id,conta_bancaria_id,estado,'
                                               'prazo_decisao,titularidade_confirmada,'
                                               'credito_regular,validado_em,expira_em,criado_em,'
                                               'atualizado_em'),
    ('notificacao',              'apagavel',   'id,canal,evento,categoria,obrigatoria,estado,'
                                               'tentativas,enviada_em,criado_em'),
    ('dispositivo',              'apagavel',   'nenhum'),     -- token de push cifrado
    ('alembic_version',          'nenhum',     'nenhum');

-- Colunas que o kixi_leitura nunca lê numa tabela 'filtrado' (o verificar-papeis.sql usa o
-- mesmo padrão para provar que nenhuma coluna sensível está legível, em nenhuma tabela).
CREATE TEMP TABLE _sensivel (padrao text) ON COMMIT DROP;
INSERT INTO _sensivel VALUES ('(hash|cifrad|segredo|senha|palavra|token|totp|email|telefone|'
    'telemovel|nome_completo|nascimento|morada|nif|iban|numero_conta|salario|^nota|_nota|nota_|'
    '^motivo|_motivo|^erro$|parametros|destinatario|^ip$|^antes$|^depois$|semente)');

DO $$
DECLARE
    em_falta text;
BEGIN
    SELECT string_agg(c.relname, ', ' ORDER BY c.relname) INTO em_falta
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
      AND c.relname NOT IN (SELECT tabela FROM _politica)
      -- Uma partição segue a política do pai (acesso só por ele), se o pai a tiver.
      AND NOT (c.relispartition
               AND (SELECT r.relname FROM pg_class r WHERE r.oid = pg_partition_root(c.oid))
                   IN (SELECT tabela FROM _politica));
    IF em_falta IS NOT NULL THEN
        RAISE EXCEPTION 'tabelas sem política de permissões em infra/postgres/permissoes.sql: %',
            em_falta;
    END IF;
END $$;

-- Começar do zero (idempotente) e aplicar a política.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, kixi_app, kixi_leitura;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, kixi_app, kixi_leitura;

DO $$
DECLARE
    p record;
    colunas text;
BEGIN
    FOR p IN SELECT * FROM _politica
             WHERE to_regclass('public.' || quote_ident(tabela)) IS NOT NULL LOOP
        CASE p.app
            WHEN 'acrescento' THEN
                EXECUTE format('GRANT SELECT, INSERT ON public.%I TO kixi_app', p.tabela);
            WHEN 'mutavel' THEN
                EXECUTE format('GRANT SELECT, INSERT, UPDATE ON public.%I TO kixi_app', p.tabela);
            WHEN 'apagavel' THEN
                EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I TO kixi_app',
                               p.tabela);
            WHEN 'auditoria', 'leitura' THEN
                EXECUTE format('GRANT SELECT ON public.%I TO kixi_app', p.tabela);
            ELSE
                NULL;
        END CASE;
        IF p.leitura = 'filtrado' THEN
            SELECT string_agg(quote_ident(column_name), ', ') INTO colunas
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = p.tabela
              AND column_name !~* (SELECT padrao FROM _sensivel);
        ELSIF p.leitura <> 'nenhum' THEN
            SELECT string_agg(quote_ident(trim(c)), ', ') INTO colunas
            FROM unnest(string_to_array(p.leitura, ',')) c;
        ELSE
            colunas := NULL;
        END IF;
        IF colunas IS NOT NULL THEN
            EXECUTE format('GRANT SELECT (%s) ON public.%I TO kixi_leitura', colunas, p.tabela);
        END IF;
    END LOOP;
END $$;

-- Sequências (ex.: kixikila_referencia_seq, default da referência K-xxxx).
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO kixi_app;

-- Funções: os triggers disparam sem EXECUTE. A app só chama kixi_registar_evento.
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC, kixi_app, kixi_leitura;
GRANT EXECUTE ON FUNCTION
    public.kixi_registar_evento(text, text, text, text, jsonb, inet, text) TO kixi_app;
-- Job `kixi.auditoria.manter` (0012): cria as partições mensais à frente (SECURITY DEFINER,
-- como kixi_owner: a app continua sem CREATE) e conta as linhas da DEFAULT (alerta).
-- kixi_auditoria_particao(date) fica só para o dono.
GRANT EXECUTE ON FUNCTION
    public.kixi_auditoria_garantir_particoes(integer),
    public.kixi_auditoria_linhas_na_padrao()
    TO kixi_app;

-- Tabelas criadas no futuro pelo dono (ex.: as partições da auditoria, criadas pelo job
-- através da função acima) nascem sem privilégios para a app, a leitura e PUBLIC. O REVOKE
-- ALL do início já apanha as que existem; isto fixa-o para as próximas, mesmo que alguém
-- mude os privilégios por omissão. As partições não precisam de privilégios: o acesso é
-- verificado só no pai.
ALTER DEFAULT PRIVILEGES FOR ROLE kixi_owner IN SCHEMA public
    REVOKE ALL ON TABLES FROM PUBLIC, kixi_app, kixi_leitura;

-- Papel da selagem da auditoria (revisão pós-S6, M2): `kixi_selador`, LOGIN, criado pelo
-- superutilizador (10-papeis.sh; ver back/migrations/versions/README.md). Só lê a auditoria,
-- só insere selos e só vê o instante da transação aberta mais antiga (função do dono, que
-- precisa de pg_read_all_stats; I1). Nada mais: sem dados de negócio, sem eventos, sem DDL.
-- Sem o papel, a selagem não corre fora de dev (o job falha e alerta).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kixi_selador') THEN
        RAISE WARNING 'papel kixi_selador em falta: a selagem da auditoria não corre fora de dev';
        RETURN;
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO kixi_selador', current_database());
    GRANT USAGE ON SCHEMA public TO kixi_selador;
    REVOKE CREATE ON SCHEMA public FROM kixi_selador;
    REVOKE ALL ON ALL TABLES IN SCHEMA public FROM kixi_selador;
    REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM kixi_selador;
    REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM kixi_selador;
    GRANT SELECT ON public.auditoria TO kixi_selador;
    GRANT SELECT, INSERT ON public.auditoria_selo TO kixi_selador;
    GRANT EXECUTE ON FUNCTION public.kixi_auditoria_transacoes_abertas() TO kixi_selador;
    ALTER DEFAULT PRIVILEGES FOR ROLE kixi_owner IN SCHEMA public
        REVOKE ALL ON TABLES FROM kixi_selador;
END $$;

-- Ninguém além do dono cria objetos; TEMP já foi retirado a PUBLIC na base (10-papeis.sh).
REVOKE CREATE ON SCHEMA public FROM PUBLIC, kixi_app, kixi_leitura;

COMMIT;
