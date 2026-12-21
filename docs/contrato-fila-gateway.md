# Contrato da fila entre o backend (`kixi`) e o gateway bancário (`kixi_bank_gateway`)

O backend não fala com o banco (regra 5 do CLAUDE.md, RF-BAN-02). Os dois processos só partilham o
broker Redis do Celery e este contrato. Nenhum dos pacotes importa o outro (`lint-imports`).
A versão 1 foi fixada no S4, em 30/11/2026.

## Filas

| Fila | Quem consome | Tarefas |
| --- | --- | --- |
| `gateway` | `kixi_bank_gateway.worker` | `gateway.enviar_lote` |
| `kixi` | `kixi.workers.celery_app` | `kixi.liquidacao.registar_envio`, `kixi.liquidacao.importar_retorno` |

Quem envia faz `send_task(nome, args=[envelope], queue=fila)`, pelo nome e sem importar o código do
outro lado. O gateway corre também uma tarefa periódica sua, `gateway.recolher_retornos`, com
`(banco,)` como argumento. Essa tarefa não faz parte do contrato.

## Envelope (todas as mensagens)

Os lotes levam números de conta. Por isso, nada vai em claro no Redis (regra 7, RNF-07).

```json
{"v": 1, "id": "<id>", "nonce": "<base64, 12 bytes>", "dados": "<base64 de AES-256-GCM(json)>"}
```

- **`id`:** vai em claro, porque o recetor precisa dele para montar o AAD antes de decifrar. É o
  `lote_id` ou o `sha256`, e não é um dado pessoal. Depois de decifrar, o recetor confirma que o id
  dentro do conteúdo é igual ao do envelope.

- **Chave:** 32 bytes aleatórios em base64, a mesma nos dois lados.
  - No backend vem de `KIXI_CHAVE_FILA_GATEWAY`; no gateway, de `GATEWAY_CHAVE_FILA`.
  - Fora de dev, os dois recusam arrancar com uma chave de exemplo.
- **AAD (dados associados):** `"<tarefa>|<id>"` em UTF-8, onde `<id>` é o indicado em cada mensagem.
  - Um envelope copiado para outra tarefa ou para outro lote não se decifra.
- **Mensagens inválidas:** se o envelope não decifra, ou a versão não é 1, a mensagem é recusada e
  registada no log sem o conteúdo.
- **O conteúdo:** é JSON em UTF-8. Os valores são inteiros em cêntimos e as datas seguem a ISO 8601.

## `gateway.enviar_lote` (backend → gateway)

O AAD é `enviar_lote|<lote_id>`.

```json
{
  "lote_id": "0193…",          // uuid do lote
  "banco": "BAI",              // código do banco para onde vai o ficheiro
  "tipo": "contribuicoes",     // contribuicoes | pagamentos | comissoes | receita
  "data": "2026-12-04",        // data-valor (D−5 ou D0)
  "registos": [
    {"referencia": "KXAB12…", "tipo": "debito", "conta": "0040…", "valor": 25000000}
  ]
}
```

- **`referencia`:** tem até 35 caracteres `[A-Z0-9]`, um limite compatível com o EndToEndId da ISO 20022.
  - É única para sempre e o banco devolve-a no retorno.
  - É a chave de idempotência da reconciliação (RF-LIQ-06).
- **`tipo`:** `debito` debita a conta do cliente a favor do FLG; `credito` paga da conta FLG para a conta indicada.
- **O que o gateway faz:**
  - gera o ficheiro no formato do banco (o adaptador decide);
  - assina-o e cifra-o com PGP (RF-BAN-01);
  - arquiva-o (RF-BAN-04, 10 anos);
  - envia-o por SFTP e responde com `registar_envio`.
- **Reenvio:** reenviar o mesmo `lote_id` não gera um segundo ficheiro diferente. O gateway devolve
  outra vez o resultado do primeiro envio, com o mesmo `sha256`.

## `kixi.liquidacao.registar_envio` (gateway → backend)

O AAD é `registar_envio|<lote_id>`.

