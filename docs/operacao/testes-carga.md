# Testes de carga e de rede fraca (TC-23, TC-24)

Guião para medir o RNF-01 (p95 < 400 ms nas leituras, < 800 ms nas escritas), o RNF-03
(500 utilizadores simultâneos sem degradar o RNF-01) e o RNF-16 (< 300 KB por ecrã depois da
primeira carga). Corre **antes de cada release** (secção 14.1), em **staging**: o número
oficial é o de staging, nunca o de um portátil.

| Caso | Ficheiros | Critério automático |
| --- | --- | --- |
| TC-23 | `back/scripts/carga/semente.py`, `back/scripts/carga/locustfile.py` (não são testes do pytest: ficam em `scripts/` e passam pelo Semgrep) | p95 leituras < 400 ms, escritas < 800 ms, 0 respostas 5xx e 0 inesperadas; o Locust sai com código 1 se falhar |
| TC-24 (API) | `back/tests/integration/test_tc24_tamanho_mercado.py` | respostas do ecrã 07 com 200 kixikilas < 300 KB transferidos (corre com `-m integration`, em cada PR) |
| TC-24 (web) | `perf/tc24_peso_web.py` | carga seguinte e navegação para o mercado < 300 KB; sai com código 1 se falhar |

## TC-23 — carga da API

### O que o teste faz

Cada utilizador virtual do Locust é um participante real (registado, telefone verificado,
validação bancária aprovada com salário de 850.000 Kz, sessão aberta) com a app aberta:

| Ação | Pedido | Peso |
| --- | --- | --- |
| Abrir o mercado (ecrã 07) | `GET /kixikilas` + `GET /me/capacidade` | 6 |
| Detalhe (08) | `GET /kixikilas/{id}` | 3 |
| Carteira (11) | `GET /me/carteira` | 3 |
| Movimentos (20) | `GET /me/movimentos` | 2 |
| Perfil | `GET /me` | 2 |
| Notificações (15) e sino | `GET /me/notificacoes`, `GET /me/notificacoes/nao-lidas` | 2 + 2 |
| Participações | `GET /me/participacoes` | 1 |
| Abrir uma notificação | `POST /me/notificacoes/{id}/lida` | 1 |
| Candidatar-se / desistir | `POST /kixikilas/{id}/candidaturas` com `Idempotency-Key` (20% repetem o pedido com a mesma chave e têm de receber a mesma candidatura); da vez seguinte, `DELETE /candidaturas/{id}` | 2 |

Pausa entre ações de 2 a 6 s (`KIXI_CARGA_PAUSA_MIN`/`_MAX`): com 500 utilizadores dá
~125 pedidos/s. Ao entrar, cada utilizador faz `GET /me`, abre o mercado e o sino.

Respostas de negócio previstas contam como corretas: 409 (sem vagas, já candidato, já
terminada), 422 (fora da capacidade), 404 numa desistência que já não existe e 429 do limite
por pessoa de candidaturas. Qualquer outra (401, 403, timeouts, ligação recusada) é
"inesperada" e chumba o teste, tal como qualquer 5xx.

### Limites por IP (RNF-09): porque não dão 429

Nada é desligado, nem na API nem no proxy, e não se usa `X-Forwarded-For`:

- **Semente.** O registo (10/h por IP), o login (20/min por IP) e os POST de `/auth` (60/min
  por IP) dariam 429 a partir de uma só máquina. A semente não passa pela rede: chama a app
  em processo (`httpx.ASGITransport`, como os testes de integração) com a BD e o Redis do
  ambiente, e cada participante usa um endereço próprio da gama de testes de desempenho
  198.18.0.0/15 (RFC 2544) no `scope["client"]` do ASGI. É o equivalente a 500 telemóveis
  diferentes, sem abrir nenhuma porta no proxy. Os códigos SMS ficam num mensageiro em
  memória: a semente não envia SMS nem e-mails.
- **Corrida.** Os endpoints exercidos não têm limite por IP; só as candidaturas têm limite por
  pessoa (20/h, `candidaturas_por_hora`) e o teste fica abaixo dele (16/h por utilizador).
- **Tokens.** O acesso dura 15 min (RNF-08) e o teste não faz refresh: com a rotação e a
  deteção de reutilização, dois utilizadores virtuais com o mesmo refresh token revogariam a
  sessão, e 500 refreshes de uma só máquina passariam o limite de `/auth`. Por isso
  `semente.py --renovar` renova todos os tokens (em processo, um endereço por participante)
  imediatamente antes da corrida, e o Locust recusa começar se os tokens expirarem antes do
  fim (`-t` ≤ ~14 min).

Alternativa recusada: confiar no `X-Forwarded-For` do gerador de carga. Exigiria pôr o IP do
gerador em `--forwarded-allow-ips`, isto é, mudar a configuração do sistema que se está a
medir, e qualquer engano nessa lista em produção deixaria um atacante falsificar o IP e
contornar o RNF-09.

### Preparar staging

1. Imagem igual à de produção (RNF-19), com o número de workers do Uvicorn de produção.
2. `KIXI_SMS_DRIVER=nenhum` no worker durante a semana do teste (as notificações do outbox
   da semente iriam para números fictícios) — ou parar o worker durante a semente.
