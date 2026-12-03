# ADR 0002 — Módulo `carteira`, só de leitura

- Estado: proposto (S5)
- Data: 2026-12-01

## Contexto

A carteira do participante (RF-CAR-01 a 03, ecrãs 11 e 20) junta dados de seis módulos: as
participações (candidaturas), as kixikilas (mercado), as contribuições e os pagamentos
(liquidação), as taxas (faturação), o salário validado (onboarding) e os limites
(elegibilidade). A tabela de módulos da secção 9.2 não lhe dá um dono: o esqueleto do
`GET /me/movimentos` estava em `razao/api.py`, mas o razão não conhece participações nem
taxas, e pô-lo a depender das candidaturas invertia as dependências (a CLKC usa o razão).

## Decisão

- Um módulo novo, `kixi.modules.carteira`, com `api.py` e `service.py` e **sem tabelas nem
  `models.py`**: só compõe o que os `service.py` dos outros módulos já expõem.
- As consultas às tabelas da CLKC ficam em `liquidacao/service.py` (`contribuicoes_creditadas`,
  `pagamentos_confirmados`, `ciclos_das_kixikilas`); a carteira nunca lê tabelas alheias.
- Tudo filtrado pelo participante do token; a API não recebe ids de outras pessoas (IDOR).
- `GET /me/movimentos` sai de `razao/api.py` para `carteira/api.py`; `GET /me/carteira` é novo.

## Consequências

- Nenhum módulo depende da carteira; ela pode mudar ou sair sem tocar no dinheiro.
- A secção 9.2 dos requisitos deve ganhar a linha `carteira | Carteira e movimentos do
  participante (só leitura) | CAR` (a confirmar pela equipa).