```json
{"lote_id": "…", "banco": "BAI", "ok": true, "erro": null,
 "nome": "KIXI_BAI_contribuicoes_20261204_<lote>.csv.pgp",
 "sha256": "<hex do ficheiro tal como foi enviado>",
 "caminho_objeto": "envio/BAI/2026/12/<nome>", "enviado_em": "2026-12-04T06:00:03+01:00"}
```

- Com `ok: false`, o `erro` traz um código curto, sem dados pessoais. Nesse caso o lote fica
  `rejeitado` e abre-se uma exceção `envio_falhado`.
  - O `enviado_em` vai a `null`.
  - O `nome`, o `sha256` e o `caminho_objeto` só vêm preenchidos se o ficheiro chegou a ser gerado.
  - O gateway tenta 3 vezes antes de responder `ok: false`.
- O `caminho_objeto` é relativo ao bucket do arquivo do gateway (`kixi-gateway-arquivo`, com object
  lock). Não é o bucket `kixi-ficheiros` do backend.

## `kixi.liquidacao.importar_retorno` (gateway → backend)

O AAD é `importar_retorno|<sha256>`.

```json
{"banco": "BAI", "nome": "RET_….csv.pgp", "sha256": "<hex do ficheiro recebido>",
 "caminho_objeto": "retorno/BAI/2026/12/<nome>", "recebido_em": "…",
 "valido": true, "erro": null,
 "lote_id": "…",                       // do cabeçalho do ficheiro, se legível
 "registos": [{"referencia": "KXAB12…", "estado": "executado", "valor": 25000000, "motivo": ""}]}
```

- **`estado` de cada registo:** `executado` ou `recusado`. O `motivo` é um código curto do banco.
- **Ficheiro inválido:** com `valido: false` (assinatura, esquema, total, n.º de registos ou banco
  errados), os `registos` vêm vazios e o `erro` diz o código. O backend rejeita o ficheiro inteiro
  e abre a exceção `ficheiro_rejeitado` (RF-BAN-03, TC-10). Mesmo assim, o gateway arquiva-o.
- **Idempotência:** o backend identifica o ficheiro pelo `sha256`. Um `sha256` já importado não tem
  efeito (TC-09), e uma referência já reconciliada também não, mesmo noutro ficheiro.

## Versão 1.1: correções da revisão de segurança do S4

### Envelope
- O envelope passa a ter um `kid`, além dos campos atuais:
  `{"v": 1, "kid": "<8 hex>", "id": "…", "nonce": "…", "dados": "…"}`.
  - O `kid` são os primeiros 8 caracteres hexadecimais do SHA-256 da chave.
  - O recetor aceita a chave atual e, se estiver definida, a anterior (`KIXI_CHAVE_FILA_GATEWAY_ANTERIOR`
    e `GATEWAY_CHAVE_FILA_ANTERIOR`), para se poder rodar a chave.
- O conteúdo cifrado ganha `emitido_em` e `expira_em`, em ISO 8601 com fuso.
  - O recetor recusa uma mensagem expirada (`expirada`) ou com `emitido_em` mais de 5 min no futuro.
  - O `gateway.enviar_lote` expira 2 h depois de emitido. As mensagens para o backend expiram 7 dias depois.
  - Uma mensagem recusada no backend (não decifra, expirou, `id` divergente) abre a exceção
    `mensagem_recusada`. A exceção guarda só a tarefa, o `id`, o `kid` e o motivo, nunca o conteúdo.
    - Os retornos perdidos reprocessam-se a partir do arquivo (`simulador`/CLI do gateway, `reprocessar`).

### `registar_envio`: resultado terminal
- A mensagem ganha `"resultado": "enviado" | "falhado" | "incerto"`, e `ok` só é `true` quando o resultado é `enviado`.
  - `falhado`: o ficheiro final não chegou a existir no servidor, porque falhou antes do rename ou o
    `stat` do nome final confirmou que não está lá.
  - `incerto`: não se sabe se o banco tem o ficheiro.
- O gateway grava o recibo terminal (`falhado` ou `incerto`) no arquivo **antes** de publicar. Um
  `enviar_lote` posterior com o mesmo `lote_id` não volta a enviar nada e só republica o mesmo recibo.
