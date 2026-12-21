# Migrações

| Revisão | Sprint | Conteúdo |
| --- | --- | --- |
| `0001_esquema_inicial` | S0 | `banco`, `utilizador`, `conta_bancaria`, `operador`, `parametro`, `auditoria`, `conta_razao`, `transacao_razao`, `lancamento`; triggers; contas fixas |
| `0002_auditoria_transversal` | S0 | trigger de auditoria em todas as tabelas (RF-BKO-06, RNF-12, RNF-13) |
| `0003_autenticacao` | S0 | campos de verificação, consentimentos e bloqueio; tabela `sessao` (RNF-08) |
| `0004_validacao_bancaria` | S1 | `validacao_bancaria`: uma pendente por participante, CHECKs de aprovação/rejeição, decisão imutável (RF-ONB) |
| `0005_mercado_e_candidaturas` | S2 | `kixikila` (sequência das referências, quatro olhos), `participacao` (uma viva por pessoa e kixikila), `reserva_capacidade` (FK composta para o dono) |
| `0006_ordem_de_recebimento` | S3 | `ciclo` (calendário); compromisso e segredo cifrado do sorteio, ordem, prazo dos mandatos e ativação na `kixikila`; decisão e mandato (versão e SHA-256 do texto) na `participacao`; CHECKs por estado; triggers `kixikila_sorteio_imutavel` (compromisso, semente, calendário e estado sem recuo), `participacao_ordem_imutavel` (dono, preferências, posição, mandato) e `ciclo_imutavel` (datas e beneficiário; não se apaga) |
| `0007_liquidacao` | S4 | `kixikila.dia_liquidacao` → `dia_salario` (cópia do D-salário do banco criador, regra 6.2); conta fixa `iva_a_pagar`; UNIQUE `participacao (id, banco_id)`; `contribuicao`, `lote`, `instrucao`, `ficheiro_bancario`, `excecao`, `excecao_evento` com CHECKs por estado e os triggers abaixo |
| `0008_revisao_seguranca_clkc` | S4 | revisão de segurança: lote `envio_incerto` e `recusa_chave`; exceções novas (`envio_incerto`, `envio_inesperado`, `mensagem_recusada`, `cobranca_fora_do_padrao`, `conta_destino_em_falta`, `retorno_divergente`), `aberta_por` e chaves de idempotência; `ck_excecao_quatro_olhos`; `participacao.conta_bancaria_id` (conta do mandato, imutável); `extrato_flg` e `verificacao_razao` (só de acrescento) |
| `0009_taxa_anual` | S5 | `taxa_anual` (uma por utilizador e ano, CHECKs por estado), trigger `taxa_anual_proteger`, auditoria (RF-FAT-01, RF-FAT-02, regra 6.6) |
| `0010_notificacoes` | S5 | `notificacao` (outbox transacional e caixa da app, chave única por evento, referência, destinatário e canal), `preferencias_notificacao` (ecrã 16), `dispositivo` (token de push cifrado); auditoria nas três (RF-NOT-01 a 03, Lei 22/11) |
| `0011_revisao_notificacoes` | S5 | revisão de segurança: a auditoria da `notificacao` omite os `parametros` (M1: a retenção apaga de facto); `dispositivo.sessao_familia_id` (B1: o logout apaga o telemóvel) |
| `0012_auditoria_particionada_e_selada` | pós-S6 | `auditoria` particionada por mês (RANGE de `em`, UTC) com DEFAULT de segurança; `kixi_auditoria_garantir_particoes`; `auditoria_selo` (cadeia de selos HMAC, só de acrescento) (RNF-12; revisão de segurança S0) |
| `0014_selo_auditoria_endurecido` | pós-S6 | revisão de segurança da selagem: o trigger dos selos valida contra os dados reais (M2); `kixi_auditoria_transacoes_abertas()` para o papel `kixi_selador` (I1) |
| `0015_dono_imutavel` | pós-S6 | revisão de segurança (B9): `conta_bancaria` (`id`, `utilizador_id`, `banco_id`, `numero_hash`) e `dispositivo` (`id`, `utilizador_id`, `token_hash`) imutáveis por trigger (ENABLE ALWAYS): o cifrado, preso à linha pelo AAD, fica também preso ao dono |
| `0016_gestao_backoffice` | backoffice | RF-BKO-07 e RF-BKO-03: `operador.ativado_em` (sem ele não entra); `proposta_admin` (quatro olhos por CHECK, o alvo não decide, o trigger exige o Compliance para aprovar contas Kixi e um Operador Kixi para o resto, nasce pendente, imutável depois de decidida, não se apaga; uma pendente por alvo, por e-mail e por código de banco); `convite_operador` (só o hash do token, um aberto por operador); `parametro.justificacao`; `ux_banco_custodia_flg` (uma só custódia do FLG). Tabelas novas auditadas (o nome e o e-mail do operador proposto omitidos) |

