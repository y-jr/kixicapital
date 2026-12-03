# VPS (staging e produção): instalação e pendentes

Alojamento: VPS Hostinger com Docker, sem serviços geridos. **Localização dos dados a confirmar
com o jurista** (Lei 22/11, questão 12): não pôr dados nem backups fora de Angola sem o parecer.

## Ficheiros

| Ficheiro | O quê |
| --- | --- |
| `infra/docker-compose.yml` | staging/produção: caddy, api, worker, scheduler, migracao, permissoes, postgres, backup, restauro (perfil), redis, minio, bank-gateway (perfil), prometheus, alertmanager, postgres-exporter e blackbox (perfil `observabilidade`) |
| `infra/.env.exemplo` | variáveis não secretas (copiar para `infra/.env`) |
| `infra/caddy/` | proxy (ADR 0003) |
| `infra/postgres/` | imagem com pgBackRest, papéis, permissões, scripts de backup |
| `infra/backup/ensaio-restauro.sh` | TC-25 (ver `docs/operacao/restauro.md`) |
| `infra/observabilidade/` | Prometheus (`prometheus.yml`), regras (`alertas.yml`) e os seus testes (`alertas.test.yml`), Alertmanager, blackbox; ver a secção Observabilidade |

## Papéis da BD

| Papel | Login | Para quê |
| --- | --- | --- |
| `kixi_owner` | não | dono da base, do esquema, das tabelas e das funções `SECURITY DEFINER` |
| `kixi_migracao` | sim | job `migracao` (`alembic upgrade head`); entra já como `kixi_owner` (`ALTER ROLE ... SET role`) |
| `kixi_app` | sim | api, worker, scheduler. Sem TEMP, sem CREATE, não é dono de nada; UPDATE/DELETE só onde o código precisa; `auditoria` só SELECT |
| `kixi_selador` | sim | só o worker (`KIXI_DATABASE_URL_SELO`, no `worker.env`): selagem da auditoria (hash encadeado, RNF-12). 5 ligações. Nasce no `10-papeis.sh` (LOGIN e senha) se existir o segredo `pg_senha_kixi_selador`; as permissões vêm do `permissoes.sql` |
| `kixi_monitor` | sim | só o postgres_exporter: membro de `pg_monitor` (estatísticas do servidor, nenhuma tabela da app), só leitura, 3 ligações, `statement_timeout` 10 s. Criado só se existir o segredo `pg_senha_kixi_monitor`. Ver a nota sobre `pg_read_all_stats` abaixo |
| `kixi_leitura` | sim | relatórios/BI; só leitura e **só por coluna**: nada de `auditoria`, `sessao`, `dispositivo`; em `utilizador`, `operador`, `conta_bancaria`, `validacao_bancaria` e `notificacao` só ids, estados e datas (sem hashes, segredos, nomes, contactos, BI/NIF, n.º de conta, salário, texto livre); nas outras tabelas, tudo menos as colunas que batem no padrão sensível |

- Criados por `infra/postgres/initdb/10-papeis.sh` na primeira inicialização.
- `pg_hba.conf` gerado pelo `kixi-entrypoint.sh`: o superutilizador `postgres` só por socket
  (peer: serviço `backup`, `docker exec`); por TCP só `kixi_migracao`, `kixi_app` e
  `kixi_leitura`, `kixi_selador` e `kixi_monitor`, à base `kixi`, a partir da rede `interna` (172.30.20.0/24, `KIXI_PG_REDE_APP`),
  com scram-sha-256; tudo o resto recusado.
- **`kixi_monitor` e `pg_read_all_stats` (revisão pós-S6, I2).** O `pg_monitor` inclui o
  `pg_read_all_stats`: o `kixi_monitor` vê o `pg_stat_activity` de todas as sessões, incluindo
  o texto da consulta em curso (`query`) e o utilizador/IP de cada ligação. É aceitável
  porque: (1) a app usa sempre consultas parametrizadas (SQLAlchemy/asyncpg), por isso o texto
  tem `$1, $2`, nunca valores (BI, NIF, contas e salários vão cifrados e nem os parâmetros
  aparecem); (2) o postgres_exporter só exporta contagens e durações (o coletor
  `stat_activity` agrega por estado e base), nunca o texto; (3) a senha está no Vault, a
  ligação só é aceite da rede `interna` e o papel é só de leitura, sem acesso a nenhuma tabela
  da app. O risco que fica: quem tiver a senha do `kixi_monitor` e acesso à rede `interna` lê
  os nomes das tabelas e a forma das consultas. Não ligar o coletor `stat_statements` nem pôr
  o texto das consultas em etiquetas.
