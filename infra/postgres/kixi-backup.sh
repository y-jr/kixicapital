#!/usr/bin/env bash
# Serviço `backup` (RNF-05): prepara o repositório, faz o backup completo diário e vigia o
# arquivo de WAL. Corre na mesma imagem do Postgres, com o volume de dados e o socket
# partilhados (o pgBackRest lê os ficheiros diretamente e liga-se pelo socket).
#
# Métricas (textfile collector do node_exporter; RNF-14): kixi_backup.prom em
# KIXI_DIR_METRICAS, reescrito a cada volta (escrita atómica, kixi-comum.sh):
#   kixi_backup_ultimo_completo_timestamp_seconds   fim do backup completo mais recente NO
#                                                   REPOSITÓRIO (pgbackrest info; 0 se nenhum)
#   kixi_backup_completos_no_repositorio            backups completos no repositório
#   kixi_backup_ultimo_resultado                    1 = o último backup tentado acabou bem, 0 = falhou
#   kixi_backup_ultima_duracao_seconds              duração do último backup tentado
#   kixi_backup_ultima_execucao_timestamp_seconds   fim do último backup tentado
#   kixi_backup_metricas_timestamp_seconds          última escrita (o serviço está vivo)
# Ler do repositório (e não só lembrar o último sucesso) faz com que um reinício do serviço
# não apague o histórico nem invente um backup.
#
# Uso: kixi-backup.sh            serviço (ciclo sem fim)
#      kixi-backup.sh --metricas escreve as métricas uma vez a partir do repositório e sai
#
# Variáveis (sem segredos):
#   KIXI_BACKUP_HORA          hora do backup completo diário, HH:MM no fuso TZ (02:30)
#   KIXI_ARQUIVO_INTERVALO    segundos entre verificações do arquivo de WAL (60)
#   KIXI_CHECK_INTERVALO      segundos entre `pgbackrest check` de ponta a ponta (3600)
#   KIXI_DIR_METRICAS         pasta do textfile collector (imagem: /var/lib/kixi-metricas)
set -uo pipefail
# shellcheck source=kixi-comum.sh
source /usr/local/bin/kixi-comum.sh

HORA="${KIXI_BACKUP_HORA:-02:30}"
INTERVALO="${KIXI_ARQUIVO_INTERVALO:-60}"
INTERVALO_CHECK="${KIXI_CHECK_INTERVALO:-3600}"

# Estado das métricas. Arranca do último ficheiro escrito (se o repositório não responder,
# não se perde o que se sabia).
COMPLETO_TS=$(metrica_anterior kixi_backup kixi_backup_ultimo_completo_timestamp_seconds 0)
COMPLETOS_N=$(metrica_anterior kixi_backup kixi_backup_completos_no_repositorio 0)
COMPLETO_DURACAO=0
RESULTADO=$(metrica_anterior kixi_backup kixi_backup_ultimo_resultado "")
DURACAO=$(metrica_anterior kixi_backup kixi_backup_ultima_duracao_seconds 0)
EXECUCAO_TS=$(metrica_anterior kixi_backup kixi_backup_ultima_execucao_timestamp_seconds 0)

proximo_backup() {  # epoch da próxima ocorrência de HORA
    local hoje
    hoje=$(date -d "today $HORA" +%s)
    if (( hoje > $(date +%s) )); then echo "$hoje"; else date -d "tomorrow $HORA" +%s; fi
}

# Backups completos no repositório (sem os marcados com erro): quantos, e o fim e a duração do
# mais recente. O JSON do `pgbackrest info` é lido pelo próprio Postgres (a imagem não traz jq).
ler_repositorio() {
    local json linha
    json=$(pgbackrest --stanza=kixi --output=json info 2>/dev/null) || return 1
    linha=$(psql -h /var/run/postgresql -U postgres -d postgres -AtX -F ' ' -v ON_ERROR_STOP=1 \
        -v info="$json" <<'SQL'
SELECT count(*),
       coalesce(max((b->'timestamp'->>'stop')::bigint), 0),
       coalesce((array_agg((b->'timestamp'->>'stop')::bigint - (b->'timestamp'->>'start')::bigint
                           ORDER BY (b->'timestamp'->>'stop')::bigint DESC))[1], 0)
FROM json_array_elements(:'info'::json) AS s,
     json_array_elements(coalesce(s->'backup', '[]'::json)) AS b
WHERE b->>'type' = 'full' AND NOT coalesce((b->>'error')::boolean, false);
SQL
    ) || return 1
    read -r COMPLETOS_N COMPLETO_TS COMPLETO_DURACAO <<<"$linha"
}