## Auditoria particionada e selada (0012)

1. **Partição mensal** (`auditoria_pAAAA_MM`, meses em UTC; `auditoria_padrao` = DEFAULT). A
   chave primária é `(id, em)`. Os triggers de linha do pai (`trg_auditoria_so_acrescento`)
   clonam-se para cada partição, incluindo as futuras, com `ENABLE ALWAYS`; o de TRUNCATE é
   por instrução e é criado em cada partição por `kixi_auditoria_particao`.
2. **Partições à frente**: o job `kixi.auditoria.manter` (a cada 5 min) chama
   `kixi_auditoria_garantir_particoes(meses)` (SECURITY DEFINER do dono; o `kixi_app` só tem
   EXECUTE) com `ParametrosAuditoria.meses_particoes_futuras` (3). As partições novas pertencem
   ao dono e não dão acesso a ninguém: a app lê pela `auditoria` (o PostgreSQL só verifica os
   privilégios no pai).
3. **DEFAULT de segurança**: só recebe linhas se faltar a partição do mês (ex.: `em` no
   futuro distante, ou o job parado meses). O job conta-as (`kixi_auditoria_linhas_na_padrao`)
   e regista um log CRITICAL. Correção (como dono): `DETACH` da DEFAULT, criar a partição do
   mês, copiar as linhas, voltar a ligar a DEFAULT vazia.
4. **Retenção de 10 anos** (RNF-12): nada se apaga. O job lista (log WARNING) as partições
   cujo mês acabou há mais de 10 anos; desanexá-las (`ALTER TABLE auditoria DETACH PARTITION
   …`, só o dono), arquivá-las (pg_dump, com os selos) e decidir o DROP é operação com quatro
   olhos. Depois, `verificar-auditoria --desde N` começa no primeiro selo ainda presente.
5. **Selagem** (`auditoria_selo`): blocos de até 10.000 linhas, por ordem de id (UUIDv7):
   intervalo de ids, n.º de linhas, SHA-256 do bloco (serialização canónica em
   `auditoria/domain.py`) e HMAC-SHA256 encadeado com o selo anterior, com a chave
   `KIXI_CHAVE_SELO_AUDITORIA` (só no worker e na CLI). Só se selam linhas mais velhas que a
   margem (120 s) e anteriores ao início da transação aberta mais antiga que já escreveu
   (`pg_stat_activity`): uma transação em curso pode ainda fazer COMMIT de ids mais baixos.
   Duas selagens em paralelo: advisory lock, a segunda desiste. O trigger
   `kixi_auditoria_selo_encadear` só aceita o selo seguinte (número + 1, `hash_anterior` certo,
   ids depois do último); UPDATE, DELETE e TRUNCATE são recusados.
6. **Verificação**: `python -m kixi.cli verificar-auditoria` recalcula a cadeia e mostra o
   primeiro bloco adulterado (saída 1). O hash do último selo vai para os logs da selagem
   (âncora fora da BD): apagar os últimos selos só se deteta comparando com ela.
