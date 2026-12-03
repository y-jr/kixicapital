# shellcheck shell=bash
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

# Métricas para o textfile collector do node_exporter (RNF-05, RNF-14), na pasta
# KIXI_DIR_METRICAS (volume `metricas_textfile`, partilhado só com o node_exporter, que o monta
# só de leitura). Escrita atómica: ficheiro temporário NA MESMA pasta (escondido e sem .prom,
# que o node_exporter ignora) e `mv`, para nunca se ler um ficheiro a meio. Sem a pasta (p.ex.
# no `restauro`), não faz nada.
escrever_metricas() {  # nome (sem .prom); conteúdo (formato de texto do Prometheus) no stdin
    local dir="${KIXI_DIR_METRICAS:-}" tmp
    [[ -n "$dir" && -d "$dir" ]] || { cat >/dev/null; return 0; }
    if ! tmp=$(mktemp "$dir/.$1.XXXXXX" 2>/dev/null); then
        cat >/dev/null
        registar erro metricas_nao_escritas "$1: $dir sem escrita" >&2
        return 1
    fi
    # mktemp cria com 0600: o node_exporter (outro uid) precisa de ler.
    if cat >"$tmp" && chmod 0644 "$tmp" && mv -f "$tmp" "$dir/$1.prom"; then
        return 0
    fi
    rm -f "$tmp"
    registar erro metricas_nao_escritas "$1" >&2
    return 1
}

# Valor de uma métrica (sem etiquetas) num ficheiro .prom escrito antes; "$3" se não houver.
metrica_anterior() {  # nome_ficheiro metrica valor_por_omissao
    local f="${KIXI_DIR_METRICAS:-/nao-existe}/$1.prom" v=""
    [[ -r "$f" ]] && v=$(awk -v m="$2" '$1 == m {print $2; exit}' "$f")
    echo "${v:-$3}"
}
