# Homologação (UAT) com o banco piloto: guiões

**Quando:** depois do code freeze, nas 6 semanas antes do go-live (secção 15 dos requisitos).
**Onde:** staging na VPS, ligado ao SFTP de testes do banco (secção 9.4), com dados sintéticos.
Nunca produção.
**Critério de saída:** o banco assina a ata (secção 9 deste documento). É um dos critérios do
go-live (secção 14.1): todos os casos M aprovados, 0 defeitos críticos ou altos abertos, pentest
sem vulnerabilidades altas abertas, UAT assinado e ciclo completo simulado com saldos certos.

Estes guiões cobrem o que só o banco pode confirmar: a validação dos clientes, a decisão sobre as
candidaturas e a troca real de ficheiros. O resto (cálculos, razão, concorrência, idempotência
interna) já tem testes automáticos (secção 14.2) e entra aqui só como evidência.

## 1. Papéis

| Quem | Lado | O que faz na UAT |
| --- | --- | --- |
| Gestor de produto | Kixi | Conduz as sessões, regista decisões, assina pela Kixi |
| QA | Kixi | Prepara os dados, regista resultados e defeitos, junta as evidências |
| Tech lead | Kixi | Acompanha os ficheiros, analisa os defeitos, prepara as correções |
| DevOps | Kixi | Staging, chaves, SFTP, logs e métricas durante as sessões |
| Financeiro Kixi (2 pessoas) | Kixi | Aprova lotes e resolve exceções no backoffice (quatro olhos) |
| Operador Kixi (2 pessoas) | Kixi | Cria e publica as kixikilas de teste (quatro olhos) |
| Analista do banco | Banco | Valida clientes e decide candidaturas no portal |
| Supervisor do banco | Banco | O mesmo, mais reportar incumprimentos e acompanhar os ciclos |
| Equipa de integração do banco | Banco | SFTP, chaves PGP, processamento dos ficheiros, retornos e extratos |
| Operações de custódia do banco | Banco | Conta FLG de testes: créditos, pagamentos e extratos |

## 2. Antes de começar (critérios de entrada)

Nenhuma sessão com o banco começa sem estes pontos fechados. Os que dependem do banco vão no
pedido formal de arranque.

**Do lado da Kixi**
- [ ] Code freeze: versão marcada (tag) e imagens publicadas com digest; staging corre essas imagens.
- [ ] Staging na VPS com o checklist de `docs/operacao/vps.md` cumprido, incluindo os papéis da BD,
      os segredos fora do repositório (`GATEWAY_AMBIENTE=staging`) e a observabilidade.
- [ ] CI verde no commit marcado, incluindo o `seguranca-imagens` (ou exceções aprovadas e em vigor).
- [ ] Ciclo completo simulado (TC-16) e os TC-01 a TC-21 a passar nesse commit; relatório de cobertura.
- [ ] Parâmetros de staging aprovados (quatro olhos) no backoffice (O10): limites por nível,
      faixas de contribuição, prazo de decisão (2 dias úteis), taxa anual, feriados de Angola.
- [ ] Contas de operador criadas com 2FA (`python -m kixi.cli criar-operador`), uma por pessoa, sem contas partilhadas.
- [ ] Participantes sintéticos registados na app (secção 3), com telefones e e-mails de teste da Kixi.

**Do lado do banco**
- [ ] Formato dos ficheiros escolhido: `csv-v1` (já implementado) ou ISO 20022. **O ISO 20022 ainda
      não está implementado** (`formato_iso20022.py`): se o banco o exigir, a UAT só começa depois
      de o implementar e testar contra os XSD, com as versões das mensagens confirmadas pelo banco.
- [ ] Servidor SFTP de testes: endereço, porta, utilizador, pastas (por omissão `/entrada`, `/saida`,
      `/saida/processados`) e a chave de host (`ssh-ed25519 …`).
- [ ] Chaves trocadas e impressões digitais confirmadas **por um canal diferente** do e-mail
      (telefone ou presencialmente): chave SSH pública da Kixi, chave PGP pública da Kixi, chave PGP
      pública do banco.
- [ ] Dia de processamento de salários (D-salário) do banco; o D0 é D-salário + 2 dias úteis (regra 6.2).
- [ ] Contas de teste no ambiente do banco: uma por participante sintético e a conta FLG de testes.
- [ ] Utilizadores do portal para cada analista e supervisor, com a app de TOTP instalada.
- [ ] Regras do banco que a Kixi tem de confirmar: taxa de esforço face aos limites por nível
      (questão 6 da secção 16), convénio de cobertura do incumprimento (questão 1), custos a zero (questão 11).

