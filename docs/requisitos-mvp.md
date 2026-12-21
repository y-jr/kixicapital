# Kixi Capital — Documento de Requisitos do MVP

29 de outubro de 2026 · Yango · versão online: https://claude.ai/artifact/CGxcjjJrFdBa37nvbZBan4

## 1. Resumo e âmbito

O MVP da Kixi Capital permite criar kixikilas de até 6 participantes, validar cada participante pelo seu banco, cobrar as contribuições e pagar a cabeça mensal com a comissão de 1% descontada na liquidação. Tudo fica registado num livro-razão de dupla entrada. O piloto corre com um banco, mas o modelo de dados e a integração já suportam vários bancos.

**Stack:** backend em Python (FastAPI); frontend em Flutter para web e mobile.

**Dentro do âmbito**

- Registo, login com 2FA e perfil do participante (app Flutter web, Android e iOS)
- Validação do participante pelo banco num portal próprio (aprovação manual pelo operador do banco)
- Mercado de kixikilas por nível (primário, secundário, terciário)
- Candidatura com preferência de recebimento e motor de elegibilidade (limite sobre o salário, compromisso global)
- Definição da ordem de recebimento e ativação da kixikila
- Central de Liquidação (CLKC): calendário, instruções ao banco, reconciliação e pagamento da cabeça
- Livro-razão com comissão (0,7% Kixi, 0,3% bancos) e taxa anual
- Integração bancária por ficheiros em lote (SFTP), atrás de um adaptador que permite trocar por API mais tarde
- Carteira, ordens e histórico do participante
- Notificações por SMS, e-mail e push
- Backoffice Kixi (operações, financeiro, compliance) e auditoria completa

**Fora do âmbito do MVP**

- Integração bancária em tempo real (API ou EMIS)
- Mais de um banco em produção
- Receitas B2B, serviços institucionais e integrações de terceiros
- Pagamentos por cartão ou carteiras móveis
- Qualquer apresentação de rendimento: a kixikila é poupança coletiva rotativa, não investimento
- Cofre Digital

## 2. Decisões do inquérito

O inquérito “Respostas Financeiras Para Desenvolvimento” fixa as regras abaixo. Onde havia duas respostas ou nenhuma, adotei a hipótese indicada. As questões que ficaram em aberto foram fechadas a 30/11/2026 (secção 16).

| Tema | Decisão | Impacto no sistema |
| --- | --- | --- |
| Comissão | 1% da cabeça: 70% Kixi (0,7%), 30% bancos (0,3%) em partes iguais pelos bancos envolvidos | Cálculo na liquidação; 3 tipos de lançamento no razão |
| Momento da cobrança | Descontada da cabeça no momento da liquidação | O beneficiário recebe cabeça − 1%; sem cobrança posterior |
| FLG | Propriedade jurídica da Kixi, sob custódia bancária | Conta FLG no razão espelha uma conta real no banco de custódia |
| CLKC | Motor de coordenação da liquidação, não detém dinheiro | Serviço de liquidação emite instruções; o banco executa |
| Participantes | Máximo 6 por kixikila | Validação na criação; duração = n.º de participantes em meses (hipótese) |
| Taxa anual | 1.000 Kz por utilizador/ano (o inquérito também refere 500 Kz; adotei a “última decisão”) | Módulo de faturação com valor configurável |
| Ordem de recebimento | Os participantes elegíveis indicam preferência | Algoritmo de atribuição com desempate (secção 6) |
| Limite de comprometimento | 30%, 40% e 50% do salário mensal para os mercados terciário, secundário e primário | Motor de elegibilidade por nível de mercado |
| Compromisso global | A Kixi consolida os compromissos de todas as kixikilas, com validação do banco | Verificação global antes de cada nova adesão |
| Posicionamento | Poupança coletiva rotativa; retirar “Desempenho” e linguagem de investimento | Textos e ecrãs sem rendimento |
| Custos de transação | A definir com bancos e operador de pagamentos; sem cobrança surpresa ao utilizador | Campos de custo configuráveis, inicialmente a zero |
| Adesão prevista | 1.666 pessoas/mês, 20.000 utilizadores/ano | Base do dimensionamento (secção 7) |

## 3. Atores e perfis de acesso

O sistema tem 7 perfis, separados por canal. Um utilizador do banco só vê os clientes do seu banco.

| Perfil | Canal | O que faz |
| --- | --- | --- |
| Participante | App Kixi (Flutter web, Android, iOS) | Regista-se, candidata-se, indica preferência, acompanha carteira e ordens |
| Analista do banco | Portal do Banco (Flutter web) | Avalia e aprova ou rejeita candidaturas; confirma salário e capacidade |
| Supervisor do banco | Portal do Banco | Igual ao analista + gere utilizadores do banco e vê relatórios do banco |
| Operador Kixi | Backoffice (Flutter web) | Cria e publica kixikilas, gere bancos, acompanha operações |
| Financeiro Kixi | Backoffice | Aprova lotes de liquidação, trata reconciliação e exceções |
| Compliance / auditor | Backoffice (só leitura) | Consulta auditoria, razão e relatórios |
| Sistema | Workers agendados | Gera instruções, lê retornos do banco, envia notificações, cobra a taxa anual |

Acesso controlado por papéis (RBAC) no backend; ações financeiras críticas exigem dupla aprovação (quatro olhos).

## 4. Ciclo de vida

Uma kixikila só fica ativa com todas as vagas aprovadas, a ordem sorteada e os mandatos de débito aceites. Depois da ativação, a única saída do caminho normal é a suspensão por contribuição em falta.

```mermaid
stateDiagram-v2
    direction LR
    state "Kixikila" as K {
        [*] --> Rascunho
        Rascunho --> Publicada: publicação
        Publicada --> Completa: vagas aprovadas
        Publicada --> Cancelada: sem vagas no prazo
        Completa --> OrdemDefinida: sorteio
        OrdemDefinida --> Ativa: mandatos aceites
        Ativa --> Suspensa: contribuição em falta
        Suspensa --> Ativa: exceção resolvida
        Ativa --> Concluida: último ciclo pago
        Concluida --> [*]
    }
    state "Candidatura" as C {
        [*] --> Submetida
        Submetida --> EmAnalise: reserva vaga
        EmAnalise --> Aprovada: banco aprova
        EmAnalise --> RejeitadaOuExpirada: rejeita ou prazo esgota
        Aprovada --> Desistencia: desiste antes da ordem
        Aprovada --> MandatoAceite: assina
        MandatoAceite --> CandAtiva: kixikila ativa
        CandAtiva --> CandConcluida: recebeu e pagou
    }
```

A desistência é possível em qualquer estado da candidatura até a ordem ser definida; o diagrama mostra-a a partir de “Aprovada” para não sobrecarregar. Cada transição é gravada na auditoria com o autor e o motivo.

## 5. Requisitos funcionais

São 61 requisitos em 12 módulos. Prioridade MoSCoW: **M** = obrigatório para o piloto, **S** = deve ter, **C** = pode ficar para depois.

### 5.1 Conta e autenticação (AUT)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-AUT-01 | Registo com nome, data de nascimento, BI, NIF, telefone, e-mail, banco principal, n.º de conta e palavra-passe | M |
| RF-AUT-02 | Verificação do telefone por OTP SMS e do e-mail por ligação | M |
| RF-AUT-03 | Login por e-mail ou telefone + palavra-passe, com 2FA obrigatório (TOTP ou SMS) | M |
| RF-AUT-04 | Recuperação de palavra-passe por OTP | M |
| RF-AUT-05 | Bloqueio temporário após 5 tentativas falhadas | M |
| RF-AUT-06 | Consentimento explícito para partilha de dados com o banco e para débito autorizado, guardado com data e versão dos termos | M |
| RF-AUT-07 | Desbloqueio biométrico na app móvel | C |

