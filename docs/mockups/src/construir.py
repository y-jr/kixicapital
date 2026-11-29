"""Gera os mockups HTML a partir dos modelos em src/ (identidade visual v1.1).

    python docs/mockups/src/construir.py

Saída:
    docs/mockups/<modelo>.html          pré-visualização (logótipos SVG inline)
    docs/mockups/figma/<quadro>.html    importação no Figma (html_to_figma): ecrãs agrupados em
                                        quadros por fluxo (QUADROS) e logótipos achatados com
                                        achatar_svg.py (o conversor ignora a escala do viewBox e
                                        deforma os gradientes userSpaceOnUse)

Marcadores nos modelos:
    {{i:nome}} / {{i:nome:16}}             ícone (traçado escalado ao tamanho final)
    {{logo:kixi-logo-negativo:32}}         logótipo de docs/identidade/logos com 32 px de altura
    {{sb}} / {{sb:claro}}                  barra de estado do telemóvel
    {{nav:mercado}}                        navegação inferior da app
    {{lado:banco:validacoes}}              barra lateral (banco | bo | part)
    {{topo-d:banco}}                       barra superior desktop (banco | bo | part)
    {{facetas:L:A}} {{facetas-claras:L:A:canto}} {{montanhas:L:A}}   motivos da apresentação
    {{separador:N}} / {{separador-p:N}}    separador numerado verde (motivo das páginas da apresentação)
"""

from __future__ import annotations

import itertools
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from achatar_svg import achatar  # noqa: E402

AQUI = Path(__file__).parent
SAIDA = AQUI.parent
LOGOS = SAIDA.parent / "identidade" / "logos"

