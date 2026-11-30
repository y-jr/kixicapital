# Rastreabilidade RF → código → testes

Atualizar sempre que um requisito é implementado ou alterado. Estado: **feito** (código + teste),
**parcial** (domínio feito, falta persistência/API), **esqueleto** (endpoint/ecrã devolve "por implementar").

| Requisito | Backend | Frontend | Testes | Estado |
| --- | --- | --- | --- | --- |
| RF-AUT-01, 02, 06 (registo, verificação, consentimentos) | `modules/identidade/service.py` (`registar`, `verificar_telefone`, `verificar_email`), `domain.py`, `otp.py`; `POST /auth/registo`, `/auth/otp/verificar`, `/auth/otp/reenviar`, `/auth/email/verificar`; migração 0003 | `kixi_app/features/auth` (`registo_pagina.dart` 04–05, `codigo_pagina.dart` 03, `verificar_email_pagina.dart` sem mockup), `kixi_core` (`ServicoAutenticacao`); `GET /bancos` | `tests/integration/test_registo_api.py`, `tests/unit/test_identidade_domain.py` (sem TC na secção 14), `kixi_app/test/auth_test.dart` | feito |
| RF-AUT-03, 05 (login 2FA por SMS, bloqueio) | `service.py` (`iniciar_login`, `concluir_login`); `POST /auth/login`, `/auth/2fa` | `kixi_app/features/auth` (`boas_vindas_pagina.dart` 01, `entrar_pagina.dart` 02, `codigo_pagina.dart` 03), `router.dart` (redirecionamento sem sessão) | `tests/integration/test_login_api.py` (TC-18), `kixi_app/test/auth_test.dart`, `app_test.dart`, `kixi_core/test/autenticacao_test.dart` | feito |
| RF-AUT-04 (recuperação) | `service.py` (`pedir_recuperacao`, `concluir_recuperacao`); `POST /auth/recuperar`, `/auth/recuperar/concluir` | `kixi_app/features/auth/recuperar_pagina.dart` (sem mockup) + ecrã 03 | `test_login_api.py` (sem TC), `kixi_app/test/auth_test.dart` | feito |
| RF-AUT-07 (biometria) | — | `kixi_app` | — | por fazer |
| RNF-07 (cifra por campo) | `core/cifra.py` (AES-256-GCM com AAD, HMAC-SHA256 para pesquisa) | — | `tests/unit/test_cifra.py`, `test_registo_api.py` | feito |
| RNF-08 (sessão) | `core/security.py` (JWT 15 min), `service.py` (refresh opaco com rotação e deteção de reutilização), tabela `sessao`; `POST /auth/refresh`, `/auth/sair` | — | `test_login_api.py` | feito |
| RNF-09 (limites) | `core/redis_cliente.py` (`limitar`, atómico), limite por IP em todos os POST de `/auth`, limites de registo, login e recuperação, quotas de OTP por finalidade, falhas de OTP por pessoa em 24 h | — | `test_registo_api.py`, `test_login_api.py` (TC-18) | feito |
| RF-ONB-01 (pedido de validação) | `identidade/service.py` (`_garantir_pedido_validacao`, depois do telefone verificado), `onboarding/service.py` (`criar_pedido`, prazo em dias úteis); migração 0004 | — | `tests/integration/test_validacao_api.py` (sem TC na secção 14) | feito |
| RF-ONB-02, 03 (decisão do banco, salário como fonte única) | `onboarding/service.py` (`decidir`, `salario_validado_vigente`); `POST /banco/validacoes/{id}/decisao`; CHECKs e decisão imutável (0004) | `kixi_banco/features/validacoes/validacao_detalhe_pagina.dart` (B04) | `test_validacao_api.py`, `kixi_banco/test/validacoes_test.dart` | feito |
| RF-ONB-04 (validade de 12 meses, revalidação) | `onboarding/service.py` (`estado_efetivo`, `pedir_revalidacao`); `POST /banco/validacoes/{id}/revalidar` | B04 ("Pedir revalidação") | `test_validacao_api.py` | parcial (falta o pedido automático antes de expirar, um job do S5) |
| RF-ONB-05 (o participante vê o estado) | `GET /me` (`identidade/api.py`) | `kixi_app/features/onboarding` (06; rejeitada e expirada sem mockup), `perfil_pagina.dart` (16) | `test_validacao_api.py`, `kixi_app/test/app_test.dart` | feito |
| RF-MKT-01 a 06 | `modules/mercado/api.py` | `kixi_app/features/mercado`, `kixi_backoffice/features/kixikilas` | — | esqueleto |
| RF-CAN-02 (elegibilidade) | `modules/elegibilidade/domain.py` | — | `tests/unit/test_elegibilidade.py` (TC-03) | parcial (o salário vem de `onboarding.service.salario_validado_vigente`; falta ligar no S2) |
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
| RF-BKO-01 (validações) | `onboarding/api.py` (`GET /banco/validacoes` paginado e mascarado, `GET /banco/validacoes/{id}` com dados completos só enquanto o pedido está pendente, auditado e limitado) | `kixi_banco/features/validacoes` (B03, B04) | `test_validacao_api.py` (TC-17), `kixi_banco/test/validacoes_test.dart` | feito (as candidaturas, B05–B06, são do S2/S3) |
| RF-BKO-02, 04, 05 | vários `api.py` | `kixi_banco`, `kixi_backoffice` | — | esqueleto |
| RF-BKO-07 (2FA dos operadores) | `service.py` (`login_operador`, `criar_operador`), `kixi/cli.py`; `POST /auth/operador/login` | `kixi_banco/features/auth/entrar_pagina.dart` (B01), `router.dart` | `test_login_api.py` (TC-19), `kixi_banco/test/app_test.dart` (TC-19) | parcial (falta a gestão de operadores no backoffice e o login do `kixi_backoffice`) |
| RF-BKO-03 (parâmetros versionados) | `modules/parametros/models.py`, migração 0001 (nasce por aprovar, só a aprovação a altera, depois imutável; `ck_parametro_quatro_olhos`) | `kixi_backoffice/features/parametros` | `tests/integration/test_auditoria_parametros_bd.py` | parcial (falta API e fluxo de aprovação) |
| RF-BKO-06 (auditoria) | `modules/auditoria/models.py`, `service.py` (`com_acao`, `registar_evento`); `core/contexto.py` (ator, IP, `X-Request-ID`); `core/db.py` (`SessaoKixi`); migração 0001 (só de acrescento) e 0002 (trigger `kixi_auditar` em todas as tabelas, na mesma transação, dados pessoais `[omitido]`) | `kixi_backoffice/features/auditoria` | `tests/integration/test_auditoria_transversal.py`, `test_auditoria_parametros_bd.py`, `tests/unit/test_contexto.py` (sem TC na secção 14) | parcial (falta `GET /admin/auditoria` e ecrã O09) |
| RNF-12 (100% das escritas auditadas) | migração 0002: trigger de auditoria em todas as tabelas | — | `test_auditoria_transversal.py` (verifica que nenhuma tabela fica sem trigger) | feito |
| RNF-12 (só de acrescento) | migração 0001: triggers em `conta_razao`, `transacao_razao`, `lancamento`, `auditoria` | — | `tests/integration/` | feito |
| Esquema e ids (secção 10) | `core/db.py` (UUIDv7, convenção de nomes), `migrations/env.py` (`TABELAS_MIGRADAS`) | — | `tests/unit/test_uuid7.py`, `tests/integration/test_migracoes.py` | parcial (tabelas do S0 e `validacao_bancaria`, do S1) |
| Regra 6.2 (dias úteis) | `modules/liquidacao/calendario.py` | — | TC-21 | parcial |