### 5.2 Validação bancária (ONB)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-ONB-01 | Após o registo, criar pedido de validação para o banco indicado | M |
| RF-ONB-02 | O analista do banco confirma titularidade da conta, salário mensal líquido e situação de crédito | M |
| RF-ONB-03 | O salário validado pelo banco é a única fonte para o cálculo da capacidade | M |
| RF-ONB-04 | Revalidação do salário a cada 12 meses ou a pedido do banco | S |
| RF-ONB-05 | O participante vê o estado da validação (pendente, aprovado, rejeitado com motivo) | M |

### 5.3 Mercado e kixikilas (MKT)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-MKT-01 | O operador Kixi cria kixikila com banco criador, nível de mercado, contribuição mensal, n.º de participantes (2 a 6), data de início e prazo de candidatura | M |
| RF-MKT-02 | Publicação exige aprovação de um segundo operador | S |
| RF-MKT-03 | O mercado lista kixikilas abertas com vagas, contribuição, duração, início e fim | M |
| RF-MKT-04 | Filtro “compatíveis” mostra só as kixikilas dentro da capacidade do participante | M |
| RF-MKT-05 | Kixikilas fora da capacidade aparecem bloqueadas com o motivo | S |
| RF-MKT-06 | Cancelamento de kixikila antes do início, com notificação aos candidatos | M |

### 5.4 Candidatura e elegibilidade (CAN)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-CAN-01 | O participante candidata-se a uma kixikila compatível e indica preferência de recebimento (posições por ordem) | M |
| RF-CAN-02 | Antes de aceitar a candidatura, o sistema verifica o compromisso global contra o limite do nível (secção 6) | M |
| RF-CAN-03 | A vaga fica reservada durante a análise do banco; a capacidade é reservada no mesmo momento | M |
| RF-CAN-04 | O banco do participante aprova ou rejeita, com motivo, dentro do prazo configurado (padrão 2 dias úteis) | M |
| RF-CAN-05 | Sem resposta no prazo, a candidatura expira e a vaga e a capacidade são libertadas | M |
| RF-CAN-06 | O participante pode desistir até à definição da ordem | M |
| RF-CAN-07 | Após aprovação, o participante assina o mandato de débito e aceita o calendário | M |

### 5.5 Ordem de recebimento (ORD)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-ORD-01 | Quando todas as vagas estão aprovadas, o sistema atribui as posições pelas preferências, com desempate determinístico e registado | M |
| RF-ORD-02 | O calendário (datas de contribuição e de recebimento) é gerado e mostrado a todos | M |
| RF-ORD-03 | A ordem fica imutável depois da ativação | M |
| RF-ORD-04 | Se a kixikila não encher até à data de início, o operador adia ou cancela | M |

### 5.6 Liquidação — CLKC (LIQ)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-LIQ-01 | Gerar, por banco e por ciclo, o lote de instruções de contribuição (D−5) | M |
| RF-LIQ-02 | Importar o retorno do banco e reconciliar cada contribuição recebida no FLG | M |
| RF-LIQ-03 | Com todas as contribuições do ciclo confirmadas, calcular cabeça, comissão e reparticão, e gerar a instrução de pagamento ao beneficiário (D0) | M |
| RF-LIQ-04 | Lotes de pagamento exigem aprovação do Financeiro Kixi antes do envio | M |
| RF-LIQ-05 | Contribuição em falta gera exceção, alerta ao banco e ao Financeiro, e suspende o pagamento do ciclo | M |
| RF-LIQ-06 | Todas as operações são idempotentes: reprocessar um ficheiro ou reexecutar um job não duplica movimentos | M |
| RF-LIQ-07 | Gerar mensalmente o lote de reparticão da comissão aos bancos (0,3%) | S |

### 5.7 Livro-razão (RAZ)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-RAZ-01 | Contabilidade de dupla entrada: cada transação tem linhas cujo total é zero | M |
| RF-RAZ-02 | Lançamentos imutáveis; correções só por estorno | M |
| RF-RAZ-03 | Valores em cêntimos de Kz (inteiros), nunca em vírgula flutuante | M |
| RF-RAZ-04 | Saldos por conta calculáveis em qualquer data | M |
| RF-RAZ-05 | Balancete diário automático com alerta se não fechar | M |

### 5.8 Integração bancária (BAN)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-BAN-01 | Troca de ficheiros por SFTP com o banco, com formato versionado e assinatura (hash + PGP) | M |
| RF-BAN-02 | Adaptador por banco atrás de uma interface comum (ficheiro hoje, API amanhã) | M |
| RF-BAN-03 | Validação de esquema de cada ficheiro recebido; ficheiro inválido é rejeitado inteiro e notificado | M |
| RF-BAN-04 | Arquivo de todos os ficheiros enviados e recebidos durante 10 anos | M |

### 5.9 Taxa anual (FAT)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-FAT-01 | Cobrar a taxa anual (1.000 Kz, configurável) no aniversário da primeira adesão, incluída no lote do banco | M |
| RF-FAT-02 | Recibo da taxa visível na carteira | S |

### 5.10 Carteira e ordens do participante (CAR)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-CAR-01 | Carteira com total comprometido por mês, capacidade disponível, total contribuído e total recebido | M |
| RF-CAR-02 | Histórico de movimentos (contribuições, recebimentos, comissão, taxa anual) | M |
| RF-CAR-03 | Ordens em curso com próximo pagamento e próximo recebimento; histórico de kixikilas concluídas | M |
| RF-CAR-04 | Extrato em PDF por kixikila | C |

### 5.11 Notificações (NOT)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-NOT-01 | SMS e e-mail em: resultado da candidatura, ativação, 3 dias antes da contribuição, recebimento, exceções | M |
| RF-NOT-02 | Notificações push na app móvel | S |
| RF-NOT-03 | Preferências de notificação no perfil (exceto avisos obrigatórios) | S |

### 5.12 Backoffice, portal do banco e auditoria (BKO)

| ID | Requisito | Prior. |
| --- | --- | --- |
| RF-BKO-01 | Portal do Banco: fila de validações e candidaturas, aprovar ou rejeitar com motivo | M |
| RF-BKO-02 | Portal do Banco: obrigações do ciclo por cliente e estado de cada contribuição | M |
| RF-BKO-03 | Backoffice: gestão de bancos, níveis de mercado, limites e taxas (parâmetros versionados) | M |
| RF-BKO-04 | Backoffice: painel de liquidação com lotes, exceções e reconciliação | M |
| RF-BKO-05 | Relatórios: volume, comissão por banco, kixikilas ativas, participantes, exceções | S |
| RF-BKO-06 | Registo de auditoria de todas as ações (quem, o quê, quando, de onde, antes/depois) | M |
| RF-BKO-07 | Gestão de utilizadores internos e do banco com 2FA obrigatório | M |

## 6. Regras de negócio e cálculos

Todos os valores são guardados em cêntimos de Kz (inteiros) e todos os parâmetros (percentagens, limites, taxas, prazos) são configuráveis e versionados: uma kixikila usa sempre a versão em vigor na sua ativação.

### 6.1 Cabeça e comissão

```latex
\text{cabeça} = n \times c \qquad C = \mathrm{round}(1\% \times \text{cabeça}) \qquad K = \mathrm{round}(70\% \times C) \qquad B = C - K
```

- n = participantes, c = contribuição mensal, C = comissão, K = parte Kixi, B = parte dos bancos.
- O beneficiário recebe cabeça − C.
- B divide-se em partes iguais pelos bancos distintos dos participantes da kixikila; os cêntimos que sobram vão para o banco com mais participantes e, em caso de empate, para o banco criador.
- O 1% inclui o IVA (secção 16): o razão separa o IVA da parte Kixi numa conta “IVA a pagar”.
- Arredondamento: meio para cima, ao cêntimo.

| Exemplo: 6 participantes × 250.000 Kz, participantes de 2 bancos | Kz |
| --- | --- |
| Cabeça | 1.500.000,00 |
| Comissão (1%) | 15.000,00 |
| Kixi (0,7%) | 10.500,00 |
| Bancos (0,3%), 2.250,00 cada | 4.500,00 |
| Beneficiário recebe | 1.485.000,00 |

### 6.2 Calendário

