#!/usr/bin/env bash
# Serviço `backup` (RNF-05): prepara o repositório, faz o backup completo diário e vigia o
# arquivo de WAL. Corre na mesma imagem do Postgres, com o volume de dados e o socket
# partilhados (o pgBackRest lê os ficheiros diretamente e liga-se pelo socket).
#
# Variáveis (sem segredos):
#   KIXI_BACKUP_HORA          hora do backup completo diário, HH:MM no fuso TZ (02:30)
#   KIXI_ARQUIVO_INTERVALO    segundos entre verificações do arquivo de WAL (60)
#   KIXI_CHECK_INTERVALO      segundos entre `pgbackrest check` de ponta a ponta (3600)
set -uo pipefail
# shellcheck source=kixi-comum.sh
source /usr/local/bin/kixi-comum.sh

HORA="${KIXI_BACKUP_HORA:-02:30}"
INTERVALO="${KIXI_ARQUIVO_INTERVALO:-60}"
INTERVALO_CHECK="${KIXI_CHECK_INTERVALO:-3600}"

proximo_backup() {  # epoch da próxima ocorrência de HORA
    local hoje
    hoje=$(date -d "today $HORA" +%s)
    if (( hoje > $(date +%s) )); then echo "$hoje"; else date -d "tomorrow $HORA" +%s; fi
}

backup_completo() {
    local inicio
    inicio=$(date +%s)
    if pgbackrest --stanza=kixi --type=full backup; then
        registar info backup_concluido "tipo=full duracao_s=$(($(date +%s) - inicio))"
        pgbackrest --stanza=kixi expire || alertar backup_expire_falhou "pgbackrest expire"
    else
        alertar backup_falhou "pgbackrest backup terminou com erro"
    fi
}

until pg_isready -q -h /var/run/postgresql -U postgres; do sleep 2; done
registar info arranque "$(pgbackrest version)"

# Idempotente: se a stanza já existe e corresponde à base, não faz nada.
pgbackrest --stanza=kixi stanza-create || alertar stanza_create_falhou "pgbackrest stanza-create"
kixi-arquivo-wal.sh --completo || true

# Sem nenhum backup no repositório, faz já o primeiro (sem ele não há restauro possível).
if ! pgbackrest --stanza=kixi info --output=json | grep -q '"label"'; then
    backup_completo
fi

seguinte=$(proximo_backup)
ultimo_check=$(date +%s)
while true; do
    sleep "$INTERVALO"
    agora=$(date +%s)
    if (( agora - ultimo_check >= INTERVALO_CHECK )); then
        kixi-arquivo-wal.sh --completo >/dev/null || true
        ultimo_check=$agora
    else
        kixi-arquivo-wal.sh >/dev/null || true
    fi
    if (( agora >= seguinte )); then
        backup_completo
        seguinte=$(proximo_backup)
    fi
done
