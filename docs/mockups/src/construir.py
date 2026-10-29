"""Gera os mockups HTML a partir dos modelos em src/.

    python docs/mockups/src/construir.py

Marcadores nos modelos:
    {{i:nome}} / {{i:nome:16}}    ícone SVG (tamanho opcional)
    {{sb}} / {{sb:claro}}         barra de estado do telemóvel
    {{nav:mercado}}               navegação inferior da app (separador ativo)
    {{lado:banco:validacoes}}     barra lateral do portal do banco / {{lado:bo:lotes}} backoffice
    {{topo-d:banco}}              barra superior desktop
Cada <section class="ecra ..." data-nome="..."> vira um quadro com legenda.
"""

import re
from pathlib import Path

AQUI = Path(__file__).parent
SAIDA = AQUI.parent

ICONES = {
    "loja": '<path d="M3 9l1.5-5h15L21 9"/><path d="M4 9v11h16V9"/><path d="M9 20v-6h6v6"/><path d="M3 9c0 1.7 1.3 3 3 3s3-1.3 3-3c0 1.7 1.3 3 3 3s3-1.3 3-3c0 1.7 1.3 3 3 3s3-1.3 3-3"/>',
    "carteira": '<rect x="3" y="6" width="18" height="14" rx="2"/><path d="M3 10h18"/><path d="M16 15h.01"/><path d="M6 6l9-3 1 3"/>',
    "lista": '<path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
    "pessoa": '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-6 8-6s8 2 8 6"/>',
    "sino": '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 8 3 8H3s3-1 3-8"/><path d="M10 21a2 2 0 0 0 4 0"/>',
    "seta-d": '<path d="m9 18 6-6-6-6"/>',
    "voltar": '<path d="m15 18-6-6 6-6"/>',
    "visto": '<path d="M20 6 9 17l-5-5"/>',
    "cadeado": '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    "escudo": '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/><path d="m9 12 2 2 4-4"/>',
    "lupa": '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
    "cal": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "alerta": '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 8h.01"/>',
    "relogio": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "banco": '<path d="M3 10 12 4l9 6"/><path d="M5 10v8M9.5 10v8M14.5 10v8M19 10v8M3 21h18"/>',
    "grupo": '<circle cx="9" cy="8" r="3.5"/><path d="M2 20c0-3.5 3-5.5 7-5.5s7 2 7 5.5"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.6c2.4.6 4 2.5 4 5.4"/>',
    "painel": '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
    "caixa": '<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
    "livro": '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5M8 7h7M8 11h7"/>',
    "olho": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "ajustes": '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
    "x": '<path d="M18 6 6 18M6 6l12 12"/>',
    "mais": '<path d="M12 5v14M5 12h14"/>',
    "filtro": '<path d="M3 5h18l-7 8v6l-4-2v-4z"/>',
    "descarregar": '<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',
    "entrada-s": '<path d="M17 7 7 17M7 8v9h9"/>',
    "saida-s": '<path d="M7 17 17 7M8 7h9v9"/>',
    "digital": '<path d="M12 11v3a7 7 0 0 1-1.5 4.4"/><path d="M8.5 9.5a3.5 3.5 0 0 1 7 1.5v2.5a10 10 0 0 1-.8 4"/><path d="M5.5 11.5a6.5 6.5 0 0 1 13-1.5v3"/><path d="M4 7.5A9 9 0 0 1 20 8"/>',
    "sem-rede": '<path d="M2 2l20 20"/><path d="M8.5 16.5a5 5 0 0 1 7 0"/><path d="M5 12.6a10 10 0 0 1 5.2-2.8M14 9.8a10 10 0 0 1 5 2.8"/><path d="M2 8.8a15 15 0 0 1 4.2-2.6M10.8 5a15 15 0 0 1 11.2 3.8"/><path d="M12 20h.01"/>',
    "atualizar": '<path d="M21 12a9 9 0 1 1-2.6-6.4L21 8"/><path d="M21 3v5h-5"/>',
    "sair": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
    "ficheiro": '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h5"/>',
    "dado": '<rect x="3" y="3" width="18" height="18" rx="4"/><path d="M8 8h.01M16 16h.01M12 12h.01M16 8h.01M8 16h.01"/>',
    "envio": '<path d="M22 2 11 13M22 2l-7 20-4-9-9-4z"/>',
    "mensagem": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
    "telemovel": '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
    "chave": '<circle cx="8" cy="15" r="4"/><path d="m10.8 12.2 8.2-8.2M17 6l2 2M15 8l2 2"/>',
    "ampulheta": '<path d="M6 2h12M6 22h12M7 2c0 5 10 5 10 10S7 17 7 22M17 2c0 5-10 5-10 10s10 5 10 10"/>',
    "estrela": '<path d="m12 3 2.7 5.6 6.3.9-4.5 4.4 1 6.1L12 17l-5.5 3 1-6.1L3 9.5l6.3-.9z"/>',
}


