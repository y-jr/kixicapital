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

## Auditoria (0002)

Cada tabela de negócio tem dois triggers que escrevem em `auditoria` na mesma transação. Numa
tabela nova, a migração tem de os criar (o teste `test_todas_as_tabelas_tem_trigger_de_auditoria`
falha se faltarem):

```python
op.execute("CREATE TRIGGER trg_<t>_auditoria AFTER INSERT OR UPDATE OR DELETE ON <t> "
           "FOR EACH ROW EXECUTE FUNCTION kixi_auditar('<campo pessoal extra>', ...)")
op.execute("CREATE TRIGGER trg_<t>_auditoria_truncate AFTER TRUNCATE ON <t> "
           "FOR EACH STATEMENT EXECUTE FUNCTION kixi_auditar()")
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
