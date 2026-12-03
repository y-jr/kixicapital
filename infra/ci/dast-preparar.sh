#!/usr/bin/env bash
# Prepara o ambiente efémero do DAST (OWASP ZAP) em infra/ci/.dast/: chaves e palavras-passe
# aleatórias, geradas a cada execução e deitadas fora no fim (não são segredos de nenhum
# ambiente; a CI nunca as imprime). A API corre em modo `staging`, com as mesmas validações
# de arranque que na VPS, atrás do mesmo Caddy, e liga-se à BD como kixi_app. Como na VPS, a
# API não recebe a KIXI_CHAVE_SELO_AUDITORIA (só o worker.env; revisão pós-S6, M2).
set -euo pipefail
AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
D="$AQUI/.dast"
rm -rf "$D" && mkdir -p "$D/segredos"
umask 022

# tr: o openssl nativo do Windows termina as linhas em \r\n.
chave() { openssl rand -base64 32 | tr -d '\r\n'; }
senha() { openssl rand -hex 20 | tr -d '\r\n'; }

for s in pg_senha_kixi_migracao pg_senha_kixi_app pg_senha_kixi_leitura pg_senha_kixi_selador; do
    senha >"$D/segredos/$s"
done
PG_APP="$(<"$D/segredos/pg_senha_kixi_app")"
PG_MIG="$(<"$D/segredos/pg_senha_kixi_migracao")"
REDIS="$(senha)"

cat >"$D/app.env" <<EOF
KIXI_AMBIENTE=staging
KIXI_DATABASE_URL=postgresql+asyncpg://kixi_app:${PG_APP}@postgres:5432/kixi
KIXI_REDIS_URL=redis://kixi:${REDIS}@redis:6379/0
KIXI_JWT_SEGREDO=$(chave)
KIXI_CHAVE_CIFRAGEM_CAMPOS=$(chave)
KIXI_CHAVE_HMAC_PESQUISA=$(chave)
KIXI_CHAVE_FILA_GATEWAY=$(chave)
KIXI_CONTAS_DESTINO={"KIXI":"000000000001"}
KIXI_SMS_DRIVER=nenhum
KIXI_SMTP_HOST=127.0.0.1
KIXI_URL_APP=https://app.kixi.test
KIXI_URL_PORTAL_BANCO=https://banco.kixi.test
KIXI_URL_BACKOFFICE=https://backoffice.kixi.test
KIXI_CORS_ORIGENS=["https://app.kixi.test","https://banco.kixi.test","https://backoffice.kixi.test"]
EOF
printf 'KIXI_DATABASE_URL=postgresql+asyncpg://kixi_migracao:%s@postgres:5432/kixi\n' "$PG_MIG" \
    >"$D/migracao.env"
printf 'POSTGRES_PASSWORD=%s\nREDIS_SENHA=%s\n' "$(senha)" "$REDIS" >"$D/compose.env"
chmod -R a+rX "$D"
echo "ambiente do DAST preparado em $D"
mkdir -p "$D/web-vazio" && printf '<!doctype html><title>kixi</title>\n' >"$D/web-vazio/index.html"
