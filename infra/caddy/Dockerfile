# Proxy reverso (docs/adr/0003-proxy-caddy.md). Imagem própria para:
# - a mesma imagem e o mesmo Caddyfile em staging e produção (RNF-19);
# - utilizador não-root e sem capabilities (o compose abre as portas baixas com o sysctl
#   net.ipv4.ip_unprivileged_port_start=0, só no namespace de rede do contentor);
# - recompilar o Caddy com dependências corrigidas quando o Trivy encontra uma CVE corrigível
#   antes de sair uma versão nova do Caddy (hoje: golang.org/x/net, CVE-2026-78661, e
#   klauspost/compress, CVE-2026-116591). Retirar
#   o --replace quando a versão do Caddy já trouxer a correção;
# - no futuro, acrescentar aqui o WAF (coraza-caddy + OWASP CRS, secção 9.1).
FROM caddy:2.11.9-builder-alpine@sha256:86e132d1d6db8850352b2dbc15f82a4cb25363ac305ee41e11405873e5931f37 AS build
# XCADDY_SETCAP=0: o builder oficial põe cap_net_bind_service=ep no binário, e um binário com
# capabilities de ficheiro não arranca com `cap_drop: [ALL]` + no-new-privileges ("exec
# /usr/bin/caddy: operation not permitted"). As portas baixas vêm do sysctl (ver acima).
RUN XCADDY_SETCAP=0 xcaddy build v2.11.9 \
    --replace golang.org/x/net=golang.org/x/net@v0.62.0 \
    --replace github.com/klauspost/compress=github.com/klauspost/compress@v1.20.2 \
    --output /usr/bin/caddy

FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
RUN apk upgrade --no-cache \
    && addgroup -S -g 10002 caddy \
    && adduser -S -D -H -u 10002 -G caddy caddy \
    && mkdir -p /data /config /srv/web \
    && chown -R caddy:caddy /data /config
# O binário novo não traz a capability de ficheiro do oficial (não é precisa: ver acima).
COPY --from=build /usr/bin/caddy /usr/bin/caddy
COPY Caddyfile /etc/caddy/Caddyfile
USER caddy
