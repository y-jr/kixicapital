# Mockups do MVP

São 40 ecrãs. Usam a identidade visual extraída de `KIXI CAPITA 1.1.pdf` ([../identidade/README.md](../identidade/README.md)) e dados fictícios coerentes com as regras da secção 6 dos requisitos.

## Figma

Ficheiro: [Kixi Capital — Mockups do MVP](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD).

Tem 10 quadros, um por fluxo, e a secção “Marca · componentes”. Essa secção tem o logótipo em componentes:
- horizontal: positivo, negativo e branco;
- símbolo: positivo e negativo;
- vertical;
- ícone da app.

| Quadro | Ecrãs | Nó |
| --- | --- | --- |
| Identidade visual | 00 · Identidade, 00 · Componentes | [55:2](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD?node-id=55-2) |
| App do participante — Acesso e registo | 01–06 | [51:2](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD?node-id=51-2) |
| App do participante — Mercado e candidatura | 07–10, 17, 18 | [52:2](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD?node-id=52-2) |
| App do participante — Carteira, ordens e conta | 11–16 | [53:2](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD?node-id=53-2) |
| App do participante — Versão web | 19–20 | [54:2](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD?node-id=54-2) |
| Portal do Banco — Acesso, painel e validação de clientes | B01–B04 | [56:2](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD?node-id=56-2) |
| Portal do Banco — Candidaturas e ciclos | B05–B08 | [57:2](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD?node-id=57-2) |
| Backoffice — Operações e kixikilas | O01–O04 | [58:2](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD?node-id=58-2) |
| Backoffice — Liquidação | O05–O07 | [59:2](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD?node-id=59-2) |
| Backoffice — Controlo financeiro | O08–O10 | [60:2](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD?node-id=60-2) |

**Páginas:**

| Página | Conteúdo |
| --- | --- |
| 01 · Identidade e app do participante | “Marca · componentes”, Identidade visual e os 4 quadros do participante |
| 02 · Portal do Banco | 56:2 e 57:2 |
| 03 · Backoffice | 58:2, 59:2 e 60:2 |

Nos ecrãs, o logótipo entra como vetor achatado e não como instância. Para trocar por instâncias, usa os componentes da secção “Marca · componentes”.

## HTML local

Abre os ficheiros no browser.

| Ficheiro | Ecrãs | Tipos |
| --- | --- | --- |
| `0-identidade.html` | 00 · Identidade visual (1440 × 1290), 00 · Componentes (1440 × 1020) | Folha de identidade: logótipo, cor, tipografia e motivos. Biblioteca de componentes |
| `1-participante.html` | 01–18 em telemóvel (390 × 844), 19–20 em web (1440 × 900) | Boas-vindas com hero da marca, formulários, OTP, estados de espera e sucesso, mercado, detalhe, folha inferior, diálogo de erro, estado vazio e sem ligação, carteira, calendário |
| `2-banco.html` | B01–B08 (1440 × 900) | Entrada com 2FA e painel da marca, painel, filas em tabela, decisão com painel lateral, diálogo de rejeição, ciclos e falhas |
| `3-backoffice.html` | O01–O10 (1440 × 900) | Painel com gráfico, lista, formulário com pré-visualização, ordem sorteada com separadores numerados, lotes, aprovação com 2FA, exceções, balancete, auditoria, parâmetros versionados |

Os ecrãs usam Plus Jakarta Sans. O browser carrega-a de `front/packages/kixi_ui/fonts/` por `@font-face`, por isso abre os HTML a partir do repositório.

## Alterar

Os HTML de `docs/mockups/` e `docs/mockups/figma/` são gerados. Edita estes ficheiros:
- `src/*.html`: ecrãs. Os marcadores estão descritos no topo de `src/construir.py`.
- `src/kixi.css`: tokens e componentes.

Depois corre:

```bash
python docs/mockups/src/construir.py
```

O script gera dois conjuntos de ficheiros:
- **Pré-visualização** (`<modelo>.html`): logótipos em SVG inline.
- **Importação no Figma** (`figma/A-participante.html` e `figma/B-identidade-banco-backoffice.html`): ecrãs agrupados em quadros `.quadro-fluxo`.

Para enviar ao Figma, usa o `html_to_figma` com o seletor `.quadro-fluxo`. O conversor tem limitações que a geração já contorna:

| Limitação do conversor | Como é contornada |
| --- | --- |
| Ignora a escala do `viewBox` | Os ícones já vêm no tamanho final e os logótipos vêm achatados por `src/achatar_svg.py` |
| Deforma gradientes em `userSpaceOnUse` | `achatar_svg.py` também os converte |
| Não suporta `clip-path` | Os motivos vêm em SVG |

O plano Starter do Figma permite no máximo 3 páginas por ficheiro.

A versão anterior, sem a identidade do PDF, está no primeiro commit (`96ae49e`).