7. `auditoria_selo` e as partições não têm trigger de auditoria (são a própria auditoria);
   `test_todas_as_tabelas_tem_trigger_de_auditoria_ativo` exclui-as.

### Revisão de segurança da selagem (0014)

8. **Selos validados contra os dados** (M2 a): `kixi_auditoria_selo_encadear` (SECURITY
   DEFINER) só aceita um selo cujo `id_inicio` é a primeira linha por selar, cujo `id_fim`
   existe na `auditoria` e cujo `n_linhas` é a contagem real do intervalo. Um selo forjado a
   acabar no fim do espaço dos UUID (que parava a selagem) é recusado.
9. **Papel `kixi_selador`** (M2 b): só ele insere em `auditoria_selo` (o kixi_app só lê).
   Tem SELECT na `auditoria` e nos selos, INSERT nos selos e EXECUTE em
   `kixi_auditoria_transacoes_abertas()`; mais nada (`infra/postgres/permissoes.sql`,
   `verificar-selador.sql`). O worker liga-se com `KIXI_DATABASE_URL_SELO`. **Tarefa de
   devops** (superutilizador; no `10-papeis.sh` e, numa base existente, à mão):

   ```sql
   CREATE ROLE kixi_selador LOGIN PASSWORD :'senha_selador' CONNECTION LIMIT 3;
   ALTER ROLE kixi_selador SET idle_in_transaction_session_timeout = '5min';
   ALTER ROLE kixi_selador SET statement_timeout = '5min';
   GRANT pg_read_all_stats TO kixi_owner;   -- I1: ver as transações de todos os papéis
   ```

   e acrescentar `kixi_selador` à linha TCP do `pg_hba` em `kixi-entrypoint.sh`. O
   `permissoes.sql` dá-lhe CONNECT, USAGE e as permissões acima (e avisa se o papel faltar).
10. **Chave e ligação só no worker** (M2 c): `KIXI_CHAVE_SELO_AUDITORIA`,
    `KIXI_DATABASE_URL_SELO`, `KIXI_ANCORA_AUDITORIA_URL` e `KIXI_ANCORA_AUDITORIA_TOKEN` vão
    num env_file só do worker/beat; a API arranca sem elas e não as usa.
11. **Métricas** (M2 d, `kixi.workers.auditoria`): `kixi_auditoria_linhas_por_selar`,
    `kixi_auditoria_ultimo_selo_timestamp_segundos`, `kixi_auditoria_linhas_na_padrao`,
    `kixi_auditoria_ancora_falhas_total`. Alerta proposto: `kixi_auditoria_linhas_por_selar >
    0 and time() - kixi_auditoria_ultimo_selo_timestamp_segundos > 900` durante 10 min;
    `kixi_auditoria_linhas_na_padrao > 0`; `increase(kixi_auditoria_ancora_falhas_total[2h]) >
    0`.
12. **Âncora externa** (M3): no fim de cada selagem com selos novos, e uma vez por hora, o
    worker faz POST JSON `{origem, versao_formato, numero, hash, selado_em, chave_id,
    publicado_em}` para `KIXI_ANCORA_AUDITORIA_URL` (HTTPS; fora da VPS; nenhum dado da
    auditoria). `verificar-auditoria --ancora NUMERO:HASH` falha se a cadeia não tiver esse
    selo com esse hash (selos apagados ou cadeia refeita). Quem recebe a âncora tem de a
    guardar fora do alcance de quem administra a VPS (ex.: bucket com object lock noutra conta).
13. **Migrações e selagem** (I1): a selagem só sela linhas anteriores à transação aberta mais
    antiga (pelo `pg_stat_activity`, visto pelo dono com `pg_read_all_stats`) e com mais de
    120 s. Sem `pg_read_all_stats`, uma migração longa (ou um psql aberto) não é vista e uma
    linha dela pode cair num intervalo já selado: falso alarme na verificação. **Parar o
    beat (`kixi-scheduler`) durante as migrações** e voltar a ligá-lo no fim; o job regista um
    aviso se o dono não vir todas as sessões.