- Redes: o Postgres está só na `interna` e na `saida_bd` (com o `backup` e o `restauro`, para o
  S3 dos backups). O Caddy (`borda`, `saida_proxy`) não alcança o Postgres; a api e o worker
  saem pela `saida_app`.
- `infra/postgres/verificar-leitura.sql` prova, como `kixi_leitura`, que nenhuma coluna
  sensível de nenhuma tabela é legível.
- `infra/postgres/permissoes.sql` corre depois de cada migração (job `permissoes`) e **falha se
  houver uma tabela sem política**: cada migração com tabelas novas tem de acrescentá-las aí.
- `infra/postgres/verificar-papeis.sql` prova, como `kixi_app`, que DISABLE TRIGGER, DROP,
  TEMP, UPDATE/DELETE nas tabelas de acrescento, INSERT na auditoria, TRUNCATE e
  `session_replication_role` são recusados. Verificado a 02/12/2026 com as migrações 0001–0011.
- Não foi preciso mudar código: o `migrations/env.py` já lê `KIXI_DATABASE_URL`; o job de
  migração recebe a URL do `kixi_migracao` (`migracao.env`) e a app a do `kixi_app` (`app.env`).

## Segredos (Vault → ficheiros)

O Vault Agent (no host) escreve em `/run/kixi/segredos` (tmpfs, `0400`), com o dono certo para
o contentor que os lê (os `secrets:` do compose sem Swarm montam o ficheiro com as permissões
do host):

| Ficheiro | Lido por (uid) |
| --- | --- |
| `app.env`, `migracao.env` | Docker (env_file), app uid 10001. O `app.env` (api, worker, scheduler) **não** leva a `KIXI_CHAVE_SELO_AUDITORIA` |
| `worker.env` | Docker (env_file), só o worker: `KIXI_CHAVE_SELO_AUDITORIA`, `KIXI_DATABASE_URL_SELO` (papel `kixi_selador`) e a âncora externa da cadeia, `KIXI_ANCORA_AUDITORIA_URL` e `KIXI_ANCORA_AUDITORIA_TOKEN` (destino fora do alcance de quem administra a VPS: outra conta ou bucket com object lock; a escolher). A API não a recebe: com RCE na API não se refazem selos (revisão pós-S6, M2) |
| `gateway.env` | Docker (env_file) |
| `pg_senha_postgres`, `pg_senha_kixi_{migracao,app,leitura,monitor,selador}` | postgres 999 |
| `pg_senha_kixi_monitor_exporter` (o mesmo valor que `pg_senha_kixi_monitor`) | postgres_exporter 65534 |
| `alertmanager_webhook_url` | alertmanager 65532 |
| `pgbackrest_repo1_{s3_endpoint,s3_bucket,s3_region,s3_key,s3_key_secret,cipher_pass}` | postgres 999 |
| `alerta_webhook_url` | postgres 999 |
| `redis_users.acl` (`user kixi on #<sha256> ~* &* +@all -@admin -@dangerous +info`, idem `gateway`, `user default off`) | redis 999 |
| `minio_root_user`, `minio_root_password` | minio 65532 |

## Observabilidade (RNF-14, secção 9.1)

```bash
cp observabilidade/alvos/blackbox.yml.exemplo observabilidade/alvos/blackbox.yml  # domínios
docker compose --env-file .env --profile observabilidade up -d
```

| Serviço | Imagem (por digest) | Redes | O quê |
| --- | --- | --- | --- |
| `prometheus` | `prom/prometheus:v3.16.0-distroless` | `observabilidade` (172.30.30.10) | lê as métricas de 15 em 15 s, avalia `alertas.yml`, retém 30 dias / 5 GB (`KIXI_PROMETHEUS_RETENCAO`) |
| `alertmanager` | `prom/alertmanager:v0.35.1-distroless` | `observabilidade` (172.30.30.11), `saida_alertas` | agrupa e envia por webhook; uma instância, sem gossip |
| `postgres-exporter` | `postgres-exporter:v0.21.1` | `interna`, `observabilidade` | papel `kixi_monitor`; coletor `stat_archiver` ligado (arquivo de WAL) |
| `blackbox` | `prom/blackbox-exporter:v0.29.1-distroless` | `observabilidade`, `saida_sondas` | sondas HTTPS aos domínios públicos (`/health`, validade dos certificados) |

Alvos lidos pelo Prometheus:

| Job | Alvo | Métricas |
| --- | --- | --- |
| `worker` | `172.30.30.20:9101/metrics` (IP fixo; o worker não escala) | `kixi_job_*`, `kixi_razao_*`, `kixi_flg_*`, `kixi_ficheiro_*`, `kixi_excecoes_*`, `kixi_auditoria_*` (`back/src/kixi/core/metricas.py`). A etiqueta `job` das `kixi_job_*` (nome da tarefa) passa a `tarefa` (`metric_relabel_configs`) |
| `caddy` | `caddy:9180/metrics` | `caddy_http_request_*` por sítio (`per_host`); o sítio :9180 só responde à sub-rede `observabilidade` |
| `postgres` | `postgres-exporter:9187` | `pg_up`, `pg_stat_archiver_*`, `pg_stat_database_*`, ... |
| `blackbox` | `blackbox:9115/probe` | `probe_success`, `probe_ssl_earliest_cert_expiry` |
| `prometheus`, `alertmanager`, `blackbox-exporter` | os próprios | `up` |

Regras e segurança:

- Nenhum `ports:`: a rede `observabilidade` é `internal`. Só o Alertmanager (webhook) e o
  blackbox (sondas aos domínios públicos) têm saída, cada um numa rede própria. O Prometheus
  não está na `interna` (não alcança o Postgres, o Redis nem o MinIO).
- Imagens oficiais fixadas por digest; sem root (65532 nas distroless, 65534 no exporter),
  sistema de ficheiros só de leitura, `cap_drop: [ALL]`, `no-new-privileges`.
- Worker: `KIXI_METRICAS_ENDERECO=172.30.30.20` (o seu IP fixo na `observabilidade`: o
  servidor de métricas não escuta na `interna` nem na `saida_app`; revisão pós-S6, B4),
  `KIXI_METRICAS_PORTA=9101` e `PROMETHEUS_MULTIPROC_DIR=/tmp/kixi-metricas` (pool prefork;
  tmpfs vazio a cada arranque). Por ter IP fixo, o worker não se escala com `--scale`: sobe-se
  a concorrência do pool.
- O webhook do Alertmanager é um segredo (os URLs de Slack/Teams/Chat levam o token): o
  Vault escreve-o em `alertmanager_webhook_url` e o Alertmanager lê-o com `url_file`. O
  Alertmanager não expande variáveis de ambiente, por isso não há `${...}` no YAML. O corpo é
  o JSON do Alertmanager (versão 4); se o destino precisar de outro formato, pôr um relé.
- Críticos (`severidade=critica`: razão desequilibrado, FLG divergente, arquivo de WAL,
  Postgres em baixo, sonda falhada) saem em 10 s e repetem de hora a hora; os outros
  agrupam 30 s e repetem de 4 em 4 h.
- Mudar regras: editar `alertas.yml`, acrescentar o caso em `alertas.test.yml` e confirmar
  com `promtool test rules` (a CI corre `promtool check config`, `promtool test rules`,
  `amtool check-config`, `blackbox --config.check` e `docker compose config` no job
  `observabilidade` da `ci.yml`). Recarregar: `docker compose kill -s HUP prometheus`.
- Consulta (sem Grafana por agora): túnel SSH até ao IP fixo, sem publicar nada:
  `ssh -L 9090:172.30.30.10:9090 -L 9093:172.30.30.11:9093 vps` e abrir
  `http://localhost:9090`. Se o host não alcançar a rede `internal`, usar um `socat`
  temporário em `127.0.0.1` ligado à rede `kixi_observabilidade`.
- Papéis `kixi_monitor` e `kixi_selador` numa base já inicializada (o `initdb` só corre no
  primeiro arranque): `docker compose exec postgres psql -U postgres -d kixi` e os blocos de
  `infra/postgres/initdb/10-papeis.sh` (com as senhas do Vault), depois recriar o postgres
  (o pg_hba gerado já aceita os dois).
- Selagem da auditoria: alerta `SelagemAuditoriaParada` (último selo há mais de 30 min com
  linhas por selar, ou linhas por selar sempre a crescer em 30 min), com as métricas
  `kixi_auditoria_ultimo_selo_timestamp_segundos` e `kixi_auditoria_linhas_por_selar` do worker.

Validado localmente a 03/12/2026: `promtool test rules` (14 regras), `amtool check-config`,
e a cadeia completa num ensaio com contentores (métrica do worker → regra `JobFalhou` →
Alertmanager → webhook pelo `url_file`; `ArquivoWalFalhou` em pendente contra um Postgres 16
com o `archive_command` a falhar; Caddy com `cap_drop: [ALL]` a servir :9180 só à rede
`observabilidade`).

Por fazer: Grafana, Loki (os logs já são JSON), node_exporter com o textfile do `backup`
(`kixi_backup_ultimo_completo_timestamp_seconds`, alerta `BackupCompletoEmFalta`), uma sonda
**de fora da VPS** (se a VPS cair, o Prometheus cai com ela: a meta de 99,5% precisa de um
monitor externo e de um alerta "Watchdog" sempre a disparar, para detetar o silêncio do
Alertmanager), e métricas da API (hoje só as do Caddy).

