# VPS (staging e produção): instalação e pendentes

Alojamento: VPS Hostinger com Docker, sem serviços geridos. **Localização dos dados a confirmar
com o jurista** (Lei 22/11, questão 12): não pôr dados nem backups fora de Angola sem o parecer.

## Ficheiros

| Ficheiro | O quê |
| --- | --- |
| `infra/docker-compose.yml` | staging/produção: caddy, api, worker, scheduler, migracao, permissoes, postgres, backup, restauro (perfil), redis, minio, bank-gateway (perfil), prometheus, alertmanager, postgres-exporter, blackbox, node-exporter, loki, alloy e grafana (perfil `observabilidade`) |
| `infra/.env.exemplo` | variáveis não secretas (copiar para `infra/.env`) |
| `infra/caddy/` | proxy (ADR 0003) |
| `infra/postgres/` | imagem com pgBackRest, papéis, permissões, scripts de backup |
| `infra/backup/ensaio-restauro.sh` | TC-25 (ver `docs/operacao/restauro.md`) |
| `infra/observabilidade/` | Prometheus (`prometheus.yml`), regras (`alertas.yml`) e os seus testes (`alertas.test.yml`), Alertmanager, blackbox, Loki (`loki.yml`), Alloy (`config.alloy`), Grafana (`grafana/provisioning`, `grafana/dashboards`); ver a secção Observabilidade |
| `infra/grafana/` | imagem `kixi-grafana` (a oficial com `apk upgrade` e só os plugins usados) |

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
| `alertmanager_heartbeat_url` (URL de ping do monitor externo, com o token) | alertmanager 65532 |
| `grafana_admin_senha` | grafana 472 |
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
| `prometheus` | `prom/prometheus:v3.17.0-distroless` (a LTS 3.13.7 tinha o CVE-2026-85280) | `observabilidade_nucleo` (172.30.31.10, onde escuta), `metricas_alvos` (172.30.30.10, só pedidos) | lê as métricas de 15 em 15 s, avalia `alertas.yml`, retém 30 dias / 5 GB (`KIXI_PROMETHEUS_RETENCAO`) |
| `alertmanager` | `prom/alertmanager:v0.35.1-distroless` | `observabilidade_nucleo` (172.30.31.11), `saida_alertas` | agrupa e envia por webhook; uma instância, sem gossip; envia o Watchdog para o heartbeat externo |
| `grafana` | `kixi-grafana` (`infra/grafana`, Grafana 13.3.3) | `observabilidade_nucleo` (172.30.31.12) | dashboards e exploração de logs; só por túnel SSH |
| `loki` | `grafana/loki:3.7.11` | `observabilidade_nucleo` | logs dos contentores, um só binário, retenção `KIXI_LOKI_RETENCAO` (744h = 31 dias) |
| `alloy` | `grafana/alloy:v1.23.0-distroless` | `observabilidade_nucleo` | lê do journal do host os logs dos contentores do projeto (driver journald) e envia-os para o Loki |
| `node-exporter` | `prom/node-exporter:v1.13.1-distroless` | `metricas_alvos` | CPU, memória, carga, PSI, discos e o textfile do `backup` |
| `postgres-exporter` | `postgres-exporter:v0.21.1` | `interna`, `metricas_alvos` | papel `kixi_monitor`; coletor `stat_archiver` ligado (arquivo de WAL) |
| `blackbox` | `prom/blackbox-exporter:v0.30.0-distroless` | `metricas_alvos`, `saida_sondas` | sondas HTTPS aos domínios públicos (`/health`, validade dos certificados) |

Alvos lidos pelo Prometheus:

| Job | Alvo | Métricas |
| --- | --- | --- |
| `worker` | `172.30.30.20:9101/metrics` (IP fixo; o worker não escala) | `kixi_job_*`, `kixi_razao_*`, `kixi_flg_*`, `kixi_ficheiro_*`, `kixi_excecoes_*`, `kixi_auditoria_*` (`back/src/kixi/core/metricas.py`). A etiqueta `job` das `kixi_job_*` (nome da tarefa) passa a `tarefa` (`metric_relabel_configs`) |
| `caddy` | `caddy:9180/metrics` | `caddy_http_request_*` por sítio (`per_host`); o sítio :9180 só responde ao IP do Prometheus (172.30.30.10/32) |
| `postgres` | `postgres-exporter:9187` | `pg_up`, `pg_stat_archiver_*`, `pg_stat_database_*`, ... |
| `blackbox` | `blackbox:9115/probe` | `probe_success`, `probe_ssl_earliest_cert_expiry` |
| `node` | `node-exporter:9100` | `node_cpu_*`, `node_memory_*`, `node_load*`, `node_pressure_*`, `node_disk_*`, `node_filesystem_*` (mountpoint `/disco-docker`) e `kixi_backup_*` (textfile) |
| `loki`, `alloy`, `grafana` | os próprios | `up`, a saúde da recolha de logs (`loki_distributor_*`, `loki_process_dropped_lines_total`) e as linhas descartadas pelo journald (`loki_process_custom_journald_linhas_suprimidas_total`) |
| `prometheus` (`172.30.31.10:9090`), `alertmanager`, `blackbox-exporter` | os próprios | `up` |

### Regras e segurança

- **Duas redes, ambas `internal` e sem `ports:`** (revisão M1):
  - `observabilidade_nucleo` (172.30.31.0/24): Prometheus (.10), Alertmanager (.11), Grafana
    (.12), Loki e Alloy. O Loki não tem autenticação e o Alertmanager aceita silences: por
    isso nenhum alvo está aqui.
  - `metricas_alvos` (172.30.30.0/24, a sub-rede de antes): o Prometheus (.10) e o que ele lê:
    Caddy :9180, worker :9101 (.20 = `KIXI_METRICAS_ENDERECO`, sem mudança no backend),
    postgres_exporter, node_exporter e blackbox. O Prometheus só escuta no IP do núcleo
    (`--web.listen-address=172.30.31.10:9090`): daqui só faz pedidos.
  - Um Caddy ou um worker comprometido não chega ao Loki (nem resolve o nome), ao
    Alertmanager, ao Grafana, ao Alloy nem à API do Prometheus; chega aos exporters (métricas
    de leitura) e ao `/probe` do blackbox. Verificado localmente a 03/12/2026 a partir de um
    contentor na `metricas_alvos`: `loki` "bad address", 172.30.31.x "Network unreachable",
    172.30.30.10:9090 "Connection refused".
- Só o Alertmanager (webhook e heartbeat) e o blackbox (sondas aos domínios públicos) têm
  saída, cada um numa rede própria. O Prometheus, o Grafana, o Loki e o Alloy não estão na
  `interna` (não alcançam o Postgres, o Redis nem o MinIO).
- Imagens fixadas por digest; sem root (65532 nas distroless, 65534 no postgres_exporter,
  10001 no Loki, 472 no Grafana, 473 no Alloy, com o grupo systemd-journal), sistema de ficheiros só de
  leitura, `cap_drop: [ALL]`, `no-new-privileges`, sem `ports:`.
- Limites para uma VPS pequena (`mem_limit`/`cpus`/`pids_limit`): Prometheus 1 GB / 1 vCPU,
  Loki 512 MB / 0,5, Grafana 384 MB / 0,5, Alloy 256 MB / 0,5, Alertmanager e
  postgres_exporter 128 MB / 0,25, blackbox e node_exporter 64 MB. No total ~2,5 GB e 3,5
  vCPU de teto (em uso, ~0,5 GB). Medido localmente a 03/12/2026: Grafana ~150 MB, Loki
  ~60 MB, Alloy ~60 MB, Prometheus ~60 MB (com poucos dias de dados). Se o Prometheus ou o
  Loki baterem no teto (OOM no `docker compose ps`), subir o limite antes de baixar a
  retenção.