## Regras que a BD garante (0009, taxa anual)

1. **Uma por utilizador e ano** (`uq_taxa_anual_utilizador_id_ano`): o job das 05:30 insere com
   `ON CONFLICT DO NOTHING`, por isso reexecutá-lo não cria outra (TC-15).
2. **Dados de origem imutáveis** (`taxa_anual_proteger`): utilizador, ano, valor, IVA, vencimento e
   versão dos parâmetros nunca mudam; não se apaga nem se trunca.
3. **Estado sem recuo**: `pendente → paga | falhou`, `falhou → paga | em_atraso`, `em_atraso → paga`
   (cobrança manual, por fazer). Uma taxa paga não muda. `tentativas` e `falhas` nunca descem.
4. **CHECKs**: `0 ≤ iva < valor`; `falhas ≤ tentativas`; `pendente` ⇔ sem falhas e sem `paga_em`;
   `paga` ⇔ `paga_em`; a instrução, a referência e a conta existem juntas e só com uma tentativa.
5. O débito usa a finalidade `taxa_anual` da `instrucao` (já prevista na 0007) dentro do lote de
   `contribuicoes` do banco do participante: o tipo de lote `taxas` fica por usar e o contrato da
   fila não muda. A chave semântica é `taxa:<utilizador>:<ano>:<tentativa>` (`ux_instrucao_chave_ativa`).

## Regras que a BD garante (0010, notificações)

1. **Idempotência** (`uq_notificacao_evento_referencia_destinatario_canal`): o serviço insere com
   `ON CONFLICT DO NOTHING`; repetir o evento ou o job (ex.: o aviso de débito) não duplica.
2. **Um destinatário** (`ck_notificacao_um_destinatario`, `ck_notificacao_destinatario_coerente`):
   participante **ou** operador; `destinatario` é `u:<id>` ou `o:<id>` e entra na chave única.
3. **Caixa** (`ck_notificacao_caixa_do_participante`, `ck_notificacao_lida_so_na_caixa`): só o
   canal `inapp` tem `lida_em`, e só para participantes. Nasce `enviada`.
4. **Estados** `pendente → enviada | falhou`; `enviada` com `enviada_em`; `tentativas` de 0 a 20
   (o worker para nas 5, por parâmetro).
5. **Minimização**: `parametros` só com ids e valores não pessoais (validado no domínio, antes
   do INSERT); o texto compõe-se no envio. `dispositivo.token_cifrado` (AES-256-GCM) e
   `token_hash` (HMAC, único) ficam omitidos na auditoria pelo filtro de dados pessoais.
6. **Retenção**: o job `kixi.notificacoes.retencao` apaga as notificações com mais de 12 meses
   (a confirmar com o DPO). Desde a 0011 (M1), o trigger `trg_notificacao_auditoria` recebe
   `'parametros'` como campo a omitir: a auditoria guarda só ids, evento, canal e estado, por
   isso apagar a notificação apaga de facto os valores. As linhas de auditoria anteriores à
   0011 (só de dev) ficam, porque a `auditoria` é só de acrescento.
7. `preferencias_notificacao` tem `id` próprio (o trigger de auditoria precisa dele) e
   `utilizador_id` único.
8. **Dispositivos** (0011, B1): `sessao_familia_id` liga o token à sessão em que foi
   registado; revogar a família (logout, reutilização do refresh, recuperação da
   palavra-passe) apaga-o. Um token de outra conta é recusado com 409.

## Regras que a BD garante (0007, CLKC)

1. **Instruções** (`instrucao_proteger`): valor, conta, destino, referência, chave, lote e
   finalidade nunca mudam; o estado só avança (`pendente → enviada → executada | recusada`,
   `pendente | recusada → revogada`; numa contribuição, `recusada → executada`, o banco cobre
   até D0); não se apagam. `referencia` `[A-Z0-9]{1,35}` única para sempre; `chave` semântica
   única entre as não revogadas (`ux_instrucao_chave_ativa`).