# ------------------------------------------------------------------ ícones (24x24, traço 2)
ICONES = {
    "loja": '<path d="M3 9l1.5-5h15L21 9"/><path d="M4 9v11h16V9"/><path d="M9 20v-6h6v6"/><path d="M3 9c0 1.7 1.3 3 3 3s3-1.3 3-3c0 1.7 1.3 3 3 3s3-1.3 3-3c0 1.7 1.3 3 3 3s3-1.3 3-3"/>',
    "carteira": '<path d="M5 6h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2z"/><path d="M3 10h18"/><path d="M16 15h.01"/><path d="M6 6l9-3 1 3"/>',
    "lista": '<path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
    "pessoa": '<path d="M12 4a4 4 0 1 0 0 8a4 4 0 1 0 0-8z"/><path d="M4 21c0-4 3.6-6 8-6s8 2 8 6"/>',
    "sino": '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 8 3 8H3s3-1 3-8"/><path d="M10 21a2 2 0 0 0 4 0"/>',
    "seta-d": '<path d="m9 18 6-6-6-6"/>',
    "voltar": '<path d="m15 18-6-6 6-6"/>',
    "visto": '<path d="M20 6 9 17l-5-5"/>',
    "cadeado": '<path d="M6 11h12a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-6a2 2 0 0 1 2-2z"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    "escudo": '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/><path d="m9 12 2 2 4-4"/>',
    "lupa": '<path d="M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14z"/><path d="m21 21-4.3-4.3"/>',
    "cal": '<path d="M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "alerta": '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
    "info": '<path d="M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18z"/><path d="M12 11v6M12 8h.01"/>',
    "relogio": '<path d="M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18z"/><path d="M12 7v5l3 2"/>',
    "banco": '<path d="M3 10 12 4l9 6"/><path d="M5 10v8M9.5 10v8M14.5 10v8M19 10v8M3 21h18"/>',
    "grupo": '<path d="M9 4.5a3.5 3.5 0 1 0 0 7a3.5 3.5 0 1 0 0-7z"/><path d="M2 20c0-3.5 3-5.5 7-5.5s7 2 7 5.5"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.6c2.4.6 4 2.5 4 5.4"/>',
    "painel": '<path d="M4.5 3h4a1.5 1.5 0 0 1 1.5 1.5v6a1.5 1.5 0 0 1-1.5 1.5h-4A1.5 1.5 0 0 1 3 10.5v-6A1.5 1.5 0 0 1 4.5 3zM15.5 3h4A1.5 1.5 0 0 1 21 4.5v2A1.5 1.5 0 0 1 19.5 8h-4A1.5 1.5 0 0 1 14 6.5v-2A1.5 1.5 0 0 1 15.5 3zM15.5 12h4a1.5 1.5 0 0 1 1.5 1.5v6a1.5 1.5 0 0 1-1.5 1.5h-4a1.5 1.5 0 0 1-1.5-1.5v-6a1.5 1.5 0 0 1 1.5-1.5zM4.5 16h4A1.5 1.5 0 0 1 10 17.5v2A1.5 1.5 0 0 1 8.5 21h-4A1.5 1.5 0 0 1 3 19.5v-2A1.5 1.5 0 0 1 4.5 16z"/>',
    "caixa": '<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
    "livro": '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5M8 7h7M8 11h7"/>',
    "olho": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><path d="M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6z"/>',
    "ajustes": '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><path d="M15 4a2 2 0 1 0 0 4a2 2 0 1 0 0-4zM9 10a2 2 0 1 0 0 4a2 2 0 1 0 0-4zM17 16a2 2 0 1 0 0 4a2 2 0 1 0 0-4z"/>',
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
    "dado": '<path d="M7 3h10a4 4 0 0 1 4 4v10a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V7a4 4 0 0 1 4-4z"/><path d="M8 8h.01M16 16h.01M12 12h.01M16 8h.01M8 16h.01"/>',
    "envio": '<path d="M22 2 11 13M22 2l-7 20-4-9-9-4z"/>',
    "mensagem": '<path d="M5 5h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z"/><path d="m3 7 9 6 9-6"/>',
    "telemovel": '<path d="M9 2h6a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z"/><path d="M11 18h2"/>',
    "chave": '<path d="M8 11a4 4 0 1 0 0 8a4 4 0 1 0 0-8z"/><path d="m10.8 12.2 8.2-8.2M17 6l2 2M15 8l2 2"/>',
    "ampulheta": '<path d="M6 2h12M6 22h12M7 2c0 5 10 5 10 10S7 17 7 22M17 2c0 5-10 5-10 10s10 5 10 10"/>',
    "estrela": '<path d="m12 3 2.7 5.6 6.3.9-4.5 4.4 1 6.1L12 17l-5.5 3 1-6.1L3 9.5l6.3-.9z"/>',
    "brilho": '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 15v4M17 17h4"/>',
    "tendencia": '<path d="M3 17l6-6 4 4 8-8"/><path d="M14 7h7v7"/>',
    "lateral": '<path d="M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M9 3v18"/>',
    "barras": '<path d="M4 20V11M10 20V5M16 20v-6M2 20h20"/>',
}

