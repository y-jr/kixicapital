#!/usr/bin/env bash
# Entrypoint da imagem kixi-postgres (servidor, serviço `backup` e restauro).
#
# 1. Segredos do pgBackRest: lidos dos ficheiros /run/secrets/pgbackrest_repo1_* (Vault) para um
#    ficheiro de opções 0600 em /tmp/kixi-pg (tmpfs no compose), que só o pgBackRest
#    lê (PGBACKREST_CONFIG_INCLUDE_PATH). Não vão para o ambiente do postmaster, por isso os
#    processos dos backends não os herdam (revisão de segurança S6).
# 2. pg_hba.conf gerado (revisão S6, M3), passado ao servidor com -c hba_file:
#      - socket local: só o superutilizador `postgres`, por peer (o serviço backup e as
#        operações com `docker exec`); nenhum outro papel por socket;
#      - TCP: só kixi_migracao, kixi_app, kixi_leitura, kixi_monitor (postgres_exporter) e
#        kixi_selador (selagem da auditoria, só o worker), à base kixi, a partir da sub-rede
#        KIXI_PG_REDE_APP (a rede `interna` do compose), com scram-sha-256;
#      - tudo o resto recusado. Sem KIXI_PG_REDE_APP, não há acesso por TCP.
set -euo pipefail

DIR_SEGREDOS="${KIXI_DIR_SEGREDOS:-/run/secrets}"
DIR_CONF="${PGBACKREST_CONFIG_INCLUDE_PATH:-/tmp/kixi-pg}"
umask 077
mkdir -p "$DIR_CONF"
chmod 0700 "$DIR_CONF"

{
    echo "[global]"
    for opcao in s3-endpoint s3-bucket s3-region s3-key s3-key-secret cipher-pass; do
        ficheiro="$DIR_SEGREDOS/pgbackrest_repo1_${opcao//-/_}"
        if [[ -r "$ficheiro" ]]; then
            printf 'repo1-%s=%s\n' "$opcao" "$(tr -d '\r\n' <"$ficheiro")"
        fi
    done
} >"$DIR_CONF/segredos.conf"
export PGBACKREST_CONFIG_INCLUDE_PATH="$DIR_CONF"

if [[ "${1:-}" == "postgres" ]]; then
    # Noutra pasta: o pgBackRest lê todos os *.conf da pasta incluída.
    HBA="/tmp/kixi-pg-hba/pg_hba.conf"
    mkdir -p "$(dirname "$HBA")"
    chmod 0700 "$(dirname "$HBA")"
    {
        echo "# gerado por kixi-entrypoint.sh"
        echo "local   all   postgres   peer"
        echo "local   all   all        reject"
        if [[ -n "${KIXI_PG_REDE_APP:-}" ]]; then
            echo "host    kixi  kixi_migracao,kixi_app,kixi_leitura,kixi_monitor,kixi_selador  ${KIXI_PG_REDE_APP}  scram-sha-256"
        fi
        echo "host    all   all   0.0.0.0/0   reject"
        echo "host    all   all   ::/0        reject"
    } >"$HBA"
    chmod 0600 "$HBA"
    set -- "$@" -c "hba_file=$HBA"
    exec docker-entrypoint.sh "$@"
fi
exec "$@"
