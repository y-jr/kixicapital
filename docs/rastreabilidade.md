# Rastreabilidade RF → código → testes

Atualizar sempre que um requisito é implementado ou alterado. Estado: **feito** (código + teste),
**parcial** (domínio feito, falta persistência/API), **esqueleto** (endpoint/ecrã devolve "por implementar").

| Requisito | Backend | Frontend | Testes | Estado |
| --- | --- | --- | --- | --- |
| RF-AUT-01 a 07 | `modules/identidade/api.py` | `kixi_app/features/auth` | — | esqueleto |
| RF-ONB-01 a 05 | `modules/onboarding/api.py` | `kixi_banco/features/validacoes` | — | esqueleto |
| RF-MKT-01 a 06 | `modules/mercado/api.py` | `kixi_app/features/mercado`, `kixi_backoffice/features/kixikilas` | — | esqueleto |
| RF-CAN-02 (elegibilidade) | `modules/elegibilidade/domain.py` | — | `tests/unit/test_elegibilidade.py` (TC-03) | parcial |
| RF-CAN-01, 03 a 07 | `modules/candidaturas/api.py` | `kixi_app/features/ordens`, `kixi_banco/features/candidaturas` | — | esqueleto |
| RF-ORD-01 (sorteio) | `modules/candidaturas/ordem.py` | — | `tests/unit/test_ordem.py` (TC-08) | parcial |
| RF-ORD-02 a 04 | — | — | — | por fazer |
| RF-LIQ-03 (cálculo) | `modules/liquidacao/domain.py`, `lancamentos.py` | — | `tests/unit/test_liquidacao.py` (TC-01, TC-02) | parcial |
| RF-LIQ-01, 02, 04 a 07 | `modules/liquidacao/api.py`, `workers/tarefas.py` | `kixi_backoffice/features/lotes`, `excecoes` | — | esqueleto |
| RF-RAZ-01, 02 | `modules/razao/domain.py`, `models.py`, `migrations/versions/0001_esquema_inicial.py` (triggers: só de acrescento, soma zero diferida, transação fechada por `criada_xid`, `search_path` fixo) | — | `tests/unit/test_razao_calendario_formato.py`, `tests/integration/test_razao_bd.py` (TC-13) | parcial (falta `razao/service.py`) |
| RF-RAZ-03 | `core/money.py` | `kixi_ui/formatos.dart` | ambos | feito |
| RF-RAZ-04, 05 | `modules/razao/api.py`, `workers/tarefas.py` | `kixi_backoffice/features/razao` | — | esqueleto |
| RF-BAN-01 a 04 | `kixi_bank_gateway/formato.py`, `adaptadores.py` | — | TC-10 | parcial |
| RF-FAT-01, 02 | `workers/tarefas.py` | — | — | esqueleto |
| RF-CAR-01 a 04 | `modules/elegibilidade/api.py`, `razao/api.py` | `kixi_app/features/carteira`, `ordens` | — | esqueleto |
| RF-NOT-01 a 03 | `modules/notificacoes` | `kixi_app/features/perfil` | — | por fazer |
| RF-BKO-01, 02, 04, 05, 07 | vários `api.py` | `kixi_banco`, `kixi_backoffice` | — | esqueleto |
| RF-BKO-03 (parâmetros versionados) | `modules/parametros/models.py`, migração 0001 (nasce por aprovar, só a aprovação a altera, depois imutável; `ck_parametro_quatro_olhos`) | `kixi_backoffice/features/parametros` | `tests/integration/test_auditoria_parametros_bd.py` | parcial (falta API e fluxo de aprovação) |
| RF-BKO-06 (auditoria) | `modules/auditoria/models.py`, `service.py` (`com_acao`, `registar_evento`); `core/contexto.py` (ator, IP, `X-Request-ID`); `core/db.py` (`SessaoKixi`); migração 0001 (só de acrescento) e 0002 (trigger `kixi_auditar` em todas as tabelas, na mesma transação, dados pessoais `[omitido]`) | `kixi_backoffice/features/auditoria` | `tests/integration/test_auditoria_transversal.py`, `test_auditoria_parametros_bd.py`, `tests/unit/test_contexto.py` (sem TC na secção 14) | parcial (falta `GET /admin/auditoria` e ecrã O09) |
| RNF-12 (100% das escritas auditadas) | migração 0002: trigger de auditoria em todas as tabelas | — | `test_auditoria_transversal.py` (verifica que nenhuma tabela fica sem trigger) | feito |
| RNF-12 (só de acrescento) | migração 0001: triggers em `conta_razao`, `transacao_razao`, `lancamento`, `auditoria` | — | `tests/integration/` | feito |
| Esquema e ids (secção 10) | `core/db.py` (UUIDv7, convenção de nomes), `migrations/env.py` (`TABELAS_MIGRADAS`) | — | `tests/unit/test_uuid7.py`, `tests/integration/test_migracoes.py` | parcial (só as tabelas do S0) |
| Regra 6.2 (dias úteis) | `modules/liquidacao/calendario.py` | — | TC-21 | parcial |