- No backend:
  - `falhado`: o lote fica `rejeitado`, as instruções são revogadas e o job seguinte pode gerar outro lote.
  - `incerto`: o lote fica `envio_incerto` e abre-se a exceção `envio_incerto`. Não se gera outro
    lote até um Financeiro resolver a exceção com `decisao`:
    - `nao_chegou`: o lote é revogado e pode ser gerado outro;
    - `chegou`: o lote fica `enviado`.

### Nova tarefa `kixi.liquidacao.importar_extrato` (gateway → backend)
O AAD é `importar_extrato|<sha256>`. É o extrato da conta FLG enviado pelo banco de custódia, que
o gateway recolhe na mesma pasta dos retornos. O formato v1 tem `tipo=extrato` no cabeçalho, e no
corpo uma linha por movimento com `referencia;valor` (com sinal, em cêntimos).

```json
{"banco": "BAI", "nome": "EXT_….csv.pgp", "sha256": "…", "caminho_objeto": "retorno/BAI/…",
 "recebido_em": "…", "emitido_em": "…", "expira_em": "…",
 "valido": true, "erro": null,
 "data": "2026-12-04",               // data do extrato (fim do dia ou intradiário)
 "saldo_inicial": 0, "saldo_final": 150000000,
 "movimentos": [{"referencia": "…", "valor": 25000000}]}
```

- O backend guarda o extrato (idempotente pelo `sha256`) e compara o `saldo_final` com o saldo da
  conta FLG no razão nessa data. Esta é a verificação "FLG = extrato" (`flg_confere`) do balancete.
- Para aprovar um lote de pagamentos, comissões ou receita, é preciso um extrato com data ≥ à data
  do lote cujo saldo confira com o razão. Sem ele, a aprovação dá 409 `extrato_em_falta` ou
  `flg_nao_confere` (`# a confirmar`: idade máxima do extrato e se o banco envia extratos intradiários).

## Formatos dos ficheiros (19/12/2026)

O contrato da fila não muda com o formato: o gateway converte os mesmos JSON para o formato do
banco (`GATEWAY_BANCO_<B>_FORMATO`).

- **`csv-v1`**: CSV com linha de controlo e trailer (`formato.py`); nomes `….csv.pgp`.
- **`iso20022-v1`**: pain.008.001.08 (`contribuicoes`), pain.001.001.09 (`pagamentos`,
  `comissoes`, `receita`), retorno em pain.002.001.10 e extrato da conta FLG em camt.053.001.08
  (`formato_iso20022.py`, XSD oficiais em `kixi_bank_gateway/xsd/`); nomes `….xml.pgp`.
  - O `lote_id` vai no `MsgId` sem hífens (o `MsgId` tem até 35 caracteres) e volta no
    `OrgnlMsgId`; o gateway exige que o `lote_id` seja um UUID na forma canónica.
  - Precisa de `GATEWAY_BANCO_<B>_CONTA_FLG` (e, opcional, `_BIC`).
  - Os ficheiros recebidos são validados contra o XSD antes das regras do contrato; os códigos de
    erro novos são `xml_mal_formado`, `mensagem_desconhecida`, `esquema_invalido`,
    `moeda_invalida` e `conta_divergente`.
  - Limites antes da validação (revisão de segurança): XML em claro até 32 MiB
    (`ficheiro_grande`), profundidade até 32 níveis e sem `SplmtryData` (`esquema_invalido`); o
    gpg pára aos 64 MiB descomprimidos. No pain.002, `GrpSts`, `PmtInfSts` e `NbOfTxsPerSts`, se
    vierem, têm de bater com o estado de cada instrução.
- **Qualquer formato:** uma falha inesperada a ler um ficheiro (que nenhuma regra previu) rejeita-o
  inteiro com `erro_leitura` em vez de parar a recolha; um ficheiro cujo processamento falhe fica
  no servidor e a recolha segue para os seguintes.
  - Versões das mensagens, nomes dos participantes, referência do mandato e estados aceites:
    a confirmar com o banco piloto (lista no topo de `formato_iso20022.py`).