- Worker: `KIXI_METRICAS_ENDERECO=172.30.30.20` (o seu IP fixo na `metricas_alvos`: o
  servidor de métricas não escuta na `interna` nem na `saida_app`; revisão pós-S6, B4),
  `KIXI_METRICAS_PORTA=9101` e `PROMETHEUS_MULTIPROC_DIR=/tmp/kixi-metricas` (pool prefork;
  tmpfs vazio a cada arranque). Por ter IP fixo, o worker não se escala com `--scale`: sobe-se
  a concorrência do pool.
- Os webhooks do Alertmanager são segredos (os URLs de Slack/Teams/Chat e de ping levam o
  token): o Vault escreve-os em `alertmanager_webhook_url` e `alertmanager_heartbeat_url` e o
  Alertmanager lê-os com `url_file` (relidos a cada envio). O Alertmanager não expande
  variáveis de ambiente, por isso não há `${...}` no YAML. O corpo é o JSON do Alertmanager
  (versão 4); se o destino precisar de outro formato, pôr um relé.
- Críticos (`severidade=critica`: razão desequilibrado, FLG divergente, arquivo de WAL,
  `pgbackrest check` falhado, Postgres em baixo, sonda falhada) saem em 10 s e repetem de
  hora a hora; os outros agrupam 30 s e repetem de 4 em 4 h. O `Watchdog` vai só para o
  heartbeat, de minuto a minuto.
- Mudar regras: editar `alertas.yml`, acrescentar o caso em `alertas.test.yml` e confirmar
  com `promtool test rules`. A CI (job `observabilidade` da `ci.yml`) corre `promtool check
  config`, `promtool test rules`, `amtool check-config` e as rotas (Watchdog → heartbeat),
  `blackbox --config.check`, `loki -verify-config`, `alloy fmt` e `alloy validate`,
  `infra/ci/verificar-dashboards.py`, o arranque do `kixi-grafana` com o provisionamento
  (2 fontes e todos os dashboards depois do login; 401 sem login e com Basic; zanzana
  desligado), o formato das métricas do backup, a ausência de `otelcol.*` no `config.alloy`,
  a ausência de `telegram_configs` no `alertmanager.yml`
  e `docker compose config`. O `seguranca.yml` passa o Trivy a todas as imagens do perfil,
  cada uma com as suas exceções (`.trivyignore` global + `infra/seguranca/trivy/<imagem>.trivyignore`;
  ver o LEIA-ME dessa pasta).
  Recarregar o Prometheus: `docker compose kill -s HUP prometheus`.

### Consulta: túnel SSH

Nada é publicado. Grafana, Prometheus e Alertmanager têm IP fixo na rede
`observabilidade_nucleo`:

```bash
ssh -L 3000:172.30.31.12:3000 -L 9090:172.30.31.10:9090 -L 9093:172.30.31.11:9093 vps
```

e abrir `http://localhost:3000` (Grafana). Os cookies do Grafana são `Secure` e
`SameSite=Strict`: os browsers aceitam-nos em `http://localhost` (contexto seguro), por isso
usar `localhost` e não outro nome. Se o host não alcançar a rede `internal`, usar um `socat`
temporário em `127.0.0.1` ligado à rede `kixi_observabilidade_nucleo`.

### Grafana

- Imagem `kixi-grafana` (`infra/grafana/Dockerfile`): a oficial 13.3.3 (Alpine, fixada por
  digest) com `apk upgrade` e só os plugins `prometheus`, `loki` e `canvas` (os outros
  incluídos traziam CVEs HIGH e não são usados). A CI constrói-a e publica-a com digest como
  as outras (`KIXI_IMAGEM_GRAFANA`).
- Utilizador `admin`, palavra-passe do segredo `grafana_admin_senha` (o `/run.sh` da imagem lê
  `GF_SECURITY_ADMIN_PASSWORD__FILE`). **Só vale na primeira inicialização** do volume
  `grafana_dados`; para a mudar depois (pelo stdin, para não aparecer no `ps`):

  ```bash
  sudo cat /run/kixi/segredos/grafana_admin_senha | docker compose exec -T -w /usr/share/grafana \
    grafana grafana cli admin reset-admin-password --password-from-stdin
  ```

  (ou apagar o volume, que só tem a base do Grafana: os dashboards vêm do repositório).