## 3. Dados de teste

Tudo sintético. Nenhum dado real de clientes do banco entra em staging (RNF-07, Lei 22/11).

| Conjunto | O quê | Para que guiões |
| --- | --- | --- |
| P1 a P6 | 6 participantes, clientes do banco piloto, salários entre 300.000 e 2.000.000 Kz | Validação, candidaturas, ciclo |
| P7, P8 | 2 participantes de um segundo banco **sintético** (`BTESTE`), validados pela Kixi em staging | Isolamento entre bancos (G-06), comissão entre bancos |
| P9 | Participante com compromisso perto do limite | Elegibilidade (G-11) |
| P10 | Participante para rejeitar na validação | G-06 |
| K1 | Kixikila de 2 participantes, terciária, 50.000 Kz/mês, início antes do primeiro D0 da UAT | Ciclo real com o banco (bloco D) |
| K2 | Kixikila de 6 participantes, 2 bancos, 250.000 Kz/mês | Exemplo da regra 6.1 e TC-01, mostrado no backoffice e no portal |
| K3 | Kixikila de 3 participantes, publicada e deixada sem resposta do banco | Expiração (G-10) |

**Valores esperados da K2 (regra 6.1):** cabeça 1.500.000,00 Kz; comissão 15.000,00; Kixi 10.500,00
(com o IVA separado na conta "IVA a pagar"); bancos 4.500,00, 2.250,00 cada; beneficiário 1.485.000,00.

## 4. O tempo na UAT

Os jobs da CLKC correm pela data real (`kixi.workers.celery_app`: cobrança às 06:00, liquidação às
08:00, um D0 por banco e por mês). Em 6 semanas cabe **um D0 do banco**, ou dois se a UAT começar
logo depois de um. Por isso:

- O bloco D corre à volta do D0 real do banco: D−5 (cobrança), os dias até D0 (retornos e extrato) e
  D0 (pagamento). Marcar as sessões no calendário com o banco assim que o D-salário for conhecido.
- O ciclo completo de vários meses (TC-16), a taxa anual no aniversário (TC-15) e os feriados (TC-21)
  são mostrados pelos testes com relógio simulado. A ata regista-os como evidência e não como guiões.
- **Decisão a tomar antes da UAT:** se o banco quiser ver mais de um ciclo real, há duas saídas:
  (a) estender a UAT até ao D0 seguinte; ou (b) acrescentar um relógio controlado **só em staging**,
  que exige revisão de segurança, porque nunca pode chegar à produção. Recomendação: (a). O piloto
  já prevê 3 ciclos reais com acompanhamento (secção 13).
- A expiração da candidatura (G-10) precisa de 2 dias úteis reais: a K3 é publicada no primeiro dia.

## 5. Guiões

Cada guião tem um id (G-xx), o requisito e o caso de teste, quem o executa, os passos e o resultado
esperado. O QA regista o resultado na folha da secção 7 com a evidência (captura, nome e SHA-256 do
ficheiro, id do lote ou da exceção). Capturas com dados pessoais só dos sintéticos.

### Bloco A — Canal com o banco

**G-01 Ligação SFTP** (RF-BAN-01) · Integração do banco + DevOps
1. A Kixi configura o host, o utilizador, a chave SSH e a chave de host do banco no gateway de staging.
2. O gateway liga-se e lista as pastas de envio e de retorno.
3. A Kixi troca temporariamente a chave de host esperada por outra.

Esperado: em 2, liga-se só com a chave SSH, sem palavra-passe; em 3, recusa a ligação com
`chave_host_invalida` (sem confiança cega). Repor a chave certa.

**G-02 Assinatura e cifra PGP** (RF-BAN-01, RF-BAN-03) · Integração do banco
1. A Kixi envia um lote de teste (do G-12, ou um lote só com 1 registo de valor simbólico).
2. O banco decifra-o com a sua chave privada e verifica a assinatura com a chave pública da Kixi.
3. O banco devolve um retorno assinado com a sua chave e cifrado para a Kixi.

Esperado: as duas verificações passam; o banco confirma que a impressão digital usada é a combinada
no arranque; o gateway aceita o retorno.

