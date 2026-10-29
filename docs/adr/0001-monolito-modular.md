# ADR 0001 — Monólito modular em FastAPI com gateway bancário isolado

- Estado: aceite
- Data: 2026-10-29

## Contexto

O MVP tem uma equipa de 2 a 3 programadores de backend e cerca de 20.000 utilizadores no primeiro ano
(~3.400 kixikilas, ~20.000 contribuições por mês). O risco está na correção financeira e na integração
com o banco, não na escala.

## Decisão

- Um só código Python (`back/src/kixi`) com módulos de fronteiras rígidas, implantado como 3 processos:
  `kixi-api` (FastAPI), `kixi-worker` (Celery) e `kixi-scheduler` (Celery Beat).
- O `kixi_bank_gateway` é um pacote e um processo à parte, numa zona de rede isolada, porque tem
  credenciais e ligações próprias a cada banco. Comunica só por fila.
- Fronteiras verificadas no CI com `import-linter` (ver `back/pyproject.toml`).

## Consequências

- Transações ACID simples entre módulos (ex.: candidatura + reserva de capacidade numa só transação).
- Um módulo pode ser extraído para serviço próprio mais tarde, porque já só é usado pelo seu `service.py`.
- Microserviços ficam fora de questão até haver mais bancos e equipas; revisitar quando entrar o segundo banco.