- Sem acesso anónimo, sem registo nem criação de organizações, sem snapshots externos nem
  dashboards públicos, sem alertas próprios (estão no Prometheus), sem telemetria, sem
  verificação de versões, sem instalar plugins, CSP ligada, cookies `Secure` + `HttpOnly` +
  `SameSite=Strict`. A proteção contra força bruta no login fica ligada (por omissão).
- Autenticação (revisão B6): só por sessão de login, **sem Basic auth na API**
  (`GF_AUTH_BASIC_ENABLED=false`); sessão com no máximo 12 h e 1 h de inatividade.
  `GF_FEATURE_TOGGLES_zanzana=false` (em minúsculas: o Grafana distingue maiúsculas nos nomes
  das flags, e a `GF_FEATURE_TOGGLES_ZANZANA` usada até 19/12/2026 não tinha efeito; o zanzana
  só estava desligado por omissão): a autorização com o OpenFGA embutido fica desligada (onde
  está o CVE-2026-137181). A CI verifica o log "Zanzana is not enabled", o `featureToggles` e
  que não existe `/var/lib/grafana/zanzana.db`.
- **Contas**: cada pessoa da equipa tem uma conta nominal com o papel **Viewer** (criada pelo
  admin em Administration → Users, palavra-passe entregue por canal seguro e trocada no
  primeiro login). O `admin` serve só para administrar (criar/desativar contas, rodar a
  palavra-passe) e não se usa no dia a dia nem se partilha. Ao sair alguém da equipa,
  desativar a conta no mesmo dia.
- Fontes de dados (`grafana/provisioning/datasources`, uid `prometheus` e `loki`) e
  dashboards (`grafana/dashboards/*.json`, pasta "Kixi") provisionados por ficheiro, não
  editáveis na interface. Para mudar um dashboard: editar na interface, exportar o JSON,
  substituir o ficheiro no repositório (manter o `uid`) e voltar a subir o Grafana.
- Dashboards: **Disponibilidade e API** (sondas, 5xx, latência p95 e pedidos do Caddy,
  certificados, alvos), **Negócio** (razão, FLG, exceções, jobs, ficheiros rejeitados,
  selagem da auditoria), **PostgreSQL e backups** (arquivo de WAL, backups, ligações,
  tamanho), **Host** (CPU, memória, carga, PSI, disco e previsão a 24 h) e **Logs** (por
  serviço, com filtro).

### Logs: driver journald, Alloy e Loki

- **Driver de logs: `journald`** (âncora `logging: &logs` do compose). Os contentores escrevem
  no journal do host, com os campos `CONTAINER_NAME`, `SYSLOG_IDENTIFIER` (= nome do
  contentor, opção `tag`), `PRIORITY` (6 = stdout, 3 = stderr) e as etiquetas do compose
  pedidas em `labels` (`COM_DOCKER_COMPOSE_PROJECT`, `COM_DOCKER_COMPOSE_SERVICE`). O
  `docker logs` / `docker compose logs` continua a funcionar (o driver journald lê do journal).
  `journalctl COM_DOCKER_COMPOSE_SERVICE=api` ou `journalctl -t kixi-api-1` também servem.
- **Coletor: Grafana Alloy** (o promtail está em fim de vida), `loki.source.journal`. Lê **só
  o journal** (`/var/log/journal` e `/etc/machine-id`, só de leitura), como o utilizador
  `alloy` da imagem (473) **com o grupo `systemd-journal` do host** (`group_add`,
  `KIXI_GID_SYSTEMD_JOURNAL`); sem root, `cap_drop: [ALL]`, `no-new-privileges`, sistema de
  ficheiros só de leitura; o cursor fica no volume `alloy_dados`.
- **Não lê `/var/lib/docker/containers` nem o socket do Docker.** Essa pasta tem o
  `config.v2.json` de cada contentor, com o ambiente (o `app.env` e o `worker.env`, onde estão
  `KIXI_CHAVE_SELO_AUDITORIA` e `KIXI_DATABASE_URL_SELO`); um Alloy comprometido levaria a
  chave do selo. O socket seria pior (root no host).