- Duração da kixikila = n meses; um recebimento por mês.
- Cada banco define o seu dia de processamento de salários (D-salário). No MVP há um só D0 por banco, igual para todas as suas kixikilas: D0 = D-salário + 2 dias úteis. As contribuições do ciclo são creditadas no FLG até ao D0.
- O primeiro D0 é o primeiro dia de liquidação igual ou posterior à data de início da kixikila.
- Instruções enviadas em D−5; pagamento da cabeça em D0, após reconciliação completa.
- Datas que caem em fim de semana ou feriado passam para o dia útil seguinte (calendário de feriados de Angola configurável).

### 6.3 Elegibilidade e compromisso global

```latex
G + c \le \min(L) \times S
```

- G = soma das contribuições mensais de todas as participações ativas ou reservadas do utilizador, em qualquer banco; S = salário mensal validado pelo banco.
- L: terciário 30%, secundário 40%, primário 50%. min(L) é o limite mais restritivo entre o nível da nova kixikila e os níveis das participações ativas ou reservadas do utilizador.
- Faixas de contribuição mensal (proposta inicial, parâmetro): terciário 10.000 a 100.000 Kz; secundário 100.001 a 500.000 Kz; primário 500.001 a 2.000.000 Kz. Cada nível pode ter também um salário mínimo (parâmetro).
- Exemplo com S = 850.000 Kz: capacidade de 255.000 (terciário), 340.000 (secundário) e 425.000 Kz (primário).
- A capacidade é reservada ao submeter a candidatura e libertada se for rejeitada, expirar ou houver desistência.
- Utilizador com taxa anual em atraso ou exceção aberta não pode fazer novas candidaturas.

### 6.4 Ordem de recebimento

1. Cada candidato ordena as posições que prefere (pelo menos uma).
2. Quando todas as vagas estão aprovadas, os candidatos são ordenados por sorteio auditável com compromisso e revelação: na publicação gera-se um segredo e publica-se o seu SHA-256; a semente = hash da referência da kixikila, da data de fecho e do segredo, que é revelado depois do sorteio.
3. Pela ordem do sorteio, cada candidato recebe a posição livre mais alta na sua lista; sem nenhuma livre, recebe a primeira posição livre.
4. O resultado e a semente ficam na auditoria e qualquer pessoa pode reproduzi-lo.

### 6.5 Exceções

- Contribuição não creditada no FLG até D0: o pagamento do ciclo fica suspenso, o banco do participante e o Financeiro Kixi são alertados e é aberta uma exceção.
- Exceção resolvida (crédito recebido): o pagamento segue no dia útil seguinte.
- O banco do participante cobre o incumprimento: pelo convénio, credita o FLG até D0 quer o cliente pague quer não, e recupera o valor fora da plataforma. Para o sistema, uma contribuição em falta é um atraso do banco: abre exceção contra o banco e, quando o banco reportar o incumprimento do cliente, bloqueia o participante.
- Um fundo de reserva fica fora do MVP.

### 6.6 Taxa anual

- 1.000 Kz por utilizador e por ano, IVA incluído, cobrada no aniversário da primeira ativação, no mesmo lote de débitos do banco.
- A falha na cobrança bloqueia novas candidaturas, mas não as participações em curso.

## 7. Requisitos não funcionais

O dimensionamento parte de 20.000 utilizadores no primeiro ano (1.666 por mês). Com 6 participantes por kixikila, isso dá cerca de 3.400 kixikilas e 20.000 contribuições por mês. É uma carga baixa, por isso a prioridade é correção e segurança, não escala.

| ID | Categoria | Requisito | Meta |
| --- | --- | --- | --- |
| RNF-01 | Desempenho | Tempo de resposta da API | p95 < 400 ms em leituras, < 800 ms em escritas |
| RNF-02 | Desempenho | Lote mensal de liquidação | 20.000 instruções geradas e reconciliadas em < 15 min |
| RNF-03 | Capacidade | Utilizadores simultâneos | 500 sem degradar o RNF-01 (10× o pico previsto) |
| RNF-04 | Disponibilidade | API e apps | 99,5% mensal; janelas de manutenção fora de D−5 a D0 |
| RNF-05 | Recuperação | Base de dados | RPO ≤ 5 min (backup contínuo), RTO ≤ 4 h; teste de restauro mensal |
| RNF-06 | Segurança | Padrão de referência | OWASP ASVS nível 2 (API e web), OWASP MASVS-L1 (mobile) |
| RNF-07 | Segurança | Cifragem | TLS 1.2+ em trânsito; AES-256 em repouso; BI, NIF e n.º de conta cifrados por campo |
| RNF-08 | Segurança | Credenciais | Palavras-passe com Argon2id; token de acesso de 15 min; refresh de 7 dias com rotação |
| RNF-09 | Segurança | Abuso | Rate limiting por IP e por utilizador; proteção contra força bruta no login e OTP |
| RNF-10 | Segurança | Segredos | Em cofre de segredos (Vault ou equivalente), nunca no código nem em variáveis de CI expostas |
| RNF-11 | Integridade | Operações financeiras | Idempotência com chave por pedido; transações ACID; razão sempre a zero |
| RNF-12 | Auditoria | Rastreabilidade | 100% das ações de escrita auditadas; auditoria e razão só de acrescento; retenção de 10 anos |
| RNF-13 | Privacidade | Proteção de dados (Lei 22/11) | Consentimento registado; minimização; nenhum dado pessoal em logs; alojamento conforme parecer jurídico |
| RNF-14 | Observabilidade | Logs, métricas, traces | Logs estruturados com id de correlação; alertas para falha de job, razão desequilibrado e erros 5xx > 1% |
| RNF-15 | Compatibilidade | Clientes | Android 8+, iOS 15+, últimas 2 versões de Chrome, Edge, Safari e Firefox |
| RNF-16 | Rede | Ligações fracas | Ecrã principal utilizável em 3G (< 300 KB por ecrã após a primeira carga) |
| RNF-17 | Usabilidade | Acessibilidade e língua | WCAG 2.1 AA; português de Angola; formato de moeda 1.500.000,00 Kz |
| RNF-18 | Manutenção | Qualidade de código | Cobertura ≥ 80% global e ≥ 95% nos módulos de razão, liquidação e elegibilidade; lint e tipos no CI |
| RNF-19 | Portabilidade | Implantação | Tudo em contentores; o mesmo artefacto em staging e produção |

## 8. Arquitetura

As três apps Flutter falam apenas com a API, através do proxy. Os jobs e o calendário correm em workers do mesmo código. O gateway bancário é o único componente com ligação à rede do banco e recebe tarefas por fila, nunca diretamente da internet.

```mermaid
flowchart TB
    subgraph Clientes
        APP["App Kixi<br/>Flutter · web, Android, iOS<br/>Participantes"]
        BANCO_UI["Portal do Banco<br/>Flutter web"]
        BO["Backoffice Kixi<br/>Flutter web"]
    end
    PROXY["Proxy e WAF<br/>Traefik/Nginx + ModSecurity · TLS · rate limiting"]
    subgraph Backend["Backend Kixi — monólito modular (FastAPI)"]
        API["kixi-api<br/>identidade · onboarding · mercado<br/>candidaturas · elegibilidade<br/>liquidação (CLKC) · razão · faturação<br/>notificações · relatórios · auditoria · parâmetros"]
        WORKER["kixi-worker<br/>Celery 5"]
        SCHED["kixi-scheduler<br/>Celery Beat"]
    end
    GW["kixi-bank-gateway<br/>zona de rede isolada"]
    BANK[("Banco piloto<br/>SFTP · PGP")]
    NOTIF[("SMS · SMTP · FCM/APNs")]
    subgraph Dados
        PG[("PostgreSQL 16")]
        REDIS[("Redis 7")]
        MINIO[("MinIO (S3)")]
        VAULT[("HashiCorp Vault")]
    end
    APP & BANCO_UI & BO -->|HTTPS · JSON · JWT| PROXY --> API
    SCHED --> REDIS --> WORKER
    API & WORKER --> PG & REDIS & MINIO & VAULT
    WORKER -->|tarefas e resultados| GW
    GW <-->|SFTP| BANK
    WORKER -->|envio| NOTIF
```