3. Um banco ativo (o piloto); a semente usa o primeiro ativo de `/bancos`, ou
   `--banco-codigo`. A semente **não cria bancos** (fora de dev, um banco sem conta de
   destino impede a API de arrancar).
4. O gerador de carga numa máquina à parte (não no host da API), na mesma região, a apontar
   para o Caddy (o caminho real), não para o Uvicorn.
5. Confirmar `KIXI_WEB_WORKERS` (processos Uvicorn, ~1 por vCPU) e `KIXI_WEB_KEEPALIVE`
   (75 s, maior do que o keep-alive do Caddy para o upstream) no `back/Dockerfile`.
6. **Staging nunca partilha a BD nem o Redis de produção.** A BD não tem nenhum marcador do
   ambiente: a semente só se protege pelo `KIXI_AMBIENTE` (recusa `producao`) e pelo
   `--confirmo <ambiente>`, que tem de repetir o `KIXI_AMBIENTE`. Uma configuração de staging
   apontada por engano para a BD de produção não seria detetada.

### Riscos da semente (revisão de segurança S6, B4)

- **Corre com os segredos de staging.** A semente chama a app em processo, por isso precisa
  de tudo o que a API tem: BD, Redis, chave JWT, chaves de cifragem e de HMAC. Só a corre quem
  já tem acesso ao contentor `api` de staging (`docker compose exec api …`), nunca a partir de
  uma máquina pessoal com os segredos copiados.
- **Nenhum token é forjado.** Os participantes entram pelo registo → OTP → login → 2FA; os 3
  operadores (2 `kixi_operador` para os quatro olhos, 1 `banco_analista`) são criados pelo
  serviço com palavra-passe aleatória e entram pelo login real com TOTP (RF-BKO-07). No fim da
  semente — mesmo se falhar a meio — as sessões dos operadores terminam e os operadores ficam
  desativados (`ativo = false`), com a ação `desativar_operadores_carga` na auditoria (ator
  `cli:semente-carga`).
- **Palavra-passe dos participantes**: aleatória, uma por execução, guardada só no ficheiro de
  saída.
- **Ficheiro de saída** (`scripts/carga/utilizadores.local.json`): tokens de sessão e a
  palavra-passe. Criado com permissões 0600 (no Windows o modo é só indicativo; vale a ACL da
  pasta), fora do git (`scripts/carga/.gitignore`) e apagado pelo `--limpar`, que também
  suspende os participantes (`suspender_participantes_carga` na auditoria).

### Correr

A partir de `back/`, dentro do contentor `api` de staging (`docker compose exec api …`), com as
variáveis `KIXI_*` do ambiente. O `--confirmo` é obrigatório em todos os passos:

```bash
pip install -e ".[carga]"
# 1) uma vez por ambiente (~2 min para 500): participantes, validações e 60 kixikilas
python scripts/carga/semente.py --confirmo staging --utilizadores 500 --kixikilas 60
# 2) imediatamente antes de cada corrida
python scripts/carga/semente.py --confirmo staging --renovar
# 3) a corrida oficial: 500 utilizadores, 10/s, 10 minutos
locust -f scripts/carga/locustfile.py --host https://<api-staging> \
    --headless -u 500 -r 10 -t 10m --csv scripts/carga/resultados/staging
echo $?   # 0 = TC-23 cumprido
# 4) no fim: suspende os participantes da semente, confirma os operadores desativados e
#    apaga o ficheiro de tokens
python scripts/carga/semente.py --confirmo staging --limpar
```

O fim da saída tem o resumo do critério:

```
=== TC-23 (RNF-01/03) ===
leituras  pedidos=  ... p50=  .. ms p95=  .. ms (limite 400) ...  OK
escritas  pedidos=  ... p50=  .. ms p95=  .. ms (limite 800) ...  OK
5xx=0 inesperados=0
TC-23: OK
```

Se o gerador não aguentar 500 utilizadores num processo, usar o modo distribuído (um master e
N workers, cada um com uma fatia disjunta dos participantes):

```bash
locust -f scripts/carga/locustfile.py --master --expect-workers 4 --headless -u 500 -r 10 -t 10m
KIXI_CARGA_WORKERS=4 locust -f scripts/carga/locustfile.py --worker   # x4
```

Os participantes da semente ficam na BD de staging (nomes "Participante Carga …"), suspensos
depois do `--limpar`; as candidaturas que ficarem abertas expiram sozinhas (RF-CAN-05).

### Resultados locais (indicativos, não oficiais)

Máquina: portátil Windows 11, Intel Core Ultra 9 185H (22 threads lógicos), 32 GB RAM;
PostgreSQL 16 e Redis 7 no Docker Desktop (WSL2); Uvicorn com 4 workers e o Locust na mesma
máquina, com outras suites de testes a correr ao mesmo tempo; 82 kixikilas publicadas.
Corridas de 2026-12-02:

| Corrida | Pedidos | Leituras p50 / p95 / p99 | Escritas p50 / p95 / p99 | 5xx / inesperados | TC-23 |
| --- | --- | --- | --- | --- | --- |
| 50 utilizadores, 2 min | 1.540 (13/s) | 35 / 87 / 1.300 ms | 49 / 100 / 2.500 ms | 0 / 0 | OK |
| 500 utilizadores, 5 min (a) | 42.623 (142/s) | 52 / 770 / 2.400 ms | 70 / 1.200 / 2.500 ms | 0 / 14 | FALHOU |
| 500 utilizadores, 5 min (b) | 39.970 (134/s) | 52 / **310** / 680 ms | 38 / **250** / 500 ms | 0 / 0 | **OK** |

(a) e as caudas de ~2 s da corrida de 50 não são da API, são do ambiente local:
- `localhost` no `KIXI_DATABASE_URL` do `.env` de dev: no Windows o asyncpg tenta primeiro
  `::1`, o Docker só escuta em 127.0.0.1, e cada ligação nova à BD demora **2,05 s** (com
  127.0.0.1, 17 ms). Como o pool do SQLAlchemy abre e fecha ligações de *overflow* sob carga,
  isso aparece como p95 de 2,2 s. Localmente, usar `127.0.0.1` nas URLs.
- O Uvicorn fecha ligações inativas ao fim de 5 s (`--timeout-keep-alive` por omissão) e as
  pausas do teste são de 2 a 6 s: corrida entre o fecho e o pedido seguinte
  (`ConnectionAbortedError`). (b) correu com `--timeout-keep-alive 75`.

(b) teve poucas escritas de candidatura (266) porque as corridas anteriores deixaram as vagas
ocupadas; em staging, a semente é nova.

## TC-24 — rede fraca (RNF-16)

O "ecrã principal" assumido é o **mercado (ecrã 07)** — a confirmar.

### API

`test_tc24_tamanho_mercado.py` publica 200 kixikilas (estimativa de kixikilas abertas ao mesmo
tempo no 1.º ano, a confirmar) e mede o que o ecrã 07 pede: `GET /kixikilas`,
`GET /me/capacidade` e o sino. Resultado (2026-12-02):

| Resposta | Transferido | Com gzip |
| --- | --- | --- |
| `GET /kixikilas` (200 kixikilas) | 101,2 KB | 14,2 KB |
| `GET /me/capacidade` | 0,2 KB | 0,1 KB |
| `GET /me/notificacoes/nao-lidas` | < 0,1 KB | < 0,1 KB |
| **Total do ecrã 07** | **101,4 KB** | **14,3 KB** |

**A API não comprime**: não há `GZipMiddleware`, e no `infra/caddy/Caddyfile` o `encode zstd
gzip` só está nos estáticos das apps web, não no bloco `(api)` nem no `handle /api/*`. Com
compressão, o ecrã 07 desce de 101 KB para 14 KB (7×). (Antes de ligar, o revisor de segurança
deve confirmar o risco BREACH; uma opção é excluir `/api/v1/auth/*`.) `GET /kixikilas` não é paginado: cresce
~0,5 KB por kixikila publicada e passa os 300 KB perto das 600 kixikilas abertas.

A app pede `GET /kixikilas` uma só vez (o filtro por nível é local) e guarda o mercado e a
capacidade 1 minuto em memória: voltar ao ecrã 07 dentro desse minuto não transfere nada; o
valor acima é o pior caso (cache expirada ou "puxar para atualizar").

### App web

```bash
cd front/apps/kixi_app && flutter build web --release
python perf/tc24_peso_web.py front/apps/kixi_app/build/web --api-kb 101.4
```

Resultado (Flutter 3.47.5, dart2js + CanvasKit, Chromium):

| Momento | Transferido |
| --- | --- |
| 1.ª carga (gzip) | 3.361 KB (CanvasKit 2.053 KB, main.dart.js 977 KB, 5 pesos da Plus Jakarta Sans 290 KB) |
| Carga seguinte com cache HTTP válida | ≈ 107 KB (15 revalidações 304 + API) |
| Navegar para o mercado dentro da app | ≈ 113 KB (API + logótipos, limite superior) |
| Pior caso, sem cabeçalhos de cache | ≈ 3.462 KB (igual à 1.ª carga) |

O RNF-16 só se cumpre se o proxy servir os estáticos com `ETag`/`Last-Modified` e
`Cache-Control: no-cache` nos ficheiros sem hash no nome (o Flutter já não gera service
worker). O `Caddyfile` atual cumpre no essencial: o `file_server` envia `ETag` e
`Last-Modified`, `index.html` e `flutter_bootstrap.js` têm `no-cache`, `/assets/*` 1 h e
`/canvaskit/*` 1 dia. O `main.dart.js` não tem `Cache-Control` (o browser usa cache
heurística e revalida pelo `ETag`) — convém pôr `no-cache` explícito, para uma versão nova
nunca ficar presa. O build para a VPS usa `--no-web-resources-cdn` (CanvasKit servido pelo
Caddy, com gzip), o que não muda os tamanhos acima. Verificar em staging com o DevTools (rede "Slow 3G", segunda visita): a coluna
"Transferred" do ecrã 07 tem de somar < 300 KB.
