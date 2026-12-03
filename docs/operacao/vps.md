# VPS (staging e produção): instalação e pendentes

Alojamento: VPS Hostinger com Docker, sem serviços geridos. **Localização dos dados a confirmar
com o jurista** (Lei 22/11, questão 12): não pôr dados nem backups fora de Angola sem o parecer.

## Ficheiros

| Ficheiro | O quê |
| --- | --- |
| `infra/docker-compose.yml` | staging/produção: caddy, api, worker, scheduler, migracao, permissoes, postgres, backup, restauro (perfil), redis, minio, bank-gateway (perfil) |
| `infra/.env.exemplo` | variáveis não secretas (copiar para `infra/.env`) |
| `infra/caddy/` | proxy (ADR 0003) |
| `infra/postgres/` | imagem com pgBackRest, papéis, permissões, scripts de backup |
| `infra/backup/ensaio-restauro.sh` | TC-25 (ver `docs/operacao/restauro.md`) |
| `infra/observabilidade/alertas.yml` | regras do Prometheus, para quando houver observabilidade |

## Papéis da BD

| Papel | Login | Para quê |
| --- | --- | --- |
| `kixi_owner` | não | dono da base, do esquema, das tabelas e das funções `SECURITY DEFINER` |
| `kixi_migracao` | sim | job `migracao` (`alembic upgrade head`); entra já como `kixi_owner` (`ALTER ROLE ... SET role`) |
| `kixi_app` | sim | api, worker, scheduler. Sem TEMP, sem CREATE, não é dono de nada; UPDATE/DELETE só onde o código precisa; `auditoria` só SELECT |
| `kixi_leitura` | sim | relatórios/BI; só leitura e **só por coluna**: nada de `auditoria`, `sessao`, `dispositivo`; em `utilizador`, `operador`, `conta_bancaria`, `validacao_bancaria` e `notificacao` só ids, estados e datas (sem hashes, segredos, nomes, contactos, BI/NIF, n.º de conta, salário, texto livre); nas outras tabelas, tudo menos as colunas que batem no padrão sensível |

- Criados por `infra/postgres/initdb/10-papeis.sh` na primeira inicialização.
- `pg_hba.conf` gerado pelo `kixi-entrypoint.sh`: o superutilizador `postgres` só por socket
  (peer: serviço `backup`, `docker exec`); por TCP só `kixi_migracao`, `kixi_app` e
  `kixi_leitura`, à base `kixi`, a partir da rede `interna` (172.30.20.0/24, `KIXI_PG_REDE_APP`),
  com scram-sha-256; tudo o resto recusado.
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
| `app.env`, `migracao.env` | Docker (env_file), app uid 10001 |
| `gateway.env` | Docker (env_file) |
| `pg_senha_postgres`, `pg_senha_kixi_{migracao,app,leitura}` | postgres 999 |
| `pgbackrest_repo1_{s3_endpoint,s3_bucket,s3_region,s3_key,s3_key_secret,cipher_pass}` | postgres 999 |
| `alerta_webhook_url` | postgres 999 |
| `redis_users.acl` (`user kixi on #<sha256> ~* &* +@all -@admin -@dangerous +info`, idem `gateway`, `user default off`) | redis 999 |
| `minio_root_user`, `minio_root_password` | minio 65532 |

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
7. **Observabilidade**: Prometheus + postgres_exporter + Grafana + Loki (os logs já são JSON) e
   as regras de `infra/observabilidade/alertas.yml`; métricas de negócio no backend (propostas).
8. **Registo de imagens**: a CI publica `kixi-app`, `kixi-gateway`, `kixi-postgres` e
   `kixi-caddy` com digest; o `.env` aponta para os digests (RNF-19).
9. **Builds web**: `flutter build web --release --no-web-resources-cdn` (obrigatório para a
   CSP) para `/opt/kixi/web/<app>`. Hoje a URL da API é compilada (`--dart-define=KIXI_API_URL`),
   por isso o build de staging difere do de produção — contra o RNF-19 (ver relatório do S6).
10. **Primeiro ensaio de restauro em staging** com o repositório real e registo em
    `docs/operacao/restauro.md`; depois, todos os meses.
11. **Kernel**: o compose usa o sysctl `net.ipv4.ip_unprivileged_port_start` por contentor (o
    Caddy corre sem root e sem capabilities); suportado em qualquer kernel recente.
12. **gpg**: não usar Ubuntu 26.04 no host do gateway (secção 6 do contexto).
