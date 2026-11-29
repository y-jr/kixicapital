"""Achata um SVG para o conversor HTML→Figma (html_to_figma).

O conversor ignora a escala do viewBox e transforma mal gradientes userSpaceOnUse. Este módulo
produz um SVG equivalente em que:
- todas as coordenadas já estão em píxeis de apresentação (viewBox = 0 0 largura altura);
- as transformações translate/scale dos <g> são aplicadas aos caminhos;
- <rect> vira <path>;
- gradientes userSpaceOnUse passam a objectBoundingBox (frações da caixa real de cada forma,
  calculada amostrando as curvas), um gradiente por forma.
Suporta o subconjunto usado nos logótipos de docs/identidade/logos.
"""

from __future__ import annotations

import itertools
import re
import xml.etree.ElementTree as ET

NS = "{http://www.w3.org/2000/svg}"
_TOK = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
_PARAMS = {"m": 2, "l": 2, "h": 1, "v": 1, "c": 6, "s": 4, "q": 4, "t": 2, "a": 7, "z": 0}
_ids = itertools.count(1)


def _n(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _transform(attr: str | None):
    s, a, b = 1.0, 0.0, 0.0
    if not attr:
        return s, a, b
    for nome, args in re.findall(r"(translate|scale)\(([^)]*)\)", attr):
        nums = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if nome == "translate":
            tx, ty = nums[0], nums[1] if len(nums) > 1 else 0.0
            a, b = a + s * tx, b + s * ty
        else:
            s *= nums[0]
    return s, a, b


def _compor(pai, filho):
    sp, ap, bp = pai
    sc, ac, bc = filho
    return sp * sc, sp * ac + ap, sp * bc + bp


def transformar_d(d: str, T) -> tuple[str, list[tuple[float, float]]]:
    """Aplica T=(s,a,b) ao caminho; devolve (d novo, pontos absolutos amostrados para a caixa)."""
    s, a, b = T
    toks = _TOK.findall(d)
    out: list[str] = []
    pts: list[tuple[float, float]] = []
    i, cmd = 0, ""
    cx = cy = sx = sy = 0.0  # ponto corrente e início do subcaminho (já transformados)
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            out.append(cmd)
            if cmd in "Zz":
                cx, cy = sx, sy
            continue
        low = cmd.lower()
        n = _PARAMS[low]
        vals = [float(v) for v in toks[i:i + n]]
        i += n
        rel = cmd.islower()
        if low == "a":
            rx, ry, rot, fa, fs, x, y = vals
            nx, ny = (s * x, s * y) if rel else (s * x + a, s * y + b)
            out += [_n(s * rx), _n(s * ry), _n(rot), str(int(fa)), str(int(fs)), _n(nx), _n(ny)]
            ex, ey = (cx + nx, cy + ny) if rel else (nx, ny)
            pts += [(cx, cy), (ex, ey)]
            cx, cy = ex, ey
            continue
        if low == "h":
            nx = s * vals[0] if rel else s * vals[0] + a
            out.append(_n(nx))
            cx = cx + nx if rel else nx
            pts.append((cx, cy))
            continue
        if low == "v":
            ny = s * vals[0] if rel else s * vals[0] + b
            out.append(_n(ny))
            cy = cy + ny if rel else ny
            pts.append((cx, cy))
            continue
        coords = []
        for k in range(0, n, 2):
            x, y = vals[k], vals[k + 1]
            nx, ny = (s * x, s * y) if rel else (s * x + a, s * y + b)
            out += [_n(nx), _n(ny)]
            coords.append((cx + nx, cy + ny) if rel else (nx, ny))
        if low == "m":
            cx, cy = coords[-1]
            sx, sy = cx, cy
            pts.append((cx, cy))
        elif low == "c":
            p0 = (cx, cy)
            p1, p2, p3 = coords
            for j in range(1, 17):
                u = j / 16
                mu = 1 - u
                pts.append((mu ** 3 * p0[0] + 3 * mu ** 2 * u * p1[0] + 3 * mu * u ** 2 * p2[0] + u ** 3 * p3[0],
                            mu ** 3 * p0[1] + 3 * mu ** 2 * u * p1[1] + 3 * mu * u ** 2 * p2[1] + u ** 3 * p3[1]))
            cx, cy = p3
        else:  # l, s, q, t: pontos finais (suficiente para a caixa dos nossos logótipos)
            cx, cy = coords[-1]
            pts += coords
        if low == "m":
            cmd = "l" if rel else "L"  # pares seguintes a M são L
    return " ".join(out), pts


def _rect_d(el, T) -> tuple[str, list]:
    x = float(el.get("x", 0)); y = float(el.get("y", 0))
    w = float(el.get("width")); h = float(el.get("height"))
    r = float(el.get("rx", el.get("ry", 0)))
    d = (f"M{x + r} {y}H{x + w - r}A{r} {r} 0 0 1 {x + w} {y + r}V{y + h - r}A{r} {r} 0 0 1 {x + w - r} {y + h}"
         f"H{x + r}A{r} {r} 0 0 1 {x} {y + h - r}V{y + r}A{r} {r} 0 0 1 {x + r} {y}Z")
    return transformar_d(d, T)


def achatar(svg: str, altura: float) -> str:
    raiz = ET.fromstring(svg)
    vb = [float(v) for v in raiz.get("viewBox").split()]
    k = altura / vb[3]
    largura = vb[2] * k
    T0 = (k, -vb[0] * k, -vb[1] * k)

    grads = {}
    for g in raiz.iter(f"{NS}linearGradient"):
        grads[g.get("id")] = g

    defs, corpo = [], []

    def grad_para(id_ref: str, T, pts) -> str:
        g = grads[id_ref]
        stops = "".join(
            f'<stop offset="{st.get("offset")}" stop-color="{st.get("stop-color")}"'
            + (f' stop-opacity="{st.get("stop-opacity")}"' if st.get("stop-opacity") else "") + "/>"
            for st in g.iter(f"{NS}stop"))
        novo = f"gf{next(_ids)}"
        if g.get("gradientUnits") == "userSpaceOnUse":
            s, a, b = T
            x1, y1 = s * float(g.get("x1")) + a, s * float(g.get("y1")) + b
            x2, y2 = s * float(g.get("x2")) + a, s * float(g.get("y2")) + b
            xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
            bx, by = min(xs), min(ys)
            bw, bh = max(xs) - bx or 1, max(ys) - by or 1
            f = lambda v, o, t: round((v - o) / t, 4)  # noqa: E731
            attrs = f'x1="{f(x1, bx, bw)}" y1="{f(y1, by, bh)}" x2="{f(x2, bx, bw)}" y2="{f(y2, by, bh)}"'
        else:
            attrs = " ".join(f'{c}="{g.get(c)}"' for c in ("x1", "y1", "x2", "y2") if g.get(c) is not None)
        defs.append(f'<linearGradient id="{novo}" {attrs}>{stops}</linearGradient>')
        return f"url(#{novo})"

    def andar(el, T):
        tag = el.tag.replace(NS, "")
        if tag in ("defs", "title", "linearGradient"):
            return
        if tag in ("g", "svg"):
            T2 = _compor(T, _transform(el.get("transform"))) if tag == "g" else T
            for filho in el:
                andar(filho, T2)
            return
        if tag == "path":
            d, pts = transformar_d(el.get("d"), T)
        elif tag == "rect":
            d, pts = _rect_d(el, T)
        else:
            return
        fill = el.get("fill", "#000000")
        m = re.match(r"url\(#([^)]+)\)", fill)
        if m:
            fill = grad_para(m[1], T, pts)
        extra = ""
        for at in ("fill-rule", "fill-opacity", "opacity"):
            if el.get(at):
                extra += f' {at}="{el.get(at)}"'
        corpo.append(f'<path d="{d}" fill="{fill}"{extra}/>')

    andar(raiz, T0)
    w, h = _n(largura), _n(altura)
    return (f'<svg class="ic" xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'{"<defs>" + "".join(defs) + "</defs>" if defs else ""}{"".join(corpo)}</svg>')
