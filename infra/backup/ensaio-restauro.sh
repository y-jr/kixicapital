#!/usr/bin/env bash
# Ensaio de restauro (TC-25, RNF-05: RPO ≤ 5 min, RTO ≤ 4 h). Corre em Docker, no portátil,
# na CI ou em staging, sem tocar em nenhum ambiente real:
#
#   infra/backup/ensaio-restauro.sh            # ~6 min com os valores por omissão
#   ENSAIO_LINHAS=5000000 infra/backup/...     # base maior (~600 MB) para medir o RTO
#   ENSAIO_MANTER=1 infra/backup/...           # não apagar os contentores no fim
#
# Passos:
#   1. MinIO com TLS e bucket com object lock (versões retidas 1 dia em modo GOVERNANCE);
#   2. Postgres com arquivo contínuo de WAL (archive_timeout=60) e a base de ensaio;
#   3. backup completo; depois escrita contínua (um movimento a cada 100 ms, com COMMIT);
#   4. a meio, regista o instante-alvo T do PITR; mais tarde, "desastre": SIGKILL ao Postgres
#      e o volume dá-se por perdido (o WAL ainda não arquivado perde-se com ele);
#   5. restauro A até ao fim do arquivo (o caso real de desastre): mede o RTO e a perda;
#   6. restauro B para o instante T (PITR): confirma que tem tudo até T e nada depois.
# Resultado: tabela no ecrã e JSON em infra/backup/resultados/ (fora do git; copiar os números
# para o registo mensal, docs/operacao/restauro.md).
set -euo pipefail
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'   # Git Bash no Windows: não converter caminhos

AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LINHAS="${ENSAIO_LINHAS:-500000}"
ANTES_DO_ALVO="${ENSAIO_ANTES_DO_ALVO_S:-90}"
DEPOIS_DO_ALVO="${ENSAIO_DEPOIS_DO_ALVO_S:-75}"
RTO_META_S=$((4 * 3600))
RPO_META_S=$((5 * 60))

caminho_docker() { (cd "$1" && (pwd -W 2>/dev/null || pwd)); }
COMPOSE=(docker compose -f "$(caminho_docker "$AQUI")/docker-compose.ensaio.yml")
agora() { date +%s.%N; }
dif() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.1f", b - a }'; }
passo() { printf '\n== %s  %s\n' "$(date +%H:%M:%S)" "$*"; }
sql() {  # sql <contentor> <consulta>
    docker exec -i "$1" psql -h /var/run/postgresql -U postgres -d kixi -AtX -v ON_ERROR_STOP=1 -c "$2"
}

TRAB="$AQUI/.ensaio"
rm -rf "$TRAB" && mkdir -p "$TRAB/certs" "$TRAB/segredos" "$AQUI/resultados"
export ENSAIO_DIR_CERTS ENSAIO_DIR_SEGREDOS ENSAIO_S3_SEGREDO ENSAIO_CIFRA ENSAIO_PG_SENHA
ENSAIO_DIR_CERTS="$(caminho_docker "$TRAB/certs")"
ENSAIO_DIR_SEGREDOS="$(caminho_docker "$TRAB/segredos")"
# tr: o openssl nativo do Windows termina as linhas em \r\n.
aleatorio() { openssl rand "$@" | tr -d '\r\n'; }
ENSAIO_S3_SEGREDO="$(aleatorio -hex 24)"
ENSAIO_CIFRA="$(aleatorio -base64 33)"
ENSAIO_PG_SENHA="$(aleatorio -hex 16)"
for s in pg_senha_kixi_migracao pg_senha_kixi_app pg_senha_kixi_leitura; do
    aleatorio -hex 16 >"$TRAB/segredos/$s"
done
# Repositório do pgBackRest: em ficheiros, como na VPS (o entrypoint lê-os para um ficheiro de
# opções 0600; não entram no ambiente do Postgres).
printf 'minio' >"$TRAB/segredos/pgbackrest_repo1_s3_endpoint"
printf 'kixi-backup' >"$TRAB/segredos/pgbackrest_repo1_s3_bucket"
printf 'us-east-1' >"$TRAB/segredos/pgbackrest_repo1_s3_region"
printf 'ensaio' >"$TRAB/segredos/pgbackrest_repo1_s3_key"
printf '%s' "$ENSAIO_S3_SEGREDO" >"$TRAB/segredos/pgbackrest_repo1_s3_key_secret"
printf '%s' "$ENSAIO_CIFRA" >"$TRAB/segredos/pgbackrest_repo1_cipher_pass"
chmod 0644 "$TRAB/segredos/"*   # lidos pelo uid 999 do contentor (só neste ensaio)
SEGREDOS=(-e KIXI_DIR_SEGREDOS=/segredos -v "$ENSAIO_DIR_SEGREDOS:/segredos:ro")