- **Filtro no próprio journal**: `matches = "COM_DOCKER_COMPOSE_PROJECT=kixi
  _SYSTEMD_UNIT=docker.service"` (termos de campos diferentes = E). O `_SYSTEMD_UNIT` é um
  campo de confiança, posto pelo journald: uma entrada forjada por um processo do host com
  `COM_DOCKER_COMPOSE_PROJECT=kixi` não entra (verificado com `logger --journald`). Só as
  entradas dos contentores do projeto saem para o Loki; os logs do sistema (sshd com IPs, sudo,
  kernel, outros contentores) ficam no host. **Risco que fica:** o grupo `systemd-journal`
  lê o journal inteiro, por isso um Alloy comprometido lê os logs do sistema (IPs e
  utilizadores do SSH, comandos do sudo), mas não segredos. Não se recolhe o sshd para o
  Loki: os acessos SSH já ficam no journal do host, e levá-los para o Loki só juntava IPs da
  equipa a 31 dias de logs pesquisáveis.
- **Linhas descartadas pelo journald**: uma segunda fonte lê só as mensagens do próprio
  journald "Suppressed N messages from <unidade>" (`_TRANSPORT=driver`, campo de confiança, e o
  `MESSAGE_ID` a596d6fe… de "journal dropped"), envia-as ao Loki com `servico="journald"` e
  soma N em `loki_process_custom_journald_linhas_suprimidas_total` (Alloy, job `alloy`). O
  alerta `JournaldDescartouLogs` dispara quando sobe. Verificado com um limite de 200 linhas e
  3000 linhas de um contentor: "Suppressed 2253 messages from docker.service", métrica 2253.
- `/run/log/journal` não é montado: com o journal persistente só tem as entradas do arranque
  anteriores ao flush, quando o Docker ainda não corre.
- **Etiquetas** (baixa cardinalidade): `servico`, `fluxo` (stdout/stderr), `nivel` (só
  valores conhecidos: debug, info, warn(ing), aviso, error, erro, critical, fatal, panic; das
  linhas JSON da app, do backup e do Caddy), `sistema=kixi` e `ambiente`. Nada de ids
  (contentor, pedido, correlação, utilizador) em etiquetas: o `id_correlacao` fica no corpo
  da linha e procura-se com `|= "<id>"` ou `| json | id_correlacao="<id>"`.
- **Retenção do Loki: 31 dias** (`KIXI_LOKI_RETENCAO=744h`, aplicada pelo compactor; linhas
  com mais de 7 dias não entram). São logs de operação, sem dados pessoais (RNF-13). **Não
  substituem a auditoria** (tabela `auditoria`, 10 anos, selada; RNF-12) nem o arquivo dos
  ficheiros bancários (MinIO com object lock). Não há limite por tamanho: o alerta
  `DiscoQuaseCheio` vigia o volume. O alerta `LogsSemRecolha` dispara se o Loki não receber
  nada em 30 min (grupo errado, journal não persistente, driver errado).
- **Loki endurecido** (revisão M1): `deletion_mode: disabled` (sem API de apagamento; o
  DELETE dá 403; a retenção continua pelo compactor) e tetos de ingestão: 256 KB/s no total
  (rajada 2 MB), 128 KB/s por stream (rajada 1 MB), linhas cortadas aos 16 KB. Acima disso o
  Loki recusa e o Alloy acaba por descartar; o journal do host guarda tudo. No pior caso
  (~21 GB/dia antes da compressão) o `DiscoQuaseCheio` avisa antes de o disco encher.