_TOK = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def _n(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def escalar_d(d: str, k: float) -> str:
    out, cmd, i = [], "", 0
    for t in _TOK.findall(d):
        if t.isalpha():
            cmd, i = t, 0
            out.append(t)
            continue
        v = float(t)
        out.append(_n(v) if cmd in "Aa" and i % 7 in (2, 3, 4) else _n(v * k))
        i += 1
    return " ".join(out)


def icone(nome: str, tamanho: str = "20") -> str:
    s = float(tamanho)
    k = s / 24
    corpo = re.sub(r'd="([^"]+)"', lambda m: f'd="{escalar_d(m[1], k)}"', ICONES[nome])
    return (f'<svg class="ic" width="{tamanho}" height="{tamanho}" viewBox="0 0 {tamanho} {tamanho}" fill="none" '
            f'stroke="currentColor" stroke-width="{_n(2 * k)}" stroke-linecap="round" stroke-linejoin="round">{corpo}</svg>')


# ------------------------------------------------------------------ logótipos
_contador = itertools.count(1)


def _logo_svg(nome: str) -> tuple[str, float, float]:
    svg = (LOGOS / f"{nome}.svg").read_text(encoding="utf-8").strip()
    vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', svg)[1].split()]
    return svg, vb[2], vb[3]


def logo(nome: str, altura: str, modo: str) -> str:
    svg, vw, vh = _logo_svg(nome)
    h = float(altura)
    w = round(h * vw / vh, 2)
    if modo == "figma":
        # coordenadas já à escala final e gradientes em objectBoundingBox (ver achatar_svg.py)
        return achatar(svg, h)
    n = next(_contador)
    svg = re.sub(r'id="([^"]+)"', lambda m: f'id="{m[1]}-{n}"', svg)
    svg = re.sub(r'url\(#([^)]+)\)', lambda m: f'url(#{m[1]}-{n})', svg)
    svg = re.sub(r'width="[\d.]+" height="[\d.]+"', f'width="{w}" height="{h}"', svg, count=1)
    return svg.replace("<svg ", '<svg class="ic" ', 1)


# ------------------------------------------------------------------ motivos da apresentação
def _poligonos(lista, larg, alt, base_w, base_h, espelhar=False):
    kx, ky = larg / base_w, alt / base_h
    partes, defs = [], []
    for pontos, cor, opac, grad in lista:
        pts = [((base_w - x) if espelhar else x, (base_h - y) if espelhar else y) for x, y in pontos]
        d = "M" + "L".join(f"{_n(x * kx)} {_n(y * ky)}" for x, y in pts) + "Z"
        if grad:
            gid = f"g{next(_contador)}"
            x1, y1, x2, y2, paragens = grad
            stops = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in paragens)
            defs.append(f'<linearGradient id="{gid}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}">{stops}</linearGradient>')
            partes.append(f'<path d="{d}" fill="url(#{gid})" fill-opacity="{opac}"/>')
        else:
            partes.append(f'<path d="{d}" fill="{cor}" fill-opacity="{opac}"/>')
    return "".join(defs), "".join(partes)


MONTANHAS = [  # base 360x180, canto inferior direito (páginas escuras da apresentação)
    ([(0, 180), (150, 40), (290, 180)], "#0E6A73", .38, None),
    ([(110, 180), (360, 8), (360, 180)], "#0B5570", .5, None),
    ([(198, 180), (292, 86), (360, 154), (360, 180)], None, 1,
     (0, 1, 1, 0, [(0, "#16CC93"), (.55, "#0AA972"), (1, "#06736A")])),
    ([(292, 86), (360, 154), (360, 132), (300, 84)], "#031448", .28, None),
]
FACETAS = [  # base 480x330, canto superior esquerdo
    ([(0, 0), (470, 0), (0, 330)], "#0B6E73", .3, None),
    ([(0, 0), (300, 0), (0, 210)], "#12C48B", .16, None),
    ([(0, 150), (215, 0), (262, 0), (0, 184)], "#031448", .38, None),
]
FACETAS_CLARAS = [  # base 480x300, canto superior esquerdo (páginas brancas da apresentação)
    ([(0, 0), (430, 0), (0, 260)], "#EAF1F9", 1, None),
    ([(0, 0), (250, 0), (0, 150)], "#3EAFE1", .85, None),
    ([(0, 0), (150, 0), (0, 92)], "#3EB9E8", .55, None),
    ([(170, 0), (250, 0), (0, 150), (0, 103)], "#FFFFFF", .4, None),
]


def motivo(tipo: str, larg: str, alt: str, canto: str = "") -> str:
    w, h = float(larg), float(alt)
    if tipo == "montanhas":
        defs, corpo = _poligonos(MONTANHAS, w, h, 360, 180)
        pos = "right:0;bottom:0"
    elif tipo == "facetas":
        defs, corpo = _poligonos(FACETAS, w, h, 480, 330)
        pos = "left:0;top:0"
    else:
        espelhar = canto == "id"
        defs, corpo = _poligonos(FACETAS_CLARAS, w, h, 480, 300, espelhar)
        pos = "right:0;bottom:0" if espelhar else "left:0;top:0"
    return (f'<svg class="deco" style="{pos}" width="{larg}" height="{alt}" viewBox="0 0 {larg} {alt}">'
            f'{f"<defs>{defs}</defs>" if defs else ""}{corpo}</svg>')


def separador(n: str, pequeno: bool = False) -> str:
    return f'<div class="separador{" p" if pequeno else ""}"><i></i><b>{n}</b></div>'


