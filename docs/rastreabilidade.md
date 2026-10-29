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
| RF-RAZ-01, 02 (domínio) | `modules/razao/domain.py` | — | `tests/unit/test_razao_calendario_formato.py` | parcial |
| RF-RAZ-03 | `core/money.py` | `kixi_ui/formatos.dart` | ambos | feito |
| RF-RAZ-04, 05 | `modules/razao/api.py`, `workers/tarefas.py` | `kixi_backoffice/features/razao` | — | esqueleto |
| RF-BAN-01 a 04 | `kixi_bank_gateway/formato.py`, `adaptadores.py` | — | TC-10 | parcial |
| RF-FAT-01, 02 | `workers/tarefas.py` | — | — | esqueleto |
| RF-CAR-01 a 04 | `modules/elegibilidade/api.py`, `razao/api.py` | `kixi_app/features/carteira`, `ordens` | — | esqueleto |
| RF-NOT-01 a 03 | `modules/notificacoes` | `kixi_app/features/perfil` | — | por fazer |
| RF-BKO-01 a 07 | vários `api.py` | `kixi_banco`, `kixi_backoffice` | — | esqueleto |
| Regra 6.2 (dias úteis) | `modules/liquidacao/calendario.py` | — | TC-21 | parcial |