publicar_metricas() {
    {
        echo "# HELP kixi_backup_ultimo_completo_timestamp_seconds Fim (Unix) do backup completo mais recente no repositorio do pgBackRest; 0 se nao houver."
        echo "# TYPE kixi_backup_ultimo_completo_timestamp_seconds gauge"
        echo "kixi_backup_ultimo_completo_timestamp_seconds ${COMPLETO_TS:-0}"
        echo "# HELP kixi_backup_completos_no_repositorio Backups completos no repositorio (retencao: repo1-retention-full)."
        echo "# TYPE kixi_backup_completos_no_repositorio gauge"
        echo "kixi_backup_completos_no_repositorio ${COMPLETOS_N:-0}"
        if [[ -n "$RESULTADO" ]]; then
            echo "# HELP kixi_backup_ultimo_resultado Resultado do ultimo backup completo tentado: 1 = sucesso, 0 = falhou."
            echo "# TYPE kixi_backup_ultimo_resultado gauge"
            echo "kixi_backup_ultimo_resultado $RESULTADO"
            echo "# HELP kixi_backup_ultima_duracao_seconds Duracao do ultimo backup completo tentado."
            echo "# TYPE kixi_backup_ultima_duracao_seconds gauge"
            echo "kixi_backup_ultima_duracao_seconds ${DURACAO:-0}"
            echo "# HELP kixi_backup_ultima_execucao_timestamp_seconds Fim (Unix) do ultimo backup completo tentado."
            echo "# TYPE kixi_backup_ultima_execucao_timestamp_seconds gauge"
            echo "kixi_backup_ultima_execucao_timestamp_seconds ${EXECUCAO_TS:-0}"
        fi
        echo "# HELP kixi_backup_metricas_timestamp_seconds Ultima escrita destas metricas pelo servico backup."
        echo "# TYPE kixi_backup_metricas_timestamp_seconds gauge"
        echo "kixi_backup_metricas_timestamp_seconds $(date +%s)"
    } | escrever_metricas kixi_backup
}

backup_completo() {
    local inicio fim
    inicio=$(date +%s)
    if pgbackrest --stanza=kixi --type=full backup; then
        fim=$(date +%s)
        RESULTADO=1
        registar info backup_concluido "tipo=full duracao_s=$((fim - inicio))"
        pgbackrest --stanza=kixi expire || alertar backup_expire_falhou "pgbackrest expire"
    else
        fim=$(date +%s)
        RESULTADO=0
        alertar backup_falhou "pgbackrest backup terminou com erro"
    fi
    DURACAO=$((fim - inicio))
    EXECUCAO_TS=$fim
    ler_repositorio || registar aviso repositorio_nao_lido "pgbackrest info falhou"
    publicar_metricas
}

until pg_isready -q -h /var/run/postgresql -U postgres; do sleep 2; done

if [[ "${1:-}" == "--metricas" ]]; then
    if ler_repositorio && [[ -z "$RESULTADO" ]] && (( COMPLETOS_N > 0 )); then
        RESULTADO=1; DURACAO=$COMPLETO_DURACAO; EXECUCAO_TS=$COMPLETO_TS
    fi
    publicar_metricas
    exit 0
fi

registar info arranque "$(pgbackrest version)"

# Idempotente: se a stanza já existe e corresponde à base, não faz nada.
pgbackrest --stanza=kixi stanza-create || alertar stanza_create_falhou "pgbackrest stanza-create"
kixi-arquivo-wal.sh --completo || true

# Sem nenhum backup no repositório, faz já o primeiro (sem ele não há restauro possível).
if ler_repositorio; then
    # O último backup no repositório acabou bem (os falhados não ficam lá).
    if [[ -z "$RESULTADO" ]] && (( COMPLETOS_N > 0 )); then
        RESULTADO=1; DURACAO=$COMPLETO_DURACAO; EXECUCAO_TS=$COMPLETO_TS
    fi
else
    registar aviso repositorio_nao_lido "pgbackrest info falhou"
fi
publicar_metricas
if ! pgbackrest --stanza=kixi info --output=json 2>/dev/null | grep -q '"label"'; then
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
    else
        publicar_metricas
    fi
done
