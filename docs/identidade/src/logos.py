"""Gera as variantes do logótipo a partir de docs/identidade/logos/medidas.json.

    python docs/identidade/src/logos.py
"""

from __future__ import annotations

import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
LOGOS = RAIZ / "logos"
M = json.loads((LOGOS / "medidas.json").read_text(encoding="utf-8"))
C = M["caminhos"]

MARINHO = M["cores"]["kixi"]          # #041437 — "Kixi" e haste do símbolo
VERDE = M["cores"]["barras"]          # #0AA972 — barras
VERDE_NOME = M["cores"]["capital"]    # #09A36F — "Capital"
MENTA = "#21C492"                     # verde do protótipo sobre marinho (destaque em fundo escuro)
BRANCO = "#FFFFFF"

# Gradientes negativos: o marinho do original dá lugar ao branco; teal e verde ficam mais claros
# para manter contraste sobre o marinho de fundo.
LAMINA_NEG = [(0.0, "#FFFFFF"), (0.33, "#FFFFFF"), (0.5, "#C5EFE0"), (0.67, "#5ADBAE"), (0.83, "#2CCD97"),
              (1.0, MENTA)]
SETA_NEG = [(0.0, "#1F9E9C"), (0.5, "#1FB59A"), (1.0, MENTA)]


def _grad(id_, g, paragens=None) -> str:
    stops = "".join(f'<stop offset="{round(o, 3)}" stop-color="{c}"/>' for o, c in (paragens or g["paragens"]))
    return (f'<linearGradient id="{id_}" gradientUnits="userSpaceOnUse" x1="{g["x1"]}" y1="{g["y1"]}" '
            f'x2="{g["x2"]}" y2="{g["y2"]}">{stops}</linearGradient>')


def _svg(vb_w, vb_h, corpo, defs="", titulo="Kixi Capital", vb_x=0, vb_y=0, w=None, h=None) -> str:
    w = w or round(vb_w)
    h = h or round(vb_h)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb_x} {vb_y} {vb_w} {vb_h}" width="{w}" '
            f'height="{h}" role="img" aria-label="{titulo}"><title>{titulo}</title>'
            f'{f"<defs>{defs}</defs>" if defs else ""}{corpo}</svg>\n')


def simbolo(modo: str, pref: str) -> tuple[str, str]:
    """Devolve (defs, corpo) do símbolo. modo: positivo | negativo | branco | marinho."""
    if modo == "positivo":
        defs = _grad(f"{pref}-lamina", M["gradiente_lamina"]) + _grad(f"{pref}-seta", M["gradiente_seta"])
        cores = (f"url(#{pref}-lamina)", M["cores"]["haste"], f"url(#{pref}-seta)", VERDE)
    elif modo == "negativo":
        defs = (_grad(f"{pref}-lamina", M["gradiente_lamina"], LAMINA_NEG)
                + _grad(f"{pref}-seta", M["gradiente_seta"], SETA_NEG))
        cores = (f"url(#{pref}-lamina)", BRANCO, f"url(#{pref}-seta)", MENTA)
    else:
        cor = BRANCO if modo == "branco" else MARINHO
        defs, cores = "", (cor, cor, cor, cor)
    corpo = (f'<g id="simbolo"><path id="lamina" fill="{cores[0]}" d="{C["lamina"]}"/>'
             f'<path id="haste" fill="{cores[1]}" d="{C["haste"]}"/>'
             f'<path id="seta" fill="{cores[2]}" d="{C["seta"]}"/>'
             f'<path id="barras" fill="{cores[3]}" d="{C["barras"]}"/></g>')
    return defs, corpo


def nome(modo: str) -> str:
    cor_k, cor_c = {
        "positivo": (MARINHO, VERDE_NOME), "negativo": (BRANCO, MENTA),
        "branco": (BRANCO, BRANCO), "marinho": (MARINHO, MARINHO),
    }[modo]
    return (f'<g id="nome"><path id="kixi" fill="{cor_k}" fill-rule="evenodd" d="{C["kixi"]}"/>'
            f'<path id="capital" fill="{cor_c}" fill-rule="evenodd" d="{C["capital"]}"/></g>')


def main() -> None:
    W, H, SW = M["largura"], M["altura"], M["simbolo_largura"]
    ficheiros = {}
    for modo in ("positivo", "negativo", "branco", "marinho"):
        sufixo = "" if modo == "positivo" else f"-{modo}"
        defs, corpo = simbolo(modo, "kx")
        ficheiros[f"kixi-logo{sufixo}.svg"] = _svg(W, H, corpo + nome(modo), defs)
        ficheiros[f"kixi-simbolo{sufixo}.svg"] = _svg(SW, H, corpo, defs, titulo="Kixi Capital — símbolo")

    # vertical: símbolo centrado sobre o nome
    nome_x0 = 314.9   # início do "K" de Kixi (coordenadas do horizontal)
    nome_y0, nome_y1 = 81.9, 250.0
    nome_w = W - nome_x0
    gap = 64
    vw = round(nome_w, 2)
    vh = round(H + gap + (nome_y1 - nome_y0), 2)
    sx = round((nome_w - SW) / 2, 2)
    for modo in ("positivo", "negativo"):
        defs, corpo = simbolo(modo, "kv")
        sufixo = "" if modo == "positivo" else "-negativo"
        corpo_v = (f'<g transform="translate({sx} 0)">{corpo}</g>'
                   f'<g transform="translate({-nome_x0} {round(H + gap - nome_y0, 2)})">{nome(modo)}</g>')
        ficheiros[f"kixi-logo-vertical{sufixo}.svg"] = _svg(vw, vh, corpo_v, defs)

    # ícone de aplicação 1024x1024: símbolo negativo sobre marinho com faceta e montanha da identidade
    defs, corpo = simbolo("negativo", "ki")
    escala = round(560 / H, 4)
    tx = round((1024 - SW * escala) / 2, 2)
    ty = round((1024 - H * escala) / 2, 2)
    fundo = ('<linearGradient id="ki-fundo" x1="0" y1="0" x2="1" y2="1">'
             '<stop offset="0" stop-color="#001F5F"/><stop offset="1" stop-color="#031448"/></linearGradient>')
    corpo_i = ('<rect width="1024" height="1024" rx="224" fill="url(#ki-fundo)"/>'
               '<path d="M0 224A224 224 0 0 1 224 0H620L0 470Z" fill="#08916E" fill-opacity="0.3"/>'
               '<path d="M0 120A120 120 0 0 1 120 0H330L0 250Z" fill="#12C48B" fill-opacity="0.14"/>'
               f'<g transform="translate({tx} {ty}) scale({escala})">{corpo}</g>')
    ficheiros["kixi-icone-app.svg"] = _svg(1024, 1024, corpo_i, fundo + defs, titulo="Kixi Capital — ícone")

    for nome_f, conteudo in ficheiros.items():
        (LOGOS / nome_f).write_text(conteudo, encoding="utf-8")
        print(f"{nome_f}: {len(conteudo) // 1024 + 1} KB")


if __name__ == "__main__":
    main()