**G-03 Ficheiros inválidos** (RF-BAN-03, TC-10) · Integração do banco
O banco envia, um de cada vez, retornos com: (a) assinatura de outra chave; (b) total errado no
cabeçalho; (c) número de registos errado; (d) uma referência repetida; (e) outro código de banco;
(f) uma linha mal formada.

Esperado: cada um é rejeitado **inteiro**, nenhum registo é reconciliado, abre-se a exceção
`ficheiro_rejeitado` com o código (`assinatura_invalida`, `total_divergente`, `registos_divergente`,
`referencia_duplicada`, `banco_divergente`, `linha_mal_formada`) e o ficheiro fica arquivado. O banco
recebe o aviso pelo canal combinado.

**G-04 Reenvio do mesmo retorno** (RF-LIQ-06, TC-09) · Integração do banco
O banco volta a pôr na pasta um retorno já processado (o mesmo ficheiro, byte a byte), e depois um
ficheiro novo que repete uma referência já reconciliada.

Esperado: nenhum lançamento novo no razão nem estado alterado (o balancete do O08 fica igual);
o ficheiro fica arquivado como recebido.

### Bloco B — Portal do banco e validação dos clientes

**G-05 Entrada no portal** (RF-BKO-07, TC-19) · Analista e supervisor
1. Cada pessoa entra no portal (B01) com e-mail, palavra-passe e o código TOTP.
2. Um operador criado sem 2FA tenta entrar.
3. Errar a palavra-passe 5 vezes seguidas.

Esperado: em 1, entra e vê o painel B02 só com dados do seu banco; em 2, não entra; em 3, a conta
fica bloqueada temporariamente (RF-AUT-05).

**G-06 Validar e rejeitar clientes** (RF-ONB-01, 02, 03, 05; RF-BKO-01) · Analista
1. P1 a P6 registam-se na app; os pedidos aparecem na fila B03, com os dados mascarados.
2. O analista abre o detalhe (B04), confirma a titularidade, o salário mensal líquido e a situação de
   crédito no sistema do banco, e aprova P1 a P6 com o salário confirmado.
3. Rejeita P10 com o motivo "Conta não pertence ao titular".
4. O analista do banco piloto tenta abrir, pelo endereço direto, um pedido de P7 (banco `BTESTE`).

Esperado: em 2, cada participante vê "aprovado" (ecrãs 06 e 16) e a capacidade por nível calculada
sobre o salário validado (exemplo da regra 6.3: com 850.000 Kz, 255.000, 340.000 e 425.000 Kz); em
3, P10 vê o motivo; em 4, o portal dá "não encontrado" (TC-17). Cada consulta ao detalhe e cada
decisão ficam na auditoria (O09).

**G-07 Revalidação** (RF-ONB-04) · Analista
O analista pede a revalidação do salário de P2. P2 vê a validação pendente; o analista aprova com um
salário diferente.

Esperado: a capacidade de P2 passa a usar o novo salário; as participações em curso não mudam.

### Bloco C — Candidaturas

**G-08 Aprovar candidaturas** (RF-CAN-01, 03, 04, 07; RF-NOT-01) · Participantes + analista
1. P1 e P2 candidatam-se à K1 e escolhem as posições que preferem (ecrã 09).
2. O analista aprova as duas na fila B05, dentro do prazo.
3. Com as 2 vagas aprovadas, o sistema faz o sorteio e gera o calendário.
4. P1 e P2 leem o mandato e o calendário e assinam com o código SMS (ecrãs 13 e 14).

Esperado: a vaga e a capacidade ficam reservadas na submissão (o mercado mostra menos vagas); cada
participante recebe SMS e e-mail com o resultado; a ordem aparece no O04 e é reproduzível pela
semente revelada (regra 6.4); com os 2 mandatos, a K1 fica ativa e ambos são notificados.

**G-09 Rejeitar uma candidatura** (RF-CAN-04, RF-BKO-01) · Analista
P6 candidata-se à K2; o analista rejeita com motivo (B06).

Esperado: P6 vê o motivo; a vaga volta ao mercado e a capacidade de P6 é libertada.

**G-10 Expiração** (RF-CAN-05, TC-07) · Analista (não faz nada)
P3, P4 e P5 candidatam-se à K3 no primeiro dia; o banco não decide.

Esperado: ao fim de 2 dias úteis, as candidaturas expiram, as vagas e a capacidade são libertadas e
os participantes são notificados; os pedidos saem da fila do portal.

