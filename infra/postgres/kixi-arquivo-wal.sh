#!/usr/bin/env bash
# Verifica o arquivo contínuo de WAL (RNF-05, RNF-14) e alerta se falhar.
#
# Falha quando:
#   1. a última tentativa do archive_command falhou (pg_stat_archiver.last_failed_time mais
#      recente do que last_archived_time);
#   2. há mais de KIXI_WAL_PENDENTES_MAX segmentos à espera de arquivo (ficheiros .ready):
#      com archive_timeout=60, 5 segmentos ≈ 5 min de atraso, que é o RPO.
# Com `--completo`, corre também `pgbackrest check` (troca de segmento e confirmação de que
# chegou ao repositório): prova de ponta a ponta, por isso só de hora a hora.
#
# Métricas (textfile do node_exporter, kixi_backup_arquivo_wal.prom; kixi-comum.sh):
#   kixi_backup_arquivo_wal_ok                          1 = a última verificação passou
#   kixi_backup_arquivo_wal_pendentes                   segmentos .ready por arquivar
#   kixi_backup_arquivo_wal_verificacao_timestamp_seconds
#   kixi_backup_arquivo_wal_check_ok                    1 = o último `pgbackrest check` passou
#   kixi_backup_arquivo_wal_check_timestamp_seconds     (os dois mantêm-se entre verificações
#                                                       sem --completo)
#
# Saída: 0 se está bem; 1 se alertou.
set -uo pipefail
# shellcheck source=kixi-comum.sh
source /usr/local/bin/kixi-comum.sh

PGDATA="${PGDATA:-/var/lib/postgresql/data}"
PENDENTES_MAX="${KIXI_WAL_PENDENTES_MAX:-5}"
METRICAS=kixi_backup_arquivo_wal

problema=0
check_ok=$(metrica_anterior "$METRICAS" kixi_backup_arquivo_wal_check_ok "")
check_ts=$(metrica_anterior "$METRICAS" kixi_backup_arquivo_wal_check_timestamp_seconds 0)

pendentes=$(find "$PGDATA/pg_wal/archive_status" -name '*.ready' 2>/dev/null | wc -l)

if estado=$(psql -h /var/run/postgresql -U postgres -d postgres -AtX -F ' ' -c "
    SELECT failed_count,
           coalesce(extract(epoch FROM last_failed_time)::bigint, 0),
           coalesce(extract(epoch FROM last_archived_time)::bigint, 0),
           coalesce(last_failed_wal, '-')
    FROM pg_stat_archiver" 2>&1); then
    read -r falhas ultima_falha ultimo_arquivo wal_falhado <<<"$estado"
    if (( ultima_falha > ultimo_arquivo )); then
        alertar arquivo_wal_falhou "archive_command falhou (${falhas} falhas; segmento ${wal_falhado})"
        problema=1
    fi
else
    alertar arquivo_wal_sem_ligacao "não foi possível ler pg_stat_archiver"
    problema=1
fi

if (( pendentes > PENDENTES_MAX )); then
    alertar arquivo_wal_atrasado "${pendentes} segmentos por arquivar (máximo ${PENDENTES_MAX})"
    problema=1
fi

if [[ "${1:-}" == "--completo" ]]; then
    check_ts=$(date +%s)
    if saida=$(pgbackrest --stanza=kixi --log-level-console=error check 2>&1); then
        check_ok=1
    else
        check_ok=0
        alertar arquivo_wal_check_falhou "${saida:0:300}"
        problema=1
    fi
fi

{
    echo "# HELP kixi_backup_arquivo_wal_ok Ultima verificacao do arquivo de WAL (kixi-arquivo-wal.sh): 1 = bem, 0 = alertou."
    echo "# TYPE kixi_backup_arquivo_wal_ok gauge"
    echo "kixi_backup_arquivo_wal_ok $((1 - problema))"
    echo "# HELP kixi_backup_arquivo_wal_pendentes Segmentos de WAL a espera de arquivo (.ready)."
    echo "# TYPE kixi_backup_arquivo_wal_pendentes gauge"
    echo "kixi_backup_arquivo_wal_pendentes $pendentes"
    echo "# HELP kixi_backup_arquivo_wal_verificacao_timestamp_seconds Instante (Unix) da ultima verificacao."
    echo "# TYPE kixi_backup_arquivo_wal_verificacao_timestamp_seconds gauge"
    echo "kixi_backup_arquivo_wal_verificacao_timestamp_seconds $(date +%s)"
    if [[ -n "$check_ok" ]]; then
        echo "# HELP kixi_backup_arquivo_wal_check_ok Ultimo pgbackrest check de ponta a ponta: 1 = passou, 0 = falhou."
        echo "# TYPE kixi_backup_arquivo_wal_check_ok gauge"
        echo "kixi_backup_arquivo_wal_check_ok $check_ok"
        echo "# HELP kixi_backup_arquivo_wal_check_timestamp_seconds Instante (Unix) do ultimo pgbackrest check."
        echo "# TYPE kixi_backup_arquivo_wal_check_timestamp_seconds gauge"
        echo "kixi_backup_arquivo_wal_check_timestamp_seconds $check_ts"
    fi
} | escrever_metricas "$METRICAS"

if (( problema == 0 )); then
    registar info arquivo_wal_ok "pendentes=${pendentes}"
fi
exit "$problema"
