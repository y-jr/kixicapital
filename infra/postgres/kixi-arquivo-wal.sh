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
# Saída: 0 se está bem; 1 se alertou.
set -uo pipefail
# shellcheck source=kixi-comum.sh
source /usr/local/bin/kixi-comum.sh

PGDATA="${PGDATA:-/var/lib/postgresql/data}"
PENDENTES_MAX="${KIXI_WAL_PENDENTES_MAX:-5}"

estado=$(psql -h /var/run/postgresql -U postgres -d postgres -AtX -F ' ' -c "
    SELECT failed_count,
           coalesce(extract(epoch FROM last_failed_time)::bigint, 0),
           coalesce(extract(epoch FROM last_archived_time)::bigint, 0),
           coalesce(last_failed_wal, '-')
    FROM pg_stat_archiver" 2>&1) || {
    alertar arquivo_wal_sem_ligacao "não foi possível ler pg_stat_archiver"
    exit 1
}
read -r falhas ultima_falha ultimo_arquivo wal_falhado <<<"$estado"

problema=0
if (( ultima_falha > ultimo_arquivo )); then
    alertar arquivo_wal_falhou "archive_command falhou (${falhas} falhas; segmento ${wal_falhado})"
    problema=1
fi

pendentes=$(find "$PGDATA/pg_wal/archive_status" -name '*.ready' 2>/dev/null | wc -l)
if (( pendentes > PENDENTES_MAX )); then
    alertar arquivo_wal_atrasado "${pendentes} segmentos por arquivar (máximo ${PENDENTES_MAX})"
    problema=1
fi

if [[ "${1:-}" == "--completo" ]]; then
    if ! saida=$(pgbackrest --stanza=kixi --log-level-console=error check 2>&1); then
        alertar arquivo_wal_check_falhou "${saida:0:300}"
        problema=1
    fi
fi

if (( problema == 0 )); then
    registar info arquivo_wal_ok "pendentes=${pendentes}"
fi
exit "$problema"