# ------------------------------------------------------------------ peças de estrutura
def barra_estado(variante: str) -> str:
    return (f'<div class="sb{" claro" if variante == "claro" else ""}"><span>9:41</span>'
            f'<span class="fila"><span class="bat"></span></span></div>')


NAV = [("mercado", "loja", "Mercado"), ("carteira", "carteira", "Carteira"),
       ("ordens", "lista", "Ordens"), ("perfil", "pessoa", "Perfil")]


def nav(ativo: str) -> str:
    itens = "".join(
        f'<a class="{"ativo" if chave == ativo else ""}"><span class="pil">{icone(ic, "22")}</span>{rot}</a>'
        for chave, ic, rot in NAV)
    return f'<div class="nav">{itens}</div>'


LADOS = {
    "banco": {"sub": "Portal do Banco · BAI", "grupo": "Operação",
              "itens": [("painel", "painel", "Painel", ""), ("validacoes", "escudo", "Validações", "7"),
                        ("candidaturas", "grupo", "Candidaturas", "4"), ("ciclos", "cal", "Ciclos", "")],
              "pessoa": ("CM", "Carlos Mendes", "Analista · BAI")},
    "bo": {"sub": "Backoffice", "grupo": "Gestão",
           "itens": [("painel", "painel", "Painel", ""), ("kixikilas", "grupo", "Kixikilas", ""),
                     ("lotes", "caixa", "Lotes", "3"), ("excecoes", "alerta", "Exceções", "2"),
                     ("razao", "livro", "Razão", ""), ("auditoria", "olho", "Auditoria", ""),
                     ("parametros", "ajustes", "Parâmetros", "1")],
           "pessoa": ("AN", "Ana Neto", "Financeiro · Kixi")},
    "part": {"sub": "", "grupo": "Plataforma",
             "itens": [("mercado", "loja", "Mercado", ""), ("carteira", "carteira", "Carteira", ""),
                       ("ordens", "lista", "Ordens", ""), ("notificacoes", "sino", "Notificações", "2"),
                       ("utilizador", "pessoa", "Utilizador", "")],
             "pessoa": None},
}


def lado(app: str, ativo: str, modo: str) -> str:
    cfg = LADOS[app]
    itens = "".join(
        f'<a class="{"ativo" if chave == ativo else ""}">{icone(ic)}{rot}'
        f'{f"<span class=badge>{badge}</span>" if badge else ""}</a>'
        for chave, ic, rot, badge in cfg["itens"])
    sub = f'<div class="sub-logo">{cfg["sub"]}</div>' if cfg["sub"] else '<div style="height:18px"></div>'
    if cfg["pessoa"]:
        ini, nome, papel = cfg["pessoa"]
        fim = (f'<div class="fim"><span class="av" style="background:#112A62">{ini}</span>'
               f'<div class="col"><span class="forte med">{nome}</span><span class="peq" style="color:#8FA3D1">{papel}</span></div></div>')
    else:
        fim = f'<div class="fim" style="color:#C9D3EE">{icone("sair", "18")}<span class="med forte">Terminar sessão</span></div>'
    return (f'<div class="lado"><div class="marca">{logo("kixi-logo-negativo", "30", modo)}</div>{sub}'
            f'<div class="grupo">{cfg["grupo"]}</div>{itens}{fim}</div>')


def topo_d(app: str) -> str:
    if app == "part":
        return ('<div class="topo-d"><span class="suave">' + icone("lateral") + '</span>'
                '<span class="av">JT</span><div class="col" style="gap:0"><span class="forte">Joana Tchikuteni</span>'
                '<span class="peq suave">joana.tchikuteni@email.ao</span></div><span class="cresce"></span>'
                '<div class="info-conta"><span>Conta Kixi</span><b>KXC-2026-098341</b></div>'
                '<div class="info-conta"><span>Banco associado</span><b>BAI · 0040 •••• 8901</b></div>'
                '<div class="info-conta"><span>Salário validado</span><b class="positivo">850.000,00 Kz</b></div>'
                f'<div class="icbtn">{icone("sino")}<span class="ponto"></span></div></div>')
    texto = "Pesquisar cliente, BI mascarado ou referência" if app == "banco" else \
        "Pesquisar kixikila, lote, participante ou referência"
    return (f'<div class="topo-d"><div class="busca">{icone("lupa", "18")}{texto}</div><div class="cresce"></div>'
            f'<span class="estado ok">{icone("escudo", "14")}Produção · piloto</span>'
            f'<div class="icbtn">{icone("sino")}<span class="ponto"></span></div></div>')