2. **Lotes** (`lote_proteger`): banco, tipo, data, total, registos e autor nunca mudam; a
   aprovação, depois de dada, também não; o estado só avança (`gerado → aprovado | recusado`,
   `aprovado → enviado | rejeitado`, `enviado → concluido`). Quatro olhos por CHECK
   (`ck_lote_quatro_olhos`: `aprovado_por <> gerado_por_operador_id`).
3. **Total do lote** (`lote_total_confere`, constraint trigger diferido em `lote` e
   `instrucao`): no COMMIT, as instruções de cada lote somam o total e são tantas como os
   registos. Acrescentar uma instrução a um lote fechado faz falhar o COMMIT.
4. **Estados sem recuo**: `ciclo` (`agendado → em_cobranca → reconciliado → pago → fechado`;
   `em_cobranca → suspenso → reconciliado`; `agendado → cancelado`), `contribuicao`
   (`pendente → creditada | falha`, `falha → creditada`) e `excecao`
   (`aberta → escalada → resolvida`); na `kixikila`, `concluida` é final.
5. **Só de acrescento**: `ficheiro_bancario` (SHA-256 único: reimportar é um no-op, TC-09) e
   `excecao_evento` (a cronologia do O07).
6. **Exceções**: `chave` semântica única entre as não resolvidas (`ux_excecao_chave_aberta`):
   um job reexecutado não abre a mesma exceção duas vezes.
7. Todos os triggers `trg_*` são ENABLE ALWAYS; a auditoria omite as notas (`nota`,
   `nota_resolucao`), que são texto livre dos operadores.
8. O `downgrade` da 0007 só apaga a conta `iva_a_pagar` se não tiver lançamentos.

## Regras que a BD garante (0008, revisão de segurança do S4)

1. **Envio incerto** (A1): `aprovado → envio_incerto → enviado | rejeitado`, sem outras saídas.
   Enquanto o lote está incerto, as instruções continuam ativas e a chave semântica não se
   liberta: nenhum job gera outro lote até um Financeiro decidir.
2. **Quatro olhos no desbloqueio** (`ck_excecao_quatro_olhos`, L3): um
   `incumprimento_reportado` não é resolvido por quem o abriu nem por quem o escalou.
3. **Conta do mandato** (M2): com o mandato aceite, `participacao.conta_bancaria_id` é
   obrigatória (`ck_participacao_mandato_completo`) e imutável (`participacao_ordem_imutavel`).
   Os mandatos já aceites recebem a conta principal na migração.
4. **Só de acrescento**: `extrato_flg` (SHA-256 único: reimportar é um no-op; A2) e
   `verificacao_razao` (resultado de cada execução do job, que o painel O01 lê; L6).
5. O `downgrade` recria os CHECKs antigos `NOT VALID`: as linhas de dev com os valores novos
   ficam, mas não entram outras.

## Regras que a BD garante (0001)

1. **Só de acrescento** (RF-RAZ-02, TC-13, RNF-12): `conta_razao`, `transacao_razao`, `lancamento` e
   `auditoria` recusam `UPDATE`, `DELETE` e `TRUNCATE` (`kixi_recusar_alteracao`).
2. **Razão equilibrado** (RF-RAZ-01): constraint trigger `DEFERRABLE INITIALLY DEFERRED` em
   `transacao_razao` e `lancamento`; no `COMMIT`, cada transação tem 2 ou mais lançamentos e soma zero.
3. **Transação fechada**: `transacao_razao.criada_xid` guarda o id da transação de BD de topo
   (`pg_current_xact_id()`, 64 bits, igual dentro de savepoints). Um lançamento só entra se
   `criada_xid` for o da transação de BD atual. Impede acrescentar um par equilibrado a uma transação
   antiga. `criada_em` é sempre `now()`.
4. **Parâmetros** (RF-BKO-03, regras 6 e 8): uma versão nasce por aprovar; a única alteração possível é a
   aprovação (só muda `aprovado_por`); depois é imutável. Uma proposta pendente pode ser retirada
   (`DELETE`). `ck_parametro_quatro_olhos` impede que quem propõe aprove.