def icone(nome: str, tamanho: str = "20") -> str:
    return (f'<svg class="ic" width="{tamanho}" height="{tamanho}" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
            f'{ICONES[nome]}</svg>')


def barra_estado(variante: str) -> str:
    cor = ' style="color:#fff"' if variante == "claro" else ""
    return f'<div class="sb"{cor}><span>9:41</span><span class="fila"><span class="bat"></span></span></div>'


NAV = [("mercado", "loja", "Mercado"), ("carteira", "carteira", "Carteira"),
       ("ordens", "lista", "Ordens"), ("perfil", "pessoa", "Perfil")]


def nav(ativo: str) -> str:
    itens = "".join(
        f'<a class="{"ativo" if chave == ativo else ""}"><span class="pil">{icone(ic, "22")}</span>{rot}</a>'
        for chave, ic, rot in NAV)
    return f'<div class="nav">{itens}</div>'


LADOS = {
    "banco": {
        "sub": "Portal do Banco · BAI",
        "itens": [("painel", "painel", "Painel", ""), ("validacoes", "escudo", "Validações", "7"),
                  ("candidaturas", "grupo", "Candidaturas", "4"), ("ciclos", "cal", "Ciclos", "")],
        "pessoa": ("CM", "Carlos Mendes", "Analista · BAI"),
    },
    "bo": {
        "sub": "Backoffice",
        "itens": [("painel", "painel", "Painel", ""), ("kixikilas", "grupo", "Kixikilas", ""),
                  ("lotes", "caixa", "Lotes", "3"), ("excecoes", "alerta", "Exceções", "2"),
                  ("razao", "livro", "Razão", ""), ("auditoria", "olho", "Auditoria", ""),
                  ("parametros", "ajustes", "Parâmetros", "1")],
        "pessoa": ("AN", "Ana Neto", "Financeiro · Kixi"),
    },
}


def lado(app: str, ativo: str) -> str:
    cfg = LADOS[app]
    itens = "".join(
        f'<a class="{"ativo" if chave == ativo else ""}">{icone(ic)}{rot}'
        f'{f"<span class=badge>{badge}</span>" if badge else ""}</a>'
        for chave, ic, rot, badge in cfg["itens"])
    ini, nome, papel = cfg["pessoa"]
    return (f'<div class="lado"><div class="logo"><span class="logo-m">K</span>Kixi <b>Capital</b></div>'
            f'<div class="sub-logo">{cfg["sub"]}</div>{itens}'
            f'<div class="fim"><span class="av" style="background:rgba(255,255,255,.14);color:#fff">{ini}</span>'
            f'<div class="col"><span class="forte med">{nome}</span><span class="peq" style="color:#A5B4FC">{papel}</span></div></div></div>')


def topo_d(app: str) -> str:
    texto = "Pesquisar cliente, BI mascarado ou referência" if app == "banco" else \
        "Pesquisar kixikila, lote, participante ou referência"
    return (f'<div class="topo-d"><div class="busca">{icone("lupa", "18")}{texto}</div><div class="cresce"></div>'
            f'<span class="estado ok">Produção · piloto</span>'
            f'<div class="icbtn">{icone("sino")}<span class="ponto"></span></div></div>')


def construir(modelo: str, css: str) -> str:
    html = (AQUI / modelo).read_text(encoding="utf-8")
    html = re.sub(r"\{\{i:([\w-]+)(?::(\d+))?\}\}", lambda m: icone(m[1], m[2] or "20"), html)
    html = re.sub(r"\{\{sb(?::(\w+))?\}\}", lambda m: barra_estado(m[1] or ""), html)
    html = re.sub(r"\{\{nav:(\w+)\}\}", lambda m: nav(m[1]), html)
    html = re.sub(r"\{\{lado:(\w+):(\w+)\}\}", lambda m: lado(m[1], m[2]), html)
    html = re.sub(r"\{\{topo-d:(\w+)\}\}", lambda m: topo_d(m[1]), html)
    html = re.sub(r'(<section class="ecra[^"]*" data-nome="([^"]+)">)',
                  r'<figure class="peca"><figcaption>\2</figcaption>\1', html)
    html = html.replace("</section>", "</section></figure>")
    titulo = re.search(r"<!--\s*titulo:\s*(.+?)\s*-->", html)
    return ("<!doctype html><html lang=\"pt\"><head><meta charset=\"utf-8\">"
            f"<title>{titulo[1] if titulo else 'Kixi Capital'}</title><style>{css}</style></head>"
            f"<body><div class=\"quadro\">{html}</div></body></html>")


if __name__ == "__main__":
    css = (AQUI / "kixi.css").read_text(encoding="utf-8")
    for modelo in sorted(AQUI.glob("*.html")):
        destino = SAIDA / modelo.name
        destino.write_text(construir(modelo.name, css), encoding="utf-8")
        print(f"{destino.name}: {destino.stat().st_size // 1024} KB")
