# Funções comuns dos scripts de backup (incluído com `source`). Logs numa linha JSON, sem
# dados pessoais; alertas por webhook (segredo em /run/secrets/alerta_webhook_url, do Vault).

registar() {  # nivel evento detalhe
    printf '{"ts":"%s","nivel":"%s","servico":"kixi-backup","evento":"%s","detalhe":"%s"}\n' \
        "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2" "$(tr -d '"\\\n' <<<"$3")"
}

alertar() {  # evento detalhe
    local webhook="${KIXI_DIR_SEGREDOS:-/run/secrets}/alerta_webhook_url"
    registar erro "$1" "$2" >&2
    if [[ -r "$webhook" ]]; then
        curl -fsS -m 10 -H 'Content-Type: application/json' \
            -d "{\"alerta\":\"$1\",\"servico\":\"postgres\",\"ambiente\":\"${KIXI_AMBIENTE:-?}\",\"detalhe\":\"$(tr -d '"\\\n' <<<"$2")\"}" \
            "$(<"$webhook")" >/dev/null \
            || registar erro alerta_nao_enviado "$1" >&2
    fi
}
