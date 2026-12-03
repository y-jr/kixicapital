#!/usr/bin/env bash
# Papéis da base `kixi` (secção 6 do docs/contexto-desenvolvimento.md; README das migrações).
# Corre só na primeira inicialização do volume, como o superutilizador `postgres`.
#
#   kixi_owner     NOLOGIN. Dono da base, do esquema `public`, das tabelas e das funções.
#   kixi_migracao  LOGIN, membro de kixi_owner, com `SET role = kixi_owner` à entrada: o
#                  job de migração (alembic) cria tudo como kixi_owner sem mudar código.
#   kixi_app       LOGIN. API, workers e scheduler. Não é dono de nada, sem CREATE no esquema
#                  e sem TEMP: não consegue DISABLE TRIGGER, DROP, nem tabelas temporárias.
#                  Permissões por tabela em /docker-entrypoint-initdb.d/../permissoes.sql
#                  (aplicadas pelo job `permissoes` depois de cada migração).
#   kixi_leitura   LOGIN. Relatórios, só SELECT.
#
# Palavras-passe: ficheiros em /run/secrets (Vault), nunca em variáveis do compose.
set -euo pipefail

DIR="${KIXI_DIR_SEGREDOS:-/run/secrets}"
ler() {
    local f="$DIR/$1"
    [[ -r "$f" ]] || { echo "falta o segredo $1" >&2; exit 1; }
    tr -d '\r\n' <"$f"
}

psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres \
    -v senha_migracao="$(ler pg_senha_kixi_migracao)" \
    -v senha_app="$(ler pg_senha_kixi_app)" \
    -v senha_leitura="$(ler pg_senha_kixi_leitura)" <<'SQL'
CREATE ROLE kixi_owner NOLOGIN;
CREATE ROLE kixi_migracao LOGIN PASSWORD :'senha_migracao' IN ROLE kixi_owner;
ALTER ROLE kixi_migracao SET role = 'kixi_owner';
CREATE ROLE kixi_app LOGIN PASSWORD :'senha_app' CONNECTION LIMIT 200;
-- Uma transação esquecida aberta segura bloqueios do razão: corta ao fim de 5 min.
ALTER ROLE kixi_app SET idle_in_transaction_session_timeout = '5min';
CREATE ROLE kixi_leitura LOGIN PASSWORD :'senha_leitura' CONNECTION LIMIT 10;
ALTER ROLE kixi_leitura SET default_transaction_read_only = on;
ALTER ROLE kixi_leitura SET statement_timeout = '60s';

CREATE DATABASE kixi OWNER kixi_owner ENCODING 'UTF8' TEMPLATE template0;
REVOKE ALL ON DATABASE kixi FROM PUBLIC;          -- inclui TEMP e CONNECT
GRANT CONNECT ON DATABASE kixi TO kixi_migracao, kixi_app, kixi_leitura;
SQL

psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d kixi <<'SQL'
ALTER SCHEMA public OWNER TO kixi_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO kixi_app, kixi_leitura;
SQL
echo "papéis kixi_owner, kixi_migracao, kixi_app e kixi_leitura criados"