**G-11 Elegibilidade face à política do banco** (RF-CAN-02, RF-MKT-04/05, TC-03) · Analista + gestor de produto
P9 tenta candidatar-se a uma kixikila que excede o limite do nível; depois a outra dentro do limite.

Esperado: a primeira aparece bloqueada com o motivo (ecrã 17) e a API recusa-a; a segunda é aceite.
O banco confirma por escrito se os limites de 30/40/50% e as faixas são compatíveis com a sua taxa
de esforço (questão 6 da secção 16). Se não forem, muda-se o parâmetro (quatro olhos) e repete-se.

### Bloco D — Ciclo real com ficheiros (à volta do D0 do banco)

**G-12 Cobrança em D−5** (RF-LIQ-01, RF-BAN-01, RF-BAN-04) · Sistema + integração do banco
1. Às 06:00 de D−5, o job gera o lote de contribuições da K1 (`cobranca_sem_aprovacao`, em vigor por
   omissão: o lote de cobrança não espera aprovação).
2. O gateway gera o ficheiro, assina-o, cifra-o, arquiva-o e põe-no em `/entrada`.
3. O banco confirma a receção e o SHA-256 do ficheiro.

Esperado: o O05 mostra o lote enviado com o nome e o SHA-256 que o banco confirma; o B08 mostra as
contribuições dos seus clientes como pedidas; os participantes receberam o aviso 3 dias antes do débito.

**G-13 Retorno com uma recusa** (RF-LIQ-02, RF-LIQ-05, RF-BKO-02, TC-11) · Integração do banco
O banco executa o débito de P1 e recusa o de P2 com o motivo `SALDO`; envia o retorno.

Esperado: a contribuição de P1 fica reconciliada e lançada no FLG; a de P2 fica em falta; o B08
mostra os dois estados. Se em D0 a contribuição de P2 ainda não estiver no FLG: o pagamento do ciclo
fica suspenso, abre-se uma exceção contra o banco (O07), e o Financeiro e o supervisor do banco são
alertados (regra 6.5).

**G-14 O banco cobre a falta** (regra 6.5, RF-LIQ-05) · Operações de custódia
1. Pelo convénio, o banco credita no FLG o valor de P2 e envia o extrato da conta FLG.
2. O Financeiro resolve a exceção (O07).

Esperado: o extrato é aceite e o saldo confere com o razão (`flg_confere` no balancete); o pagamento
segue no dia útil seguinte; nada fica duplicado.

**G-15 Incumprimento do cliente** (RF-LIQ-05, regra 6.5) · Supervisor
O supervisor reporta, no portal, que P2 não pagou a contribuição.

Esperado: P2 deixa de poder fazer novas candidaturas (a app mostra o motivo), mas a participação na
K1 continua; o desbloqueio exige uma segunda pessoa (quatro olhos).

**G-16 Pagamento da cabeça em D0** (RF-LIQ-03, RF-LIQ-04, TC-12) · Financeiro Kixi (2 pessoas) + custódia
1. Às 08:00 de D0, com todas as contribuições no FLG, o job calcula a cabeça e gera o lote de pagamento.
2. Um financeiro tenta aprovar antes de chegar o extrato do FLG do dia; depois de chegar, aprova
   com um código TOTP novo (O06).
3. O gateway envia o ficheiro de pagamento; o banco executa e devolve a confirmação e o extrato.

Esperado: na K1, cabeça 100.000,00 Kz, comissão 1.000,00, Kixi 700,00 (com o IVA à parte), banco
300,00, beneficiário 99.000,00; em 2, a primeira tentativa dá `extrato_em_falta` (ou
`flg_nao_confere` se o saldo não bater) e a segunda passa. Um lote gerado pelo job basta um
Financeiro; se um operador o tiver gerado, essa pessoa não o pode aprovar (quatro olhos, TC-12,
mostrado pelo teste automático); depois da confirmação, o
beneficiário vê o recebimento na carteira e recebe SMS e push; o O08 mostra o balancete a zero e a
conta da kixikila em liquidação sem saldo.

**G-17 Repartição da comissão** (RF-LIQ-07) · Financeiro + custódia
No primeiro dia útil do mês seguinte ao D0, o job gera o lote de comissões ao banco; o Financeiro
aprova; o banco executa.

Esperado: o valor é a soma dos 0,3% dos ciclos pagos no mês; a conta "Comissão a pagar ao banco"
fica a zero depois da confirmação. Se a UAT acabar antes, mostra-se o lote gerado em staging e o
teste automático. Neste caso, regista-se como evidência.

