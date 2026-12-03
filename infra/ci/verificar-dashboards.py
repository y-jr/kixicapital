"""Verifica os dashboards do Grafana (CI, job `observabilidade` da ci.yml).

Para cada infra/observabilidade/grafana/dashboards/*.json:
  - é JSON válido, com `uid` e `title`, e o `uid` não se repete entre ficheiros;
  - os ids dos painéis não se repetem dentro do dashboard;
  - cada painel e cada consulta usam uma fonte de dados provisionada
    (grafana/provisioning/datasources/*.yml) pelo `uid`, nunca pelo nome nem por omissão;
  - cada consulta tem `expr`.

Só a biblioteca padrão (corre com `python3 -I`). Saída 1 com a lista dos problemas.
"""

import json
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
GRAFANA = RAIZ / "infra" / "observabilidade" / "grafana"


def uids_provisionados() -> set[str]:
    uids = set()
    for f in (GRAFANA / "provisioning" / "datasources").glob("*.yml"):
        uids.update(re.findall(r"^\s+uid:\s*([\w-]+)\s*$", f.read_text(encoding="utf-8"), re.M))
    return uids


def paineis(lista):
    for p in lista:
        yield p
        yield from paineis(p.get("panels", []))


def main() -> int:
    fontes = uids_provisionados()
    problemas: list[str] = []
    if not fontes:
        problemas.append("nenhuma fonte de dados provisionada encontrada")
    vistos: dict[str, str] = {}
    ficheiros = sorted((GRAFANA / "dashboards").glob("*.json"))
    if not ficheiros:
        problemas.append("nenhum dashboard em grafana/dashboards")
    for f in ficheiros:
        nome = f.relative_to(RAIZ).as_posix()
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            problemas.append(f"{nome}: JSON inválido ({e})")
            continue
        uid, titulo = d.get("uid"), d.get("title")
        if not uid or not titulo:
            problemas.append(f"{nome}: sem uid ou title")
        elif uid in vistos:
            problemas.append(f"{nome}: uid {uid!r} repetido (também em {vistos[uid]})")
        else:
            vistos[uid] = nome
        ids: set[int] = set()
        for p in paineis(d.get("panels", [])):
            pid = p.get("id")
            if pid in ids:
                problemas.append(f"{nome}: id de painel {pid} repetido")
            ids.add(pid)
            if p.get("type") == "row":
                continue
            ds = (p.get("datasource") or {}).get("uid")
            if ds not in fontes:
                problemas.append(f"{nome}: painel {p.get('title')!r} com fonte {ds!r} não provisionada")
            for alvo in p.get("targets", []):
                ads = (alvo.get("datasource") or {}).get("uid", ds)
                if ads not in fontes:
                    problemas.append(f"{nome}: consulta de {p.get('title')!r} com fonte {ads!r} não provisionada")
                if not str(alvo.get("expr", "")).strip():
                    problemas.append(f"{nome}: consulta de {p.get('title')!r} sem expr")
        for v in d.get("templating", {}).get("list", []):
            vds = (v.get("datasource") or {}).get("uid")
            if v.get("type") == "query" and vds not in fontes:
                problemas.append(f"{nome}: variável {v.get('name')!r} com fonte {vds!r} não provisionada")
    for p in problemas:
        print(f"ERRO: {p}")
    if not problemas:
        print(f"OK: {len(ficheiros)} dashboards, fontes {sorted(fontes)}")
    return 1 if problemas else 0


if __name__ == "__main__":
    sys.exit(main())
