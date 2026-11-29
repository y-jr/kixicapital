"""Traçado vetorial de rasters de logótipo: contornos subpixel + ajuste de Bézier cúbicas.

Método (sem dependências além de numpy, Pillow e contourpy, que vem com o matplotlib):
1. tinta = 255 - min(R, G, B): o fundo branco vale 0; marinho, teal e verde valem ~0,96
2. desfoque gaussiano leve no original (remove o ruído de JPEG) e ampliação bicúbica
3. iso-linha a meia intensidade com contourpy (precisão subpixel)
4. deteção de cantos verdadeiros (viragem concentrada num arco curto)
5. ajuste de Bézier cúbicas entre cantos (Philip J. Schneider, Graphics Gems, 1990),
   com troços quase retos emitidos como linhas
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import contourpy
import numpy as np
from PIL import Image

# ---------------------------------------------------------------- imagem


def carregar(caminho) -> tuple[np.ndarray, np.ndarray]:
    rgb = np.asarray(Image.open(caminho).convert("RGB")).astype(np.float64)
    tinta = (255.0 - rgb.min(axis=2)) / 255.0
    return rgb, tinta


def _gauss(sigma: float) -> np.ndarray:
    r = max(1, int(math.ceil(3 * sigma)))
    x = np.arange(-r, r + 1, dtype=np.float64)
    k = np.exp(-(x ** 2) / (2 * sigma ** 2))
    return k / k.sum()


def _conv1d(a: np.ndarray, k: np.ndarray, eixo: int) -> np.ndarray:
    r = len(k) // 2
    pad = [(0, 0), (0, 0)]
    pad[eixo] = (r, r)
    p = np.pad(a, pad, mode="edge")
    n = a.shape[eixo]
    out = np.zeros_like(a)
    for i, w in enumerate(k):
        sl = [slice(None), slice(None)]
        sl[eixo] = slice(i, i + n)
        out += w * p[tuple(sl)]
    return out


def desfocar(a: np.ndarray, sigma: float) -> np.ndarray:
    k = _gauss(sigma)
    return _conv1d(_conv1d(a, k, 0), k, 1)


def ampliar(a: np.ndarray, escala: int) -> np.ndarray:
    im = Image.fromarray(a.astype(np.float32))
    return np.asarray(im.resize((a.shape[1] * escala, a.shape[0] * escala), Image.BICUBIC), dtype=np.float64)


def erodir(mascara: np.ndarray, raio: int) -> np.ndarray:
    m = mascara.copy()
    for _ in range(raio):
        p = np.pad(m, 1, mode="constant", constant_values=False)
        m = (p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:])
    return m


# ---------------------------------------------------------------- contornos


@dataclass
class Contorno:
    pts: np.ndarray  # (n, 2) em coordenadas SVG do raster original (píxel k ocupa [k, k+1])

    @property
    def area(self) -> float:
        x, y = self.pts[:, 0], self.pts[:, 1]
        return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))

    @property
    def caixa(self) -> tuple[float, float, float, float]:
        return (float(self.pts[:, 0].min()), float(self.pts[:, 1].min()),
                float(self.pts[:, 0].max()), float(self.pts[:, 1].max()))

    @property
    def centro(self) -> tuple[float, float]:
        c = self.pts.mean(axis=0)
        return float(c[0]), float(c[1])

    @property
    def perimetro(self) -> float:
        return float(np.linalg.norm(np.roll(self.pts, -1, 0) - self.pts, axis=1).sum())


def contornos(tinta: np.ndarray, escala: int = 4, sigma: float = 0.6, nivel: float = 0.48,
              sigma_ampliado: float = 0.8, min_pts: int = 12) -> list[Contorno]:
    campo = ampliar(desfocar(tinta, sigma), escala)
    if sigma_ampliado:
        campo = desfocar(campo, sigma_ampliado)
    gen = contourpy.contour_generator(z=campo, line_type=contourpy.LineType.Separate)
    res = []
    for linha in gen.lines(nivel):
        pts = (np.asarray(linha, dtype=np.float64) + 0.5) / escala
        if len(pts) < min_pts:
            continue
        if np.linalg.norm(pts[0] - pts[-1]) < 1e-9:
            pts = pts[:-1]
        res.append(Contorno(pts))
    return res


# ---------------------------------------------------------------- cantos


def _arco(pts: np.ndarray) -> tuple[np.ndarray, float]:
    seg = np.linalg.norm(np.roll(pts, -1, 0) - pts, axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    return s, float(s[-1])


def _angulos(pts: np.ndarray, L: float) -> np.ndarray:
    n = len(pts)
    s, total = _arco(pts)
    base = s[:-1]
    s_ext = np.concatenate([base - total, base, base + total])
    idx_ext = np.concatenate([np.arange(n)] * 3)
    jf = np.clip(np.searchsorted(s_ext, base + L), 0, 3 * n - 1)
    jb = np.clip(np.searchsorted(s_ext, base - L) - 1, 0, 3 * n - 1)
    v1 = pts - pts[idx_ext[jb]]
    v2 = pts[idx_ext[jf]] - pts
    n1 = np.linalg.norm(v1, axis=1) + 1e-12
    n2 = np.linalg.norm(v2, axis=1) + 1e-12
    cos = np.clip((v1 * v2).sum(axis=1) / (n1 * n2), -1, 1)
    return np.degrees(np.arccos(cos))


def cantos(pts: np.ndarray, L_curto: float = 1.3, L_longo: float = 3.2,
           ang_min: float = 30.0, concentracao: float = 0.62) -> list[int]:
    """Índices de cantos verdadeiros: a viragem medida num arco curto já é quase toda a
    viragem medida num arco longo (numa curva suave a viragem cresce com o arco)."""
    a_c = _angulos(pts, L_curto)
    a_l = _angulos(pts, L_longo)
    cand = np.where((a_c > ang_min) & (a_c > concentracao * a_l))[0]
    if len(cand) == 0:
        return []
    s, total = _arco(pts)
    ordem = cand[np.argsort(-a_c[cand])]
    aceites: list[int] = []
    for i in ordem:
        ok = True
        for j in aceites:
            d = abs(s[i] - s[j])
            d = min(d, total - d)
            if d < 2.2 * L_curto:
                ok = False
                break
        if ok:
            aceites.append(int(i))
    return sorted(aceites)


# ---------------------------------------------------------------- Bézier (Schneider)


def _bz(b, t):
    mt = 1 - t
    return ((mt ** 3)[:, None] * b[0] + (3 * mt ** 2 * t)[:, None] * b[1]
            + (3 * mt * t ** 2)[:, None] * b[2] + (t ** 3)[:, None] * b[3])


def _bz1(b, t):
    mt = 1 - t
    return ((3 * mt ** 2)[:, None] * (b[1] - b[0]) + (6 * mt * t)[:, None] * (b[2] - b[1])
            + (3 * t ** 2)[:, None] * (b[3] - b[2]))


def _bz2(b, t):
    return ((6 * (1 - t))[:, None] * (b[2] - 2 * b[1] + b[0]) + (6 * t)[:, None] * (b[3] - 2 * b[2] + b[1]))


def _unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def _parametrizar(pts):
    d = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    return d / d[-1] if d[-1] > 0 else d


def _gerar(pts, u, t1, t2):
    p0, p3 = pts[0], pts[-1]
    A1 = t1[None, :] * (3 * (1 - u) ** 2 * u)[:, None]
    A2 = t2[None, :] * (3 * (1 - u) * u ** 2)[:, None]
    c00, c01, c11 = (A1 * A1).sum(), (A1 * A2).sum(), (A2 * A2).sum()
    tmp = pts - _bz(np.array([p0, p0, p3, p3]), u)
    x0, x1 = (A1 * tmp).sum(), (A2 * tmp).sum()
    det = c00 * c11 - c01 * c01
    seg = np.linalg.norm(p3 - p0)
    if abs(det) > 1e-12:
        a1 = (x0 * c11 - x1 * c01) / det
        a2 = (c00 * x1 - c01 * x0) / det
    else:
        a1 = a2 = seg / 3
    if a1 < 1e-6 * seg or a2 < 1e-6 * seg:
        a1 = a2 = seg / 3
    return np.array([p0, p0 + t1 * a1, p3 + t2 * a2, p3])


def _erro(pts, b, u):
    d2 = ((_bz(b, u) - pts) ** 2).sum(axis=1)
    i = int(np.argmax(d2[1:-1])) + 1 if len(pts) > 2 else 1
    return math.sqrt(float(d2.max())), i


def _reparam(b, pts, u):
    q, q1, q2 = _bz(b, u), _bz1(b, u), _bz2(b, u)
    num = ((q - pts) * q1).sum(axis=1)
    den = (q1 * q1).sum(axis=1) + ((q - pts) * q2).sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        nu = np.where(np.abs(den) > 1e-12, u - num / den, u)
    return np.clip(nu, 0, 1)


def ajustar(pts, t1, t2, erro, prof=0):
    if len(pts) == 2 or prof > 40:
        d = np.linalg.norm(pts[-1] - pts[0]) / 3
        return [np.array([pts[0], pts[0] + t1 * d, pts[-1] + t2 * d, pts[-1]])]
    u = _parametrizar(pts)
    b = _gerar(pts, u, t1, t2)
    emax, corte = _erro(pts, b, u)
    if emax < erro:
        return [b]
    if emax < erro * 4:
        for _ in range(16):
            u = _reparam(b, pts, u)
            b = _gerar(pts, u, t1, t2)
            emax, corte = _erro(pts, b, u)
            if emax < erro:
                return [b]
    corte = min(max(corte, 1), len(pts) - 2)
    tc = _unit(pts[corte - 1] - pts[corte + 1])
    return ajustar(pts[:corte + 1], t1, tc, erro, prof + 1) + ajustar(pts[corte:], -tc, t2, erro, prof + 1)


def _ponto_a(pts, s, alvo):
    """Ponto da polilinha aberta à distância de arco `alvo` (a partir do início)."""
    j = int(np.clip(np.searchsorted(s, alvo), 1, len(pts) - 1))
    return pts[j]


def ajustar_contorno(pts: np.ndarray, erro: float = 0.3, passo: float = 0.4,
                     cantos_idx: list[int] | None = None) -> list[np.ndarray]:
    """Devolve uma lista de Bézier cúbicas (4x2) que fecham o contorno."""
    if cantos_idx is None:
        cantos_idx = cantos(pts)
    n = len(pts)
    if not cantos_idx:
        cantos_idx = [0]
        sem_cantos = True
    else:
        sem_cantos = False
    curvas: list[np.ndarray] = []
    for k, c0 in enumerate(cantos_idx):
        c1 = cantos_idx[(k + 1) % len(cantos_idx)]
        if c1 <= c0:
            idx = list(range(c0, n)) + list(range(0, c1 + 1))
        else:
            idx = list(range(c0, c1 + 1))
        seg = pts[idx]
        # reamostra para ~passo px (acelera e reduz ruído)
        s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(seg, axis=0), axis=1))])
        if s[-1] < 1e-6:
            continue
        m = max(2, int(s[-1] / passo) + 1)
        alvos = np.linspace(0, s[-1], m)
        seg = np.column_stack([np.interp(alvos, s, seg[:, 0]), np.interp(alvos, s, seg[:, 1])])
        s = alvos
        L = min(1.2, s[-1] / 3)
        if sem_cantos:
            t = _unit(_ponto_a(seg, s, L) - _ponto_a(seg, s, s[-1] - L))
            t1, t2 = t, -t
        else:
            t1 = _unit(_ponto_a(seg, s, L) - seg[0])
            t2 = _unit(_ponto_a(seg, s, s[-1] - L) - seg[-1])
        curvas += ajustar(seg, t1, t2, erro)
    return curvas


# ---------------------------------------------------------------- saída SVG


def _f(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def caminho(curvas: list[np.ndarray], tol_reta: float = 0.15, dx: float = 0, dy: float = 0) -> str:
    if not curvas:
        return ""
    off = np.array([dx, dy])
    p0 = curvas[0][0] + off
    partes = [f"M{_f(p0[0])} {_f(p0[1])}"]
    for b in curvas:
        b = b + off
        corda = b[3] - b[0]
        L = np.linalg.norm(corda)
        if L > 0.6:
            nrm = np.array([-corda[1], corda[0]]) / L
            d1, d2 = abs(np.dot(b[1] - b[0], nrm)), abs(np.dot(b[2] - b[0], nrm))
            reta = d1 < tol_reta and d2 < tol_reta
        else:
            reta = True
        if reta:
            partes.append(f"L{_f(b[3][0])} {_f(b[3][1])}")
        else:
            partes.append("C" + " ".join(f"{_f(p[0])} {_f(p[1])}" for p in b[1:]))
    partes.append("Z")
    return "".join(partes)


def circulo(cx: float, cy: float, r: float, dx: float = 0, dy: float = 0) -> str:
    cx, cy = cx + dx, cy + dy
    return (f"M{_f(cx - r)} {_f(cy)}a{_f(r)} {_f(r)} 0 1 0 {_f(2 * r)} 0"
            f"a{_f(r)} {_f(r)} 0 1 0 {_f(-2 * r)} 0Z")


def retangulo_arredondado(x0, y0, x1, y1, r, dx=0, dy=0) -> str:
    x0, x1, y0, y1 = x0 + dx, x1 + dx, y0 + dy, y1 + dy
    return (f"M{_f(x0 + r)} {_f(y0)}H{_f(x1 - r)}A{_f(r)} {_f(r)} 0 0 1 {_f(x1)} {_f(y0 + r)}"
            f"V{_f(y1 - r)}A{_f(r)} {_f(r)} 0 0 1 {_f(x1 - r)} {_f(y1)}H{_f(x0 + r)}"
            f"A{_f(r)} {_f(r)} 0 0 1 {_f(x0)} {_f(y1 - r)}V{_f(y0 + r)}A{_f(r)} {_f(r)} 0 0 1 {_f(x0 + r)} {_f(y0)}Z")


def ajustar_circulo(pts: np.ndarray) -> tuple[float, float, float]:
    """Círculo por mínimos quadrados (Kåsa)."""
    x, y = pts[:, 0], pts[:, 1]
    A = np.column_stack([x, y, np.ones_like(x)])
    bb = x ** 2 + y ** 2
    c, *_ = np.linalg.lstsq(A, bb, rcond=None)
    cx, cy = c[0] / 2, c[1] / 2
    r = math.sqrt(c[2] + cx ** 2 + cy ** 2)
    return float(cx), float(cy), float(r)


def hexa(c) -> str:
    return "#%02X%02X%02X" % tuple(int(round(min(255, max(0, v)))) for v in c)


def _ajuste_ao_longo(P, C, d, paragens):
    s = P @ d
    s0, s1 = np.percentile(s, 0.5), np.percentile(s, 99.5)
    offs = np.linspace(0, 1, paragens)
    meia = (s1 - s0) / (paragens - 1) / 2
    cores = []
    for o in offs:
        alvo = s0 + o * (s1 - s0)
        sel = np.abs(s - alvo) <= meia
        cores.append(np.median(C[sel], axis=0) if sel.any() else C[np.argmin(np.abs(s - alvo))])
    cores = np.array(cores)
    t = np.clip((s - s0) / (s1 - s0), 0, 1)
    pred = np.column_stack([np.interp(t, offs, cores[:, k]) for k in range(3)])
    return float(np.abs(pred - C).mean()), s0, s1, offs, cores


def gradiente_linear(rgb: np.ndarray, mascara: np.ndarray, paragens: int = 5, fixo=None):
    """Ajusta um gradiente linear às cores dentro da máscara.

    A direção é procurada (passos de 2°, depois 0,25°) para minimizar o erro médio de
    reconstrução das cores com paragens nas medianas; `fixo` impõe um vetor de direção.
    Devolve (p0, p1, [(offset, cor_hex)], erro_medio, angulo_graus).
    """
    ys, xs = np.nonzero(mascara)
    P = np.column_stack([xs + 0.5, ys + 0.5])
    C = rgb[ys, xs]
    if fixo is not None:
        melhor_d = _unit(np.asarray(fixo, dtype=np.float64))
    else:
        def avaliar(graus):
            r = math.radians(graus)
            return _ajuste_ao_longo(P, C, np.array([math.cos(r), math.sin(r)]), paragens)[0]
        cand = np.arange(-180, 180, 2.0)
        erros = [avaliar(a) for a in cand]
        a0 = float(cand[int(np.argmin(erros))])
        fino = np.arange(a0 - 2, a0 + 2.01, 0.25)
        a_best = float(fino[int(np.argmin([avaliar(a) for a in fino]))])
        r = math.radians(a_best)
        melhor_d = np.array([math.cos(r), math.sin(r)])
    erro, s0, s1, offs, cores = _ajuste_ao_longo(P, C, melhor_d, paragens)
    # orienta do escuro para o claro (marinho → verde), para leitura natural das paragens
    if cores[0].sum() > cores[-1].sum():
        melhor_d = -melhor_d
        erro, s0, s1, offs, cores = _ajuste_ao_longo(P, C, melhor_d, paragens)
    pm = P.mean(axis=0)
    sm = float(pm @ melhor_d)
    p0 = pm + (s0 - sm) * melhor_d
    p1 = pm + (s1 - sm) * melhor_d
    angulo = math.degrees(math.atan2(melhor_d[1], melhor_d[0]))
    return p0, p1, [(float(o), hexa(c)) for o, c in zip(offs, cores)], erro, angulo