5. **Contas fixas** do razão (secção 10.2), com ids fixos: `flg_custodia`, `receita_comissoes`,
   `receita_taxa_anual`, `operacional_kixi`.
6. Todas as funções têm `SET search_path = pg_catalog, public, pg_temp`: uma tabela temporária com o
   mesmo nome não as engana (testado em `test_razao_bd.py`).
7. O `downgrade` só corre com `KIXI_AMBIENTE=dev`, porque apaga o razão e a auditoria.

## Operação (VPS): estas regras só valem se a app não for dona da BD

O dono das tabelas ou um superutilizador anula tudo isto (`ALTER TABLE ... DISABLE TRIGGER`,
`SET session_replication_role = replica`, `DROP`). Antes de produção (tarefa do `devops-infra`):

- `kixi_owner` (NOLOGIN): dono do esquema, usado só pelo job de migração;
- `kixi_app`: sem `CREATE` no esquema e sem `TEMP`; `SELECT`/`INSERT` nas tabelas de acrescento,
  `UPDATE`/`DELETE` só onde o domínio precisa (ex.: `parametro`);
- `kixi_leitura`: relatórios;
- `REVOKE TEMP ON DATABASE kixi FROM PUBLIC`;
- não publicar as portas do Postgres, Redis e MinIO na VPS (o Docker contorna o UFW): sem `ports:`
  ou só `127.0.0.1:`. O `docker-compose.yml` atual é só para desenvolvimento.

### Recifragem das colunas cifradas (RNF-07, pendente de segurança pós-S6)

Desde o pendente "AES-GCM com o id da linha", o dado associado da cifra por campo leva o id da
linha (`core/cifra.py`, formato 2). **O formato 1 (AAD só com o campo) só existe em bases de
dev**: não houve staging nem produção antes desta mudança. Só se lê com `KIXI_AMBIENTE=dev`;
fora de dev é recusado (`ChaveInvalida`) e, por desenho, o `recifrar-campos` também não o
converte (conta essas linhas como falhadas e sai com 1). `KIXI_AMBIENTE=dev` é **proibido em
staging e produção** (além disto, desliga as verificações de segredos do `config.py`). A
leitura do formato 1 (`_decifrar_legado`) é para remover antes de produção.

Para passar os cifrados ao formato atual (e, numa rotação, à versão de chave atual), sem
migração de esquema, com o serviço `migracao` do `infra/docker-compose.yml` (recebe a
`KIXI_DATABASE_URL` do `kixi_migracao` por `migracao.env`; nada de palavras-passe na linha de
comando nem no histórico da shell):

```bash
docker compose run --rm migracao python -m kixi.cli recifrar-campos [--lote 500]
```

Em dev, com o `docker-compose.yml` da raiz, basta `python -m kixi.cli recifrar-campos` (o
utilizador `kixi` de dev é o dono).

- **Papel: `kixi_migracao`** (entra como `kixi_owner`, o dono), como as migrações. O
  `kixi_app` tem `UPDATE` em `utilizador`, `conta_bancaria`, `operador` e `dispositivo`
  (`infra/postgres/permissoes.sql`) e recifra essas colunas, mas o segredo do sorteio está
  protegido pelo trigger `trg_kixikila_sorteio` (0006/0007, ENABLE ALWAYS). O comando
  desliga-o com `ALTER TABLE kixikila DISABLE TRIGGER` dentro da transação de cada lote e
  repõe o estado lido de `pg_trigger` antes do COMMIT (DDL transacional: nenhuma outra sessão
  o vê desligado); só o dono o pode fazer. O compromisso (SHA-256 do segredo) não muda e
  continua a ser verificado no sorteio.
