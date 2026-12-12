# PostgreSQL 16 com pgBackRest (RNF-05, TC-25): arquivo contínuo de WAL e backups base para um
# repositório S3 (MinIO noutra máquina ou fornecedor a confirmar, ver docs/operacao/restauro.md).
#
# Mesma imagem para o servidor, para o serviço `backup` (agendador e alerta do arquivo) e para o
# restauro. Base Debian (trixie) e não Alpine, porque o pgBackRest vem do repositório PGDG que a
# imagem oficial já traz configurado. Base fixada por versão e digest (L5); o pgBackRest segue a
# versão do PGDG no momento do build (2.60.1 a 02/12/2026; `pgbackrest version`).
FROM postgres:16.16-trixie@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a

# - apt-get upgrade: correções de segurança do Debian em cada build (o Trivy falha a CI com
#   HIGH/CRITICAL corrigíveis);
# - sem gosu: corremos sempre como postgres (USER abaixo), o entrypoint oficial só o usa como
#   root, e o binário traz uma stdlib Go antiga com CVEs.
USER root
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends pgbackrest ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* /usr/local/bin/gosu \
    && install -d -o postgres -g postgres -m 0750 /var/log/pgbackrest /var/spool/pgbackrest \
        /var/lib/pgbackrest /tmp/pgbackrest \
    && install -d -o postgres -g postgres -m 0755 /var/lib/kixi-metricas \
    && rm -f /etc/pgbackrest.conf \
    && install -d -m 0755 /etc/pgbackrest /etc/pgbackrest/conf.d

COPY --chmod=0644 pgbackrest.conf /etc/pgbackrest/pgbackrest.conf
COPY --chmod=0755 kixi-entrypoint.sh kixi-backup.sh kixi-arquivo-wal.sh kixi-comum.sh /usr/local/bin/
COPY --chmod=0755 initdb/ /docker-entrypoint-initdb.d/

# Utilizador não-root (uid 999 da imagem oficial). O docker-entrypoint.sh funciona sem root
# desde que o volume de dados seja do postgres, o que acontece num volume novo do Docker.
USER postgres
# O pgBackRest lê aqui o ficheiro de opções com os segredos (escrito pelo kixi-entrypoint.sh,
# 0600); fixo para também valer em `docker exec ... pgbackrest`.
ENV PGBACKREST_CONFIG_INCLUDE_PATH=/tmp/kixi-pg
# Métricas do serviço `backup` para o textfile collector do node_exporter (kixi-comum.sh). No
# compose é o volume `metricas_textfile`: vazio na primeira montagem, o Docker copia esta pasta
# com o dono (postgres) e o modo (0755: o node_exporter, 65532, só lê).
ENV KIXI_DIR_METRICAS=/var/lib/kixi-metricas

ENTRYPOINT ["kixi-entrypoint.sh"]
# - wal_level=replica: arquivo e réplica (secção 9.1);
# - archive_timeout=60: força a troca de segmento ao fim de 60 s com escrita, por isso a perda
#   máxima por falta de arquivo é ~1 min (RPO ≤ 5 min com margem para o envio);
# - archive_command síncrono: menos peças; o volume é baixo (secção 7). Se o envio falhar, o
#   WAL acumula-se em pg_wal (nunca se perde) e o `kixi-arquivo-wal.sh` alerta;
# - log_line_prefix sem dados de clientes; log_statement=none (nada de parâmetros nos logs);
#   log_error_verbosity=terse: sem DETAIL/HINT/CONTEXT, porque o DETAIL das violações de
#   unicidade e de CHECK traz os valores (e-mail, telefone, a linha inteira; revisão M2.1).
CMD ["postgres", \
     "-c", "wal_level=replica", \
     "-c", "archive_mode=on", \
     "-c", "archive_command=pgbackrest --stanza=kixi archive-push %p", \
     "-c", "archive_timeout=60", \
     "-c", "max_wal_senders=5", \
     "-c", "wal_keep_size=1GB", \
     "-c", "password_encryption=scram-sha-256", \
     "-c", "log_line_prefix=%m [%p] %q%u@%d ", \
     "-c", "log_statement=none", \
     "-c", "log_error_verbosity=terse", \
     "-c", "log_min_error_statement=panic"]
