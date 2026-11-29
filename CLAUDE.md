# Kixi Capital — MVP

Plataforma que digitaliza a kixikila (poupança coletiva rotativa angolana) integrada com os bancos.
A fonte de verdade do produto é [`docs/requisitos-mvp.md`](docs/requisitos-mvp.md); a rastreabilidade
RF → código → testes está em [`docs/rastreabilidade.md`](docs/rastreabilidade.md).
Ponto de situação, mapa ecrã → RF → código e próximos passos: [`docs/contexto-desenvolvimento.md`](docs/contexto-desenvolvimento.md)
(ler no início de cada sessão).

## Mapa

| Pasta | O quê |
| --- | --- |
| `back/` | Python 3.12+, FastAPI, monólito modular (`src/kixi`) + gateway bancário isolado (`src/kixi_bank_gateway`) |
| `front/` | Flutter: pub workspace com `apps/kixi_app`, `apps/kixi_banco`, `apps/kixi_backoffice`, `packages/kixi_core`, `packages/kixi_ui` |
| `docs/` | Requisitos, ADRs, rastreabilidade |
| `docs/identidade/` | Identidade visual extraída de "KIXI CAPITA 1.1.pdf": logótipos SVG, paleta, tipografia, motivos |
| `docs/mockups/` | 40 ecrãs em HTML (`src/*.html` + `src/kixi.css`) — a especificação visual de cada ecrã |
| `.claude/agents/` | Agentes especializados do projeto (ver abaixo) |

## Comandos

```bash
# backend (a partir de back/)
.venv/Scripts/python -m pytest -q
.venv/Scripts/ruff check src tests
.venv/Scripts/lint-imports
# frontend (a partir de front/)
flutter analyze
dart run melos test
# infraestrutura local (a partir da raiz)
docker compose up -d postgres redis minio sftp-banco mailpit
```

## Regras que não se negociam

1. **Dinheiro em cêntimos inteiros** (`kixi.core.money`). Nunca `float`/`double`. Arredondamento meio para cima.
2. **Razão de dupla entrada**: cada transação soma zero, lançamentos imutáveis, correções só por estorno.
3. **Idempotência** em tudo o que mexe em dinheiro: `Idempotency-Key` na API, chave única por instrução,
   ficheiro identificado por SHA-256. Reexecutar um job nunca duplica movimentos.
4. **Fronteiras entre módulos**: um módulo só usa outro pelo seu `service.py`. `domain.py` não importa
   FastAPI, SQLAlchemy nem Celery. Verificado por `lint-imports`.
5. **O backend não fala com o banco**: só o `kixi_bank_gateway`, por fila.
6. **Quatro olhos** em publicar kixikilas, aprovar lotes e mudar parâmetros.
7. **Auditoria** de todas as escritas; nenhum dado pessoal (BI, NIF, n.º de conta) em logs ou em claro na BD.
8. **Parâmetros versionados**: percentagens, limites e taxas vêm de `parametros`, nunca escritos no código
   fora de `parametros/domain.py`.
9. **Posicionamento**: poupança coletiva rotativa, não investimento. Nada de "rendimento" ou "desempenho".
10. Cada alteração que implementa um RF atualiza `docs/rastreabilidade.md` e tem o teste (TC-xx) correspondente.
11. **Identidade visual**: cada ecrã Flutter segue o mockup correspondente em `docs/mockups/src/` e usa só
    `KixiCores`/`KixiGradientes`/`KixiTema` do `kixi_ui` (nada de cores soltas). Contraste WCAG 2.1 AA (RNF-17).
    O logótipo vem sempre de `docs/identidade/logos/` — nunca recriado com texto.

## Decisões em aberto

Estão na secção 16 dos requisitos. Não inventar respostas: usar o valor por omissão de
`parametros/domain.py`, marcar `# a confirmar` e avisar.

## Agentes

| Agente | Quando usar |
| --- | --- |
| `produto-requisitos` | Antes de implementar um RF: confirma âmbito, regras, critérios e atualiza a rastreabilidade |
| `backend-fastapi` | Endpoints, services, modelos, migrações nos módulos do `back/` |
| `razao-liquidacao` | Tudo o que toca em dinheiro: razão, CLKC, comissão, lotes, reconciliação, taxa anual |
| `gateway-bancario` | Formato de ficheiros, SFTP/PGP, adaptadores por banco, retornos |
| `flutter-frontend` | Ecrãs e lógica das 3 apps Flutter e dos pacotes partilhados |
| `qa-testes` | Escrever ou rever testes a partir dos casos TC-xx da secção 14 |
| `revisor-seguranca` | Rever alterações contra ASVS L2 / MASVS antes do merge (só leitura) |
| `devops-infra` | Docker, CI/CD, ambientes, observabilidade, backups |

Língua: português de Angola/Portugal no código de domínio, nos textos e nos commits.
