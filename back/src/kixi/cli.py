"""Comandos de administração.

    python -m kixi.cli criar-operador --nome "Ana Silva" --email ana@banco.ao \
        --papel banco_analista --banco-id <uuid>

A palavra-passe é pedida no terminal, ou lida da entrada padrão com `--palavra-passe-stdin`
(nunca como argumento nem como variável de ambiente, que ficam no histórico da shell, em
/proc e no `docker inspect`). O comando mostra o URI otpauth uma só vez, para configurar a
app de autenticação (TOTP, RF-BKO-07); não o guarde nem o redirecione para ficheiros.
A ação fica auditada com o ator `cli:criar-operador`.
"""

import argparse
import asyncio
import getpass
import sys
import uuid

from kixi.core.contexto import em_contexto
from kixi.core.db import SessionLocal
from kixi.core.excecoes import ErroNegocio
from kixi.core.security import Papel
from kixi.modules.identidade.service import criar_operador


async def _criar_operador(args: argparse.Namespace) -> int:
    if args.palavra_passe_stdin:
        palavra_passe = sys.stdin.readline().rstrip("\n")
    else:
        palavra_passe = getpass.getpass("Palavra-passe do operador: ")
    with em_contexto("cli:criar-operador"):
        async with SessionLocal() as session:
            try:
                operador_id, uri = await criar_operador(
                    session,
                    nome=args.nome,
                    email=args.email,
                    papel=Papel(args.papel),
                    palavra_passe=palavra_passe,
                    banco_id=uuid.UUID(args.banco_id) if args.banco_id else None,
                )
            except ErroNegocio as erro:
                print(f"Erro: {erro.detalhe}", file=sys.stderr)
                return 1
    print(f"Operador criado: {operador_id}")
    print("Configure a app de autenticação com este URI (mostrado só agora):")
    print(uri)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="kixi.cli")
    comandos = parser.add_subparsers(dest="comando", required=True)
    criar = comandos.add_parser("criar-operador", help="cria um operador com 2FA (TOTP)")
    criar.add_argument("--nome", required=True)
    criar.add_argument("--email", required=True)
    criar.add_argument(
        "--papel", required=True, choices=[p.value for p in Papel if p != Papel.PARTICIPANTE]
    )
    criar.add_argument("--banco-id", help="obrigatório para banco_analista e banco_supervisor")
    criar.add_argument("--palavra-passe-stdin", action="store_true", help="lê da entrada padrão")
    args = parser.parse_args()
    if args.comando == "criar-operador":
        return asyncio.run(_criar_operador(args))
    return 2


if __name__ == "__main__":
    sys.exit(main())
