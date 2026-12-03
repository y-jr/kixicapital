# Kixi Capital — backend

Monólito modular em FastAPI (secção 9 de [`docs/requisitos-mvp.md`](../docs/requisitos-mvp.md)).
Um só código, três processos — `kixi-api`, `kixi-worker`, `kixi-scheduler` — mais o
`kixi-bank-gateway`, que corre isolado e só fala com o resto por fila.

## Arranque local

```bash
python -m venv .venv
.venv/Scripts/python -m pip install --require-hashes -r requirements/dev.txt -r requirements/build.txt
.venv/Scripts/python -m pip install --no-deps --no-build-isolation -e .
cp .env.example .env
docker compose -f ../docker-compose.yml up -d postgres redis minio
.venv/Scripts/alembic upgrade head
.venv/Scripts/uvicorn kixi.main:app --reload
```

API em http://localhost:8000/docs.

## Dependências (locks com hashes)

O `pyproject.toml` declara intervalos; o que se instala na CI e nas imagens é sempre um lock de
`requirements/`, com `pip install --require-hashes` (revisão de segurança S6, M4):

| Lock | Onde |
| --- | --- |
| `requirements/dev.txt` | CI e desenvolvimento (base + `dev` + `gateway`) |
| `requirements/app.txt` | imagem `app` (api, worker, scheduler) |
| `requirements/gateway.txt` | imagem `gateway` |
| `requirements/build.txt` | hatchling e editables, para instalar o projeto sem isolamento de build |

Para mudar uma dependência: editar o `pyproject.toml` e correr, a partir da raiz,
`back/requirements/atualizar.sh` (só precisa de Docker; mantém as versões já fixadas).
Para subir versões: `--upgrade` (tudo) ou `--upgrade-package <nome>`. Depois: testes,
`pip-audit --require-hashes --disable-pip -r back/requirements/app.txt` (e `gateway.txt`) e o
workflow `seguranca` (Trivy). Fazer commit dos 4 locks juntos.

## Qualidade

```bash
.venv/Scripts/python -m pytest              # unitários + smoke
.venv/Scripts/python -m pytest -m integration  # precisa de Docker (Testcontainers)
.venv/Scripts/ruff check src tests
.venv/Scripts/lint-imports                  # fronteiras entre módulos
.venv/Scripts/mypy src
```

## Estrutura

```
src/kixi/
  config.py            variáveis KIXI_*
  main.py              create_app(): routers de todos os módulos em /api/v1
  modelos.py           regista todos os modelos para o Alembic
  core/                db, money (cêntimos), errors (RFC 9457), security (JWT, Argon2, RBAC)
  modules/<módulo>/
    api.py             endpoints (contrato da secção 11)
    service.py         ÚNICA interface usada por outros módulos
    models.py          tabelas SQLAlchemy (FKs por nome de tabela, sem importar outros módulos)
    domain.py          regras puras, sem FastAPI/SQLAlchemy — testadas com Hypothesis
  workers/             Celery (worker + beat)
src/kixi_bank_gateway/ formato dos ficheiros, adaptadores SFTP/PGP, worker da fila "gateway"
tests/unit/            TC-01, 02, 03, 08, 10, 21 e invariantes do razão
migrations/            Alembic (ver migrations/versions/README.md para os triggers do razão)
```

## Estado

| Já implementado e testado | Por implementar (devolve 501) |
| --- | --- |
| Cálculo da liquidação e comissão (`liquidacao/domain.py`) | Casos de uso de cada `service.py` |
| Lançamentos de um ciclo (`liquidacao/lancamentos.py`) | Persistência e migração inicial |
| Razão: transações equilibradas, estorno, saldos | Tarefas agendadas (`workers/tarefas.py`) |
| Elegibilidade por nível e motivos de recusa | Adaptador SFTP/PGP |
| Sorteio auditável da ordem de recebimento | 2FA, OTP, cifragem por campo |
| Calendário de dias úteis | |
| Formato e validação de ficheiros bancários | |