Transversal: OpenTelemetry · Prometheus · Grafana · Loki · Sentry · CI/CD.

## 9. Serviços e tecnologia

O backend é um **monólito modular** em FastAPI: um só código com módulos de fronteiras rígidas, implantado como 3 processos (API, workers, agendador). Para uma equipa de 2 a 3 programadores e 20.000 utilizadores, microserviços trariam custo operacional sem ganho. Só o gateway bancário corre à parte, numa zona de rede isolada, porque tem credenciais e ligações próprias a cada banco.

### 9.1 Processos e infraestrutura

| Serviço | Tipo | Responsabilidade | Tecnologia |
| --- | --- | --- | --- |
| kixi-api | Backend | API REST para as 3 apps; regras de negócio; RBAC | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, Uvicorn/Gunicorn |
| kixi-worker | Backend | Jobs assíncronos: liquidação, reconciliação, notificações, relatórios | Celery 5 (mesmo código que a API) |
| kixi-scheduler | Backend | Dispara os jobs do calendário (D−5, D0, taxa anual, balancete diário, expirações) | Celery Beat, uma instância com lock |
| kixi-bank-gateway | Backend isolado | Gera, assina, envia e recebe ficheiros por banco; valida esquemas | Python, Paramiko (SFTP), python-gnupg; adaptador por banco |
| PostgreSQL | Dados | Dados de negócio, razão, auditoria | PostgreSQL 16, backup contínuo (WAL) e réplica |
| Redis | Dados | Broker de filas, cache, rate limiting, OTP | Redis 7 |
| Armazenamento de objetos | Dados | Ficheiros bancários, extratos, documentos | MinIO (compatível com S3), cifrado |
| Cofre de segredos | Segurança | Chaves de cifragem, credenciais SFTP e PGP, segredos JWT | HashiCorp Vault |
| Proxy e WAF | Rede | TLS, encaminhamento, WAF, rate limiting de borda | Traefik ou Nginx + ModSecurity (OWASP CRS) |
| Observabilidade | Operação | Métricas, logs, traces, erros, alertas | OpenTelemetry, Prometheus, Grafana, Loki, Sentry |
| CI/CD | Operação | Build, testes, análise de segurança, imagens, deploy | GitHub Actions (ou GitLab CI), registo de contentores |

### 9.2 Módulos do kixi-api

| Módulo | Responsabilidade | Requisitos |
| --- | --- | --- |
| identidade | Registo, login, 2FA, sessões, papéis | AUT, BKO-07 |
| onboarding | Pedidos de validação bancária, salário validado | ONB |
| mercado | Kixikilas, níveis, publicação | MKT |
| candidaturas | Candidaturas, preferências, mandato, ordem de recebimento | CAN, ORD |
| elegibilidade | Compromisso global, reservas de capacidade, limites por nível | CAN-02/03 |
| liquidacao (CLKC) | Calendário, lotes, reconciliação, exceções, pagamentos | LIQ |
| razao | Contas, transações de dupla entrada, saldos, balancete | RAZ |
| faturacao | Taxa anual | FAT |
| notificacoes | Modelos e envio por SMS, e-mail, push | NOT |
| relatorios | Indicadores e exportações | BKO-05 |
| auditoria | Registo só de acrescento de todas as ações | BKO-06 |
| parametros | Taxas, limites, prazos e feriados versionados | BKO-03 |

Regra de fronteira: um módulo só chama outro pela sua interface de serviço, nunca pelas tabelas dele. Fica garantida por testes de arquitetura (import-linter).

### 9.3 Frontend Flutter

Um monorepo Flutter (gerido com Melos) com 3 apps e 2 pacotes partilhados.

| App / pacote | Plataformas | Público |
| --- | --- | --- |
| kixi\_app | Web, Android, iOS | Participantes |
| kixi\_banco | Web | Analistas e supervisores do banco |
| kixi\_backoffice | Web | Equipa Kixi |
| kixi\_core | — | Cliente da API gerado a partir do OpenAPI, modelos, autenticação |
| kixi\_ui | — | Design system: cores, tipografia, componentes, formatos de Kz |

Bibliotecas: Riverpod (estado), go\_router (navegação), Dio (HTTP), freezed e json\_serializable (modelos), flutter\_secure\_storage (tokens), local\_auth (biometria), Firebase Cloud Messaging (push), intl (formatos pt-AO).

### 9.4 Ambientes

| Ambiente | Uso | Dados |
| --- | --- | --- |
| dev | Desenvolvimento local (Docker Compose) | Sintéticos |
| staging | Testes integrados e homologação com o banco | Sintéticos + SFTP de testes do banco |
| produção | Piloto | Reais; acesso restrito e auditado |

Para o piloto: Docker Compose em 2 VMs de aplicação atrás de um balanceador, PostgreSQL com réplica e gateway bancário numa VM separada. Passar a Kubernetes (k3s) quando entrar o segundo banco. A localização do alojamento depende do parecer sobre a Lei 22/11.

## 10. Modelo de dados e livro-razão

São 22 tabelas em PostgreSQL. Os valores são `BIGINT` em cêntimos, os ids são UUIDv7 e os dados pessoais sensíveis são cifrados por campo. As tabelas do razão e da auditoria não aceitam `UPDATE` nem `DELETE`: um trigger recusa-os.

### 10.1 Entidades

| Entidade | Campos principais | Relações |
| --- | --- | --- |
| banco | código, nome, dia de processamento de salários, estado | tem operadores, contas, lotes |
| utilizador | nome, BI\*, NIF\*, telefone, e-mail, hash da palavra-passe, segredo TOTP\*, estado | tem contas bancárias e participações |
| conta\_bancaria | banco, n.º de conta\*, principal | pertence a utilizador e banco |
| validacao\_bancaria | estado, salário validado, validado por, validado em, expira em | utilizador × banco |
| operador | papel, banco (vazio se for da Kixi), 2FA | pertence a banco ou à Kixi |
| nivel\_mercado | código, limite %, faixa de contribuição | versionado em parametro |
| kixikila | referência, banco criador, nível, contribuição, n.º de participantes, início, estado, versão de parâmetros | tem participações e ciclos |
| participacao | estado, preferências, posição, banco, mandato aceite em | utilizador × kixikila |
| reserva\_capacidade | valor, estado | pertence a participação |
| ciclo | número, data de liquidação, beneficiário, estado | pertence a kixikila; tem contribuições |
| contribuicao | valor, estado | participação × ciclo; ligada a instrução |
| lote | banco, tipo (contribuições, pagamentos, comissões, taxas), estado, aprovado por | tem instruções e ficheiro |
| instrucao | tipo, valor, conta, chave de idempotência, estado | pertence a lote |
| ficheiro\_bancario | direção, nome, hash, assinatura válida, caminho no armazenamento | pertence a banco e lote |
| excecao | tipo, estado, responsável, resolvida em | ciclo ou contribuição |
| conta\_razao | código, tipo, dono | tem lançamentos |
| transacao\_razao | tipo, referência, chave de idempotência (única) | tem 2 ou mais lançamentos |
| lancamento | conta, valor com sinal | pertence a transação |
| taxa\_anual | ano, valor, estado | pertence a utilizador |
| notificacao | canal, modelo, estado, tentativas | pertence a utilizador |
| auditoria | ator, ação, entidade, antes, depois, IP, data | todas as entidades |

\* cifrado por campo. Os parâmetros (taxas, limites, prazos, feriados) ficam numa tabela `parametro` com versão e data de entrada em vigor.

### 10.2 Contas do razão