## Pendentes na VPS

1. **Firewall**: só 22 (SSH com chave, de IPs da equipa), 80 e 443 (TCP e UDP). Lembrar que o
   Docker contorna o UFW: nenhum `ports:` além do Caddy.
1. **IPv6 (revisão de segurança S6, M1)**. Se o DNS publicar um registo AAAA para os
   domínios, o daemon Docker TEM de ter IPv6 a sério, senão o `docker-proxy` (userland proxy)
   aceita a ligação IPv6 e entrega-a ao Caddy com o IP do gateway da bridge: todos os clientes
   IPv6 aparecem com o mesmo IP na auditoria e partilham os limites por IP (RNF-09; um atacante
   pode bloquear toda a gente). Em `/etc/docker/daemon.json`:

   ```json
   { "ipv6": true, "ip6tables": true, "userland-proxy": false,
     "fixed-cidr-v6": "fd00:6b69:7869::/64" }
   ```

   e a rede `borda` com `enable_ipv6: true`. A alternativa é **não publicar AAAA**. Depois de
   mudar, confirmar com `infra/ci/verificar-ip-cliente.sh` (adaptado ao domínio real) que o IP
   que chega ao Uvicorn é o do cliente. Na CI essa verificação corre em cada PR (IPv4).
2. **Vault**: instalar (ou usar o da equipa), políticas por serviço, Vault Agent com os modelos
   da tabela acima.
3. **Destino dos backups** (parecer jurídico): criar o bucket com object lock e versões, regra
   de ciclo de vida, credenciais só com PutObject/GetObject/ListBucket/DeleteObject.
4. **Bucket dos ficheiros bancários** no MinIO local com object lock (10 anos): o gateway recusa
   arrancar sem ele fora de dev.
5. **Gateway numa VM separada** (secção 9.4), sem entrada da internet: Redis e MinIO por TLS entre
   as VMs (o gateway exige `GATEWAY_S3_TLS=true` fora de dev); compose próprio por fazer.
6. **Réplica do PostgreSQL** (secção 9.1): segunda VPS com `primary_conninfo` e slot; o arquivo
   de WAL já está pronto (`wal_level=replica`, `max_wal_senders`).
7. **Observabilidade**: Prometheus, Alertmanager, postgres_exporter e blackbox no perfil
   `observabilidade` (secção acima). Falta: Grafana, Loki, node_exporter, monitor externo,
   e na VPS os segredos `pg_senha_kixi_monitor{,_exporter}`, `pg_senha_kixi_selador`,
   `worker.env` e `alertmanager_webhook_url` (e tirar a chave do selo do `app.env`).
8. **Registo de imagens**: a CI publica `kixi-app`, `kixi-gateway`, `kixi-postgres` e
   `kixi-caddy` com digest; o `.env` aponta para os digests (RNF-19).
9. **Builds web**: `flutter build web --release --no-web-resources-cdn` (obrigatório para a
   CSP) para `/opt/kixi/web/<app>`, **sem** `--dart-define=KIXI_API_URL`: em release na web, o
   `kixi_core` usa a própria origem (`Uri.base.origin`) e cada app chama a API em
   `https://<app>/api/*`, que o Caddy encaminha para a API com o Host do sítio e
   `X-Forwarded-Proto: https`. É isto que isola o cookie `__Host-kixi_refresh` (Path=/, sem
   Domain) por app e deixa a API exigir Origin = própria origem; como não há pedidos entre
   origens, o CORS deixa de ser preciso (e as credenciais entre origens também). O mesmo
   build serve staging e produção (RNF-19). Garantias: a CSP das apps tem `connect-src
   'self'` (um build com a API noutro domínio é bloqueado pelo browser), a CI falha se algum
   build web de release passar `KIXI_API_URL` (`infra/ci/verificar-builds-web.py`) e o DAST
   prova a mesma origem em cada sítio (`infra/ci/verificar-mesma-origem.sh`, revisão pós-S6,
   A1). O domínio `api.` fica para as apps móveis.
10. **Primeiro ensaio de restauro em staging** com o repositório real e registo em
    `docs/operacao/restauro.md`; depois, todos os meses.
11. **Kernel**: o compose usa o sysctl `net.ipv4.ip_unprivileged_port_start` por contentor (o
    Caddy corre sem root e sem capabilities); suportado em qualquer kernel recente.
12. **gpg**: não usar Ubuntu 26.04 no host do gateway (secção 6 do contexto).
