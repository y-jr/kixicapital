"""Reconstrói o logótipo Kixi Capital em vetor a partir do raster da apresentação v1.1.

    python docs/identidade/src/vetorizar.py

Entrada: docs/identidade/origem/kixi-logo-origem.png (1126x435, JPEG extraído da página 1)
Saída:   docs/identidade/logos/*.svg e docs/identidade/logos/medidas.json

Regularizações (o original foi gerado em raster e tem pequenas irregularidades):
- pontos dos "i" passam a círculos perfeitos (ajuste por mínimos quadrados);
- as 3 barras passam a retângulos arredondados de largura, passo e base iguais;
- tudo o resto é traçado fielmente (erro máximo 0,3 px no raster original).
A assinatura "Investe hoje. Constrói o teu futuro." não é incluída: na apresentação o
logótipo aparece sempre sem ela e o texto colide com o posicionamento (poupança, não investimento).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from matplotlib.path import Path as MPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tracar import (ajustar_circulo, ajustar_contorno, caminho, carregar, circulo,  # noqa: E402
                    contornos, erodir, gradiente_linear, hexa, retangulo_arredondado)

RAIZ = Path(__file__).resolve().parents[1]
ORIGEM = RAIZ / "origem" / "kixi-logo-origem.png"
SAIDA = RAIZ / "logos"


def mascara_de(contorno_pts, forma, buracos=()):
    h, w = forma
    x0, y0 = np.floor(contorno_pts.min(axis=0)).astype(int)
    x1, y1 = np.ceil(contorno_pts.max(axis=0)).astype(int)
    xs, ys = np.meshgrid(np.arange(max(0, x0), min(w, x1)) + 0.5, np.arange(max(0, y0), min(h, y1)) + 0.5)
    pts = np.column_stack([xs.ravel(), ys.ravel()])
    dentro = MPath(contorno_pts).contains_points(pts)
    for b in buracos:
        dentro &= ~MPath(b).contains_points(pts)
    m = np.zeros(forma, dtype=bool)
    m[ys.astype(int).ravel()[dentro], xs.astype(int).ravel()[dentro]] = True
    return m


def recortar_x_max(pts: np.ndarray, x_max: float) -> np.ndarray:
    """Sutherland–Hodgman contra o semiplano x <= x_max (mantém a ordem do contorno)."""
    out = []
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        ina, inb = a[0] <= x_max, b[0] <= x_max
        if ina:
            out.append(a)
        if ina != inb:
            t = (x_max - a[0]) / (b[0] - a[0])
            out.append(a + t * (b - a))
    return np.array(out)


def main() -> None:
    rgb, tinta = carregar(ORIGEM)
    forma = tinta.shape
    cs = contornos(tinta)

    def escolher(cond):
        return [c for c in cs if cond(*c.caixa, c.area)]

    v = escolher(lambda x0, y0, x1, y1, a: x1 < 260 and y0 < 60 and a > 10000)[0]
    seta = escolher(lambda x0, y0, x1, y1, a: x1 < 260 and 150 < y0 < 200 and a > 5000)[0]
    barras = sorted(escolher(lambda x0, y0, x1, y1, a: 100 < x0 < 210 and y0 > 240 and y1 > 330 and a > 500),
                    key=lambda c: c.caixa[0])
    letras = [c for c in cs if c.caixa[0] > 330 and c.caixa[1] < 300]
    kixi = [c for c in letras if c.caixa[2] < 680]
    capital = [c for c in letras if c.caixa[0] > 700]
    assert len(barras) == 3 and len(kixi) == 6 and len(capital) == 11, (len(barras), len(kixi), len(capital))

    # ---------------------------------------------------------- cores
    def mediana(contorno_lista):
        m = np.zeros(forma, dtype=bool)
        externos = [c for c in contorno_lista if c.area > 0]
        internos = [c.pts for c in contorno_lista if c.area < 0]
        for c in externos:
            m |= mascara_de(c.pts, forma, internos)
        m = erodir(m, 2) & (tinta > 0.85)
        return hexa(np.median(rgb[m], axis=0)), int(m.sum())

    cor_kixi, n1 = mediana(kixi)
    cor_capital, n2 = mediana(capital)
    cor_barras, n3 = mediana(barras)

    # A forma "V" = haste vertical marinho + lâmina diagonal em gradiente. No original o
    # gradiente corre ao longo da lâmina e a haste é marinho sólido, por isso o gradiente é
    # ajustado só na lâmina e a haste vira uma camada própria (V recortado a x < X_HASTE).
    cheia_v = mascara_de(v.pts, forma)
    bordas = []
    for y in range(75, 140, 5):
        xs = np.nonzero(cheia_v[y])[0]
        corte = np.nonzero(np.diff(xs) > 1)[0]
        bordas.append(int(xs[corte[0]] if len(corte) else xs.max()) + 1)
    x_haste = float(np.median(bordas)) + 0.5
    xx = np.tile(np.arange(forma[1]) + 0.5, (forma[0], 1))
    m_v = erodir(cheia_v, 2) & (tinta > 0.85)
    m_lamina = m_v & (xx >= x_haste)
    cor_haste = hexa(np.median(rgb[m_v & (xx < x_haste - 1)], axis=0))
    m_seta = erodir(mascara_de(seta.pts, forma), 2) & (tinta > 0.85)
    g_v = gradiente_linear(rgb, m_lamina, paragens=7)
    g_seta = gradiente_linear(rgb, m_seta, paragens=6)
    haste_pts = recortar_x_max(v.pts, x_haste)

    # ---------------------------------------------------------- geometria
    # barras: retângulos arredondados iguais
    caixas = np.array([b.caixa for b in barras])
    largura = float(np.mean(caixas[:, 2] - caixas[:, 0]))
    passo = float(np.mean(np.diff(caixas[:, 0])))
    base = float(np.mean(caixas[:, 3]))
    x_ini = float(caixas[0, 0])
    topos = []
    for b in barras:
        x0, y0, x1, y1 = b.caixa
        p = b.pts
        meio = (p[:, 0] > x0 + 0.3 * (x1 - x0)) & (p[:, 0] < x1 - 0.3 * (x1 - x0)) & (p[:, 1] < (y0 + y1) / 2)
        topos.append(float(np.median(p[meio, 1])))
    raio_barra = round(0.1 * largura, 2)
    geo_barras = [(x_ini + i * passo, topos[i], x_ini + i * passo + largura, base) for i in range(3)]

    def letras_path(grupo, dx, dy):
        partes = []
        for c in grupo:
            x0, y0, x1, y1 = c.caixa
            redondo = c.perimetro ** 2 / (4 * np.pi * abs(c.area)) < 1.05 and abs(c.area) < 800 and c.area > 0
            if redondo:
                cx, cy, r = ajustar_circulo(c.pts)
                partes.append(circulo(cx, cy, r, dx, dy))
            else:
                partes.append(caminho(ajustar_contorno(c.pts), dx=dx, dy=dy))
        return "".join(partes)

    # enquadramento: origem no canto superior esquerdo do símbolo, margem 0
    todos = np.vstack([v.pts, seta.pts] + [b.pts for b in barras] + [c.pts for c in kixi + capital])
    minx, miny = todos.min(axis=0)
    maxx, maxy = todos.max(axis=0)
    minx = min(minx, x_ini)
    dx, dy = -float(minx), -float(miny)
    largura_total = float(maxx - minx)
    altura_total = float(max(maxy, base) - miny)
    simbolo_dir = float(max(v.caixa[2], seta.caixa[2], geo_barras[-1][2]) - minx)

    d_v = caminho(ajustar_contorno(v.pts), dx=dx, dy=dy)
    d_haste = caminho(ajustar_contorno(haste_pts), dx=dx, dy=dy)
    d_seta = caminho(ajustar_contorno(seta.pts), dx=dx, dy=dy)
    d_barras = "".join(retangulo_arredondado(*g, raio_barra, dx=dx, dy=dy) for g in geo_barras)
    d_kixi = letras_path(kixi, dx, dy)
    d_capital = letras_path(capital, dx, dy)

    def grad(g):
        p0, p1, paragens, erro, angulo = g
        return {"x1": round(p0[0] + dx, 2), "y1": round(p0[1] + dy, 2), "x2": round(p1[0] + dx, 2),
                "y2": round(p1[1] + dy, 2), "paragens": paragens, "erro_medio_rgb": round(erro, 2),
                "angulo_graus": round(angulo, 2)}

    medidas = {
        "origem": str(ORIGEM.relative_to(RAIZ.parent.parent)).replace("\\", "/"),
        "largura": round(largura_total, 2), "altura": round(altura_total, 2),
        "simbolo_largura": round(simbolo_dir, 2),
        "cores": {"kixi": cor_kixi, "capital": cor_capital, "barras": cor_barras, "haste": cor_haste},
        "x_haste": round(x_haste + dx, 2),
        "amostras": {"kixi": n1, "capital": n2, "barras": n3},
        "gradiente_lamina": grad(g_v), "gradiente_seta": grad(g_seta),
        "barras": {"largura": round(largura, 2), "passo": round(passo, 2), "raio": raio_barra,
                   "topos": [round(t + dy, 2) for t in topos], "base": round(base + dy, 2)},
        "caminhos": {"lamina": d_v, "haste": d_haste, "seta": d_seta, "barras": d_barras,
                     "kixi": d_kixi, "capital": d_capital},
    }
    SAIDA.mkdir(parents=True, exist_ok=True)
    (SAIDA / "medidas.json").write_text(json.dumps(medidas, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in medidas.items() if k != "caminhos"}, ensure_ascii=False, indent=1))
    print({k: len(v) for k, v in medidas["caminhos"].items()})


if __name__ == "__main__":
    main()
