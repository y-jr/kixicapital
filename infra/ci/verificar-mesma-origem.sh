#!/usr/bin/env bash
# Verificação de fumo (revisão de segurança pós-S6, A1): cada app web chama a API na PRÓPRIA
# origem (https://<app>/api/*, encaminhado pelo Caddy), e a API vê essa origem: Host = domínio
# do sítio e esquema https (X-Forwarded-Proto do Caddy, aceite só porque vem do proxy de
# confiança). É disto que dependem a verificação do Origin e o cookie `__Host-kixi_refresh`
# (Path=/, sem Domain) isolado por app.
#
# Como se vê o que a API recebe sem mexer no código: o redirecionamento de barra final do
# Starlette (`/api/v1/kixikilas/` -> 307) constrói o Location a partir do esquema e do Host
# que a app recebeu. Tem de ser https://<o mesmo sítio>/api/v1/kixikilas, mesmo com um
# X-Forwarded-Proto/X-Forwarded-Host falsos vindos do cliente.
#
#   bash infra/ci/verificar-mesma-origem.sh     (com o ambiente do DAST de pé)
set -euo pipefail
export MSYS_NO_PATHCONV=1

CURL=curlimages/curl:8.11.1@sha256:c1fe1679c34d9784c1b0d1e5f62ac0a79fca01fb6377cdd33e90473c6f9f9a69
ROTA=/api/v1/kixikilas
falhas=0

for sitio in app.kixi.test banco.kixi.test backoffice.kixi.test api.kixi.test; do
    resposta="$(docker run --rm --network kixi-dast_borda "$CURL" -sk -o /dev/null \
        -H "X-Forwarded-Proto: http" -H "X-Forwarded-Host: atacante.example" \
        -w '%{http_code} %{redirect_url}' "https://$sitio$ROTA/")"
    esperado="307 https://$sitio$ROTA"
    if [[ "$resposta" == "$esperado" ]]; then
        echo "ok   $sitio: a API vê https://$sitio"
    else
        echo "FALHOU $sitio: esperado '$esperado', veio '$resposta'" >&2
        falhas=$((falhas + 1))
    fi
done

if ((falhas)); then
    echo "A API não vê a origem de cada sítio (Host/X-Forwarded-Proto do Caddy ou" \
        "FORWARDED_ALLOW_IPS errados, ou o /api/* não chega à API)." >&2
    exit 1
fi
echo "ok: cada sítio serve a API na própria origem, com Host e esquema certos"