**G-18 Arquivo** (RF-BAN-04) · DevOps + integração do banco
Para cada ficheiro do bloco D, comparar o SHA-256 arquivado (`kixi-gateway-arquivo`, com object lock)
com o que o banco tem.

Esperado: todos coincidem; nenhum ficheiro do arquivo pode ser apagado nem substituído durante a retenção.

### Bloco E — Relatórios e auditoria

**G-19 O que o banco vê** (RF-BKO-02, RF-BKO-05) · Supervisor
O supervisor percorre o painel B02, os ciclos B07 e B08 e os relatórios do seu banco.

Esperado: só aparecem clientes do banco piloto; os números do ciclo batem com os ficheiros trocados.

**G-20 Rasto completo** (RF-BKO-06) · Compliance Kixi
Escolher a contribuição de P2 e seguir, na auditoria (O09), todas as ações: pedido, retorno, exceção,
crédito do banco, resolução, incumprimento e desbloqueio.

Esperado: cada passo tem autor, data, origem e o antes e o depois, sem BI, NIF nem n.º de conta em claro.

## 6. Defeitos

| Severidade | Definição | Para o go-live |
| --- | --- | --- |
| Crítico | Dinheiro errado, duplicado ou perdido; dados de um banco visíveis a outro; ficheiro inválido aceite | Bloqueia |
| Alto | Um fluxo M não se completa sem contornar o sistema; reconciliação que exige intervenção na BD | Bloqueia |
| Médio | Um fluxo completa-se com um contorno documentado; mensagem errada ou enganadora | Plano com data, aceite pelo banco |
| Baixo | Texto, apresentação, melhoria | Lista para depois do piloto |

- Cada defeito é uma issue no GitHub com a etiqueta `uat`, o guião (G-xx), a severidade e as
  evidências **sem dados pessoais**. Ficheiros do banco nunca vão para a issue: só o nome e o SHA-256.
- Uma correção é um pull request com CI verde e, se tocar em dinheiro, autenticação ou ficheiros,
  revisão do `revisor-seguranca`. Depois volta a staging com uma tag nova, e repetem-se o guião do
  defeito e os do mesmo bloco.

## 7. Folha de resultados

| Guião | Data | Executado por | Resultado (OK / falha / bloqueado) | Evidência | Defeito |
| --- | --- | --- | --- | --- | --- |
| G-01 | | | | | |
| G-02 | | | | | |
| … | | | | | |
| G-20 | | | | | |

## 8. Calendário de referência (6 semanas)

| Semana | O quê |
| --- | --- |
| 1 | Arranque; critérios de entrada; bloco A (canal e ficheiros de teste) |
| 2 | Bloco B (portal e validações); K3 publicada para o G-10 |
| 3 | Bloco C (candidaturas, sorteio, mandatos); K1 ativa antes de D−5 |
| 4 | Bloco D até D0 (depende do D-salário do banco) |
| 5 | Bloco E; repetição dos guiões com defeitos corrigidos |
| 6 | Reserva; revisão final; assinatura da ata |

## 9. Ata de aceitação

> O banco **[nome]** e a Kixi Capital executaram os guiões G-01 a G-20 em staging entre
> **[data]** e **[data]**, na versão **[tag]**. Resultados na folha da secção 7; defeitos médios e baixos
> abertos e respetivos planos em anexo; nenhum defeito crítico ou alto aberto.
> Formato dos ficheiros acordado: **[csv-v1 / ISO 20022, versões]**. D-salário: **[dia]**.
>
> Pelo banco: ______________________ (nome, cargo, data)
> Pela Kixi Capital: ______________________ (nome, cargo, data)

## 10. A confirmar antes do arranque

- Formato dos ficheiros (questão 2 da secção 16); se for ISO 20022, implementar antes da UAT.
- `total` no cabeçalho do retorno: soma de todas as linhas, executadas e recusadas (`formato.py`).
- Se o banco envia extratos intradiários e qual a idade máxima aceite para aprovar um lote (contrato v1.1).
- Intervalo da recolha de retornos (`GATEWAY_RETORNOS_SEGUNDOS`, 300 s por omissão).
- Um ou dois ciclos reais na UAT (secção 4).
- Segundo banco sintético `BTESTE` em staging para o isolamento: confirmar que o banco aceita que
  os testes de isolamento corram só do lado da Kixi.
