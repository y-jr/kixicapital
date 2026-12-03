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

A 03/12/2026 não há nenhuma exceção aprovada. Os achados pendentes de decisão estão no
relatório da observabilidade: CVE-2026-137181 (openfga no Grafana), CVE-2026-78661
(x/net/html no plugin loki do Grafana, no Alertmanager e no blackbox) e GHSA-vf52-ppm4-c35w
(receivers OTLP no Alloy).
