"""Comandos de administração.

    python -m kixi.cli criar-operador --nome "Ana Silva" --email ana@banco.ao \
        --papel banco_analista --banco-id <uuid>

A palavra-passe é pedida no terminal, ou lida da entrada padrão com `--palavra-passe-stdin`
(nunca como argumento nem como variável de ambiente, que ficam no histórico da shell, em
/proc e no `docker inspect`). O comando mostra o URI otpauth uma só vez, para configurar a
app de autenticação (TOTP, RF-BKO-07); não o guarde nem o redirecione para ficheiros.
A ação fica auditada com o ator `cli:criar-operador`.

    python -m kixi.cli verificar-auditoria [--desde N] [--ancora NUMERO:HASH]

Recalcula a cadeia de selos da auditoria (RNF-12, migração 0012) com a chave
`KIXI_CHAVE_SELO_AUDITORIA` e diz o primeiro bloco adulterado. Sai com 0 se estiver íntegra,
1 se não. Só lê. `--desde N` começa no selo N, com o N−1 como base (depois de desanexar
partições). `--ancora` é uma âncora publicada fora da VPS (`KIXI_ANCORA_AUDITORIA_URL`): a
cadeia tem de ter esse selo com esse hash, senão foram apagados selos ou a cadeia foi refeita.

    python -m kixi.cli recifrar-campos [--lote N]

Passa todas as colunas cifradas por campo (BI, NIF, n.º de conta, TOTP dos operadores,
segredo do sorteio, token de push) para o formato atual de `core/cifra.py` (dado associado
com o id da linha; versão de chave atual). Por lotes, idempotente e reexecutável; só mostra
contagens por tabela, nunca valores nem ids. Ação auditada com o ator `cli:recifrar-campos`.
Correr como o dono das tabelas (`KIXI_DATABASE_URL` com `kixi_migracao`, como as migrações):
o segredo do sorteio está protegido pelo trigger `trg_kixikila_sorteio`, que o comando
desliga só dentro da transação de cada lote, e o `kixi_app` não o pode fazer (as outras
colunas recifram-se também com o `kixi_app`). Sai com 0 se tudo ficou no formato atual.
"""

import argparse
import asyncio
import getpass
import sys
import uuid

from sqlalchemy.exc import DBAPIError

from kixi.core.contexto import em_contexto
from kixi.core.db import SessionLocal
from kixi.core.excecoes import ErroNegocio
from kixi.core.recifragem import LOTE_POR_OMISSAO, RecifragemRecusada, recifrar_campo
from kixi.core.security import Papel
from kixi.modules.auditoria.service import (
    ChaveSeloEmFalta,
    chave_do_selo,
    registar_evento,
    verificar,
)
from kixi.modules.identidade import service as identidade
from kixi.modules.identidade.service import criar_operador
from kixi.modules.mercado import service as mercado
from kixi.modules.notificacoes import service as notificacoes

CAMPOS_CIFRADOS = (
    *identidade.CAMPOS_CIFRADOS,
    *mercado.CAMPOS_CIFRADOS,
    *notificacoes.CAMPOS_CIFRADOS,
)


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


def _ancora(texto: str) -> tuple[int, str]:
    numero, _, hash_hex = texto.partition(":")
    if not numero.isdigit() or len(hash_hex) != 64:
        raise argparse.ArgumentTypeError("use NUMERO:HASH (hash SHA-256 em hexadecimal)")
    try:
        bytes.fromhex(hash_hex)
    except ValueError as erro:
        raise argparse.ArgumentTypeError("hash em hexadecimal") from erro
    return int(numero), hash_hex.lower()


async def _verificar_auditoria(args: argparse.Namespace) -> int:
    try:
        chave = chave_do_selo()
    except ChaveSeloEmFalta as erro:
        print(f"Erro: {erro}", file=sys.stderr)
        return 2
    async with SessionLocal() as session:
        resultado = await verificar(session, chave, desde=args.desde, ancora=args.ancora)
    print(
        f"Selos verificados: {resultado.selos_verificados} ({resultado.linhas_verificadas} linhas)"
    )
    if not resultado.ok:
        if resultado.intervalo_adulterado:
            de, ate = resultado.intervalo_adulterado
            onde = f" (ids de {de}, exclusive, a {ate})"
        else:
            onde = ""
        print(f"ADULTERADO: selo {resultado.primeiro_adulterado}{onde}: {resultado.motivo}")
        return 1
    print(f"Íntegra. Último selo: {resultado.ultimo_selo}, hash {resultado.ultimo_hash}")
    if args.ancora:
        print(f"Âncora {args.ancora[0]} confere.")
    else:
        print("Compare com a última âncora publicada (--ancora NUMERO:HASH).")
    print(f"Linhas ainda por selar: {resultado.linhas_por_selar}")
    return 0


async def _recifrar_campos(args: argparse.Namespace) -> int:
    codigo = 0
    with em_contexto("cli:recifrar-campos"):
        for campo in CAMPOS_CIFRADOS:
            async with SessionLocal() as session:
                try:
                    r = await recifrar_campo(
                        session, campo, args.lote, registar_evento=registar_evento
                    )
                except RecifragemRecusada as erro:
                    print(f"Erro: {erro}", file=sys.stderr)
                    codigo = 1
                    continue
                except DBAPIError as erro:
                    # Sem o texto da exceção: traz o SQL (e, sem hide_parameters, valores).
                    print(
                        f"Erro: {campo.tabela}.{campo.coluna}: a base de dados recusou"
                        f" ({type(erro.orig).__name__}); nada desse lote ficou gravado",
                        file=sys.stderr,
                    )
                    codigo = 1
                    continue
            print(f"{r.tabela}.{r.coluna}: {r.recifradas} recifradas, {r.falhadas} falhadas")
            if r.falhadas:
                codigo = 1
    return codigo


def _positivo(texto: str) -> int:
    if not texto.isdigit() or int(texto) < 1:
        raise argparse.ArgumentTypeError("tem de ser um inteiro positivo")
    return int(texto)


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
    verificar_aud = comandos.add_parser(
        "verificar-auditoria", help="verifica a cadeia de selos da auditoria (RNF-12)"
    )
    verificar_aud.add_argument("--desde", type=int, default=1, help="primeiro selo a verificar")
    verificar_aud.add_argument(
        "--ancora", type=_ancora, help="NUMERO:HASH publicado fora da VPS (64 hex)"
    )
    recifrar = comandos.add_parser(
        "recifrar-campos", help="passa as colunas cifradas para o formato atual (RNF-07)"
    )
    recifrar.add_argument(
        "--lote", type=_positivo, default=LOTE_POR_OMISSAO, help="linhas por transação"
    )
    args = parser.parse_args()
    if args.comando == "criar-operador":
        return asyncio.run(_criar_operador(args))
    if args.comando == "verificar-auditoria":
        return asyncio.run(_verificar_auditoria(args))
    if args.comando == "recifrar-campos":
        return asyncio.run(_recifrar_campos(args))
    return 2


if __name__ == "__main__":
    sys.exit(main())
