"""TC-24 (RNF-16): peso da app web do participante (kixi_app) na 1.ª carga e nas seguintes.

RNF-16: o ecrã principal tem de ser utilizável em 3G, com < 300 KB por ecrã depois da primeira
carga. O ecrã principal assumido é o mercado (ecrã 07) — a confirmar.

Analisa o build `flutter build web --release` (sem browser) e separa:

1. primeira carga: tudo o que o browser descarrega para arrancar a app (index.html, bootstrap,
   main.dart.js, CanvasKit, fontes do FontManifest, manifestos) — com e sem gzip;
2. carga seguinte (reabrir a app com a cache HTTP válida): os ficheiros sem hash no nome
   revalidam-se (304, só cabeçalhos) e o resto vem da cache; somam-se as respostas da API do
   ecrã 07 (medidas pelo teste back/tests/integration/test_tc24_tamanho_mercado.py);
3. navegar para o mercado dentro da app (SPA): só a API e imagens ainda não carregadas.

O critério do RNF-16 aplica-se a 2 e 3; sai com código 1 se algum passar o orçamento.

    flutter build web --release   # em front/apps/kixi_app
    python perf/tc24_peso_web.py front/apps/kixi_app/build/web --api-kb 101.4

Pressupostos (verificar no proxy de staging, ver docs/operacao/testes-carga.md):
- o proxy serve os estáticos com ETag/Last-Modified e `Cache-Control: no-cache` nos ficheiros
  sem hash (index.html, flutter_bootstrap.js, main.dart.js, manifestos) — sem isto, a carga
  seguinte é igual à primeira;
- sem service worker (o Flutter deixou de o gerar), a cache é só a HTTP;
- a CanvasKit vem da CDN da Google (www.gstatic.com/flutter-canvaskit/<revisão>), salvo
  `useLocalCanvasKit`; conta-se igual, porque é descarregada na mesma.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

KB = 1024
ORCAMENTO_KB = 300  # RNF-16
CABECALHOS_304 = 400  # bytes por revalidação (pedido + resposta 304), estimativa


def _tamanhos(caminho: Path) -> tuple[int, int]:
    dados = caminho.read_bytes()
    return len(dados), len(gzip.compress(dados, compresslevel=6))


def _arranque(web: Path, browser: str) -> list[Path]:
    """O que o browser pede para mostrar o primeiro ecrã."""
    ficheiros = [web / n for n in ("index.html", "flutter_bootstrap.js", "manifest.json")]
    if (web / "favicon.png").exists():
        ficheiros.append(web / "favicon.png")
    config = (web / "flutter_bootstrap.js").read_text(encoding="utf-8")
    wasm = '"compileTarget":"dart2wasm"' in config
    ficheiros.append(web / ("main.dart.wasm" if wasm else "main.dart.js"))
    if wasm:
        ficheiros += [web / "main.dart.mjs", web / "canvaskit" / "skwasm.js"]
        ficheiros.append(web / "canvaskit" / "skwasm.wasm")
    else:
        pasta = web / "canvaskit" / ("chromium" if browser == "chromium" else "")
        ficheiros += [pasta / "canvaskit.js", pasta / "canvaskit.wasm"]
    assets = web / "assets"
    ficheiros += [assets / "AssetManifest.bin.json", assets / "FontManifest.json"]
    # O motor carrega no arranque todas as fontes declaradas no FontManifest.
    for familia in json.loads((assets / "FontManifest.json").read_text(encoding="utf-8")):
        ficheiros += [assets / f["asset"] for f in familia["fonts"]]
    return [f for f in ficheiros if f.exists()]


def _imagens(web: Path) -> list[Path]:
    """Imagens dos pacotes (logótipos): limite superior do que um ecrã pode pedir a mais."""
    pasta = web / "assets" / "packages"
    return sorted(p for p in pasta.rglob("*") if p.suffix in {".svg", ".png", ".jpg", ".webp"})


def main() -> int:
    parser = argparse.ArgumentParser(description="TC-24: peso da app web")
    parser.add_argument("web", type=Path, help="pasta build/web do kixi_app")
    parser.add_argument("--browser", choices=["chromium", "outro"], default="chromium")
    parser.add_argument(
        "--api-kb",
        type=float,
        default=101.4,
        help="KB transferidos pelas respostas da API do ecrã 07 (teste TC-24 do backend)",
    )
    parser.add_argument("--orcamento-kb", type=float, default=ORCAMENTO_KB)
    args = parser.parse_args()

    arranque = _arranque(args.web, args.browser)
    print(f"Primeira carga ({args.browser}):")
    total = total_gz = 0
    for f in sorted(arranque, key=lambda p: -p.stat().st_size):
        bruto, gz = _tamanhos(f)
        total += bruto
        total_gz += gz
        nome = f.relative_to(args.web).as_posix()
        print(f"  {nome:58} {bruto / KB:9.1f} KB  gzip {gz / KB:8.1f} KB")
    print(f"  {'TOTAL':58} {total / KB:9.1f} KB  gzip {total_gz / KB:8.1f} KB")

    imagens = _imagens(args.web)
    imagens_gz = sum(_tamanhos(f)[1] for f in imagens)
    revalidacoes = len(arranque) * CABECALHOS_304
    seguinte = revalidacoes / KB + args.api_kb
    navegacao = args.api_kb + imagens_gz / KB
    print("\nCarga seguinte (reabrir a app, cache HTTP válida):")
    print(
        f"  {len(arranque)} revalidações 304 ≈ {revalidacoes / KB:.1f} KB"
        f" + API {args.api_kb:.1f} KB = {seguinte:.1f} KB"
    )
    print("Navegar para o mercado dentro da app:")
    print(
        f"  API {args.api_kb:.1f} KB + imagens ainda não vistas (limite superior, gzip)"
        f" {imagens_gz / KB:.1f} KB = {navegacao:.1f} KB"
    )
    print(
        f"Pior caso sem cabeçalhos de cache: {(total_gz / KB) + args.api_kb:.1f} KB (= 1.ª carga)"
    )

    falhou = max(seguinte, navegacao) >= args.orcamento_kb
    print(
        f"\nTC-24 (< {args.orcamento_kb:.0f} KB depois da 1.ª carga):", "FALHOU" if falhou else "OK"
    )
    return 1 if falhou else 0


if __name__ == "__main__":
    sys.exit(main())