- **IP dos clientes** (revisão M3, até ao parecer do jurista/DPO):
  - o Caddy mascara o IP nos seus logs (`ip_mask`: /24 em IPv4, /48 em IPv6, em
    `request>remote_ip` e `request>client_ip`) e retira o `X-Forwarded-For` que o cliente
    mande. Hoje o Caddyfile não liga logs de acesso por sítio: o que sai são os
    `http.log.error` (502/503, timeouts), que levam o pedido; verificado: 172.23.0.3 →
    172.23.0.0;
  - o Uvicorn da API escreve um log de acesso por pedido com o IP real do cliente e o caminho
    **com a query string** (`back/Dockerfile` sem `--no-access-log`). O Alloy põe a 0 o último
    octeto de qualquer IPv4 no corpo das linhas antes do Loki (IPv6 não);
  - o IP completo fica só na auditoria da app (tabela `auditoria`) e no journal do host
    (14 dias, `MaxRetentionSec`), que só o root e o grupo `systemd-journal` leem.
- **Postgres** (revisão M2.1): `log_error_verbosity=terse`. O `DETAIL` das violações de
  unicidade e de `CHECK` traz os valores (e-mail, telefone, a linha inteira), por isso não vai
  para o log; o erro e o nome da restrição continuam lá.

**Preparar o journald do host (antes de subir o compose):**

1. Journal persistente e com teto de tamanho, em `/etc/systemd/journald.conf.d/kixi.conf`:

   ```ini
   [Journal]
   Storage=persistent
   SystemMaxUse=2G
   SystemKeepFree=4G
   MaxRetentionSec=14day
   RateLimitIntervalSec=30s
   RateLimitBurst=50000
   ```

   `SystemMaxUse` é o teto do journal inteiro (por omissão 10% do disco, até 4 GB);
   `MaxRetentionSec` limita o que o `docker logs` mostra a 14 dias (o Loki guarda 31). Depois
   `sudo systemctl restart systemd-journald` e confirmar com `journalctl --disk-usage`.
2. **Limite de ritmo**: todas as linhas dos contentores entram no journal pelo `dockerd`, por
   isso contam para o limite de ritmo do `docker.service` (por omissão 10 000 linhas em 30 s;
   acima disso o journald descarta e escreve "Suppressed N messages"). O `RateLimitBurst`
   acima sobe-o; pode-se também pôr num drop-in do `docker.service`
   (`[Service]` `LogRateLimitIntervalSec=30s`, `LogRateLimitBurst=50000`).
3. `KIXI_GID_SYSTEMD_JOURNAL` no `.env`: `getent group systemd-journal | cut -d: -f3`.
4. Linhas com mais de 16 KB chegam partidas (o Docker marca-as `CONTAINER_PARTIAL_MESSAGE`); os
   logs da app são de uma linha curta.
5. Num Docker sem journald (o Docker Desktop do portátil), `KIXI_DRIVER_LOGS=json-file` para
   ensaiar o resto do perfil; aí o Alloy não recolhe nada.
6. O alerta `JournaldDescartouLogs` diz que o limite é baixo para o tráfego: subir o
   `RateLimitBurst` ou encontrar o serviço que inunda (`{servico="journald"}` no Loki).

### Métricas do host: node_exporter

- **Nenhuma montagem do host**: nem `/`, nem `/proc`, nem `/sys`, nem o socket do Docker.
  CPU, memória, carga, PSI e `diskstats` vêm do `/proc` e `/sys` do próprio contentor, que no
  Linux mostram o host inteiro (não são isolados por namespace). Coletores ligados um a um
  (`--collector.disable-defaults`): cpu, meminfo, loadavg, pressure, diskstats, filesystem,
  textfile. Utilizador 65532, só de leitura, sem capabilities.
- **Disco**: o node_exporter mede o sistema de ficheiros do volume `metricas_textfile`
  (montado só de leitura em `/disco-docker`). Um volume nomeado vive em
  `/var/lib/docker/volumes`, por isso é esse o disco medido: o do pgdata, do WAL por
  arquivar, do Loki, do Prometheus e dos logs dos contentores. Alertas `DiscoQuaseCheio`
  (> 85% durante 10 min) e `DiscoVaiEncherEm24h` (ao ritmo das últimas 6 h, com menos de 40%
  livre, durante 1 h).
