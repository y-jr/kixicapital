#!/usr/bin/env bash
# Verificação de fumo (revisão de segurança S6, M1): o IP real do cliente, posto pelo Caddy no
# X-Forwarded-For, chega ao Uvicorn — e um X-Forwarded-For falsificado pelo cliente não.
# É o IP que a auditoria e os limites por IP (RNF-09) usam.
#
# Um cliente com IP fixo (172.31.10.50) na rede `borda` do DAST faz um pedido à API pelo Caddy,
# com um X-Forwarded-For falso (203.0.113.66) e um marcador único na query string. O log de
# acesso do Uvicorn (com --proxy-headers e FORWARDED_ALLOW_IPS = IP do Caddy) tem de mostrar
# 172.31.10.50 — nem o IP do Caddy (172.31.10.2), nem o falso.
#
#   bash infra/ci/verificar-ip-cliente.sh     (com o ambiente do DAST de pé)
set -euo pipefail
export MSYS_NO_PATHCONV=1

CLIENTE=172.31.10.50
FALSO=203.0.113.66
MARCA="sonda-ip-$(date +%s)-$RANDOM"
API="$(docker ps -q -f label=com.docker.compose.project=kixi-dast -f label=com.docker.compose.service=api)"

docker run --rm --network kixi-dast_borda --ip "$CLIENTE" \
    curlimages/curl:8.11.1@sha256:c1fe1679c34d9784c1b0d1e5f62ac0a79fca01fb6377cdd33e90473c6f9f9a69 \
    -skf -o /dev/null -H "X-Forwarded-For: $FALSO" "https://api.kixi.test/health?$MARCA"
sleep 1

linha="$(docker logs "$API" 2>&1 | grep -F "$MARCA" | tail -1 || true)"
echo "log do Uvicorn: ${linha:-<nenhuma linha>}"
if [[ -z "$linha" ]]; then
    echo "FALHOU: o pedido não chegou ao Uvicorn (ou o log de acesso está desligado)" >&2
    exit 1
fi
if [[ "$linha" == *"$FALSO"* ]]; then
    echo "FALHOU: o X-Forwarded-For do cliente foi aceite (IP falsificável)" >&2
    exit 1
fi
if [[ "$linha" != *"$CLIENTE:"* ]]; then
    echo "FALHOU: o Uvicorn não vê o IP real do cliente ($CLIENTE); vê o do proxy?" >&2
    exit 1
fi
echo "ok: o Uvicorn vê o IP real do cliente e ignora o X-Forwarded-For falsificado"
