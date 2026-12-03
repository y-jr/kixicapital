"""Análise estática MobSF de um APK/IPA pela API REST (MASVS-L1, secção 14.1; RNF-06).

Uso (MobSF já a correr, p.ex. o contentor do workflow `mobsf`):

    python3 -I infra/ci/mobsf-analisar.py <app.apk> <pasta-relatorios> \
        --supressoes infra/seguranca/mobsf-supressoes.json

Variáveis: MOBSF_URL (por omissão http://127.0.0.1:8000) e MOBSF_API_KEY (a chave do
contentor, aleatória e descartada no fim do job: não é um segredo do projeto).

Passos: upload -> scan -> report_json + scorecard (+ PDF). Escreve em <pasta-relatorios>:
mobsf.json (relatório completo), mobsf-scorecard.json e mobsf.pdf (se o MobSF o gerar).
Termina com código 1 se houver achados de severidade alta (`high` no scorecard) que não
estejam no ficheiro de supressões (ou cuja `rever_ate` já passou); avisa das supressões que
não foram usadas (para as retirar ou rever). Só biblioteca padrão: corre no runner sem
instalar nada.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date
from pathlib import Path

URL = os.environ.get("MOBSF_URL", "http://127.0.0.1:8000").rstrip("/")


def _pedido(caminho: str, dados: bytes | None, tipo: str, tempo: int = 900) -> bytes:
    pedido = urllib.request.Request(  # noqa: S310 (URL fixo do contentor local)
        f"{URL}{caminho}",
        data=dados,
        headers={"Authorization": os.environ["MOBSF_API_KEY"], "Content-Type": tipo},
        method="POST",
    )
    with urllib.request.urlopen(pedido, timeout=tempo) as resposta:  # noqa: S310
        return resposta.read()


def _post(caminho: str, campos: dict[str, str], tempo: int = 900) -> bytes:
    corpo = urllib.parse.urlencode(campos).encode()
    return _pedido(caminho, corpo, "application/x-www-form-urlencoded", tempo)


def esperar_mobsf(limite_s: int = 300) -> None:
    fim = time.monotonic() + limite_s
    while time.monotonic() < fim:
        try:
            _post("/api/v1/scans", {}, tempo=10)  # 200 com a chave certa: API pronta
            return
        except urllib.error.HTTPError as erro:
            if erro.code in (401, 403):
                sys.exit("MobSF recusou a chave da API (MOBSF_API_KEY)")
            if erro.code == 405:
                return  # versões em que /scans é GET: a API já responde
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(3)
    sys.exit(f"MobSF não respondeu em {limite_s} s ({URL})")


def enviar(ficheiro: Path) -> str:
    fronteira = uuid.uuid4().hex
    corpo = b"".join(
        [
            f"--{fronteira}\r\n".encode(),
            (
                f'Content-Disposition: form-data; name="file"; filename="{ficheiro.name}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n"
            ).encode(),
            ficheiro.read_bytes(),
            f"\r\n--{fronteira}--\r\n".encode(),
        ]
    )
    resposta = json.loads(
        _pedido("/api/v1/upload", corpo, f"multipart/form-data; boundary={fronteira}")
    )
    return str(resposta["hash"])


def carregar_supressoes(caminho: Path | None) -> list[dict[str, str]]:
    if caminho is None or not caminho.exists():
        return []
    supressoes = json.loads(caminho.read_text(encoding="utf-8"))["supressoes"]
    for s in supressoes:
        if not s.get("titulo") or not s.get("motivo", "").strip():
            sys.exit(f"supressão sem `titulo` ou sem `motivo`: {s}")
        try:
            date.fromisoformat(s.get("rever_ate", ""))
        except ValueError:
            sys.exit(f"supressão sem `rever_ate` (AAAA-MM-DD) válido: {s['titulo']}")
    return supressoes


def ficheiros_do_achado(relatorio: dict, titulo: str) -> list[str]:
    """Ficheiros (código descompilado) de um achado da secção `code`, pelo título."""
    achados = (relatorio.get("code_analysis") or {}).get("findings") or {}
    for regra in achados.values():
        if (regra.get("metadata") or {}).get("description") == titulo:
            return list((regra.get("files") or {}).keys())
    return []


def fonte(hash_app: str, ficheiro: str) -> str:
    resposta = _post("/api/v1/view_source", {"hash": hash_app, "file": ficheiro, "type": "apk"})
    return str(json.loads(resposta).get("data", ""))


def suprimido(
    achado: dict[str, str],
    supressoes: list[dict[str, str]],
    relatorio: dict,
    hash_app: str,
) -> dict[str, str] | None:
    """A supressão que cobre o achado, ou None.

    Com `contem`, só cobre se TODOS os ficheiros onde o MobSF encontrou o achado contiverem
    esse texto: os nomes das classes mudam com o R8 a cada build, o texto não. Assim uma
    supressão para uma biblioteca não esconde o mesmo problema noutro código."""
    secao = achado.get("section")
    for s in supressoes:
        if s["titulo"] != achado.get("title") or s.get("secao", secao) != secao:
            continue
        if date.fromisoformat(s["rever_ate"]) < date.today():
            print(f"      supressão expirada em {s['rever_ate']}: rever o motivo e a data")
            continue
        if "contem" in s:
            ficheiros = ficheiros_do_achado(relatorio, s["titulo"])
            if not ficheiros or any(s["contem"] not in fonte(hash_app, f) for f in ficheiros):
                print(f"      supressão não aplicada: nem todos os ficheiros têm {s['contem']!r}")
                continue
        return s
    return None


def main() -> int:
    argumentos = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    argumentos.add_argument("app", type=Path)
    argumentos.add_argument("saida", type=Path)
    argumentos.add_argument("--supressoes", type=Path)
    a = argumentos.parse_args()
    a.saida.mkdir(parents=True, exist_ok=True)

    esperar_mobsf()
    print(f"a enviar {a.app.name} ({a.app.stat().st_size // 1024} KiB)")
    hash_app = enviar(a.app)
    print(f"a analisar (hash {hash_app})")
    _post("/api/v1/scan", {"hash": hash_app}, tempo=1800)

    relatorio_bruto = _post("/api/v1/report_json", {"hash": hash_app})
    (a.saida / "mobsf.json").write_bytes(relatorio_bruto)
    relatorio = json.loads(relatorio_bruto)
    scorecard = json.loads(_post("/api/v1/scorecard", {"hash": hash_app}))
    (a.saida / "mobsf-scorecard.json").write_text(
        json.dumps(scorecard, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    try:
        (a.saida / "mobsf.pdf").write_bytes(_post("/api/v1/download_pdf", {"hash": hash_app}))
    except urllib.error.HTTPError as erro:  # o PDF é um extra: não falha o job
        print(f"aviso: PDF não gerado ({erro.code})")

    supressoes = carregar_supressoes(a.supressoes)
    usadas: set[str] = set()
    por_corrigir = []
    print(f"\npontuação MobSF: {scorecard.get('security_score')}/100")
    for nivel in ("high", "warning"):
        print(f"\n{nivel}: {len(scorecard.get(nivel) or [])}")
        for achado in scorecard.get(nivel) or []:
            print(f"  {achado.get('section')}: {achado.get('title')}")
            s = suprimido(achado, supressoes, relatorio, hash_app) if nivel == "high" else None
            print(f"      -> {'suprimido' if s else ('FALHA' if nivel == 'high' else 'aviso')}")
            if s:
                usadas.add(s["titulo"])
                print(f"      motivo: {s['motivo']}")
            elif nivel == "high":
                por_corrigir.append(achado)

    for s in supressoes:
        if s["titulo"] not in usadas:
            print(f"\naviso: supressão não usada (retirar ou rever): {s['titulo']}")

    if por_corrigir:
        print(f"\n{len(por_corrigir)} achado(s) de severidade alta por corrigir ou justificar")
        return 1
    print("\nsem achados de severidade alta por resolver")
    return 0


if __name__ == "__main__":
    sys.exit(main())