- **Se a VPS tiver o `/var/lib/docker` noutro disco que não o da raiz**, a raiz não é medida:
  montar só de leitura uma pasta vazia desse disco (p.ex. `/opt/kixi/disco-raiz:/disco-raiz:ro`)
  e ela aparece com o seu `mountpoint`. Numa VPS Hostinger normal há um só disco.
- A rede do host não é medida (o `/proc/net` do contentor é o da sua rede); para isso seria
  preciso `network_mode: host`, que não vale o risco.
- Memória: `MemoriaDisponivelBaixa` (< 10% durante 10 min). `HostEmBaixo`: o node_exporter
  não responde há 2 min (o `AlvoEmBaixo` não o repete).

### Métricas do backup (textfile)

O serviço `backup` escreve `kixi_backup.prom` (`kixi-backup.sh`, a cada minuto e no fim de
cada backup) e `kixi_backup_arquivo_wal.prom` (`kixi-arquivo-wal.sh`, a cada verificação) no
volume `metricas_textfile` (só o `backup` o monta com escrita; o node_exporter só leitura).
Escrita atómica: ficheiro temporário escondido na mesma pasta, `chmod 0644`, `mv`.

| Métrica | O quê |
| --- | --- |
| `kixi_backup_ultimo_completo_timestamp_seconds` | fim do backup completo mais recente **no repositório** (`pgbackrest info`), por isso sobrevive a reinícios; 0 se não houver |
| `kixi_backup_completos_no_repositorio` | quantos completos há (retenção: 14) |
| `kixi_backup_ultimo_resultado`, `kixi_backup_ultima_duracao_seconds`, `kixi_backup_ultima_execucao_timestamp_seconds` | o último backup tentado (1 = sucesso) |
| `kixi_backup_metricas_timestamp_seconds` | última escrita: o serviço está vivo |
| `kixi_backup_arquivo_wal_ok`, `kixi_backup_arquivo_wal_pendentes` | última verificação do arquivo de WAL e segmentos `.ready` |
| `kixi_backup_arquivo_wal_check_ok`, `kixi_backup_arquivo_wal_check_timestamp_seconds` | último `pgbackrest check` de ponta a ponta (de hora a hora) |

Alertas: `BackupCompletoEmFalta` (> 26 h), `BackupFalhou`, `VerificacaoArquivoWalFalhou`
(crítico) e `ServicoBackupParado` (sem escrita há 10 min, ou nunca). Forçar a escrita a partir
do repositório: `docker compose exec backup kixi-backup.sh --metricas`. O `backup` continua
também a alertar por webhook (`alerta_webhook_url`), para o caso de o perfil
`observabilidade` não estar a correr.

### Monitor externo (dead man's switch)

Se a VPS cair, o Prometheus e o Alertmanager caem com ela e ninguém avisa. Por isso:

1. **Heartbeat**: o alerta `Watchdog` está sempre a disparar e o Alertmanager envia-o de
   minuto a minuto (POST) para `alertmanager_heartbeat_url`. Fora da VPS, configurar um
   serviço que avise a equipa quando os pings param:
   - healthchecks.io (ou um healthchecks auto-alojado): um check com período 1 min e
     tolerância 5 min; o URL de ping (`https://hc-ping.com/<uuid>`) vai para o Vault como
     `alertmanager_heartbeat_url`; aceita POST;
   - ou um Uptime Kuma **noutra máquina**: monitor do tipo "Push" com intervalo 60 s e
     "Retries" 4; o URL de push vai para o Vault. Confirmar que a versão instalada aceita
     POST no `/api/push/<token>` (se só aceitar GET, pôr um relé).
   Os avisos desse serviço vão para o mesmo canal da equipa (não para a VPS).
2. **Sondas HTTPS de fora** (o healthchecks.io não faz sondas: usar o Uptime Kuma, com
   monitores HTTP(s), ou outro serviço de uptime fora da VPS), de 1 em 1 min, a cada uma
   das 3 apps e à API:
   `https://<KIXI_DOMINIO_APP>/`, `https://<KIXI_DOMINIO_BANCO>/`,
   `https://<KIXI_DOMINIO_BACKOFFICE>/` (200, HTML) e `https://<KIXI_DOMINIO_API>/health`
   (200), com aviso de certificado a 14 dias. É esta sonda que mede a meta de 99,5% mensal;
   o blackbox da VPS não vê as quedas da própria VPS.