- Se o trigger já estiver desligado (ou não existir) antes de começar, o comando recusa e
  regista um aviso: alguém o desligou fora daqui, e isso investiga-se. O `ALTER TABLE` espera
  no máximo 5 s pelo trinco da tabela (`lock_timeout`), em 3 tentativas; depois desiste com
  uma mensagem sem SQL. Correr fora das horas dos jobs da CLKC.
- Auditado: cada UPDATE (ator `cli:recifrar-campos`, ação `recifrar_campos`; a coluna bytea
  sai `[omitido]`) e cada lote com o trigger suspenso (evento
  `recifrar_campos_trigger_suspenso`). Os triggers de auditoria não são tocados.
- Idempotente e reexecutável: só toca nas linhas cujo cabeçalho não é o atual. Sai com 1 se
  alguma linha não se decifrar (fica como está) ou se uma tabela for recusada. Os logs e a
  saída só têm contagens por tabela.

## Auditoria (0002)

Cada tabela de negócio tem dois triggers que escrevem em `auditoria` na mesma transação. Numa
tabela nova, a migração tem de os criar (o teste `test_todas_as_tabelas_tem_trigger_de_auditoria`
falha se faltarem):

```python
op.execute(
    "CREATE TRIGGER trg_<t>_auditoria AFTER INSERT OR UPDATE OR DELETE ON <t> "
    "FOR EACH ROW EXECUTE FUNCTION kixi_auditar('<campo pessoal extra>', ...)"
)
op.execute(
    "CREATE TRIGGER trg_<t>_auditoria_truncate AFTER TRUNCATE ON <t> "
    "FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()"
)
```

Depois de os criar: `ALTER TABLE <t> ENABLE ALWAYS TRIGGER trg_<t>_auditoria` (e o `_truncate`),
para dispararem mesmo com `session_replication_role = replica`; o teste também o verifica.

O filtro de dados pessoais (`kixi_campo_pessoal`) não distingue maiúsculas, desce a qualquer
profundidade do JSON e apanha os tokens `bi`, `nif`, `iban`, `email`, `telefone`, `telemovel`,
`morada`, `nascimento`, `nome_completo` (ex.: `nif_cliente`) e os padrões `*_cifrado`, `*_hash`,
`hash_*`, `*segredo*`, `*palavra_passe*`, `*password*`, `*numero_conta*`, `*token*`. As colunas
`bytea` omitem-se sempre. Outros campos pessoais (ex.: `nome` em `operador`) vão como argumentos
do trigger. Uma coluna nova em `utilizador`, `conta_bancaria` ou `operador` faz falhar
`test_colunas_pessoais_classificadas_e_omitidas` até ser classificada.

Operação (VPS): `EXECUTE` das funções foi retirado a `PUBLIC`; dar `EXECUTE` em
`kixi_registar_evento` só a `kixi_app`, e tirar-lhe `INSERT` em `auditoria` e `TRUNCATE` nas
tabelas com dados pessoais. As funções devem pertencer a `kixi_owner`, não a um superutilizador.

## Como criar a próxima migração

1. Acrescentar as tabelas novas a `TABELAS_MIGRADAS` em `migrations/env.py` (os modelos de todos os
   módulos já existem, mas só entram no esquema no sprint que os implementa).
2. Com o Postgres do `docker compose` a correr: `alembic revision --autogenerate --rev-id 0002 -m "..."`.
3. Rever à mão. Triggers e dados vão com `op.execute`/`op.bulk_insert`; o autogenerate não os vê.
4. `pytest -q -m integration`: `test_migracoes.py` falha se modelos e migrações divergirem.

As constraints seguem a convenção de nomes de `core/db.py` (`ck_<tabela>_<nome>`, `uq_…`, `fk_…`):
numa `CheckConstraint`, dar só o sufixo (`name="nao_zero"`).

## Autenticação (0003)

`sessao` guarda só o SHA-256 do refresh token. O prazo (`expira_em`) conta desde o login e
mantém-se nas rotações. Ao revogar uma família, a app marca `sessao_revogada:<familia>` no
Redis, para os tokens de acesso dessa sessão deixarem de valer logo.
