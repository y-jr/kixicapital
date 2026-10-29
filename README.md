# Kixi Capital

Kixikila digital, validada pelos bancos: grupos de até 6 participantes, contribuição mensal por débito
autorizado e pagamento da cabeça com 1% de comissão descontado na liquidação.

- Requisitos do MVP: [`docs/requisitos-mvp.md`](docs/requisitos-mvp.md)
  ([versão online editável](https://claude.ai/artifact/CGxcjjJrFdBa37nvbZBan4))
- Backend (FastAPI): [`back/README.md`](back/README.md)
- Frontend (Flutter): [`front/README.md`](front/README.md)
- Decisões de arquitetura: [`docs/adr/`](docs/adr/)
- Rastreabilidade RF → código → testes: [`docs/rastreabilidade.md`](docs/rastreabilidade.md)

## Arranque rápido

```bash
docker compose up -d postgres redis minio sftp-banco mailpit
cd back && python -m venv .venv && .venv/Scripts/python -m pip install -e ".[dev,gateway]"
.venv/Scripts/uvicorn kixi.main:app --reload           # http://localhost:8000/docs
cd ../front && flutter pub get && dart run melos run:app
```
