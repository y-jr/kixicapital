# Grafana (perfil `observabilidade` do infra/docker-compose.yml; RNF-14). Imagem própria, como
# a do Redis e a do Caddy, construída e publicada pela CI com digest (KIXI_IMAGEM_GRAFANA):
#   - apk upgrade: a 13.3.3 oficial traz busybox e openssl com CVEs HIGH corrigíveis (Trivy,
#     12/12/2026);
#   - dos plugins incluídos, só as fontes de dados que usamos (prometheus, loki) e o painel
#     canvas (sem binário, e o Grafana espera-o): os outros (mysql, tempo, jaeger, ...) trazem
#     bibliotecas Go com CVEs HIGH e seriam superfície sem uso. Nenhum plugin é instalado em
#     runtime (GF_PLUGINS_PREINSTALL_DISABLED no compose);
#   - pastas de dados sem 0777 (a imagem oficial abre /var/lib/grafana a todos).
# Base Alpine e não a distroless: o /run.sh lê os GF_*__FILE (palavra-passe do admin por
# docker secret). Fixada por versão e digest; atualizar de propósito e voltar a correr o Trivy.
FROM grafana/grafana:13.3.3@sha256:0446304a3080a17bd1a795e37471547791d04ca3a72f40279013202e04a61e64

USER root
RUN apk upgrade --no-cache \
    && find /usr/share/grafana/data/plugins-bundled -mindepth 1 -maxdepth 1 -type d \
        ! -name prometheus ! -name loki ! -name canvas -exec rm -rf {} + \
    && chmod 0750 /var/lib/grafana /var/lib/grafana/plugins \
    && chmod 0755 /etc/grafana/provisioning \
    && find /etc/grafana/provisioning -mindepth 1 -type d -exec chmod 0755 {} +
USER 472
