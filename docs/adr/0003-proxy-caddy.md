# ADR 0003 — Proxy reverso: Caddy

**Estado:** aceite (S6, 02/12/2026) · **Contexto:** secções 8 e 9.1 dos requisitos; pendentes da
secção 6 do `docs/contexto-desenvolvimento.md`; alojamento numa VPS Hostinger com Docker, sem
serviços geridos.

## Decisão

Usar o **Caddy 2** (`infra/caddy/`) como proxy reverso e terminação TLS das 4 origens (API, app do
participante, portal do banco, backoffice).

## Porquê

| Critério | Caddy | nginx |
| --- | --- | --- |
| Certificados | ACME automático (emissão, renovação, OCSP), sem certbot nem cron | certbot + cron + reload; mais uma peça a falhar |
| TLS por omissão | TLS 1.2+/1.3, cifras modernas | tem de ser afinado à mão |
| Configuração | um `Caddyfile` curto, com fragmentos reutilizados pelas 3 apps | mais extenso, mais fácil de errar num cabeçalho |
| Utilizador não-root | sim, sem capabilities (sysctl `ip_unprivileged_port_start`) | possível, com mais configuração |
| WAF (secção 9.1) | Coraza + OWASP CRS como módulo (`xcaddy`), a acrescentar no mesmo Dockerfile | ModSecurity v3 + CRS, mais maduro |
| Rate limiting de borda | só por módulo | nativo (`limit_req`) |

Para uma equipa pequena numa só VPS, o que mais pesa é não haver gestão manual de certificados
nem configuração TLS à mão. O nginx ganha no WAF e no rate limiting nativos; o rate limiting já
está na API (RNF-09, por IP e por conta, no Redis) e o WAF entra como módulo do Caddy quando o
pentest o justificar.

## Consequências

- A imagem `kixi-caddy` é construída por nós (`infra/caddy/Dockerfile`, com `xcaddy`), para
  podermos recompilar com dependências corrigidas quando o Trivy encontra uma CVE antes de sair
  uma versão do Caddy (hoje: `golang.org/x/net` 0.62.0).
- Cabeçalhos: HSTS (1 ano, sem `preload` até confirmar todos os subdomínios), CSP restritiva por
  tipo de origem, `Referrer-Policy: no-referrer`, `X-Content-Type-Options`, `frame-ancestors
  'none'`/`X-Frame-Options: DENY`, COOP/CORP `same-origin`, COEP `require-corp` nas apps web,
  `Permissions-Policy` fechada; sem `Server`.
- Apps Flutter: build com `--no-web-resources-cdn` (CanvasKit e fontes da própria origem); CSP com
  `'wasm-unsafe-eval'` e `style-src 'unsafe-inline'` (o motor injeta 2 `<style>`); verificado num
  Chromium por `infra/ci/verificar-csp.mjs` em cada PR.
- API: `/docs`, `/redoc` e `/openapi.json` dão 404 na borda; corpo até 256 KB; compressão zstd/gzip
  exceto em `/api/v1/auth/*` (BREACH); `Cache-Control: no-store`.
- O Uvicorn só confia no IP fixo do Caddy (`FORWARDED_ALLOW_IPS=172.30.10.2`); o Caddy ignora
  `X-Forwarded-For` vindo do cliente.
- Keepalive para o upstream 30 s, abaixo do `--timeout-keep-alive` do Uvicorn (75 s).
