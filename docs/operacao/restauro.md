# Backup contínuo e restauro da base de dados (RNF-05, TC-25)

Metas: **RPO ≤ 5 min**, **RTO ≤ 4 h**, restauro testado **todos os meses** (secção 14.1).

## 1. Como está montado

| Peça | Onde | O quê |
| --- | --- | --- |
| Imagem `kixi-postgres` | `infra/postgres/Dockerfile` | PostgreSQL 16.16 + pgBackRest 2.60.1, não-root |
| Arquivo contínuo de WAL | `archive_command = pgbackrest archive-push`, `archive_timeout = 60` | cada segmento vai para o repositório; com escrita, no máximo 60 s ficam por enviar |
| Backup completo diário | serviço `backup` (`kixi-backup.sh`), 02:30 de Luanda | 14 completos guardados (`repo1-retention-full`, a confirmar com o DPO) |
| Vigilância | `kixi-arquivo-wal.sh` a cada 60 s; `pgbackrest check` de hora a hora | alerta por webhook se o arquivo falhar ou atrasar > 5 segmentos; logs JSON |
| Repositório | S3 compatível, **fora da VPS**, com object lock e versões | cifra AES-256 do lado do cliente (`repo1-cipher-type`) |

**Destino do repositório — a confirmar com o jurista** (Lei 22/11, questão 12): não escolher um
fornecedor fora de Angola sem o parecer. Opções: (a) MinIO noutra VPS/fornecedor em Angola, com
object lock; (b) S3 de um fornecedor com região aceite pelo parecer. Em qualquer caso: bucket com
**object lock** em modo GOVERNANCE (ou COMPLIANCE, se o parecer o pedir) e versões; uma regra de
ciclo de vida apaga as versões não correntes depois da retenção (ex.: 21 dias). O `expire` do
pgBackRest só põe marcadores de remoção; um atacante com as credenciais não apaga as versões
retidas.

Credenciais do repositório (Vault → ficheiros em `/run/kixi/segredos`, lidos pelo
`kixi-entrypoint.sh`): `pgbackrest_repo1_s3_{endpoint,bucket,region,key,key_secret}` e
`pgbackrest_repo1_cipher_pass`. **A senha de cifra tem de existir também fora da VPS** (cofre
da equipa): sem ela, os backups não servem para nada.

## 2. Ensaio mensal (TC-25)

1. Em qualquer máquina com Docker (portátil, CI ou staging):

   ```bash
   infra/backup/ensaio-restauro.sh                  # ~6 min, base de 56 MB
   ENSAIO_LINHAS=5000000 infra/backup/ensaio-restauro.sh   # base de ~600 MB
   ```

   O script monta um S3 com TLS e object lock, faz o backup completo, escreve um movimento a cada
   100 ms, provoca o desastre (`SIGKILL` e volume perdido) e restaura duas vezes: até ao fim do
   arquivo (RTO e perda) e para um instante T (PITR exato). Sai com erro se alguma meta falhar.
2. Uma vez por mês, **em staging**, restaurar também o repositório real de staging (passos da
   secção 3 com `--repo1-...` só de leitura e `archive_mode=off`).
3. Registar na tabela abaixo (o JSON fica em `infra/backup/resultados/`).

| Data | Onde | Base | Backup | RTO (fim do arquivo) | Perda medida | PITR | Quem |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 02/12/2026 | portátil (Docker Desktop) | 56 MB | 7,7 s | 9,3 s | 47 s (448 de 1598 movimentos) | exato (875/875, 0 depois de T) | devops-infra |
| 02/12/2026 | portátil (Docker Desktop) | 490 MB | 9,8 s | 15,7 s | 47,7 s (456 de 1591 movimentos) | exato (864/864, 0 depois de T; 11,1 s) | devops-infra |
| 02/12/2026 | portátil, segredos em ficheiro e pg_hba restrito (revisão S6) | 56 MB | 5,1 s | 7,2 s | 47,3 s (454 de 1597 movimentos) | exato (867/867, 0 depois de T; 7,1 s) | devops-infra |