limpar() {
    docker rm -f kixi-ensaio-verdade kixi-ensaio-a kixi-ensaio-b >/dev/null 2>&1 || true
    if [[ "${ENSAIO_MANTER:-0}" != "1" ]]; then
        "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
        docker volume rm -f kixi-ensaio_pgdata_a kixi-ensaio_pgdata_b >/dev/null 2>&1 || true
        rm -rf "$TRAB"
    fi
}
trap limpar EXIT

passo "imagem do Postgres; certificados (AC de ensaio); S3 com object lock"
"${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
"${COMPOSE[@]}" build -q postgres
# O openssl corre na imagem (o do Git Bash no Windows nem sempre aceita caminhos POSIX).
chmod 0777 "$TRAB/certs"
docker run --rm --entrypoint bash -v "$ENSAIO_DIR_CERTS:/certs" "${ENSAIO_IMAGEM:-kixi-postgres:ensaio}" -c '
    set -e; cd /certs
    openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=kixi-ensaio-ac" \
        -keyout ca.key -out ca.crt 2>/dev/null
    openssl req -newkey rsa:2048 -nodes -subj "/CN=minio" -keyout private.key -out minio.csr 2>/dev/null
    printf "subjectAltName=DNS:minio,DNS:localhost,IP:127.0.0.1\n" >san.ext
    openssl x509 -req -in minio.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 1 \
        -extfile san.ext -out public.crt 2>/dev/null
    chmod 0644 ./*'
"${COMPOSE[@]}" up -d minio >/dev/null
# O bucket cria-se de dentro da rede do ensaio (curl e openssl da imagem, com a AC de ensaio).
docker run --rm --network kixi-ensaio_ensaio -e S3_SEGREDO="$ENSAIO_S3_SEGREDO" \
    -v "$ENSAIO_DIR_CERTS:/certs:ro" --entrypoint bash "${ENSAIO_IMAGEM:-kixi-postgres:ensaio}" -c '
    set -euo pipefail
    S3=https://minio:9000
    for _ in $(seq 1 30); do curl -fsS --cacert /certs/ca.crt "$S3/minio/health/live" && break; sleep 1; done
    s3() { curl -fsS --cacert /certs/ca.crt --aws-sigv4 "aws:amz:us-east-1:s3" --user "ensaio:$S3_SEGREDO" "$@"; }
    s3 -X PUT -H "x-amz-bucket-object-lock-enabled: true" "$S3/kixi-backup" >/dev/null
    LOCK="<ObjectLockConfiguration xmlns=\"http://s3.amazonaws.com/doc/2006-03-01/\"><ObjectLockEnabled>Enabled</ObjectLockEnabled><Rule><DefaultRetention><Mode>GOVERNANCE</Mode><Days>1</Days></DefaultRetention></Rule></ObjectLockConfiguration>"
    s3 -X PUT -H "Content-MD5: $(printf "%s" "$LOCK" | openssl dgst -md5 -binary | openssl base64)" \
        --data-binary "$LOCK" "$S3/kixi-backup?object-lock=" >/dev/null
    s3 "$S3/kixi-backup?object-lock=" | grep -q GOVERNANCE'
echo "bucket kixi-backup com object lock (GOVERNANCE, 1 dia)"

passo "Postgres com arquivo de WAL; base de ensaio com $LINHAS linhas"
"${COMPOSE[@]}" up -d --wait postgres >/dev/null
PG="$("${COMPOSE[@]}" ps -q postgres)"
sql "$PG" "SHOW archive_timeout" | sed 's/^/archive_timeout = /'
sql "$PG" "
    CREATE TABLE ensaio_carga AS
        SELECT g AS id, md5(g::text) || md5((g * 7)::text) AS dados
        FROM generate_series(1, $LINHAS) g;
    CREATE TABLE ensaio_movimento (
        id bigserial PRIMARY KEY,
        criado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
        valor_centimos bigint NOT NULL);
    CREATE PROCEDURE ensaio_escrever(segundos int) LANGUAGE plpgsql AS \$\$
    DECLARE fim timestamptz := clock_timestamp() + make_interval(secs => segundos);
    BEGIN
        WHILE clock_timestamp() < fim LOOP
            INSERT INTO ensaio_movimento (valor_centimos) VALUES ((random() * 100000)::bigint);
            COMMIT;
            PERFORM pg_sleep(0.1);
        END LOOP;
    END \$\$;"
TAMANHO="$(sql "$PG" "SELECT pg_size_pretty(pg_database_size('kixi'))")"
echo "tamanho da base kixi: $TAMANHO"
docker exec "$PG" pgbackrest --stanza=kixi stanza-create >/dev/null
docker exec "$PG" pgbackrest --stanza=kixi --log-level-console=warn check
docker exec "$PG" kixi-arquivo-wal.sh --completo | sed 's/^/verificação do arquivo: /'

passo "backup completo"
t0="$(agora)"
docker exec "$PG" pgbackrest --stanza=kixi --type=full --log-level-console=warn backup
DURACAO_BACKUP="$(dif "$t0" "$(agora)")"
echo "backup completo em ${DURACAO_BACKUP} s"

passo "escrita contínua (1 movimento a cada 100 ms, cada um com COMMIT)"
docker exec -d "$PG" psql -h /var/run/postgresql -U postgres -d kixi \
    -c "CALL ensaio_escrever($((ANTES_DO_ALVO + DEPOIS_DO_ALVO + 120)))"
sleep "$ANTES_DO_ALVO"
ALVO="$(sql "$PG" "SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US') || '+00'")"
echo "instante-alvo do PITR (T): $ALVO"
sleep "$DEPOIS_DO_ALVO"
PENDENTES="$(docker exec "$PG" sh -c 'ls /var/lib/postgresql/data/pg_wal/archive_status/ | grep -c ready' || true)"

passo "desastre: SIGKILL ao Postgres; o volume dá-se por perdido"
docker kill -s KILL "$PG" >/dev/null
T_DESASTRE="$(agora)"

# A verdade (o que estava confirmado no instante do desastre) lê-se do volume perdido,
# com o arquivo desligado para não enviar nada que o desastre teria levado.
REDE="kixi-ensaio_ensaio"
docker run -d --name kixi-ensaio-verdade --network "$REDE" -e POSTGRES_PASSWORD=x \
    -v kixi-ensaio_pgdata:/var/lib/postgresql/data \
    "${ENSAIO_IMAGEM:-kixi-postgres:ensaio}" postgres -c archive_mode=off >/dev/null
until docker exec kixi-ensaio-verdade pg_isready -q -h /var/run/postgresql -U postgres -d kixi; do sleep 1; done
read -r V_TOTAL V_ULTIMO V_ATE_ALVO < <(sql kixi-ensaio-verdade "
    SELECT count(*), extract(epoch FROM max(criado_em)),
           count(*) FILTER (WHERE criado_em <= '$ALVO'::timestamptz)
    FROM ensaio_movimento" | tr '|' ' ')
V_CARGA="$(sql kixi-ensaio-verdade "SELECT md5(string_agg(dados, '' ORDER BY id)) FROM ensaio_carga")"
docker rm -f kixi-ensaio-verdade >/dev/null
echo "confirmados antes do desastre: $V_TOTAL movimentos; $PENDENTES segmentos por arquivar"

PGBR_ENV=()
while IFS= read -r v; do PGBR_ENV+=(-e "$v"); done < <(docker inspect "$PG" \
    --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^PGBACKREST_')

restaurar() {  # restaurar <nome> <opções do pgbackrest restore...>
    local nome="$1"; shift
    docker volume rm -f "kixi-ensaio_pgdata_$nome" >/dev/null 2>&1 || true
    docker run --rm --network "$REDE" "${PGBR_ENV[@]}" "${SEGREDOS[@]}" -v "$ENSAIO_DIR_CERTS:/certs:ro" \
        -v "kixi-ensaio_pgdata_$nome:/var/lib/postgresql/data" \
        "${ENSAIO_IMAGEM:-kixi-postgres:ensaio}" \
        pgbackrest --stanza=kixi --log-level-console=warn "$@" restore
    # Base restaurada com o arquivo desligado: nunca escreve no repositório de origem.
    docker run -d --name "kixi-ensaio-$nome" --network "$REDE" "${PGBR_ENV[@]}" "${SEGREDOS[@]}" \
        -v "$ENSAIO_DIR_CERTS:/certs:ro" -v "kixi-ensaio_pgdata_$nome:/var/lib/postgresql/data" \
        "${ENSAIO_IMAGEM:-kixi-postgres:ensaio}" postgres -c archive_mode=off >/dev/null
    until [[ "$(docker exec "kixi-ensaio-$nome" psql -h /var/run/postgresql -U postgres -d kixi \
               -AtX -c 'SELECT pg_is_in_recovery()' 2>/dev/null)" == "f" ]]; do
        if [[ "$(docker inspect -f '{{.State.Running}}' "kixi-ensaio-$nome")" != "true" ]]; then
            docker logs --tail 30 "kixi-ensaio-$nome" >&2
            echo "o Postgres restaurado ($nome) parou" >&2
            exit 1
        fi
        sleep 1
    done
}

passo "restauro A: até ao fim do arquivo (desastre real)"
t0="$(agora)"
restaurar a
RTO_A="$(dif "$t0" "$(agora)")"
read -r A_TOTAL A_ULTIMO < <(sql kixi-ensaio-a "
    SELECT count(*), extract(epoch FROM max(criado_em)) FROM ensaio_movimento" | tr '|' ' ')
A_CARGA="$(sql kixi-ensaio-a "SELECT md5(string_agg(dados, '' ORDER BY id)) FROM ensaio_carga")"
PERDA_A="$(dif "$A_ULTIMO" "$V_ULTIMO")"
docker rm -f kixi-ensaio-a >/dev/null

passo "restauro B: PITR para T = $ALVO"
t0="$(agora)"
restaurar b --type=time "--target=$ALVO" --target-action=promote
RTO_B="$(dif "$t0" "$(agora)")"
read -r B_TOTAL B_DEPOIS < <(sql kixi-ensaio-b "
    SELECT count(*), count(*) FILTER (WHERE criado_em > '$ALVO'::timestamptz)
    FROM ensaio_movimento" | tr '|' ' ')
docker rm -f kixi-ensaio-b >/dev/null

PITR_OK=$([[ "$B_TOTAL" == "$V_ATE_ALVO" && "$B_DEPOIS" == "0" ]] && echo sim || echo NAO)
CARGA_OK=$([[ "$A_CARGA" == "$V_CARGA" ]] && echo sim || echo NAO)
RTO_OK=$(awk -v r="$RTO_A" -v m="$RTO_META_S" 'BEGIN { print (r <= m) ? "sim" : "NAO" }')
RPO_OK=$(awk -v p="$PERDA_A" -v m="$RPO_META_S" 'BEGIN { print (p <= m) ? "sim" : "NAO" }')
DATA="$(date -u +%Y%m%dT%H%M%SZ)"

passo "resultado"
cat <<EOF
| Medida                                   | Valor                         | Meta     | Cumpre |
| ---------------------------------------- | ----------------------------- | -------- | ------ |
| Tamanho da base                          | $TAMANHO                      |          |        |
| Backup completo                          | ${DURACAO_BACKUP} s           |          |        |
| RTO, restauro até ao fim do arquivo      | ${RTO_A} s                    | ≤ 4 h    | $RTO_OK |
| Perda (RPO medido): último confirmado − último restaurado | ${PERDA_A} s | ≤ 5 min | $RPO_OK |
| Movimentos perdidos                      | $((V_TOTAL - A_TOTAL)) de $V_TOTAL |      |        |
| Dados da carga iguais (md5)              | $CARGA_OK                     |          |        |
| PITR para T: tudo até T, nada depois     | $B_TOTAL/$V_ATE_ALVO, $B_DEPOIS depois de T | exato | $PITR_OK |
| RTO, restauro PITR                       | ${RTO_B} s                    | ≤ 4 h    |        |
EOF

cat >"$AQUI/resultados/ensaio-$DATA.json" <<EOF
{"data": "$DATA", "tamanho_base": "$TAMANHO", "backup_completo_s": $DURACAO_BACKUP,
 "rto_fim_arquivo_s": $RTO_A, "perda_s": $PERDA_A, "movimentos_confirmados": $V_TOTAL,
 "movimentos_restaurados": $A_TOTAL, "segmentos_por_arquivar_no_desastre": ${PENDENTES:-0},
 "carga_igual": "$CARGA_OK", "pitr_alvo": "$ALVO", "pitr_movimentos": $B_TOTAL,
 "pitr_esperados": $V_ATE_ALVO, "pitr_depois_do_alvo": $B_DEPOIS, "rto_pitr_s": $RTO_B,
 "cumpre_rto": "$RTO_OK", "cumpre_rpo": "$RPO_OK", "pitr_exato": "$PITR_OK"}
EOF
echo "JSON: infra/backup/resultados/ensaio-$DATA.json"
[[ "$RTO_OK$RPO_OK$PITR_OK$CARGA_OK" == "simsimsimsim" ]]