| Conta | Natureza | Uma por |
| --- | --- | --- |
| FLG — custódia | Ativo (espelha a conta real no banco de custódia) | sistema |
| Kixikila em liquidação | Passivo transitório | kixikila |
| A pagar ao participante | Passivo | participante |
| A receber do banco | Ativo | banco |
| Comissão a pagar ao banco | Passivo | banco |
| Receita Kixi — comissões | Receita | sistema |
| Receita Kixi — taxa anual | Receita | sistema |
| IVA a pagar | Passivo | sistema |
| Conta operacional Kixi | Ativo | sistema |

### 10.3 Lançamentos de um ciclo

Exemplo da secção 6.1: 6 × 250.000 Kz, com 4 participantes do banco A e 2 do banco B. Cada linha é uma transação equilibrada.

| Momento | Débito | Crédito | Kz |
| --- | --- | --- | --- |
| Cada contribuição creditada no FLG (×6) | FLG | Kixikila em liquidação | 250.000,00 |
| Liquidação em D0 | Kixikila em liquidação (1.500.000,00) | A pagar ao participante | 1.485.000,00 |
|  |  | Receita Kixi — comissões | 10.500,00 |
|  |  | Comissão a pagar ao banco A | 2.250,00 |
|  |  | Comissão a pagar ao banco B | 2.250,00 |
| Pagamento confirmado pelo banco | A pagar ao participante | FLG | 1.485.000,00 |
| Repartição mensal aos bancos | Comissão a pagar ao banco A / B | FLG | 2.250,00 cada |
| Transferência da receita Kixi | Conta operacional Kixi | FLG | 10.500,00 |

No fim do ciclo, o saldo da conta “Kixikila em liquidação” é zero e o FLG só contém valores ainda por pagar. O balancete diário verifica ambos.

## 11. API

A API é REST em `/api/v1`, com JSON e contrato OpenAPI 3.1 gerado pelo FastAPI. O cliente Dart do `kixi_core` é gerado a partir desse contrato. Todas as escritas financeiras exigem o cabeçalho `Idempotency-Key`. Os erros seguem o RFC 9457 (problem+json).

| Método | Caminho | Descrição | Perfil |
| --- | --- | --- | --- |
| POST | /auth/registo | Criar conta de participante | Público |
| POST | /auth/otp/verificar | Verificar telefone ou e-mail | Público |
| POST | /auth/login | Login (devolve desafio 2FA) | Público |
| POST | /auth/2fa | Concluir login; devolve tokens (na web, o refresh token vai em cookie; ver 11.2) | Público |
| POST | /auth/refresh | Renovar a sessão com rotação do refresh token; não exige o token de acesso (na web, pelo cookie; ver 11.2) | Autenticado (refresh token) |
| POST | /auth/recuperar | Recuperar palavra-passe | Público |
| GET | /me | Perfil, banco, estado da validação | Participante |
| GET | /me/capacidade | Compromisso global e capacidade por nível | Participante |
| GET | /kixikilas | Mercado (filtros: nível, compatíveis, banco), por páginas: `limite` (30 por omissão, máx. 100) e `cursor`; resposta `{itens, proximo_cursor}`, com `proximo_cursor` a null na última página (RNF-16) | Participante |
| GET | /kixikilas/{id} | Detalhe e calendário | Participante |
| POST | /kixikilas/{id}/candidaturas | Candidatar-se com preferências | Participante |
| DELETE | /candidaturas/{id} | Desistir (antes da ordem) | Participante |
| POST | /candidaturas/{id}/mandato | Aceitar mandato de débito | Participante |
| GET | /me/participacoes | Ordens em curso e histórico | Participante |
| GET | /me/movimentos | Movimentos da carteira | Participante |
| GET | /banco/validacoes | Fila de validações de clientes | Banco |
| POST | /banco/validacoes/{id}/decisao | Aprovar ou rejeitar, com salário validado | Banco |
| GET | /banco/candidaturas | Fila de candidaturas | Banco |
| POST | /banco/candidaturas/{id}/decisao | Aprovar ou rejeitar | Banco |
| GET | /banco/ciclos | Obrigações por ciclo e estado das contribuições | Banco |
| POST | /admin/kixikilas | Criar kixikila | Operador Kixi |
| POST | /admin/kixikilas/{id}/publicar | Publicar (segundo operador) | Operador Kixi |
| POST | /admin/kixikilas/{id}/cancelar | Cancelar antes do início | Operador Kixi |
| GET | /admin/lotes | Lotes e estado | Financeiro |
| POST | /admin/lotes/{id}/aprovar | Aprovar envio de lote | Financeiro |
| GET | /admin/excecoes | Exceções abertas | Financeiro |
| POST | /admin/excecoes/{id}/resolver | Resolver exceção | Financeiro |
| GET | /admin/razao/balancete | Balancete numa data | Financeiro, Compliance |
| GET/PUT | /admin/parametros | Consultar e criar nova versão de parâmetros | Operador Kixi (com aprovação) |
| GET | /admin/auditoria | Pesquisa na auditoria | Compliance |
| GET | /admin/relatorios/{tipo} | Relatórios (`tipo`: `volume`, `comissao-banco`, `kixikilas-ativas`, `participantes`, `excecoes`; filtros `de`, `ate`, `banco`), em JSON ou CSV (`?formato=csv` ou `Accept: text/csv`) | Operador, Financeiro |

O gateway bancário não expõe API pública: recebe tarefas pela fila e reporta resultados pela fila e por um endpoint interno autenticado com mTLS.

### 11.1 Caminhos acrescentados durante a implementação

Caminhos que o backend expõe e que não estavam na tabela acima (lista tirada de `back/src/kixi/modules/*/api.py`; o contrato OpenAPI é gerado pela app e verificado por `tests/integration/test_contrato_openapi.py`). Todos com o prefixo `/api/v1`, exceto `/health`. Onde a coluna RF diz "a confirmar", o caminho não tem um requisito claro na secção 5 e a equipa Kixi deve indicar a que requisito pertence.

