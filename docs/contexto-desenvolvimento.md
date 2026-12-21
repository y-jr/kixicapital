# Contexto para continuar o desenvolvimento

Ponto de situação em 03/12/2026, para retomar o trabalho numa sessão nova do Claude Code.

As regras do projeto estão no [CLAUDE.md](../CLAUDE.md) e são carregadas automaticamente. Este documento diz o que existe, o que falta e por onde começar.

## 1. O produto em 5 linhas

- A Kixi Capital digitaliza a kixikila (poupança coletiva rotativa angolana) em conjunto com os bancos.
- Cada grupo tem de 2 a 6 participantes, que contribuem todos os meses por débito autorizado.
- Em cada mês, um participante recebe a “cabeça”, ou seja, a soma das contribuições menos 1% de comissão: 0,7% para a Kixi e 0,3% para os bancos.
- O banco valida o salário de cada participante, e esse salário define a capacidade (o limite depende do nível de mercado).
- O dinheiro passa pelo FLG (conta de custódia) e é gerido pela CLKC (Central de Liquidação) com um livro-razão de dupla entrada.

**É poupança coletiva, não investimento.** Nunca usar “rendimento” nem “desempenho”.

**Atores:** participante (app web e móvel), analista e supervisor do banco (Portal do Banco), e operador e Financeiro Kixi (Backoffice).

## 2. Fontes de verdade

