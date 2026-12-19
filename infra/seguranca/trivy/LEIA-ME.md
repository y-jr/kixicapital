# Exceções do Trivy por imagem

O job `seguranca-imagens` (`.github/workflows/seguranca.yml`) analisa cada imagem com o
`.trivyignore` global **mais** o ficheiro `<nome>.trivyignore` desta pasta, se existir. `<nome>`
é o nome da imagem sem registo, tag nem digest: `kixi-app`, `kixi-gateway`, `kixi-postgres`,
`kixi-caddy`, `kixi-redis`, `kixi-grafana`, `prometheus`, `alertmanager`, `blackbox-exporter`,
`postgres-exporter`, `node-exporter`, `loki`, `alloy`.

- O `.trivyignore` global só leva o que vale para **todas** as imagens. Uma exceção dada por
  causa de uma imagem interna (p.ex. o Grafana) não pode ir para o global: esconderia o mesmo
  CVE no `kixi-caddy` ou na `kixi-app`, que estão expostos.
- Cada linha: `<ID> exp:<AAAA-MM-DD>   # motivo` (o motivo diz porque não se aplica ou porque
  ainda não há correção; a data obriga a voltar a avaliar).
- Cada exceção precisa da aprovação do utilizador e da revisão do `revisor-seguranca`.

## Exceções em vigor

| Ficheiro | Achado | Expira | Condição (verificada na CI) |
| --- | --- | --- | --- |
| `kixi-grafana.trivyignore` | CVE-2026-137181 (openfga) | 2027-01-11 | Zanzana desligado (`GF_FEATURE_TOGGLES_zanzana=false`, em minúsculas); acesso só por túnel SSH |
| `alertmanager.trivyignore` | CVE-2026-78661 (x/net/html) | 2027-01-11 | Sem `telegram_configs` no `alertmanager.yml`; API só no IP do núcleo |

Aprovadas pelo utilizador a 19/12/2026 e revistas pelo `revisor-seguranca` (com as correções
aplicadas: a flag do zanzana estava em maiúsculas e não tinha efeito; o Alertmanager escutava
em todas as interfaces).

## Histórico

Reavaliado a 12/12/2026 e a 19/12/2026:

| Achado | Imagem | Estado |
| --- | --- | --- |
| CVE-2026-78661 (x/net/html) | `blackbox-exporter` | Resolvido: v0.30.0 |
| CVE-2026-78661 (x/net/html) | `kixi-grafana` (plugin loki) | Resolvido: Grafana 13.3.3 |
| CVE-2026-116591 (klauspost/compress) | `kixi-caddy` | Resolvido: `--replace` v1.20.2 no `infra/caddy/Dockerfile` (o Caddy 2.11.9 ainda não o traz) |
| CVE-2026-85280 (go-openapi/swag) | `prometheus` | Resolvido: v3.17.0 (a LTS 3.13.7 ainda o traz) |
| CVE-2026-136270 (glibc) | `alloy` | Resolvido: v1.22.1 |
| CVE-2026-136270 (glibc), CVE-2026-107494 (openssl) | `kixi-app`, `kixi-gateway`, `kixi-postgres` | Resolvido pelo `apt-get upgrade` dos Dockerfiles (build sem cache) |
| GHSA-vf52-ppm4-c35w (OTLP gRPC zstd) | `alloy` | Resolvido: v1.23.0 (19/12) |
| CVE-2026-97044 a 97053 (Go 1.27.5: `net/http` e `x/net`) | `kixi-caddy` | Resolvido: compilado com o Go 1.27.5 e o `x/net` v0.64.0 (19/12) |
| CVE-2026-97044 a 97053 (Go 1.27.5) | `kixi-grafana`, `prometheus`, `alertmanager`, `blackbox-exporter`, `node-exporter`, `postgres-exporter`, `alloy` | Por corrigir: à espera de versões compiladas com o Go 1.27.5 (19/12) |

A 13.3.3 oficial também traz o CVE-2026-21728 (Tempo), que não chega à `kixi-grafana`
porque o plugin tempo é removido no `infra/grafana/Dockerfile`.
