# Mockups do MVP

38 ecrãs com dados fictícios mas coerentes com as regras da secção 6 dos requisitos.

- Figma: [Kixi Capital — Mockups do MVP](https://www.figma.com/design/n4kIIuXKzxVMOyHxjDzwVD)
  (3 páginas: App do participante, Portal do Banco, Backoffice; uma secção por fluxo)
- HTML local: `1-participante.html`, `2-banco.html`, `3-backoffice.html` (abrir no browser)

| Conjunto | Ecrãs | Tipos |
| --- | --- | --- |
| App do participante | 00 fundamentos + 01–18 mobile (390×844) + 19 web (1440×900) | boas-vindas, formulários, OTP, estados de espera e sucesso, lista, detalhe, folha inferior, diálogo de erro, estado vazio e sem ligação, linha do tempo |
| Portal do Banco | B01–B08 (1440×900) | login com 2FA, painel, filas em tabela, decisão com painel lateral, diálogo de rejeição, ciclos e falhas |
| Backoffice | O01–O10 (1440×900) | painel com gráfico, lista, formulário com pré-visualização, detalhe com sorteio, lotes, aprovação com 2FA, exceções, balancete, auditoria, parâmetros versionados |

## Alterar

Os ficheiros HTML são gerados. Editar `src/*.html` (ecrãs) e `src/kixi.css` (estilos), depois:

```bash
python docs/mockups/src/construir.py
```

Para voltar a enviar ao Figma, usar `html_to_figma` com o seletor `.ecra` (até 20 ecrãs por envio).
O plano Starter do Figma permite no máximo 3 páginas por ficheiro.