# ------------------------------------------------------------------ quadros para o Figma
# Cada importação no Figma aceita até 20 elementos; agrupar os ecrãs em quadros por fluxo faz
# com que cheguem já organizados (título, legenda de cada ecrã, grelha).
QUADROS = {
    "A-participante": {
        "titulo": "Kixi Capital — App do participante",
        "fontes": ["1-participante.html"],
        "grupos": [
            ("App do participante", "Acesso e registo", ["01 ", "02 ", "03 ", "04 ", "05 ", "06 "], 6),
            ("App do participante", "Mercado e candidatura", ["07 ", "08 ", "09 ", "10 ", "17 ", "18 "], 6),
            ("App do participante", "Carteira, ordens e conta", ["11 ", "12 ", "13 ", "14 ", "15 ", "16 "], 6),
            ("App do participante", "Versão web", ["19 ", "20 "], 2),
        ],
    },
    "B-identidade-banco-backoffice": {
        "titulo": "Kixi Capital — Identidade, Portal do Banco e Backoffice",
        "fontes": ["0-identidade.html", "2-banco.html", "3-backoffice.html"],
        "grupos": [
            ("Identidade visual", "Logótipo, cor, tipografia, motivos e componentes",
             ["00 · Identidade", "00 · Componentes"], 2),
            ("Portal do Banco", "Acesso, painel e validação de clientes", ["B01", "B02", "B03", "B04"], 2),
            ("Portal do Banco", "Candidaturas e ciclos", ["B05", "B06", "B07", "B08"], 2),
            ("Backoffice", "Operações e kixikilas", ["O01", "O02", "O03", "O04"], 2),
            ("Backoffice", "Liquidação", ["O05", "O06", "O07"], 2),
            ("Backoffice", "Controlo financeiro", ["O08", "O09", "O10"], 2),
        ],
    },
}

CSS_QUADROS = """
.quadro-fluxo { background: #EEF2F7; padding: 72px 80px 96px; display: flex; flex-direction: column; gap: 52px; }
.quadro-fluxo .grupo-cab { display: flex; align-items: center; gap: 28px; }
.quadro-fluxo .grupo-cab .div { width: 1px; height: 56px; background: #CBD5E1; }
.grupo-sup { font-size: 14px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; color: #5C687A; }
.grupo-tit { font-size: 44px; font-weight: 800; letter-spacing: -.025em; color: #051539; line-height: 1.1; }
.grupo-ecras { display: grid; gap: 64px; align-items: start; }
.quadro-fluxo .peca figcaption { font-size: 18px; font-weight: 800; color: #051539; margin-bottom: 14px; }
"""


def _figuras(html: str) -> dict[str, str]:
    """{data-nome: <figure>…</figure>} de um documento já construído."""
    return {re.search(r'data-nome="([^"]+)"', f)[1]: f
            for f in re.findall(r'<figure class="peca">.*?</figure>', html, re.S)}


def quadros_figma(nome: str, css: str) -> str:
    cfg = QUADROS[nome]
    figuras: dict[str, str] = {}
    for fonte in cfg["fontes"]:
        corpo = re.search(r'<div class="quadro">(.*)</div></body>', construir(fonte, css, "figma"), re.S)[1]
        figuras.update(_figuras(corpo))
    artigos = []
    for sup, tit, prefixos, colunas in cfg["grupos"]:
        escolhidas = [next(f for n, f in figuras.items() if n.startswith(p)) for p in prefixos]
        largura_ecra = 390 if prefixos[0][:2].isdigit() and prefixos[0][:2] not in ("19", "20", "00") else 1440
        largura = 160 + colunas * largura_ecra + (colunas - 1) * 64
        cab = (f'<div class="grupo-cab">{logo("kixi-logo", "44", "figma")}<span class="div"></span>'
               f'<div class="col" style="gap:4px"><span class="grupo-sup">{sup}</span><span class="grupo-tit">{tit}</span></div>'
               f'<span class="cresce"></span><span class="pilula-marca" style="align-self:center">Mockups MVP · identidade v1.1</span></div>')
        artigos.append(f'<article class="quadro-fluxo" aria-label="{sup} · {tit}" style="width:{largura}px">{cab}'
                       f'<div class="grupo-ecras" style="grid-template-columns:repeat({colunas},{largura_ecra}px)">'
                       f'{"".join(escolhidas)}</div></article>')
    return ("<!doctype html><html lang=\"pt\"><head><meta charset=\"utf-8\">"
            f"<title>{cfg['titulo']}</title><style>{css}{CSS_QUADROS}</style></head>"
            "<body style=\"padding:40px;background:#D9DFE8\"><div style=\"display:flex;flex-direction:column;gap:120px\">"
            f"{''.join(artigos)}</div></body></html>")