| O quê | Onde |
| --- | --- |
| Requisitos: 61 RF, regras, NFR, arquitetura, API, testes TC-01 a TC-25, plano, questões em aberto | [requisitos-mvp.md](requisitos-mvp.md). A [versão online](https://claude.ai/artifact/CGxcjjJrFdBa37nvbZBan4) foi comparada a 29/10 e tem o mesmo texto |
| Estado de cada RF | [rastreabilidade.md](rastreabilidade.md) |
| Identidade visual: logótipo, cor, tipografia, motivos | [identidade/README.md](identidade/README.md) |
| Ecrãs (40) | [mockups/README.md](mockups/README.md). Os HTML de `mockups/src/` são a especificação visual que se pode ler |
| Figma | [Kixi Capital — Mockups do MVP](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD), no plano Starter, com o limite de chamadas MCP esgotado em 29/10 |
| Questões financeiras enviadas à equipa | [Claude Doc](https://claude.ai/artifact/UnRvAdpw6N8gdECcmxP7Pb) |
| PDFs de origem: apresentação e inquérito | Fora do repositório, em `C:\Users\yango\Documents\work\SYYT\Cali\` |
| Decisões de arquitetura | [adr/](adr/) |

## 3. O que já existe

### Backend (`back/`)

O backend é um monólito modular em FastAPI (`src/kixi/modules/*`), com o gateway bancário isolado em `src/kixi_bank_gateway`. O Celery está em `src/kixi/workers`.

**Domínio puro, feito e testado:**

| O quê | Ficheiros | Teste |
| --- | --- | --- |
| Cálculo de cabeça e comissão | `liquidacao/domain.py` | TC-01, TC-02 |
| Lançamentos de um ciclo | `liquidacao/lancamentos.py` | |
| Razão: transações equilibradas, estorno, saldos | `razao/domain.py` | |
| Elegibilidade por nível | `elegibilidade/domain.py` | TC-03 |
| Sorteio auditável da ordem de recebimento | `candidaturas/ordem.py` | TC-08 |
| Calendário de dias úteis | `liquidacao/calendario.py` | TC-21 |
| Formato e validação de ficheiros bancários | `kixi_bank_gateway/formato.py` | TC-10 |
| Dinheiro em cêntimos | `core/money.py` | |

**Esqueleto:**
- os endpoints de todos os módulos existem com o contrato da secção 11 e devolvem 501;
- os `service.py` não têm casos de uso;
- a migração inicial cobre só as tabelas do S0 (ver secção 5);
- as tarefas agendadas, o SFTP/PGP, o 2FA/OTP e a cifragem por campo estão por fazer.

**Verificação a 29/11:** `pytest -q` dá 37 testes a passar, `pytest -q -m integration` dá 48 (Postgres 16 em Testcontainers), e `ruff` e `lint-imports` passam (3 contratos respeitados).

### Frontend (`front/`)

O frontend é um pub workspace com Melos: 3 apps (`kixi_app`, `kixi_banco`, `kixi_backoffice`) e 2 pacotes (`kixi_core`, `kixi_ui`).

**Pronto:**
- navegação: `KixiShell` com barra inferior no telemóvel e rail lateral na web, e go_router;
- `kixi_core`: cliente Dio com `Idempotency-Key` nas escritas financeiras, sessão segura e modelos;
- `kixi_ui`: `formatarKz`.

**Tema `kixi_ui`:** já segue a identidade do PDF, com `KixiCores`, `KixiGradientes` e `KixiTema` em claro e escuro. A Plus Jakarta Sans está empacotada em `kixi_ui/fonts` (licença OFL). Os contrastes WCAG AA (RNF-17) são verificados em `test/tema_test.dart`.

**Ecrãs:** os de autenticação estão feitos (ver o passo 4 da secção 5). Os restantes são `KixiPaginaPorConstruir`, que mostra os RF que o ecrã cobre. O `kixi_backoffice` ainda não tem login (`TODO(auth)` no `router.dart`).

**Verificação a 29/10:** `flutter analyze` sem problemas, `dart format` sem alterações e todos os testes a passar.

## 4. Ecrãs → requisitos → código

Os mockups estão em `docs/mockups/src/`. Cada ecrã novo deve seguir o mockup correspondente e usar só os tokens do `kixi_ui`, sem cores hexadecimais soltas.

### App do participante (`kixi_app`)

| Mockup | RF | Pasta no Flutter |
| --- | --- | --- |
| 01 Boas-vindas · 02 Entrar · 03 Código 2FA | AUT-03, AUT-05 | `features/auth` |
| 04–05 Abrir conta (dados, banco e consentimentos) | AUT-01, AUT-02, AUT-06 | `features/auth` (registo) |
| 06 Validação bancária pendente | ONB-01, ONB-05 | `features/auth` ou `onboarding` |
| 07 Mercado · 08 Detalhe · 18 Sem resultados e sem ligação | MKT-03 a MKT-05 | `features/mercado` |
| 09 Escolher meses · 10 Candidatura enviada · 17 Erro de capacidade | CAN-01 a CAN-03 | `features/mercado` |
| 11 Carteira | CAR-01, CAR-02, FAT-02 | `features/carteira` |
| 12 Ordens em curso · 13 Calendário | CAR-03, ORD-02 | `features/ordens` |
| 14 Mandato de débito | CAN-07 | `features/ordens` |
| 15 Notificações · 16 Perfil e segurança | NOT-01, NOT-03, AUT-03, AUT-04 | `features/perfil` |
| 19 Mercado e 20 Carteira na web | as mesmas | layout largo do `KixiShell` |

### Portal do Banco (`kixi_banco`)

| Mockup | RF | Pasta no Flutter |
| --- | --- | --- |
| B01 Entrar com 2FA · B02 Painel | BKO-07 | `features/auth` |
| B03–B04 Validações de clientes | ONB-02, ONB-04, BKO-01 | `features/validacoes` |
| B05–B06 Candidaturas e rejeição | CAN-04, CAN-05, BKO-01 | `features/candidaturas` |
| B07–B08 Ciclos e falhas | BKO-02, LIQ-05 | `features/ciclos` |

### Backoffice (`kixi_backoffice`)

| Mockup | RF | Pasta no Flutter |
| --- | --- | --- |
| O01 Painel | BKO-04, BKO-05 | painel |
| O02–O04 Kixikilas: lista, criação, ordem sorteada | MKT-01, MKT-02, MKT-06, ORD-01, ORD-04 | `features/kixikilas` |
| O05–O06 Lotes e aprovação com 2FA | LIQ-01, LIQ-03, LIQ-04, LIQ-07 | `features/lotes` |
| O07 Exceções | LIQ-05, regra 6.5 | `features/excecoes` |
| O08 Razão e balancete | RAZ-04, RAZ-05 | `features/razao` |
| O09 Auditoria | BKO-06 | `features/auditoria` |
| O10 Parâmetros versionados | BKO-03 | `features/parametros` |
| Operadores e bancos (sem mockup, segue o O10) | BKO-07, BKO-03 | `features/administracao` |
| Convite do operador (sem mockup, segue o B01; também no `kixi_banco`) | BKO-07 | `features/auth/convite_pagina.dart` + `KixiAceitarConvite` (`kixi_ui`) |

## 5. Próximos passos

O plano tem 7 sprints de 2 semanas (secção 15). O **S0** (infraestrutura, CI/CD e login), o **S1** (validação bancária), o **S2** (mercado, candidaturas e limites), o **S3** (portal do banco e ordem de recebimento), o **S4** (razão, CLKC e gateway), o **S5** (carteira, notificações e taxa anual) e o **S6** (desempenho e segurança) estão feitos. Enquanto a VPS não existe, fez-se uma fase **pós-S6 de endurecimento local** (item 10); segue-se o **code freeze** e a **homologação (UAT) com o banco**, que precisa da VPS de staging. Os guiões, os critérios de entrada, os dados de teste e a ata estão em [`docs/operacao/homologacao-uat.md`](operacao/homologacao-uat.md) (19/12/2026); a secção 10 desse documento lista o que tem de ser confirmado com o banco antes do arranque.

1. ~~**Persistência base**~~ — **feito a 29/11/2026**:
   - migração `0001_esquema_inicial` com `identidade`, `parametros`, `auditoria`, `razao` e `banco` (dependência de FK);
   - triggers: só de acrescento, soma zero diferida, transação fechada, parâmetro aprovado imutável, quatro olhos (ver `back/migrations/versions/README.md`);
   - ids em UUIDv7 e convenção de nomes de constraints em `core/db.py`;
   - testes de integração com Testcontainers em `back/tests/integration/` (`pytest -q -m integration`; o `pytest -q` simples já não precisa de Docker).
2. ~~**Auditoria transversal (RF-BKO-06)**~~ — **feito a 29/11/2026**:
   - migração `0002_auditoria_transversal`: trigger `kixi_auditar` em todas as tabelas, que regista ator, ação, entidade, antes e depois (só os campos alterados), IP e id de correlação na mesma transação; dados pessoais e segredos ficam `[omitido]`;
   - `core/contexto.py`: contexto do pedido (middleware ASGI, `X-Request-ID`) e `em_contexto("job:<nome>")` para os jobs; `core/db.py`: `SessaoKixi` passa o contexto à BD;
   - `auditoria/service.py`: `com_acao(...)` (nome de negócio) e `registar_evento(...)` (consultas a dados completos e, no passo 3, logins);
   - a consulta (`GET /admin/auditoria`, ecrã O09) fica para depois;
   - **a confirmar:** o id do TC de RF-BKO-06 (a secção 14 não tem nenhum).
3. ~~**Conta e autenticação no backend (RF-AUT-01 a 06, RF-BKO-07)**~~ — **feito a 29/11/2026**:
   - registo com BI, NIF e n.º de conta cifrados (AES-256-GCM) e pesquisáveis por HMAC; consentimentos com data e versão;
   - telefone verificado por OTP SMS (Redis, só o HMAC do código) e e-mail verificado por ligação;
   - login com palavra-passe e 2FA por SMS; bloqueio de 15 min ao fim de 5 falhas (palavra-passe ou código);
   - JWT de acesso de 15 min e refresh opaco com rotação, deteção de reutilização e logout (`/auth/sair`);
   - operadores com TOTP obrigatório (`/auth/operador/login`), criados por `python -m kixi.cli criar-operador`;
   - recuperação da palavra-passe por OTP SMS, que termina todas as sessões;
   - limites por IP e por conta (RNF-09); erros sem dados pessoais;
   - caminhos novos, fora da secção 11: `/auth/otp/reenviar`, `/auth/email/verificar`, `/auth/operador/login`, `/auth/sair`, `/auth/recuperar/concluir`.
   - revisão de segurança aplicada:
     - `KIXI_AMBIENTE` passou a ser obrigatório e, fora de dev, a app não arranca com chaves de exemplo;
     - quotas de SMS separadas por finalidade;
     - falhas de OTP contadas por pessoa em 24 h, e a recuperação conta para o bloqueio;
     - registo e recuperação não revelam que contas existem (desafios falsos, aviso ao titular, envios em segundo plano);
     - os tokens de acesso são revogados no logout;
     - a sessão tem prazo absoluto (7 dias, ou 12 h para operadores);
     - registos pendentes expiram ao fim de 24 h;
     - TOTP verificado por janela de tempo;
     - Argon2 fora do event loop;
     - a CLI só lê a palavra-passe pela entrada padrão.
   - **A confirmar com a equipa Kixi** (valores em `parametros/domain.py`, `ParametrosAutenticacao`): SMS ou TOTP para participantes; fornecedor de SMS; mínimo da palavra-passe (12, pelo ASVS, ou 8, como no mockup 05); idade mínima (18); formatos do NIF e do n.º de conta; validade, tentativas, reenvio e limite de envios do OTP; duração do bloqueio (15 min, do mockup 03); limites por IP; IDs de TC para RF-AUT-01 a 04 e 06.
4. ~~**Autenticação no Flutter**~~ — **feito a 29/11/2026**:
   - `kixi_app`: ecrãs 01 (boas-vindas), 02 (entrar), 03 (código: 2FA, verificação do telefone e recuperação), 04–05 (registo em 2 passos); recuperação e `/verificar-email` sem mockup; "Terminar sessão" no perfil;
   - `kixi_banco`: B01 com TOTP; só entram papéis de banco;
   - redirecionamento: sem sessão, boas-vindas (app) ou B01 (portal); com sessão, mercado ou validações;
   - `kixi_core`: `ServicoAutenticacao`, `utilizadorAtualProvider`, uma só renovação do token de cada vez (o backend trata renovações em paralelo como reutilização);
   - `kixi_ui`: `KixiLogo` (SVG oficial, com um teste que o compara com `docs/identidade/logos`), `KixiCaixa`, `KixiCampoCodigo`, `KixiPassos`, `KixiFundoMarca`;
   - backend: `GET /bancos` público (caminho novo, para o ecrã 05);
   - diferenças face aos mockups:
     - a palavra-passe pede 12 caracteres, e não 8 (a confirmar);
     - o aviso de bloqueio do 03 não tem números, porque os valores são parâmetros por confirmar;
     - depois do registo, a app volta ao 02 (o 06 é do S1), por isso o código SMS é pedido duas vezes (a confirmar);
     - os Termos (v1.0) e a Política de Privacidade ainda não existem.
5. **Depois:**

   | Sprint | Âmbito |
   | --- | --- |
   | ~~S1~~ | ~~Validação bancária (ONB) e ecrãs B03–B04~~ — **feito a 29/11/2026** (ver abaixo) |
   | ~~S2~~ | ~~Mercado, candidaturas e limites~~ — **feito a 29/11/2026** (ver abaixo) |
   | ~~S3~~ | ~~Portal do banco e ordem de recebimento~~ — **feito a 30/11/2026** (ver abaixo) |
   | ~~S4~~ | ~~Razão, CLKC e gateway~~ — **feito a 30/11/2026** (ver o item 7) |
   | ~~S5~~ | ~~Carteira, notificações e taxa anual~~ — **feito a 02/12/2026** (ver o item 8) |
   | ~~S6~~ | ~~Desempenho e segurança~~ — **feito a 02/12/2026** (ver o item 9) |
   | ~~Pós-S6~~ | ~~Endurecimento local, sem VPS~~ — **feito a 03/12/2026** (ver o item 10) |

**S1, validação bancária, feito a 29/11/2026:**
- **Backend:**
  - migração `0004_validacao_bancaria`, com uma só validação pendente por participante, CHECKs e decisão imutável;
  - o pedido nasce quando o telefone é verificado (RF-ONB-01);
  - fila do banco mascarada e paginada; detalhe com os dados completos só enquanto o pedido está pendente, auditado e limitado;
  - decisão com salário, titularidade e crédito confirmados, ou com motivo;
  - validade de 12 meses e revalidação (RF-ONB-04);
  - `GET /me` com o estado da validação (RF-ONB-05);
  - SMS do resultado, provisório (`TODO(RF-NOT)`);
  - o salário que conta é o da decisão mais recente (`salario_validado_vigente`), a ligar à elegibilidade no S2.
- **Flutter:** ecrã 06 (rejeitada e expirada sem mockup), perfil 16 com a validação, B03 e B04 no portal; o B02 fica para o S3.
- **A confirmar com a equipa Kixi:**
  - prazo de decisão (2 dias úteis) e o que acontece quando passa;
  - lista oficial de feriados, incluindo os móveis;
  - o critério "conta-salário ativa há mais de 6 meses" do B04, que não está nos requisitos;
  - lista de motivos de rejeição;
  - se o participante pode pedir nova validação depois de uma rejeição;
  - se o analista pode encurtar a validade;
  - teto do salário (100.000.000 Kz) e limite de consultas aos dados completos (60 por hora);
  - SMS do resultado (o RF-NOT é do S5);
  - IDs de TC para RF-ONB-01 a 05;
  - B04 sem e-mail nem telefone (minimização), ao contrário do mockup.

**S2, mercado e candidaturas, feito a 29/11/2026:**
- **Backend:**
  - migração `0005`: `kixikila` (referência por sequência, quatro olhos e autores por CHECK), `participacao` (uma viva por pessoa, chave de idempotência em SHA-256) e `reserva_capacidade` (FK composta para o dono);
  - backoffice: criar, publicar com quatro olhos, cancelar (liberta tudo na mesma transação) e simular o ciclo;
  - mercado com vagas, valor a receber, compatibilidade e motivo do bloqueio; `GET /me/capacidade`;
  - candidatura com o bloqueio da kixikila e um advisory lock do participante (TC-05, TC-06), compromisso global de todos os bancos (TC-04) e limite por hora;
  - desistência recusada depois da ordem (TC-20).
- **Flutter:**
  - `kixi_app`: ecrãs 07, 08, 09, 10, 17, 18 e 19;
  - `kixi_backoffice`: login (o B01 passou a componente partilhado `KixiEntrarOperador`), O02 e O03.
- **A confirmar com a equipa Kixi:**
  - faixas de contribuição por nível (sem valores nos requisitos);
  - a versão dos parâmetros gravada na criação ou na ativação (secção 6);
  - o estado "enviada para publicação" do O03, que não existe na secção 4;
  - cancelamento automático ou só pelo operador, e se o cancelamento deve ter quatro olhos;
  - o que vê no mercado quem ainda não foi validado (hoje: tudo bloqueado);
  - se uma vaga reabre depois de uma desistência;
  - o limite de 20 candidaturas e desistências por hora;
  - IDs de TC para RF-MKT-01 a 06 e RF-CAN-01.
- **Para o S3:** decisão do banco sobre as candidaturas (B05, B06), expiração (TC-07), ordem de recebimento (O04, TC-08 em integração) e mandato (14). Manter a ordem de bloqueio kixikila → participação.

**S3, portal do banco e ordem de recebimento, feito a 30/11/2026:**
- **Backend:**
  - migração `0006`: tabela `ciclo` (o calendário), sorteio e mandato na `kixikila` e na `participacao`, CHECKs por estado e triggers que tornam a ordem, as preferências e o calendário imutáveis (RF-ORD-03);
  - decisão do banco (RF-CAN-04): fila só com os clientes do banco (TC-17), aprovação que volta a verificar a validação e a capacidade, rejeição com código e mensagem;
  - a última vaga aprovada fecha a kixikila e sorteia a ordem na mesma transação (RF-ORD-01), com as posições e os ciclos (D−5 e D0 em dias úteis, RF-ORD-02); "Reproduzir sorteio" no O04;
  - expiração (RF-CAN-05, TC-07): job de 15 em 15 minutos e recusa da decisão fora do prazo;
  - mandato (RF-CAN-07) com data e versão do texto; com todos os mandatos, a kixikila e as reservas ficam ativas;
  - adiar uma kixikila que não encheu (RF-ORD-04); o O02 assinala-a;
  - painel do banco (B02) com as filas e os prazos.
- **Revisão de segurança aplicada** (2 altos, 5 médios, 5 baixos; nenhum crítico):
  - sorteio com compromisso e revelação: na publicação gera-se um segredo (cifrado, fora da auditoria) e publica-se o seu SHA-256; a semente leva o segredo, que só é revelado no O04; a ordem base deixa de seguir a ordem de chegada;
  - prazo para os mandatos (5 dias úteis); passado o prazo, o operador cancela a kixikila e os ciclos ficam cancelados;
  - o sorteio só corre se houver tempo para os mandatos antes do primeiro D−5; senão a kixikila fica "por decidir" e o adiamento sorteia; criar, publicar e adiar exigem essa folga;
  - o mandato assina-se com código SMS (step-up) e grava o SHA-256 do texto servido pelo backend;
  - o banco só vê o salário que ele próprio validou;
  - adiar exige motivo; depois do sorteio o estado da kixikila não volta atrás (trigger);
  - a mensagem do banco não aceita números de documentos, contas ou telefones, e-mails nem ligações, e não é cortada em silêncio;
  - limite próprio para o mandato; repetir uma decisão só devolve 200 se o estado for o dessa decisão;
  - `dnspython` e `opentelemetry-api` com versões mínimas corrigidas (pip-audit).
- **Flutter:**
  - `kixi_app`: ordens (12), mandato (14) e calendário (13);
  - `kixi_banco`: painel (B02, página inicial), candidaturas (B05) e rejeição (B06);
  - `kixi_backoffice`: ordem sorteada (O04) e, no O02, estados novos, "Por decidir" e "Adiar".
- **A confirmar com a equipa Kixi:**
  - ~~**a regra 6.4 muda**~~: aceite na secção 16 (compromisso e revelação), falta atualizar o TC-08;
  - data de fecho da semente: hoje é o dia da última aprovação;
  - quatro olhos no adiamento e no cancelamento por mandatos em falta (hoje um só operador, com motivo);
  - o prazo de 5 dias úteis para os mandatos e o step-up por SMS na assinatura;
  - lista dos motivos de rejeição do B06 e limite da mensagem (500 caracteres);
  - ~~o primeiro D0~~: decidido na secção 16 (primeiro dia de liquidação igual ou posterior à data de início), a corrigir no S4;
  - adiar: que campos muda, se precisa de quatro olhos e se os candidatos podem desistir sem custo (hoje as candidaturas mantêm-se);
  - frequência do job de expiração (15 min);
  - versão dos parâmetros gravada na ativação (secção 6);
  - texto jurídico do mandato (versão 1.0) e a frase do mockup 14 "depois de assinares, a ordem fica fixa" (a ordem já é fixa desde o sorteio);
  - notificação "sorteio feito, assina o mandato" (ecrã 15; o RF-NOT é do S5);
  - IDs de TC para RF-CAN-04, RF-CAN-07 e RF-ORD-02 a 04.
- **Para o S4:** os ciclos já existem (tabela `ciclo`, estado `agendado`); os lotes de D−5 partem deles. O B02 ganha as contribuições e o próximo ciclo (RF-BKO-02).

7. ~~**S4: razão, CLKC e gateway**~~ — **feito a 30/11/2026** (ramo `s4/razao-clkc-gateway`):
   - **Correções da secção 16:**
     - D0 = D-salário do banco criador + 2 dias úteis, e o primeiro D0 ≥ data de início (o campo `dia_salario` substitui o `dia_liquidacao`, e o mandato passa à versão 1.1);
     - min(L) e as faixas de contribuição por nível (TC-03 reescrito);
     - os cêntimos sobrantes vão para o banco com mais participantes;
     - o IVA é 14/114 da parte Kixi, com a conta `iva_a_pagar`.
   - **Backend:**
     - migrações 0007 e 0008;
     - `liquidacao/clkc.py`, que é o caso de uso: D−5, envio, retorno, extrato, D0, repartição mensal, aprovação com TOTP e quatro olhos, exceções e balancete;
     - `liquidacao/portal.py` (B07, B08, O01, O05, O07) e `razao/service.py` (registar, saldo, balancete, equilíbrio);
     - os jobs em `workers/tarefas.py`.
   - **Gateway (`kixi_bank_gateway`):**
     - formato v1 (CSV com cabeçalho e trailer; extratos);
     - PGP (assinatura e cifra, com a fingerprint fixa) e SFTP (chave de host fixa, rename atómico, recibo terminal);
     - arquivo de 10 anos no MinIO com object lock;
     - CLI `reprocessar` e simulador de banco.
     - O contrato entre o backend e o gateway está em `docs/contrato-fila-gateway.md` (v1.1: envelope AES-256-GCM com `kid` e validade).
   - **Flutter:**
     - `kixi_banco`: B07, B08 e B02 com o próximo ciclo;
     - `kixi_backoffice`: O01 (página inicial), O05 e O06 (aprovação com TOTP e extrato), O07 (exceções, decisão do envio incerto) e O08 (balancete);
     - O03 sem o dia de liquidação, com o IVA.
   - **Revisão de segurança aplicada** (2 altos, 4 médios, 7 baixos; nenhum crítico):
     - um envio falhado ou incerto é terminal no gateway, e o incerto só se resolve com uma decisão do Financeiro;
     - os pagamentos, comissões e receita só se aprovam com o extrato da custódia a conferir com o FLG do razão;
     - retries e `mensagem_recusada`;
     - invariantes e limites na cobrança, e a recobrança exige aprovação;
     - a conta do mandato fica gravada;
     - as contas de destino são validadas;
     - imagem da app sem o gateway, redes separadas e ACL no Redis;
     - imagens com versão fixa;
     - o simulador só corre em dev.
   - **A confirmar com a equipa Kixi:**
     - a cobrança (D−5) sai sem aprovação quando cumpre os invariantes e os limites (500 milhões de Kz por lote e 2.000 milhões por dia e por banco);
     - o formato e a idade máxima do extrato da custódia, e se há extratos intradiários;
     - as contas de destino dos bancos e da Kixi (hoje em `KIXI_CONTAS_DESTINO`; passam para `parametros` com o O10);
     - quem reporta o incumprimento e em que prazo;
     - o IVA sobre os 0,3% dos bancos e o Imposto do Selo (fiscalista);
     - o desempate dos cêntimos quando o criador não está entre os empatados;
     - um D-salário num mês mais curto conta-se no último dia do mês.
   - **Para o S5:**
     - taxa anual (o lote e a finalidade `taxa_anual` já estão preparados);
     - carteira e `/me/movimentos`;
     - notificações (os alertas da CLKC são hoje um log e a exceção visível: `TODO(RF-NOT)`);
     - substituição (questão 13);
     - menu do backoffice filtrado por papel.

8. ~~**S5: carteira, notificações e taxa anual**~~, **feito a 02/12/2026** (ramo `s5/carteira-notificacoes-taxa`):
   - **Taxa anual (RF-FAT-01/02, regra 6.6, TC-15)**, em `faturacao/` e na migração 0009:
     - é gerada no 1.º aniversário da primeira ativação e debitada no lote D−5 do banco, na conta do mandato;
     - lança D FLG / C Receita taxa anual / C IVA a pagar (100.000 = 87.719 + 12.281);
     - até 3 tentativas, depois `em_atraso`; com a taxa em atraso, não há novas candidaturas nem kixikilas compatíveis no mercado;
     - comprovativo em `GET /me/taxas`;
     - a repartição mensal transfere também a receita da taxa (o FLG volta a zero).
   - **Notificações (RF-NOT-01 a 03)**, em `notificacoes/` e nas migrações 0010 e 0011:
     - outbox transacional e idempotente, com 5 tentativas;
     - SMS, e-mail, push (driver por definir) e caixa na app;
     - silêncio noturno das 21h às 8h;
     - preferências, em que os avisos obrigatórios não se desligam;
     - retenção de 12 meses, com a auditoria sem os parâmetros;
     - SMS e push sem valores;
     - os eventos de candidaturas, sorteio, mandato, ativação, cancelamento, validação, aviso de débito, pagamento, falta e suspensão (quem falhou não é revelado), exceções e ficheiros inválidos aos operadores, e taxa.
   - **Carteira (RF-CAR-01 a 03)**, no módulo `carteira/` (ADR 0002): `GET /me/carteira` e `GET /me/movimentos`, com cursor e filtros.
   - **O01 completo (RF-BKO-05)**: receitas sem IVA, com o IVA à parte, e cabeças pagas dos últimos 6 meses.
   - **Flutter**:
     - ecrãs 11, 20 e 15, a parte das notificações do 16 e os comprovativos;
     - O01 com gráfico;
     - menu do backoffice por papel.
   - **Substituição (questão 13)**: antes do sorteio já funcionava e tem teste. Depois do sorteio não contradiz o TC-20 (que só recusa a desistência voluntária), mas fica fora até a equipa Kixi definir a causa de saída depois do sorteio.
   - **Revisão de segurança aplicada** (2 médios, 7 baixos; sem críticos nem altos):
     - a auditoria das notificações deixa de guardar os parâmetros;
     - o valor da taxa fica preso à versão do mandato (v1.2);
     - o token de push não passa de uma conta para outra (409) e é apagado no logout;
     - o push só vai para participantes ativos, e uma falha parcial não repete o envio;
     - um SAVEPOINT por entrega;
     - os caracteres de controlo são recusados;
     - os avisos da CLKC nunca desfazem operações financeiras.
   - **A confirmar com a equipa Kixi:**
     - a primeira taxa no 1.º aniversário (quem faz só uma kixikila de 6 meses nunca paga);
     - o texto do mandato v1.2 com a cláusula da taxa (jurista);
     - 3 tentativas e depois cobrança manual (por fazer);
     - os fornecedores de SMS e FCM;
     - o silêncio noturno;
     - o SMS sem valores (DPO);
     - a retenção de 12 meses (DPO);
     - o aviso de débito 3 dias antes do D−5;
     - o token de outra conta recusado com 409.
   - **Para o S6**:
     - desempenho (TC-22 e 23);
     - segurança e pentest;
     - TC-24 e 25;
     - FCM real;
     - cobrança manual da taxa;
     - substituição depois do sorteio, se a equipa a aprovar;
     - relatórios CSV (RF-BKO-05);
     - `relatorios/api.py` por formatar.

9. ~~**S6: desempenho e segurança**~~, **feito a 02/12/2026** (ramo `s6/desempenho-seguranca`):
   - **Lote mensal (RNF-02, TC-22)**, em `tests/integration/test_desempenho_lote.py` (marcador `desempenho`, corre com `pytest -m desempenho`):
     - 20.000 instruções e 6 bancos: de 925 s para 348 s (geração 182, aprovação 3, envio 21, reconciliação 141), no Docker Desktop em Windows; o limite é 15 min;
     - otimizações: crédito em lote na reconciliação (`clkc._creditar_contribuicoes`), `razao.registar_varias` (o `registar` delega nele), `mercado.bloquear_varias`, um INSERT por ciclo e listas IN em blocos de 5.000;
     - testes `test_razao_registar_varias.py` e `test_reconciliacao_em_lote.py`.
   - **Carga da API (RNF-01, RNF-03, TC-23)**, em `scripts/carga/` (`semente.py`, `locustfile.py`) e `docs/operacao/testes-carga.md`: localmente, 500 utilizadores durante 5 min dão p95 de 310 ms nas leituras e 250 ms nas escritas, sem erros 5xx. O número oficial é o de staging (pendente).
   - **Rede fraca (RNF-16, TC-24)**, em `test_tc24_tamanho_mercado.py` e `perf/tc24_peso_web.py`:
     - o mercado com 200 kixikilas pesa 101 KB (14 KB com gzip); a carga seguinte, com cache, ~107 KB; a primeira carga, 3,4 MB com gzip;
     - no Flutter: cache de 1 min do mercado, um só GET e novas tentativas só sem ligação ou com 502–504.
   - **Restauro (RNF-05, TC-25)**: `infra/postgres` (pgBackRest, `archive_timeout` de 60 s, cifra), `infra/backup/ensaio-restauro.sh` e `docs/operacao/restauro.md`. Ensaio local com 490 MB: RTO de 15,7 s, perda de 47,7 s e PITR exato. Falta o ensaio em staging.
   - **Segurança na CI (RNF-06)**: `.github/workflows/seguranca.yml` (Semgrep, gitleaks, Trivy, ZAP à API e à web, verificação da CSP), com as ações fixadas por SHA; 0 achados localmente. O MobSF não foi feito (feito no pós-S6, item 10).
   - **Qualidade (RNF-18)**: contrato OpenAPI com Schemathesis (`test_contrato_openapi.py`: 65 operações, 0 erros); cobertura de 92,1% global, 95,9% no razão, 98,6% na elegibilidade e 94,0% na liquidação (abaixo dos 95%); a CI ainda não tem limiar (ambos resolvidos no pós-S6, item 10).
   - **Relatórios (RF-BKO-05)**: `GET /admin/relatorios/{tipo}` (volume, comissão por banco, kixikilas ativas, participantes, exceções), em JSON e CSV (UTF-8 com BOM, `;`, fórmulas neutralizadas, cêntimos inteiros), auditado; ecrã `/relatorios` no `kixi_backoffice`.
   - **Autenticação e dados pessoais:**
     - bloqueio por (conta, IP) (RNF-09, TC-18): 5 falhas do mesmo IP bloqueiam o par durante 15 min; teto de 20 falhas por conta em 15 min; atraso progressivo até 2 s; vale para login, 2FA, recuperação, operadores e step-up;
     - limpeza horária dos registos pendentes com mais de 24 h (RNF-13, `workers/identidade.py`);
     - repetir uma candidatura com a mesma `Idempotency-Key` já não gasta a quota (RNF-11).
   - **Push (RF-NOT-02)**: driver FCM HTTP v1 (`KIXI_PUSH_DRIVER=fcm`, `KIXI_FCM_*`), em `test_push_fcm.py`. Falta obter o token do FCM no telemóvel (`TODO(RF-NOT-02)` no `kixi_core`).
   - **Infraestrutura:** Uvicorn com `KIXI_WEB_WORKERS` e keep-alive de 75 s; compressão da API exceto em `/auth` (BREACH); na web em release, o `config.dart` usa a origem (RNF-19); segredos em `/run/secrets` (`config.py`); CSP e `Referrer-Policy` no Caddy (`infra/caddy`, ADR 0003); âmbito do pentest em `docs/seguranca/pentest-ambito.md`; VPS em `docs/operacao/vps.md`.
   - **Pendentes da secção 6 resolvidos:** ver a secção 6.
   - **Revisão de segurança aplicada** (4 médios, 6 baixos; sem críticos nem altos):
     - limites e bloqueios por IP contam o IPv6 pelo prefixo /64 (`core/rede.py`); o IP real do cliente é verificado no DAST e o IPv6 da VPS está no `vps.md`;
     - `kixi_leitura` só com GRANT por coluna, sem hashes, segredos, contactos nem auditoria (`verificar-leitura.sql`);
     - Postgres fora da rede do Caddy; `pg_hba` só aceita os papéis da app, a partir da rede interna; `postgres` só por socket;
     - dependências com lock e hashes (`back/requirements/`, `--require-hashes` nas imagens e na CI);
     - o atraso e o bloqueio do login são iguais para contas que não existem (sem enumeração); bloqueio do par atómico (Lua);
     - datas fora de 2024-01-01 a hoje + 1 ano dão 422 nos relatórios; um carácter inválido para o Postgres dá 422 e não 500;
     - semente de carga em `back/scripts/carga/`, com palavra-passe aleatória, ficheiro 0600, operadores desativados no fim e `--confirmo`;
     - `persist-credentials: false` na CI; Redis com imagem própria fixada por digest; senha de cifra dos backups fora do ambiente do Postgres.
   - **A confirmar com a equipa Kixi:**
     - os limites da cobrança (500 milhões de Kz por lote e 2.000 milhões por dia e por banco) obrigam a aprovar todos os meses os lotes dos 3 maiores bancos;
     - o ecrã principal do RNF-16 é o mercado (07);
     - o destino dos backups (jurista);
     - as colunas dos relatórios e o id do TC do RF-BKO-05;
     - o projeto Firebase e o parecer do DPO para o push;
     - a cobrança manual da taxa depois de 3 tentativas (por fazer, mecanismo por definir);
     - a causa de saída depois do sorteio (questão 13), que fica fora até ser definida.
   - **Riscos conhecidos:** os dois do S6 (reexecução do job do lote em ~100 s e `GET /kixikilas` sem paginação) foram resolvidos no pós-S6 (item 10).
   - **Antes de produção:** TC-23 e TC-25 em staging, pentest e os pendentes que restam na secção 6. O MobSF, o limiar de cobertura na CI e a liquidação nos 95% ficaram feitos no pós-S6.

10. ~~**Pós-S6: endurecimento local**~~, **feito a 03/12/2026** (ramo `pos-s6/endurecimento`, PR #9), enquanto a VPS não existe:
   - **Refresh da web em cookie `HttpOnly` (RNF-08, ASVS V3)**, em `identidade/sessao_web.py`:
     - com `X-Kixi-Cliente: web`, o refresh vai no cookie `kixi_refresh` (`HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/api/v1/auth`, `Max-Age` até ao fim absoluto da sessão); refresh e sair pelo cookie;
     - `Origin` verificada (403 `origem_invalida`); CORS com credenciais e sem `*`; `KIXI_COOKIE_REFRESH_SEGURO=false` só em dev;
     - Flutter: `kixi_core/lib/src/auth/contrato_sessao_web.dart`; na web o refresh nunca é guardado; a sessão recupera-se ao recarregar; trinco entre separadores (Web Locks, `trinco_entre_separadores*.dart`);
     - em dev as 3 apps partilham o cookie (mesmo host da API); em produção cada app tem a sua origem;
     - teste `test_sessao_web.py`.
   - **Paginação do mercado (RNF-16, TC-24)**:
     - `GET /kixikilas` devolve `{itens, proximo_cursor}`, 30 por página (máx. 100), cursor assinado (`core/cursor.py`);
     - filtros `nivel`, `banco` e `compativeis` no SQL antes de paginar (`elegibilidade.domain.tetos_de_contribuicao`, com um teste de propriedades que prova a equivalência com `verificar`);
     - índice `ix_kixikila_estado_inicio_id` (migração 0013);
     - página de 30 com 200 kixikilas: 15,3 KB (2,5 KB com gzip);
     - Flutter: scroll infinito nos ecrãs 07 e 19, cache de 1 min por filtro.
   - **Auditoria (RNF-12)**, migração 0012:
     - partição mensal (UTC) com partição DEFAULT de segurança; job `kixi.auditoria.manter` de 5 em 5 min garante 3 meses à frente e avisa partições com mais de 10 anos (nada é apagado);
     - selagem por hash encadeado com HMAC (`KIXI_CHAVE_SELO_AUDITORIA`), tabela `auditoria_selo` só de acrescento, `python -m kixi.cli verificar-auditoria`;
     - medido: 100k eventos ~5% mais lento (dentro do ruído); selagem ~42k linhas/s;
     - testes `test_auditoria_selagem.py`, `test_auditoria_particoes.py`, `test_auditoria_selo.py`.
   - **Métricas e alertas (RNF-14)**, em `core/metricas.py` e `workers/metricas.py` (worker na porta 9101, multiprocess):
     - jobs (`kixi_job_falhas_total`, `kixi_job_duracao_segundos`), razão (`kixi_razao_desequilibrio_centimos`, `kixi_razao_transacoes_desequilibradas`, `kixi_razao_ultima_verificacao_timestamp_segundos`), FLG (`kixi_flg_diferenca_centimos`), ficheiros rejeitados e exceções abertas;
     - balancete de 2 em 2 min (TC-14 < 5 min; `KIXI_BALANCETE_INTERVALO_MINUTOS`);
     - `infra/observabilidade`: Prometheus, Alertmanager (webhook por `url_file`), blackbox, postgres-exporter, papel `kixi_monitor`; regras testadas com `promtool` (`alertas.test.yml`) e job `observabilidade` na CI;
     - testes `test_metricas.py`, `test_metricas_negocio.py`, `test_balancete.py`;
     - o alerta de 5xx > 1% usa as métricas do Caddy; faltam na VPS Grafana/Loki, node_exporter e um monitor externo.
   - **Cobertura (RNF-18)**: liquidação 94,0% → 96,7%, razão 95,9% → 98,4%, elegibilidade ~98%, global ~92%; a CI falha abaixo de 90% global e de 95% em razão, liquidação e elegibilidade; testes novos em `test_clkc_caminhos_de_erro.py`; código possivelmente morto assinalado, não apagado (`clkc.py`, `sem_conta`).
   - **Reexecução do job D−5 (RNF-02, TC-22)**: de ~100 s para 0,2–0,3 s (`clkc._ciclos_por_recobrar`); TC-22 total 188–199 s (limite 900 s).
   - **MobSF (RNF-06, MASVS-L1)**, em `.github/workflows/mobsf.yml` (semanal e em PR que toque `android`, `ios` ou `pubspec`; APK release ofuscado; MobSF 4.6.9; falha em achados altos não suprimidos, `infra/seguranca/mobsf-supressoes.json` com motivo):
     - `minSdk` subido para 26 (RNF-15: Android 8+) e aviso suprimido;
     - falso positivo AES/CBC do `androidx.biometric`;
     - o release está assinado com a chave de debug: falta a assinatura de publicação (chave no Vault ou Play App Signing), antes da publicação.
   - **Ícone da app**: gerado do SVG oficial por `kixi_ui/tool/gerar_icones.dart` (Android adaptativo, iOS e web das 3 apps; `manifest.json` com nome e cores).
   - **Revisão de segurança aplicada** (1 alto, 3 médios, 4 baixos; nenhum crítico):
     - (alto) as 3 apps são o mesmo site, por isso um XSS numa app podia levar a sessão de outra (p.ex. do backoffice). Agora: cookie `__Host-kixi_refresh` (`Path=/`, sem `Domain`), `Origin` obrigatório e igual à própria origem, `Sec-Fetch-Site` same-origin, sessão presa à app pelo papel (`sessao_web.PAPEIS_POR_APP`, a confirmar), CORS sem credenciais fora de dev; as apps web chamam a API só na própria origem (build de release sem `KIXI_API_URL`, verificado na CI e no DAST; `connect-src 'self'`); a API não arranca fora de dev sem `KIXI_URL_APP`, `KIXI_URL_PORTAL_BANCO` e `KIXI_URL_BACKOFFICE` em https;
     - cookie duplicado (cookie tossing) dá 401 e apaga o cookie;
     - selagem: o trigger valida cada selo contra as linhas reais (migração 0014); papel `kixi_selador` só para o worker, com a chave e a URL num `worker.env` que a API não recebe; métricas e alertas de selagem parada, partição DEFAULT com linhas e âncora falhada;
     - âncora externa: o último selo é publicado por webhook (`KIXI_ANCORA_AUDITORIA_URL`) e `verificar-auditoria --ancora numero:hash` deteta selos apagados ou refeitos;
     - `KIXI_CORS_ORIGENS` só https fora de dev; release Android exige chave real (debug só com `KIXI_ASSINATURA_DEBUG=1`, na CI do MobSF); MobSF também em mudanças de Dart; métricas do worker só na rede de observabilidade; supressões do MobSF com data de revisão.
   - **A confirmar (revisão):** o mapeamento app → papéis; o destino da âncora da auditoria (fora do alcance de quem administra a VPS); a chave de assinatura Android (Vault ou Play App Signing).
   - **A confirmar com a equipa Kixi:**
     - auditoria: guardar a chave do selo só no worker e ancorar o último hash fora da BD (S3 Object Lock ou Loki); parâmetros `ParametrosAuditoria`; rotação da chave; janela da migração 0012 (bloqueia a auditoria enquanto copia);
     - intervalo do balancete (2 min).
   - **Segue-se** o code freeze e a homologação (UAT) com o banco, que precisa da VPS de staging.

11. ~~**Pós-S6: pendentes locais**~~, **feito a 03/12/2026** (ramo `pos-s6/pendentes`, sobre o PR #9):
   - **Cifragem por campo com o id da linha (RNF-07)**: `core/cifra.py` formato 2 (`0x02 | versão da chave | nonce | cifrado`; AAD = cabeçalho + campo + `0x00` + id da linha), o cifrado de uma linha não decifra noutra; o formato antigo só é lido em dev; `python -m kixi.cli recifrar-campos` (papel `kixi_migracao`, por lotes, idempotente, auditado; desliga o trigger do sorteio só dentro da transação do lote); os ids passam a ser gerados antes de cifrar.
   - **Id de correlação no servidor**: o `X-Request-ID` da resposta e o id da auditoria são sempre gerados no servidor; o do cliente só vai para os logs (`core/registos.py`, JSON na API e no worker).
   - **Observabilidade (RNF-14, RNF-05)**: node_exporter, métricas do backup (`kixi_backup_*`), Loki (31 dias) com Alloy a ler o journal (driver `journald`, nunca `/var/lib/docker/containers`, que tem o ambiente dos contentores), Grafana com 5 dashboards, `Watchdog` para um heartbeat fora da VPS, alertas de host, backup e logs (25 regras testadas); CI valida Loki, Alloy e dashboards; Trivy às imagens de observabilidade.
   - **Requisitos**: secção 11.1 e 11.2 com os 33 caminhos que faltavam (65 operações, igual ao contrato OpenAPI).
   - **Revisão de segurança aplicada** (3 médios, 9 baixos; nenhum crítico ou alto):
     - rede de observabilidade separada em `observabilidade_nucleo` (172.30.31.0/24: Prometheus .10, Alertmanager .11, Grafana .12, Loki, Alloy) e `metricas_alvos` (172.30.30.0/24: Caddy, worker .20, exporters); o Caddy e o worker já não alcançam o Loki nem o Alertmanager; Loki sem API de eliminação e com tetos de ingestão;
     - dados pessoais fora dos logs: `log_error_verbosity=terse` no Postgres, `hide_parameters=True` em todos os motores (`core/db.criar_motor`), Uvicorn com `--no-access-log`, `FormatadorJson` com chaves proibidas, tipos simples e linhas até 12 KB;
     - IP dos clientes mascarado nos logs do Caddy (/24, /48) e no Alloy (IPv4) até ao parecer do jurista/DPO;
     - recifragem: recusa se o trigger do sorteio já estiver desligado, `lock_timeout` com tentativas, evento de auditoria por lote;
     - migração 0015: dono imutável em `conta_bancaria` (`utilizador_id`, `banco_id`, `numero_hash`) e `dispositivo` (`utilizador_id`, `token_hash`);
     - Alloy só com entradas do `docker.service`; alerta `JournaldDescartouLogs`; Grafana sem Basic, sessão de 12 h (1 h inativa), `zanzana` desligado;
     - Trivy com exceções por imagem (`infra/seguranca/trivy/`), sem entradas; Prometheus na linha LTS 3.13.6 (a 12/12/2026 passou à 3.17.0, ver abaixo).
   - **Trivy (19/12/2026, ramo `manutencao/excecoes-trivy`):** Alloy 1.23.0 (resolve o GHSA-vf52), Caddy compilado com o Go 1.27.5 e `x/net` v0.64.0; exceções aprovadas até 2027-01-11 para o openfga no Grafana (zanzana desligado: a flag estava em maiúsculas e não tinha efeito, corrigida) e o `x/net/html` no Alertmanager (sem Telegram; API só no IP do núcleo), com verificações na CI. **Por resolver:** os CVE-2026-97044 a 97053 (Go 1.27.5) nas imagens de terceiros e no Grafana, sem exceção aprovada; o job `seguranca-imagens` falha até saírem versões corrigidas (ver `infra/seguranca/trivy/LEIA-ME.md`); o destino do heartbeat e das sondas externas; a máscara de IP nos logs e o IP completo na auditoria (10 anos) com o jurista/DPO; o GID do `systemd-journal` na VPS; remover a leitura do formato 1 da cifra antes de produção.
12. ~~**Backoffice: requisitos obrigatórios em falta**~~, **feito a 20/12/2026** (ramo `backoffice/obrigatorios`):
   - **RF-BKO-03, parâmetros**: `GET/PUT /admin/parametros`, aprovar (TOTP novo) e rejeitar/retirar; ecrã O10. Editáveis só os financeiros e os limites de cobrança (`CAMPOS_EDITAVEIS`); autenticação e segurança ficam no código; a taxa anual só muda com versão nova do texto do mandato. Uma versão aprovada entra em vigor a partir de amanhã, para todos os processos a terem antes (cache das versões aprovadas recarregada a cada 30 s em `get_session` e no início de cada tarefa do worker).
   - **RF-BKO-03, bancos**: criar e alterar (nome, dia de salários, custódia FLG, estado) por proposta e aprovação; código imutável; uma só custódia FLG ativa.
   - **RF-BKO-06, auditoria**: `GET /admin/auditoria` (Compliance; período até 92 dias, filtros, cursor assinado, limite por minuto; cada consulta fica auditada) e ecrã O09.
   - **RF-BKO-07, operadores**: um Operador Kixi propõe criar, desativar, reativar, mudar papel ou repor o acesso (de operadores da Kixi e dos bancos) e outro aprova com TOTP; ninguém altera a própria conta. O operador criado recebe um convite por e-mail (24 h, uso único, token só em hash na BD, no fragmento `#token=` do URL) e define a palavra-passe e a aplicação autenticadora. Desativar e mudar papel terminam as sessões. Quatro olhos garantido também na BD (`proposta_admin`, migração 0016).
   - **Revisão de segurança aplicada** (2 altos, 4 médios, 8 baixos; nenhum crítico):
     - o alvo de uma proposta não a rejeita (veto à própria desativação), também por CHECK `ck_proposta_admin_alvo_nao_decide`;
     - reativar um operador gera credenciais novas e um convite (as antigas podiam ser a razão da desativação);
     - desativar um banco termina as sessões dos seus operadores; o login e a renovação recusam operadores de bancos inativos (e convidados);
     - backoffice e portal do banco com caminhos sem `#` (`usePathUrlStrategy`), para a ligação `/convite#token=` abrir o convite;
     - parâmetros: não se propõe uma versão para antes de outra já aprovada (seria desfeita por ela); a aprovação fecha 10 min antes da meia-noite da véspera; uma linha ilegível já não deita abaixo a cache; salário mínimo vazio ou com os três níveis; teto de 100.000.000.000 Kz nos limites de cobrança;
     - cada abertura do convite gera um segredo TOTP novo; quem propôs tem de continuar Operador Kixi ativo para a proposta se aprovar; uma só custódia FLG também por índice único; aprovações cruzadas em deadlock dão 409; as listagens de operadores e propostas ficam auditadas.
     - **segregação de funções (A2, decidido a 21/12/2026):** criar, promover ou reativar uma conta da Kixi (Operador, Financeiro, Compliance) aprova-o o **Compliance**, não outro Operador Kixi; o resto continua com outro Operador. O Compliance rejeita só as que lhe cabe aprovar. Garantido também no trigger `proposta_admin_proteger` (papel de quem aprova). `exige_compliance` na listagem; o ecrã mostra "Conta da Kixi: aprova-a o Compliance."
   - **a confirmar:**
     - repor o acesso de uma conta Kixi continua com outro Operador (o convite vai para o e-mail que a conta já tem); com um só Compliance ativo, ninguém cria nem reativa contas Kixi se ele faltar;
     - prazo de validade das propostas pendentes (hoje não caducam) e step-up TOTP também para rejeitar;
     - anonimizar `proposta_admin.dados` (nome e e-mail) das propostas não aprovadas ao fim de N dias (Lei 22/11; hoje a tabela não se apaga);
     - palavras-passe dos operadores contra uma lista de palavras-passe comprometidas (ASVS V2.1.7; já era assim antes);
     - a kixikila guarda a versão dos parâmetros na **criação**; o requisito fala da **ativação** (o texto do O10 foi ajustado ao que o código faz);
     - um banco novo também precisa de entrada em `KIXI_CONTAS_DESTINO` e da configuração no gateway (feito pela equipa técnica, fora do backoffice);
     - validade do convite (24 h) e tentativas (5) em `ParametrosAutenticacao`, valores propostos;
     - nenhum mockup para os ecrãs de operadores, bancos e convite (seguem o O10 e o B01).

**Em cada RF:**
1. Usa o agente `produto-requisitos` para confirmar o âmbito.
2. Implementa com o agente da área.
3. Escreve o teste TC-xx.
4. Atualiza a `rastreabilidade.md`.
5. Pede revisão ao `revisor-seguranca` se o RF tocar em autenticação, dinheiro ou dados pessoais.

## 6. Bloqueios e pendentes fora do código

**Questões da secção 16 dos requisitos: fechadas a 30/11/2026.** O S4 está desbloqueado. Decisões que mudam código:
- incumprimento: o banco do participante credita o FLG até D0; uma contribuição em falta é exceção contra o banco (regra 6.5);
- D0 único por banco = D-salário + 2 dias úteis; o primeiro D0 não pode ser anterior à data de início (corrige o comportamento do S3);
- elegibilidade com o limite mais restritivo entre os níveis do utilizador e faixas de contribuição por nível (regra 6.3; muda `elegibilidade/domain.py` e o TC-03);
- cêntimos sobrantes da comissão para o banco com mais participantes, em empate o criador (regra 6.1);
- IVA de 14% incluído no 1% e na taxa anual: conta “IVA a pagar” no razão; a faturação certificada pela AGT fica por planear;
- substituição antes da ativação: a vaga reabre antes do sorteio; depois do sorteio o substituto herda a posição.

Várias decisões ainda têm de ser validadas pelo banco piloto, pelo jurista ou pelo fiscalista (coluna “Validar com” da secção 16). Usa-as como valores por omissão em `parametros/domain.py`.

**Formato ISO 20022 (19/12/2026, ramo `gateway/iso20022`).** O gateway já fala `iso20022-v1` além do `csv-v1` (`GATEWAY_BANCO_<B>_FORMATO`, com `_CONTA_FLG` obrigatória e `_BIC` opcional): pain.008.001.08 para as contribuições, pain.001.001.09 para pagamentos, comissões e receita, retorno em pain.002.001.10 (ACSC = executado, RJCT = recusado com o motivo) e extrato da conta FLG em camt.053.001.08. Os XSD oficiais estão em `back/src/kixi_bank_gateway/xsd/` (SHA-256 verificados num teste); a leitura usa `defusedxml` (sem DTD nem entidades) e valida contra o XSD com `xmlschema` antes das regras do contrato. Um lote de 20.000 instruções gera-se e lê-se em cerca de 20 s. **A confirmar com o banco piloto:** as versões das mensagens; se o retorno vem em pain.002 ou só em camt.054; os nomes dos participantes e a referência do mandato no pain.008 (hoje não vão); SeqTp e LclInstrm; o identificador da Kixi (`ID_KIXI`); que estados finais contam como executado (hoje só ACSC); movimentos pendentes e lançamentos agrupados no camt.053 (hoje rejeitados).

**Figma.** O MCP do Figma está limitado pelo plano Starter. Para consultar ecrãs, usa primeiro os HTML locais e guarda as chamadas ao Figma para o que só existe lá.

**Pendentes de segurança a 03/12/2026 (depois do pós-S6).** Ficam por resolver: a janela de tolerância no refresh em paralelo (agora mitigado pelo trinco entre separadores), o id da linha no AAD, o `X-Request-ID` gerado no servidor, a reautenticação (12 h no ASVS ou 7 dias), a assinatura de publicação do release Android, e Grafana/Loki e o monitor externo. O cookie `HttpOnly` da web, o hash encadeado e a partição da auditoria e o ícone da app foram resolvidos no pós-S6 (item 10); os restantes, marcados abaixo, no S6.

**~~Papéis da BD na VPS (antes de produção)~~, resolvido no S6:** `infra/postgres/initdb/10-papeis.sh` e `infra/postgres/permissoes.sql`. **Cada migração que cria tabelas tem de atualizar o `permissoes.sql`.** Contexto original: a revisão do S3 voltou a lembrá-lo: com o mesmo papel dono das tabelas, um SQLi ou credenciais roubadas chegam para `ALTER TABLE ... DISABLE TRIGGER`. A revisão de segurança do S0 mostrou que os triggers do razão só protegem se a aplicação não for dona das tabelas nem superutilizador. São precisos os papéis `kixi_owner`, `kixi_app` (sem TEMP) e `kixi_leitura`, e as portas do Postgres, Redis e MinIO não podem ser publicadas na VPS. O detalhe está em `back/migrations/versions/README.md`. Fica para o `devops-infra`.

**gpg do Ubuntu 26.04 (30/11/2026).** Com o gpg 2.4.8 e a libgcrypt 1.12, a decifragem PGP falha com "Bad passphrase" com chaves cv25519 protegidas por senha. Acontece também na linha de comandos e de forma intermitente, por isso não é do nosso código. Já foram testados:
- Ubuntu 24.04, com o gpg 2.4.4: funciona;
- Debian trixie, com o gpg 2.4.7, que é a imagem do gateway: funciona;
- Fedora 43, com o gpg 2.4.9: funciona.

Por isso o job do backend na CI está fixo em `ubuntu-24.04`. Enquanto não se confirmar uma correção, não usar o Ubuntu 26.04 nem o gpg 2.4.8 com a libgcrypt 1.12 no host nem na imagem do gateway.

**Redis e redes na VPS (revisão de segurança do S4, M4).** O `docker-compose.yml` de dev já tem um utilizador ACL por serviço (`kixi`, `gateway`; `default` desligado; sem `@admin` nem `@dangerous`) e três redes (`interna`, `gateway`, `banco`): a app não alcança o banco e o gateway só alcança o Redis, o MinIO e o SFTP. Na VPS falta:
- palavras-passe do Redis vindas do Vault, nunca as de dev (o gateway recusa arrancar fora de dev sem utilizador e palavra-passe em `GATEWAY_REDIS_URL`);
- se possível, restringir as chaves por utilizador. O Celery/kombu usa as filas (`gateway`, `kixi`), `_kombu.binding.*`, `unacked*` e canais `pidbox`, e o gateway usa `gateway:trinco:*`; a lista exata tem de ser confirmada com um worker real antes de passar de `~*` para padrões;
- TLS no Redis e no MinIO se não estiverem na mesma máquina (o gateway exige `GATEWAY_S3_TLS=true` fora de dev);
- a imagem `gateway` do `Dockerfile` não traz o pacote `kixi` nem o simulador; a `app` não traz o gateway nem o gpg.

**Pendentes da revisão de segurança da auditoria (S0, passo 2).**
- ~~`core/errors.py` não trata `IntegrityError`~~: já estava resolvido.
- ~~Na VPS, o Uvicorn tem de correr com `--forwarded-allow-ips=<ip do proxy>`, nunca `*`~~: resolvido no S6 (`FORWARDED_ALLOW_IPS` fixo).
- ~~Encadear os registos por hash ou HMAC~~: resolvido no pós-S6 (selagem com HMAC, `auditoria_selo`, `verificar-auditoria`); falta ancorar o último hash fora da BD (a confirmar).
- ~~Particionar `auditoria` por mês e definir a retenção (10 anos, RNF-12)~~: resolvido no pós-S6 (migração 0012, `kixi.auditoria.manter`).
- ~~O `X-Request-ID` do cliente é aceite se for válido~~: resolvido (item 11): o id é sempre gerado no servidor; o do cliente só vai para os logs.

**Pendentes da revisão de segurança da autenticação (S0, passo 3).**
- ~~**VPS:** `FORWARDED_ALLOW_IPS` com o IP do proxy~~: resolvido no S6.
- ~~**Bloqueio de contas alheias**~~: resolvido no S6 (falhas contadas por (conta, IP), teto por conta e atraso progressivo; ver o item 9).
- **ASVS V3.3.2:** pede reautenticação a cada 12 h, mas os participantes têm 7 dias (RNF-08). A confirmar.
- ~~**Registos pendentes**~~: resolvido no S6 (limpeza horária, `workers/identidade.py`).
- ~~**AES-GCM:** o dado associado leva só o nome do campo~~: resolvido (item 11): formato 2 com o id da linha no AAD e `recifrar-campos`.
- **Refresh em paralelo:** dois pedidos ao mesmo tempo revogam a sessão. É seguro, mas obriga a novo login. Ponderar uma janela de tolerância curta. Mitigado no pós-S6 pelo trinco entre separadores (Web Locks).

**Pendentes da revisão de segurança do Flutter (S0, passo 4).**
- ~~**Na web, o refresh token fica no `sessionStorage`**~~: resolvido no pós-S6 (cookie `kixi_refresh` `HttpOnly; Secure; SameSite=Strict`, `identidade/sessao_web.py`; ver o item 10).
- ~~**Proxy da VPS:** CSP e `Referrer-Policy`~~: resolvido no S6 (`infra/caddy`, `docs/adr/0003-proxy-caddy.md`).
- ~~**iOS:** Keychain limpo depois de uma reinstalação~~: resolvido no S6.
- ~~**Capturas de ecrã**~~: resolvido no S6 (`FLAG_SECURE` na app inteira, ecrã de privacidade no iOS).
- ~~**Ao terminar a sessão,** invalidar os providers~~: resolvido no S6.
- Falta verificar num dispositivo real os três pontos da app móvel acima (Keychain, capturas de ecrã e providers).
- ~~**Secção 11 dos requisitos:** registar os caminhos novos~~: resolvido (11.1 e 11.2 de `requisitos-mvp.md`, 65 operações, igual ao contrato OpenAPI). A confirmar: RF de `POST /auth/sair`, da caixa de notificações e de `GET /health`; o tamanho de página do mercado (30/100) está fixo em `mercado/api.py`, fora de `parametros`.

**~~Ícone da app~~**, resolvido no pós-S6: gerado de `docs/identidade/logos/kixi-icone-app.svg` por `front/packages/kixi_ui/tool/gerar_icones.dart` (Android adaptativo, iOS e web das 3 apps).

**Assinatura do release Android (antes da publicação).** O APK release está assinado com a chave de debug; falta a chave de publicação (no Vault ou Play App Signing).

**~~Observabilidade por fazer~~**, resolvido no código (item 11): Grafana, Loki com Alloy (journald), node_exporter, métricas do backup e `Watchdog`. Na VPS falta escolher o destino do heartbeat e das sondas externas (healthchecks.io ou Uptime Kuma noutra máquina) e confirmar o GID do `systemd-journal`.

## 7. Como verificar

```bash
# backend (a partir de back/)
.venv/Scripts/python -m pytest -q
.venv/Scripts/ruff check src tests
.venv/Scripts/lint-imports
# frontend (a partir de front/)
flutter analyze
dart format --output=none --set-exit-if-changed .
dart run melos test
# mockups e logótipos (a partir da raiz)
python docs/mockups/src/construir.py
python docs/identidade/src/logos.py
```

O CI (`.github/workflows/ci.yml`) corre estes passos e mais os seguintes:
- `bandit`;
- `pip-audit`;
- os testes `-m integration`;
- o build web do `kixi_app`.

O `.github/workflows/seguranca.yml` corre o Semgrep, o gitleaks, o Trivy, o ZAP (API e web) e a verificação da CSP. O `.github/workflows/mobsf.yml` corre o MobSF (semanal e em PR que toque `android`, `ios` ou `pubspec`). O job `observabilidade` do `ci.yml` valida o Prometheus e testa os alertas com `promtool`. O teste do lote (TC-22) só corre à mão, com `pytest -m desempenho` (minutos, precisa de Docker).

A CI falha com cobertura abaixo de 90% global e de 95% em razão, liquidação e elegibilidade. O `mypy` ainda não bloqueia o CI.