| Método | Caminho | Descrição | Módulo | RF | Perfil |
| --- | --- | --- | --- | --- | --- |
| POST | /auth/otp/reenviar | Reenviar o código SMS de um desafio (ecrã 03), limitado por desafio e por hora | identidade | RF-AUT-02 | Público |
| POST | /auth/email/verificar | Verificar o e-mail com o token da ligação enviada | identidade | RF-AUT-02 | Público |
| POST | /auth/recuperar/concluir | Código + nova palavra-passe; termina todas as sessões | identidade | RF-AUT-04 | Público |
| POST | /auth/operador/login | Login dos operadores do banco e da Kixi: e-mail, palavra-passe e TOTP (B01, TC-19); na web, o refresh token vai em cookie | identidade | RF-BKO-07 | Público (operadores) |
| POST | /auth/convite/abrir | Abre o convite de um operador (token da ligação do e-mail, no fragmento `#token=`): nome, e-mail e URI `otpauth` da aplicação autenticadora; não gasta o convite | identidade | RF-BKO-07 | Público (convidado) |
| POST | /auth/convite/aceitar | Define a palavra-passe e confirma um código TOTP; o convite fica usado (24 h, uso único; 5 códigos errados anulam-no) | identidade | RF-BKO-07 | Público (convidado) |
| POST | /admin/parametros/{id}/aprovar | Aprovar uma versão proposta por outro operador, com um código TOTP novo; entra em vigor na data proposta (sempre a partir de amanhã) | parametros | RF-BKO-03 | Operador Kixi |
| POST | /admin/parametros/{id}/rejeitar | Rejeitar (outro operador) ou retirar (o autor) uma versão proposta, com nota | parametros | RF-BKO-03 | Operador Kixi |
| GET | /admin/operadores | Operadores do banco e da Kixi: papel, banco, estado (`ativo`, `convidado`, `inativo`), validade do convite | administracao | RF-BKO-07 | Operador Kixi, Compliance |
| GET | /admin/bancos | Todos os bancos, ativos ou não | administracao | RF-BKO-03 | Operador Kixi, Compliance |
| GET | /admin/propostas | Propostas de gestão (filtro `estado`) | administracao | RF-BKO-07, RF-BKO-03 | Operador Kixi, Compliance |
| POST | /admin/propostas | Propor: criar, desativar, reativar, mudar papel ou repor o acesso de um operador; criar ou alterar um banco. Ninguém propõe alterações à própria conta | administracao | RF-BKO-07, RF-BKO-03 | Operador Kixi |
| POST | /admin/propostas/{id}/aprovar | Aprovar a proposta de outro operador, com um código TOTP novo; criar ou repor acesso envia o convite por e-mail. Criar, promover ou reativar uma conta da Kixi aprova-o o Compliance (`exige_compliance`) | administracao | RF-BKO-07, RF-BKO-03 | Operador Kixi (quatro olhos); Compliance nas contas Kixi |
| POST | /admin/propostas/{id}/rejeitar | Rejeitar (outro operador) ou cancelar (o autor), com nota | administracao | RF-BKO-07, RF-BKO-03 | Operador Kixi; Compliance nas contas Kixi |
| POST | /auth/sair | Terminar sessão (ecrã 16): invalida a sessão e os tokens de acesso dela; na web, lê e apaga o cookie | identidade | a confirmar (RNF-08) | Autenticado (refresh token) |
| GET | /bancos | Bancos ativos (id, código, nome) para o registo (ecrã 05); só dados públicos, em cache 5 min, limitado por IP | onboarding | RF-AUT-01 | Público |
| GET | /banco/validacoes/{id} | Detalhe do pedido de validação com os dados completos, só enquanto está pendente; consulta auditada e limitada (B04) | onboarding | RF-BKO-01, RF-ONB-02 | Banco |
| POST | /banco/validacoes/{id}/revalidar | O banco pede uma nova validação do salário | onboarding | RF-ONB-04 | Banco |
| GET | /admin/kixikilas | Lista das kixikilas para gestão, filtro `estado` (O02) | mercado | RF-MKT-01, RF-MKT-02, RF-ORD-04 | Operador Kixi |
| GET | /admin/kixikilas/simulacao | Pré-visualização do ciclo (cabeça, comissão, IVA, líquido) com os parâmetros em vigor (O03, regra 6.1) | mercado | RF-MKT-01 | Operador Kixi |
| POST | /admin/kixikilas/{id}/adiar | Adiar a kixikila que não encheu (nova data de início e de fim das candidaturas, com motivo) | mercado | RF-ORD-04 | Operador Kixi |
| GET | /admin/kixikilas/{id}/ordem | Posições, datas, preferências, mandatos e dados do sorteio (O04) | mercado | RF-ORD-01, RF-ORD-02 | Operador Kixi |
| GET | /admin/kixikilas/{id}/ordem/reproducao | Reproduzir o sorteio a partir da semente revelada (regra 6.4.4) | mercado | RF-ORD-01 | Operador Kixi |
| GET | /candidaturas/{id}/mandato | Texto do mandato e calendário do próprio participante (ecrãs 13 e 14) | candidaturas | RF-CAN-07, RF-ORD-02 | Participante |
| POST | /candidaturas/{id}/mandato/codigo | Pedir o código SMS para assinar o mandato (step-up) | candidaturas | RF-CAN-07 | Participante |
| GET | /banco/painel | Painel do banco: filas, prazos, contribuições do mês e próximo ciclo, só com os clientes do banco (B02) | candidaturas | RF-BKO-01, RF-BKO-02 | Banco |
| GET | /banco/ciclos/{id} | Contribuições dos clientes do banco num ciclo (B08); ciclo sem clientes do banco dá 404 | liquidacao | RF-BKO-02 | Banco |
| POST | /banco/contribuicoes/{id}/incumprimento | O banco reporta o incumprimento do cliente; bloqueia novas candidaturas do participante até a exceção ser resolvida (regra 6.5). Exige `Idempotency-Key` | liquidacao | RF-LIQ-05 | Banco (supervisor) |
| GET | /admin/lotes/{id} | Detalhe do lote: instruções com contas mascaradas e comparação com o razão (O05) | liquidacao | RF-LIQ-04, RF-BKO-04 | Financeiro |
| POST | /admin/lotes/{id}/recusar | Recusar o lote com motivo; as instruções são revogadas e o job seguinte gera outro. Exige `Idempotency-Key` | liquidacao | RF-LIQ-04 | Financeiro |
| GET | /admin/excecoes/{id} | Detalhe da exceção com a cronologia (O07) | liquidacao | RF-LIQ-05, RF-BKO-04 | Financeiro |
| POST | /admin/excecoes/{id}/escalar | Escalar a exceção, com nota (`Idempotency-Key` opcional) | liquidacao | RF-LIQ-05 | Financeiro |
| GET | /admin/painel | Painel do backoffice: lotes por aprovar, exceções, balancete, cabeças pagas e receitas com o IVA à parte (O01) | liquidacao | RF-BKO-04, RF-BKO-05 | Operador Kixi, Financeiro, Compliance |
| GET | /me/carteira | Carteira: compromisso mensal, capacidade, total contribuído e recebido, próximo débito e próximo recebimento (ecrãs 11 e 20) | carteira | RF-CAR-01, RF-CAR-03 | Participante |
| GET | /me/taxas | Taxas anuais do próprio participante e o comprovativo | faturacao | RF-FAT-02 | Participante |
| GET | /me/notificacoes | Caixa de notificações, com cursor (ecrã 15) | notificacoes | a confirmar | Participante |
| GET | /me/notificacoes/nao-lidas | Número de não lidas (sino da app) | notificacoes | a confirmar | Participante |
| POST | /me/notificacoes/{id}/lida | Marcar uma notificação como lida | notificacoes | a confirmar | Participante |
| POST | /me/notificacoes/lidas | Marcar todas como lidas (ecrã 15) | notificacoes | a confirmar | Participante |
| GET/PUT | /me/notificacoes/preferencias | Consultar e guardar as preferências (os avisos obrigatórios não se desligam) | notificacoes | RF-NOT-03 | Participante |
| POST | /me/dispositivos | Registar o token de push do telemóvel, ligado à sessão | notificacoes | RF-NOT-02 | Participante |
| DELETE | /me/dispositivos/{id} | Remover o token de push ao terminar sessão | notificacoes | RF-NOT-02 | Participante |
| GET | /health | Estado do serviço (fora de `/api/v1`) | sistema (`main.py`) | a confirmar | Público |

### 11.2 Sessão nas apps web

Nas três apps web, o pedido leva o cabeçalho `X-Kixi-Cliente: web`. Nesse caso, `POST /auth/2fa`, `POST /auth/operador/login` e `POST /auth/refresh` devolvem o refresh token no cookie `__Host-kixi_refresh` (`HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/`) e não no JSON; `POST /auth/refresh` e `POST /auth/sair` leem-no do cookie e ignoram o corpo, e `POST /auth/sair` apaga-o. O `Origin` é obrigatório e tem de ser a própria origem da app; uma sessão de outra app é recusada com 403 `origem_invalida`. A app móvel não envia o cabeçalho e continua a mandar o refresh token no corpo (RNF-08).

## 12. Integração bancária — ciclo mensal

Em cada ciclo, a CLKC pede as contribuições em D−5, reconcilia o retorno do banco e só paga a cabeça em D0, depois de o Financeiro aprovar o lote. O banco recupera o valor junto do cliente no salário, fora da plataforma.

```mermaid
sequenceDiagram
    participant C as CLKC (kixi-worker)
    participant G as Gateway bancário
    participant B as Banco do participante
    participant F as Banco de custódia (FLG)
    participant P as Beneficiário
    Note over C,P: D−5 — cobrança
    C->>G: lote de cobrança
    G->>B: ficheiro assinado (SFTP)
    B->>F: transfere contribuições ao FLG
    B-->>G: ficheiro de retorno
    G-->>C: retorno validado
    Note over C: reconcilia e lança no razão
    Note over C,P: D0 — pagamento
    Note over C: calcula cabeça − 1% e reparte
    Note over C: Financeiro aprova o lote (4 olhos)
    C->>G: lote de pagamento
    G->>F: instrução de pagamento
    F->>P: cabeça líquida
    F-->>G: confirmação do banco
    G-->>C: ciclo fechado
    C->>P: notificação SMS e push
    Note over B: depois: recupera a contribuição no salário
```