# ------------------------------------------------------------------ montagem
def construir(modelo: str, css: str, modo: str) -> str:
    html = (AQUI / modelo).read_text(encoding="utf-8")
    html = re.sub(r"\{\{i:([\w-]+)(?::(\d+))?\}\}", lambda m: icone(m[1], m[2] or "20"), html)
    html = re.sub(r"\{\{logo:([\w-]+):([\d.]+)\}\}", lambda m: logo(m[1], m[2], modo), html)
    html = re.sub(r"\{\{sb(?::(\w+))?\}\}", lambda m: barra_estado(m[1] or ""), html)
    html = re.sub(r"\{\{nav:(\w+)\}\}", lambda m: nav(m[1]), html)
    html = re.sub(r"\{\{lado:(\w+):(\w+)\}\}", lambda m: lado(m[1], m[2], modo), html)
    html = re.sub(r"\{\{topo-d:(\w+)\}\}", lambda m: topo_d(m[1]), html)
    html = re.sub(r"\{\{(montanhas|facetas|facetas-claras):(\d+):(\d+)(?::(\w+))?\}\}",
                  lambda m: motivo(m[1], m[2], m[3], m[4] or ""), html)
    html = re.sub(r"\{\{separador(-p)?:(\w+)\}\}", lambda m: separador(m[2], bool(m[1])), html)
    falta = re.findall(r"\{\{[^}]+\}\}", html)
    if falta:
        raise SystemExit(f"{modelo}: marcadores por resolver: {falta[:5]}")
    html = re.sub(r'(<section class="ecra[^"]*" data-nome="([^"]+)"[^>]*>)',
                  r'<figure class="peca"><figcaption>\2</figcaption>\1', html)
    html = html.replace("</section>", "</section></figure>")
    titulo = re.search(r"<!--\s*titulo:\s*(.+?)\s*-->", html)
    return ("<!doctype html><html lang=\"pt\"><head><meta charset=\"utf-8\">"
            f"<title>{titulo[1] if titulo else 'Kixi Capital'}</title><style>{css}</style></head>"
            f"<body><div class=\"quadro\">{html}</div></body></html>")


if __name__ == "__main__":
    css = (AQUI / "kixi.css").read_text(encoding="utf-8")
    (SAIDA / "figma").mkdir(exist_ok=True)
    for velho in (SAIDA / "figma").glob("*.html"):
        velho.unlink()
    modelos = sorted(AQUI.glob("*.html")) if len(sys.argv) < 2 else [AQUI / a for a in sys.argv[1:]]
    for modelo in modelos:
        (SAIDA / modelo.name).write_text(construir(modelo.name, css, "preview"), encoding="utf-8")
        n = (SAIDA / modelo.name).read_text(encoding="utf-8").count('<section class="ecra')
        print(f"{modelo.name}: {n} ecrãs · {(SAIDA / modelo.name).stat().st_size // 1024} KB")
    for nome in QUADROS:
        destino = SAIDA / "figma" / f"{nome}.html"
        destino.write_text(quadros_figma(nome, css), encoding="utf-8")
        print(f"figma/{nome}.html: {destino.read_text(encoding='utf-8').count('class=\"quadro-fluxo\"')} quadros · "
              f"{destino.stat().st_size // 1024} KB")
