"""Falha se algum build web de release passar KIXI_API_URL (revisão de segurança pós-S6, A1).

As apps web chamam a API na PRÓPRIA origem (`<app>/api/*`, encaminhado pelo Caddy): é isso
que isola o cookie `__Host-kixi_refresh` por app e permite à API exigir Origin = própria
origem. Um `flutter build web` de release com `--dart-define=KIXI_API_URL=...` (ou com
`--dart-define-from-file`, onde a URL pode ir escondida) põe as três apps a falar com o mesmo
domínio da API e desfaz esse isolamento. A CSP do Caddy (`connect-src 'self'`) bloqueá-lo-ia
em runtime; isto apanha-o antes, no PR.

Procura nos ficheiros do repositório que correm comandos (workflows, scripts, pubspec/melos,
Makefile, JSON) e nos blocos de código dos .md. `flutter build web` sem `--debug` nem
`--profile` é release (o padrão). Linhas continuadas com `\\` contam como uma só.

    python3 -I infra/ci/verificar-builds-web.py        (a partir da raiz)
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

EXTENSOES = {".yml", ".yaml", ".sh", ".bash", ".json", ".mjs", ".js", ".ps1", ".md"}
NOMES = {"Makefile", "Dockerfile"}
PROIBIDO = re.compile(r"KIXI_API_URL|--dart-define-from-file")
BUILD_WEB = re.compile(r"flutter\s+build\s+web\b")


def ficheiros() -> list[Path]:
    saida = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"],  # noqa: S607 (git do runner)
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [
        Path(f)
        for f in saida.splitlines()
        if (Path(f).suffix in EXTENSOES or Path(f).name in NOMES) and Path(f).is_file()
    ]


def linhas_logicas(texto: str, markdown: bool) -> list[tuple[int, str]]:
    """(número da primeira linha, linha com as continuações juntas). Nos .md, só o que está
    dentro de blocos ``` (o texto corrido pode falar de KIXI_API_URL à vontade)."""
    resultado: list[tuple[int, str]] = []
    dentro = not markdown
    atual, inicio = "", 0
    for n, linha in enumerate(texto.splitlines(), start=1):
        if markdown and linha.lstrip().startswith("```"):
            dentro = not dentro
            continue
        if not dentro:
            continue
        if not atual:
            inicio = n
        if linha.rstrip().endswith("\\"):
            atual += linha.rstrip()[:-1] + " "
            continue
        resultado.append((inicio, atual + linha))
        atual = ""
    if atual:
        resultado.append((inicio, atual))
    return resultado


def main() -> int:
    erros = []
    for f in ficheiros():
        try:
            texto = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for n, linha in linhas_logicas(texto, f.suffix == ".md"):
            m = BUILD_WEB.search(linha)
            if not m:
                continue
            comando = linha[m.start() :]
            if re.search(r"--(debug|profile)\b", comando):
                continue
            if PROIBIDO.search(comando):
                erros.append(f"{f.as_posix()}:{n}: {comando.strip()[:160]}")
    if erros:
        print("Builds web de release com KIXI_API_URL (a API tem de ser a própria origem):")
        print("\n".join(f"  {e}" for e in erros))
        return 1
    print("ok: nenhum build web de release passa KIXI_API_URL")
    return 0


if __name__ == "__main__":
    sys.exit(main())