- Setas a tracejado: respostas do banco, sempre por ficheiro de retorno.
- Cada ficheiro leva cabeçalho com versão do formato, banco, lote, data, n.º de registos e total em cêntimos; o gateway rejeita-o inteiro se o total ou a assinatura não baterem.
- Cada instrução leva uma referência única, que o banco devolve no retorno: é a chave de idempotência da reconciliação.
- O formato definitivo (CSV, posicional ou ISO 20022) será acordado com o banco piloto; o adaptador isola o resto do sistema dessa escolha.

## 13. Métricas de sucesso

O piloto é um sucesso se completar pelo menos 3 ciclos mensais sem nenhuma diferença de reconciliação por explicar e com ≥ 99,5% das cabeças pagas na data. As metas de adesão do piloto são uma proposta; a de 1.666/mês do inquérito aplica-se ao lançamento geral.

### 13.1 Operação financeira (critério de passagem)

| Métrica | Definição | Meta | Fonte |
| --- | --- | --- | --- |
| Pagamentos na data | Cabeças pagas em D0 ÷ cabeças previstas | ≥ 99,5% | Ciclos e lotes |
| Diferenças de reconciliação | Kz no FLG sem correspondência no razão | 0 Kz | Balancete diário |
| Razão equilibrado | Dias com balancete a zero ÷ dias | 100% | Job de balancete |
| Movimentos duplicados | Instruções ou lançamentos em duplicado | 0 | Chaves de idempotência |
| Exceções resolvidas | Exceções fechadas em ≤ 2 dias úteis ÷ abertas | ≥ 95% | Módulo de exceções |

### 13.2 Produto e adesão (piloto)

| Métrica | Definição | Meta | Fonte |
| --- | --- | --- | --- |
| Participantes validados | Utilizadores com validação bancária aprovada | ≥ 100 | Onboarding |
| Kixikilas ativas | Kixikilas com todas as vagas e ordem definida | ≥ 15 | Mercado |
| Conversão do registo | Registos que chegam a validação aprovada | ≥ 60% | Funil de eventos |
| Tempo de validação | Mediana do registo à decisão do banco | ≤ 2 dias úteis | Onboarding |
| Tempo de enchimento | Mediana da publicação à última vaga aprovada | ≤ 14 dias | Mercado |
| Preferência satisfeita | Participantes que recebem uma posição da sua lista | ≥ 80% | Ordem de recebimento |
| Readesão | Participantes de uma kixikila concluída que entram noutra | ≥ 30% | Participações |
| Satisfação | Inquérito na app após o primeiro recebimento (1 a 5) | ≥ 4,2 | Inquérito |

### 13.3 Qualidade técnica

| Métrica | Meta | Fonte |
| --- | --- | --- |
| Disponibilidade mensal | ≥ 99,5% | Monitorização externa |
| Latência p95 da API | < 400 ms (leitura), < 800 ms (escrita) | Prometheus |
| Taxa de erros 5xx | < 0,5% | Prometheus |
| Falhas da app (crash-free) | ≥ 99,5% das sessões | Sentry / Firebase Crashlytics |
| Vulnerabilidades altas ou críticas abertas | 0 no go-live | Pentest, análise de dependências |

## 14. Testes

O risco do produto está no dinheiro, por isso o esforço de teste concentra-se no razão, na liquidação e na elegibilidade. Estes módulos têm testes de propriedades, um ciclo completo simulado em cada merge e cobertura ≥ 95%.

### 14.1 Estratégia

| Nível | Ferramentas | O que cobre | Quando corre |
| --- | --- | --- | --- |
| Unitários | pytest, Hypothesis | Regras de cálculo, elegibilidade, ordem, invariantes do razão | Cada commit |
| Integração | pytest + Testcontainers (PostgreSQL, Redis, SFTP) | Repositórios, transações, triggers, jobs, gateway | Cada pull request |
| Contrato | Schemathesis (OpenAPI); esquemas dos ficheiros bancários | API conforme contrato; ficheiros conforme o formato acordado com o banco | Cada pull request |
| Arquitetura | import-linter | Fronteiras entre módulos | Cada pull request |
| Ciclo completo simulado | pytest com relógio controlado (time-machine) e banco simulado | Kixikila do início ao fim, incluindo exceções | Cada merge para main |
| Widgets Flutter | flutter\_test, golden tests | Ecrãs e componentes do kixi\_ui | Cada pull request |
| E2E | Flutter integration\_test / Patrol | Jornadas do participante, do banco e do backoffice | Diário em staging |
| Desempenho | k6 ou Locust | RNF-01 a RNF-03; lote mensal | Antes de cada release |
| Segurança automática | Bandit, pip-audit, Semgrep, Trivy, OWASP ZAP, MobSF | Código, dependências, imagens, API, apps | Cada pull request e semanal |
| Pentest | Equipa externa | ASVS nível 2, MASVS, lógica de negócio | Antes do go-live |
| Homologação (UAT) | Guiões com o banco piloto | Validação, candidaturas, ficheiros reais em SFTP de testes | Antes do go-live |
| Recuperação | Restauro em staging | RNF-05 | Mensal |

**Critérios de saída para o go-live:** todos os casos M aprovados; 0 defeitos críticos ou altos abertos; pentest sem vulnerabilidades altas abertas; UAT assinado pelo banco; ciclo completo simulado com saldos finais corretos.

### 14.2 Casos de teste

| ID | Cenário | Dado / Quando / Então | Tipo | Requisito |
| --- | --- | --- | --- | --- |
| TC-01 | Comissão padrão | Dado 6 × 250.000 Kz e 2 bancos, quando liquida, então o beneficiário recebe 1.485.000,00, a Kixi 10.500,00 e cada banco 2.250,00 | Unitário | RF-LIQ-03 |
| TC-02 | Conservação do valor | Para quaisquer n de 2 a 6, contribuição e n.º de bancos, líquido + Kixi + soma dos bancos = cabeça, ao cêntimo | Propriedade | RF-RAZ-01 |
| TC-03 | Limite por nível | Dado salário 850.000 e compromisso 200.000, quando pede uma terciária de 100.000, então é recusada (300.000 > 255.000); numa secundária de 100.000 é aceite (≤ 340.000) | Unitário | RF-CAN-02 |
| TC-04 | Compromisso entre bancos | Dado um utilizador com participações nos bancos A e B, quando calcula a capacidade, então soma ambas | Integração | RF-CAN-02 |
| TC-05 | Candidaturas simultâneas | Dadas 2 candidaturas em paralelo que juntas excedem a capacidade, então só uma é aceite | Integração (concorrência) | RF-CAN-03 |
| TC-06 | Última vaga | Dados 2 utilizadores a pedir a última vaga ao mesmo tempo, então só um a obtém | Integração (concorrência) | RF-CAN-03 |
| TC-07 | Expiração | Dada candidatura sem resposta do banco em 2 dias úteis, então expira e liberta vaga e capacidade | Integração | RF-CAN-05 |
| TC-08 | Ordem reproduzível | Dadas preferências em conflito e semente fixa, quando atribui 2 vezes, então o resultado é igual e fica auditado | Unitário | RF-ORD-01 |
| TC-09 | Ficheiro reimportado | Dado um retorno já processado, quando é importado de novo, então não cria lançamentos | Integração | RF-LIQ-06 |
| TC-10 | Ficheiro inválido | Dado ficheiro com assinatura ou esquema inválido, então é rejeitado inteiro e gera alerta | Integração | RF-BAN-03 |
| TC-11 | Contribuição em falta | Dada 1 contribuição não creditada em D0, então o pagamento fica suspenso, abre exceção e alerta o banco e o Financeiro | Ciclo simulado | RF-LIQ-05 |
| TC-12 | Quatro olhos | Dado um lote criado pelo utilizador X, quando X tenta aprová-lo, então é recusado; sem aprovação o lote não sai | API | RF-LIQ-04 |
| TC-13 | Razão imutável | Quando se tenta UPDATE ou DELETE num lançamento, então a base de dados recusa | Integração | RF-RAZ-02 |
| TC-14 | Balancete | Dado um desequilíbrio injetado, então o alerta dispara em < 5 min | Integração | RF-RAZ-05 |
| TC-15 | Taxa anual | Dado o aniversário da ativação, então a taxa entra no lote; se falhar, bloqueia novas candidaturas | Ciclo simulado | RF-FAT-01 |
| TC-16 | Kixikila completa | Dados 6 participantes, 2 bancos e 6 ciclos com relógio simulado, então cada um recebe 1 cabeça líquida e o FLG termina a zero | Ciclo simulado | LIQ, RAZ |
| TC-17 | Isolamento entre bancos | Quando o analista do banco A pede um cliente do banco B, então recebe 404 | API (segurança) | RF-BKO-01 |
| TC-18 | Força bruta | Após 5 logins falhados a conta bloqueia; pedidos de OTP acima do limite recebem 429 | API (segurança) | RF-AUT-05 |
| TC-19 | 2FA de operadores | Operador sem 2FA configurado não consegue entrar | E2E | RF-BKO-07 |
| TC-20 | Desistência tardia | Quando o participante desiste depois de definida a ordem, então é recusado | API | RF-CAN-06 |
| TC-21 | Feriado | Dado D0 num feriado, então a liquidação passa para o dia útil seguinte | Unitário | Regra 6.2 |
| TC-22 | Lote mensal | 20.000 instruções geradas e reconciliadas em < 15 min | Desempenho | RNF-02 |
| TC-23 | Carga da API | 500 utilizadores simultâneos com p95 dentro do RNF-01 | Desempenho | RNF-03 |
| TC-24 | Rede fraca | Em 3G simulado, o ecrã principal carrega com < 300 KB | E2E | RNF-16 |
| TC-25 | Restauro | Restauro de backup em staging concluído em ≤ 4 h, com perda ≤ 5 min | Recuperação | RNF-05 |