3. **Destino a confirmar** (onde corre o monitor externo e quem recebe os avisos). Os dados
   enviados são só o JSON do Watchdog (etiquetas `alertname`, `severidade`, `sistema`,
   `ambiente`); nenhum dado de utilizadores.

Validado localmente a 03/12/2026 (Docker Desktop, perfil `observabilidade` + `postgres` e
`backup`): todos os alvos novos `up` (node, loki, alloy, grafana, e os anteriores
prometheus, alertmanager, postgres, blackbox-exporter); métricas `kixi_backup_*` no Prometheus
(cenário sem S3: `BackupCompletoEmFalta`, `BackupFalhou` e `VerificacaoArquivoWalFalhou` a
disparar) e, contra um repositório pgBackRest real (MinIO do ensaio de restauro), o
`ultimo_completo` igual ao fim do backup; Loki com os logs de 10 serviços (ainda com o
json-file); Grafana com as 2 fontes e os 5 dashboards (59 consultas aceites pelo Prometheus e pelo
Loki), 401 sem login; Watchdog recebido por um recetor de teste na `saida_alertas` de minuto
a minuto. **Recolha por journald** validada num contentor Debian trixie com systemd e Docker
26.1 (o Docker Desktop não tem journald): `loki`, `alloy` e `blackbox` do compose com o driver
journald; `docker logs` a funcionar; campos `COM_DOCKER_COMPOSE_*` e `PRIORITY` no journal;
Alloy como 473 com o grupo `systemd-journal`; no Loki só os serviços do projeto, com as
etiquetas `servico`, `fluxo`, `nivel`, `sistema` e `ambiente` (o `id_correlacao` no corpo; um
nível inventado não vira etiqueta); uma linha `sshd` com IP e um contentor fora do projeto
**não** chegaram ao Loki; sem duplicados depois de reiniciar o Alloy. Não validado
localmente: `worker` e `caddy` (precisam da pilha da app), o disco, a memória e o journald
reais da VPS (gid, `SystemMaxUse`, limite de ritmo), o monitor externo.

Depois da revisão de segurança (03/12/2026), de novo no Docker Desktop com as duas redes:
todos os alvos `up` (o `caddy` com a imagem oficial 2.11.9 e o Caddyfile do repositório, lido
pelo IP .10; o `worker` não foi subido), isolamento da `metricas_alvos` confirmado (acima),
`GET /config` do Loki com `deletion_mode: disabled` e os tetos novos, `log_error_verbosity`
= `terse` no Postgres; e no ensaio com journald: entrada forjada fora do `docker.service`
recusada, IPv4 mascarado no Loki, supressões contadas.

Por fazer: métricas da API (hoje só as do Caddy), o destino do monitor externo e o log de
acesso do Uvicorn (IP e query string; `back/Dockerfile`).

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
7. **Observabilidade**: perfil `observabilidade` completo (secção acima). Falta na VPS: os
   segredos `pg_senha_kixi_monitor{,_exporter}`, `pg_senha_kixi_selador`, `worker.env`,
   `alertmanager_webhook_url`, `alertmanager_heartbeat_url` e `grafana_admin_senha` (e tirar a
   chave do selo do `app.env`); o monitor externo (heartbeat + sondas HTTPS às 3 apps e à
   API) noutra máquina; o journald do host (persistente, `SystemMaxUse`, limite de ritmo) e
   `KIXI_GID_SYSTEMD_JOURNAL` no `.env` (secção "Logs"); e confirmar que o `/var/lib/docker`
   está no disco da raiz (senão, ver "Métricas do host").
8. **Registo de imagens**: a CI publica `kixi-app`, `kixi-gateway`, `kixi-postgres`,
   `kixi-caddy`, `kixi-redis` e `kixi-grafana` com digest; o `.env` aponta para os digests
   (RNF-19).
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
