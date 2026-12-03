"""Ferramentas de operação do gateway (também em produção).

    python -m kixi_bank_gateway.cli reprocessar --sha256 <hex>
    python -m kixi_bank_gateway.cli reprocessar --caminho retorno/BAI/2026/12/RET_….csv.pgp

`reprocessar` lê o ficheiro do arquivo (RF-BAN-04), valida-o outra vez (PGP e esquema) e
publica de novo `importar_retorno` ou `importar_extrato` (M1: mensagem perdida na fila ou
recusada pelo backend). O backend é idempotente pelo sha256, por isso repetir não duplica nada.
Usa a mesma configuração do worker (variáveis GATEWAY_*).
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from .servico import reprocessar


def main(argv: Sequence[str] | None = None) -> None:
    analisador = argparse.ArgumentParser(prog="python -m kixi_bank_gateway.cli")
    sub = analisador.add_subparsers(dest="comando", required=True)
    r = sub.add_parser("reprocessar", help="publica outra vez um ficheiro recebido")
    grupo = r.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--sha256")
    grupo.add_argument("--caminho")
    args = analisador.parse_args(argv)

    from .worker import contexto  # monta o PGP, o arquivo e a fila a partir do ambiente

    try:
        mensagem = reprocessar(contexto(), resumo=args.sha256, caminho=args.caminho)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    resumo = {k: mensagem[k] for k in ("tarefa", "sha256", "caminho_objeto", "valido", "erro")}
    print(json.dumps(resumo, ensure_ascii=False))  # sem registos nem movimentos


if __name__ == "__main__":
    main()