## 15. Plano de entrega

A construção leva 7 sprints de 2 semanas. Com 6 semanas de homologação, o piloto arranca na semana 21. O caminho crítico é o banco: o formato dos ficheiros tem de estar acordado até à semana 4 para o sprint 4 (liquidação) não parar.

```mermaid
gantt
    title Go-live do piloto no fim da semana 20
    dateFormat X
    axisFormat %s
    section Preparação
    Descoberta e acordo com o banco      :0, 4
    Marco - banco e formato dos ficheiros :milestone, 4, 0
    section Construção
    S0 infraestrutura, CI/CD, login      :0, 2
    S1 registo e validação bancária      :2, 4
    S2 mercado, candidaturas, limites    :4, 6
    S3 portal do banco, ordem            :6, 8
    S4 razão, CLKC, gateway              :8, 10
    S5 carteira, notificações, taxa      :10, 12
    S6 desempenho, segurança, pentest    :12, 14
    Marco - code freeze                  :milestone, 14, 0
    section Homologação e piloto
    Homologação com o banco (UAT)        :14, 20
    Marco - go-live do piloto            :milestone, 20, 0
    Piloto - 3 ciclos mensais            :20, 34
    Marco - avaliação do piloto          :milestone, 34, 0
```

Eixo em semanas a contar do arranque.

| Perfil | Dedicação | Responsabilidade principal |
| --- | --- | --- |
| Tech lead / backend sénior | 100% | Arquitetura, razão, liquidação, gateway |
| Programador Flutter | 100% | As 3 apps e o pacote kixi\_ui |
| Programador backend / full-stack | 100% | Módulos de negócio, API, testes |
| QA | 50% | Plano de testes, E2E, UAT com o banco |
| DevOps / segurança | 50% | Infraestrutura, CI/CD, observabilidade, hardening |
| Designer | 25% | Ecrãs e design system |
| Gestor de produto (equipa Kixi) | 50% | Decisões da secção 16, relação com o banco |

Cada sprint termina com uma demonstração em staging. A definição de pronto inclui testes, revisão de código, documentação da API e auditoria das ações novas.

## 16. Questões fechadas

Fechadas a 30/11/2026. As 4 primeiras desbloqueiam a liquidação (sprint 4). Onde a decisão depende de terceiros, a coluna “Validar com” diz quem tem de a confirmar; até lá, o sistema usa a decisão como parâmetro.

| # | Questão | Decisão | Validar com |
| --- | --- | --- | --- |
| 1 | Incumprimento | O banco do participante cobre: pelo convénio, credita o FLG até D0 quer o cliente pague quer não, e recupera o valor no salário, fora da plataforma (a apresentação já diz que os bancos disponibilizam os recursos para o FLG). Sem fundo de reserva no MVP. Exposição máxima numa kixikila de 6 × 250.000 Kz: 2.250.000 Kz no 3.º mês | Banco piloto (pode tratar a exposição como crédito, com provisões e reporte à CIRC) |
| 2 | Banco piloto e canal | Ficheiros em lote por SFTP com PGP. Formato preferido ISO 20022 (pain.008 para débitos, pain.001 para pagamentos, camt.054 para retorno); se o banco não o suportar, CSV com cabeçalho e trailer. EMIS só com vários bancos | Banco piloto (a escolher pela Kixi) |
| 3 | Custódia do FLG | O banco de custódia é o banco piloto, para os fluxos ficarem dentro do mesmo banco. Conta segregada (conta de clientes ou escrow) em nome da Kixi, movimentada só por instruções que o banco executa | Jurista e BNA (Lei 40/20, Lei 14/21; ponderar o sandbox regulatório) |
| 4 | Datas | Um D0 por banco, igual para todas as kixikilas: D-salário + 2 dias úteis. Primeiro D0 = primeiro dia de liquidação igual ou posterior à data de início | Banco piloto (dia de salários) |
| 5 | Taxa anual | 1.000 Kz por utilizador e por ano, IVA incluído (a “última decisão” do inquérito) | — |
| 6 | Limites por nível | Terciário 30%, secundário 40%, primário 50% (ordem do inquérito). Aplica-se o limite mais restritivo entre os níveis do utilizador (regra 6.3). Faixas de contribuição iniciais: terciário 10.000 a 100.000 Kz; secundário 100.001 a 500.000 Kz; primário 500.001 a 2.000.000 Kz | Banco piloto (compatibilidade com a sua taxa de esforço) |
| 7 | Ordem de recebimento | Sorteio auditável com compromisso e revelação (regra 6.4, como implementado no S3). Sem ordem de inscrição nem leilão de posições | — |
| 8 | Duração | Igual ao n.º de participantes, com 1 recebimento por mês | — |
| 9 | Bancos envolvidos | Os bancos distintos dos participantes, em partes iguais. Os cêntimos sobrantes vão para o banco com mais participantes e, em empate, para o banco criador | — |
| 10 | Impostos | IVA a 14% incluído no 1% e nos 1.000 Kz; a receita líquida da Kixi fica em cerca de 0,61% da cabeça. O razão ganha a conta “IVA a pagar”. Cada comissão e cada taxa anual exigem fatura por software certificado pela AGT (fora do âmbito atual; a planear) | Fiscalista (também o Imposto do Selo) |
| 11 | Custos de transação | Débitos e transferências dentro do banco a custo zero, suportados pelo banco no convénio; a Kixi suporta os SMS. Parâmetros de custo a zero | Banco piloto |
| 12 | Dados pessoais | Produção alojada em Angola. Notificação e pedido de autorização à APD já (dados de crédito e solvabilidade). O IP é tratado como dado pessoal, com retenção definida | Jurista ou DPO |
| 13 | Substituição | Antes do sorteio, a vaga reabre e a kixikila volta a “Publicada”. Depois do sorteio e antes da ativação, o substituto fica com a posição de quem saiu, sem novo sorteio; sem substituto até ao prazo dos mandatos, o operador adia uma vez e depois cancela. Depois da ativação, ninguém sai | — |