A perda medida é o que ficou no segmento de WAL ainda não fechado no instante do desastre
(≤ `archive_timeout`). Com o volume da VPS intacto (o caso mais comum: falha do contentor ou do
SO), a perda é zero, porque o PostgreSQL recupera do próprio `pg_wal`.

## 3. Restauro em produção (desastre)

Antes de começar: abrir um incidente, avisar a equipa e o banco piloto; se estiver entre D−5 e D0,
o Financeiro decide se os lotes do dia esperam (nenhum lote sai durante o restauro).

1. **Parar a escrita**: `docker compose stop api worker scheduler bank-gateway`.
2. **Escolher o alvo**:
   - desastre (VPS ou volume perdidos): até ao fim do arquivo (por omissão);
   - erro lógico (ex.: dados apagados às 14:03): PITR para um instante anterior,
     `--type=time --target="2026-12-02 14:02:00+01" --target-action=promote`.
3. **Ver o que há**: `docker compose --profile restauro run --rm restauro` (`pgbackrest info`).
4. **Restaurar para o volume novo `pgdata_restauro`** (nunca por cima do `pgdata`, que fica
   como prova):

   ```bash
   docker compose --profile restauro run --rm restauro      pgbackrest --stanza=kixi restore [--type=time --target="..." --target-action=promote]
   ```
5. **Arrancar o Postgres no volume restaurado**:
   `docker compose stop postgres backup && KIXI_VOLUME_PGDATA=pgdata_restauro docker compose up -d postgres backup`
   (fixar `KIXI_VOLUME_PGDATA=pgdata_restauro` no `.env`); esperar por
   `SELECT pg_is_in_recovery()` = `f`.
6. **Verificar antes de abrir**:
   - `SELECT max(criado_em) FROM auditoria;` (último evento recuperado);
   - balancete: o FLG e o razão a zero (job de verificação do razão, ecrã O08);
   - lotes `aprovado`/`envio_incerto`: confirmar com o banco o que foi realmente enviado
     (o gateway recusa reenviar; o Financeiro decide no O07).
7. Novo backup completo **imediatamente** (`pgbackrest --type=full backup`): começa uma nova
   timeline.
8. `docker compose up -d`; registar RTO e perda no relatório do incidente.

RTO esperado: minutos para a base do piloto (< 1 GB; ensaio: 9 s para 56 MB). O tempo dominante
num desastre real é provisionar a VPS nova e descarregar o repositório; a meta de 4 h deixa
folga para isso.

## 4. Alertas

| Evento | Origem | Ação |
| --- | --- | --- |
| `arquivo_wal_falhou`, `arquivo_wal_atrasado`, `arquivo_wal_check_falhou` | serviço `backup` (webhook + log) | ver `docker compose logs backup postgres`; credenciais, rede para o S3, espaço; o WAL acumula-se em `pg_wal` sem se perder, mas o disco enche |
| `backup_falhou` | serviço `backup` | repetir à mão; se falhar 2 dias seguidos, incidente |
| `ArquivoWalFalhou`, `ArquivoWalAtrasado` | Prometheus (`pg_stat_archiver`, postgres_exporter) | como acima |
| `BackupCompletoEmFalta` (> 26 h), `BackupFalhou`, `VerificacaoArquivoWalFalhou`, `ServicoBackupParado` | Prometheus, métricas `kixi_backup_*` que o serviço `backup` escreve para o textfile do node_exporter (`docs/operacao/vps.md`) | ver os logs do `backup`; forçar a escrita das métricas a partir do repositório: `docker compose exec backup kixi-backup.sh --metricas` |
| `DiscoQuaseCheio`, `DiscoVaiEncherEm24h` | Prometheus (node_exporter) | com o arquivo a falhar, o WAL acumula-se em `pg_wal`: resolver o arquivo antes de o disco encher |
