"""Simulador do banco, só para dev (L7): exige GATEWAY_AMBIENTE=dev explícito.

Na imagem de produção do gateway (alvo `gateway` do Dockerfile, GATEWAY_IMAGEM=producao) este
módulo nem se importa; o ficheiro é também retirado dessa imagem.

Faz o papel do banco no servidor `sftp-banco` do docker-compose: lê os lotes da pasta de
entrada, verifica a assinatura da Kixi, e escreve na pasta de saída um retorno assinado com a
chave do banco, com todos os registos `executado` (ou `recusado`, para as referências pedidas).

    python -m kixi_bank_gateway.simulador gerar-chaves --pasta .segredos-dev
    python -m kixi_bank_gateway.simulador chave-host --host localhost --porta 2222
    python -m kixi_bank_gateway.simulador --env gateway.env preparar-arquivo
    python -m kixi_bank_gateway.simulador --env gateway.env responder --banco BAI
        [--recusar KX1 KX2] [--motivo SALDO]
    python -m kixi_bank_gateway.simulador --env gateway.env extrato --banco BAI
        --data 2026-12-04 --saldo-inicial 0 --movimentos-de-lotes [--excluir KX1]
        [--movimento REF=VALOR ...]

Variáveis próprias (além das GATEWAY_BANCO_<B>_* da ligação SFTP):
    SIMULADOR_PGP_CHAVE_BANCO[_FICHEIRO]          chave privada do banco simulado
    SIMULADOR_PGP_SENHA_BANCO
    SIMULADOR_PGP_CHAVE_KIXI_PUBLICA[_FICHEIRO]   chave pública da Kixi
    GATEWAY_PGP_FINGERPRINT_KIXI, GATEWAY_BANCO_<B>_PGP_FINGERPRINT
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import socket
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Protocol, runtime_checkable

from .adaptadores import AdaptadorBanco, AdaptadorSftp, texto_de_chave_host
from .config import ConfigBanco, ErroConfiguracao, config_banco
from .formato import (
    CSV_V1,
    RE_REFERENCIA,
    Extrato,
    FicheiroInvalido,
    Lote,
    Movimento,
    RegistoRetorno,
    Retorno,
    criar_formato,
)
from .pgp import CofrePgp, Pgp

if os.environ.get("GATEWAY_IMAGEM") == "producao":
    raise ImportError("o simulador do banco não corre na imagem de produção do gateway")


@runtime_checkable
class FormatoBanco(Protocol):
    """O lado do banco de um formato (csv-v1 e iso20022-v1): só o simulador e os testes."""

    extensao: str

    def ler_lote(self, conteudo: bytes, banco_esperado: str) -> Lote: ...

    def gerar_retorno(self, retorno: Retorno) -> bytes: ...

    def gerar_extrato(self, extrato: Extrato) -> bytes: ...


def formato_do_banco(config: ConfigBanco) -> FormatoBanco:
    formato = criar_formato(config.formato, conta_flg=config.conta_flg, bic=config.bic)
    if not isinstance(formato, FormatoBanco):  # todos os formatos têm o lado do banco
        raise ErroConfiguracao(f"o formato {config.formato} não tem lado do banco")
    return formato


MOTIVO_POR_OMISSAO = "SALDO"


def nome_retorno(nome_lote: str) -> str:
    return f"RET_{nome_lote}"


def responder_lote(
    conteudo: bytes,
    *,
    pgp_banco: Pgp,
    fingerprint_kixi: str,
    banco: str,
    recusar: Iterable[str] = (),
    motivo: str = MOTIVO_POR_OMISSAO,
    formato: FormatoBanco = CSV_V1,
) -> bytes:
    """Lote cifrado da Kixi → retorno cifrado e assinado pelo banco."""
    claro = pgp_banco.decifrar_e_verificar(conteudo, fingerprint_kixi)
    lote = formato.ler_lote(claro, banco)
    recusadas = set(recusar)
    retorno = Retorno(
        lote.lote_id,
        lote.banco,
        lote.tipo,
        lote.data,
        tuple(
            RegistoRetorno(r.referencia, "recusado", r.valor, motivo)
            if r.referencia in recusadas
            else RegistoRetorno(r.referencia, "executado", r.valor, "")
            for r in lote.registos
        ),
    )
    return pgp_banco.assinar_e_cifrar(formato.gerar_retorno(retorno), fingerprint_kixi)


def simular(
    adaptador_banco: AdaptadorBanco,
    *,
    pgp_banco: Pgp,
    fingerprint_kixi: str,
    recusar: Iterable[str] = (),
    motivo: str = MOTIVO_POR_OMISSAO,
    formato: FormatoBanco = CSV_V1,
) -> list[str]:
    """`adaptador_banco` com a visão do banco: lista os lotes, escreve os retornos."""
    escritos = []
    recusar = list(recusar)
    for nome in adaptador_banco.listar_retornos():
        conteudo = adaptador_banco.descarregar(nome)
        try:
            retorno = responder_lote(
                conteudo,
                pgp_banco=pgp_banco,
                fingerprint_kixi=fingerprint_kixi,
                banco=adaptador_banco.codigo_banco,
                recusar=recusar,
                motivo=motivo,
                formato=formato,
            )
        except FicheiroInvalido as exc:
            print(f"{nome}: lote rejeitado pelo banco simulado ({exc})", file=sys.stderr)
            continue
        adaptador_banco.enviar(nome_retorno(nome), retorno)
        adaptador_banco.marcar_processado(nome)
        escritos.append(nome_retorno(nome))
    return escritos


def movimentos_de_lotes(
    lotes: Iterable[bytes],
    *,
    pgp_banco: Pgp,
    fingerprint_kixi: str,
    banco: str,
    data: date,
    excluir: Iterable[str] = (),
    formato: FormatoBanco = CSV_V1,
) -> list[Movimento]:
    """Movimentos na conta FLG dos lotes já tratados com essa data-valor.

    Débito ao cliente entra no FLG (+); crédito (pagamento, comissão) sai do FLG (−).
    As referências em `excluir` (por exemplo, as recusadas no retorno) ficam de fora.
    """
    fora = set(excluir)
    movimentos = []
    for conteudo in lotes:
        try:
            lote = formato.ler_lote(
                pgp_banco.decifrar_e_verificar(conteudo, fingerprint_kixi), banco
            )
        except FicheiroInvalido:
            continue
        if lote.data != data:
            continue
        movimentos += [
            Movimento(r.referencia, r.valor if r.tipo == "debito" else -r.valor)
            for r in lote.registos
            if r.referencia not in fora
        ]
    return movimentos


def gerar_extrato(
    *,
    pgp_banco: Pgp,
    fingerprint_kixi: str,
    banco: str,
    data: date,
    saldo_inicial: int,
    movimentos: Sequence[Movimento],
    formato: FormatoBanco = CSV_V1,
) -> tuple[str, bytes]:
    """Extrato da conta FLG assinado pelo banco de custódia e cifrado para a Kixi."""
    extrato = Extrato(
        banco,
        data,
        saldo_inicial,
        saldo_inicial + sum(m.valor for m in movimentos),
        tuple(movimentos),
    )
    nome = f"EXT_{banco}_{data:%Y%m%d}_{secrets.token_hex(3)}{formato.extensao}.pgp"
    return nome, pgp_banco.assinar_e_cifrar(formato.gerar_extrato(extrato), fingerprint_kixi)


# --- linha de comandos --------------------------------------------------------------------------


def _ler(env: Mapping[str, str], nome: str) -> str:
    valor = env.get(nome)
    if not valor and env.get(f"{nome}_FICHEIRO"):
        valor = Path(env[f"{nome}_FICHEIRO"]).read_text(encoding="utf-8")
    if not valor:
        raise ErroConfiguracao(f"{nome} em falta")
    return valor


def _ambiente(env: Mapping[str, str]) -> str:
    """L7: só com GATEWAY_AMBIENTE=dev explícito (recusa se faltar, staging ou producao)."""
    if env.get("GATEWAY_AMBIENTE") != "dev":
        raise SystemExit("o simulador só corre com GATEWAY_AMBIENTE=dev")
    return "dev"


def _gerar_chaves(pasta: Path, banco: str, caminho_env: str | None) -> None:
    import gnupg

    from .pgp import ambiente_gpg

    pasta.mkdir(parents=True, exist_ok=True)
    # Pasta temporária curta: o socket do gpg-agent não aceita caminhos longos.
    casa = tempfile.mkdtemp(prefix="kixi-gnupg-")
    gpg = gnupg.GPG(env=ambiente_gpg(casa, "gpg"))
    linhas = []
    for quem in ("kixi", "banco"):
        senha = secrets.token_urlsafe(24)
        chave = gpg.gen_key(
            gpg.gen_key_input(
                key_type="EDDSA",
                key_curve="ed25519",
                subkey_type="ECDH",
                subkey_curve="cv25519",
                name_real=f"{quem} dev",
                name_email=f"{quem}@dev.invalid",
                passphrase=senha,
                expire_date="1y",
            )
        )
        if not chave.fingerprint:
            raise SystemExit("gpg não gerou a chave")
        (pasta / f"{quem}_publica.asc").write_text(
            gpg.export_keys(chave.fingerprint), encoding="utf-8"
        )
        (pasta / f"{quem}_privada.asc").write_text(
            gpg.export_keys(chave.fingerprint, secret=True, passphrase=senha), encoding="utf-8"
        )
        linhas.append((quem, chave.fingerprint, senha))
    shutil.rmtree(casa, ignore_errors=True)
    (kixi_fp, kixi_senha), (banco_fp, banco_senha) = [(f, s) for _, f, s in linhas]
    local = pasta.resolve().as_posix()
    absoluta = (caminho_env or local).rstrip("/")  # visto pelo gateway
    (pasta / "gateway.env.gerado").write_text(
        "\n".join(
            [
                "# Gerado por `simulador gerar-chaves` (só dev). Juntar ao back/gateway.env.",
                f"GATEWAY_PGP_CHAVE_KIXI_FICHEIRO={absoluta}/kixi_privada.asc",
                f"GATEWAY_PGP_SENHA_KIXI={kixi_senha}",
                f"GATEWAY_PGP_FINGERPRINT_KIXI={kixi_fp}",
                f"GATEWAY_BANCO_{banco}_PGP_CHAVE_PUBLICA_FICHEIRO={absoluta}/banco_publica.asc",
                f"GATEWAY_BANCO_{banco}_PGP_FINGERPRINT={banco_fp}",
                f"SIMULADOR_PGP_CHAVE_BANCO_FICHEIRO={local}/banco_privada.asc",
                f"SIMULADOR_PGP_SENHA_BANCO={banco_senha}",
                f"SIMULADOR_PGP_CHAVE_KIXI_PUBLICA_FICHEIRO={local}/kixi_publica.asc",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"chaves de dev em {pasta} (fora do repositório); variáveis em gateway.env.gerado")
    print(f"fingerprint Kixi:  {kixi_fp}\nfingerprint banco: {banco_fp}")


def _chave_host(host: str, porta: int) -> None:
    import paramiko

    with socket.create_connection((host, porta), timeout=15) as sock:
        transporte = paramiko.Transport(sock)
        try:
            transporte.start_client(timeout=15)
            chave = transporte.get_remote_server_key()
        finally:
            transporte.close()
    print(texto_de_chave_host(chave))
    print(
        "Confirmar esta chave por outro canal antes de a pôr em GATEWAY_BANCO_<B>_CHAVE_HOST.",
        file=sys.stderr,
    )


def _preparar_arquivo(env: Mapping[str, str]) -> None:
    from minio import Minio

    bucket = env.get("GATEWAY_S3_BUCKET") or "kixi-gateway-arquivo"
    cliente = Minio(
        env.get("GATEWAY_S3_ENDPOINT") or "localhost:9000",
        access_key=_ler(env, "GATEWAY_S3_ACESSO"),
        secret_key=_ler(env, "GATEWAY_S3_SEGREDO"),
        secure=(env.get("GATEWAY_S3_TLS") or "false").lower() in ("1", "true", "sim"),
    )
    if cliente.bucket_exists(bucket):
        print(f"o bucket {bucket} já existe (o object lock só se ativa na criação)")
        return
    cliente.make_bucket(bucket, object_lock=True)
    print(f"bucket {bucket} criado com object lock")


def _responder(env: Mapping[str, str], banco: str, recusar: Sequence[str], motivo: str) -> None:
    config = config_banco(env, banco, "dev")
    fp_kixi = _ler(env, "GATEWAY_PGP_FINGERPRINT_KIXI").replace(" ", "").upper()
    cofre = CofrePgp(config.pgp_fingerprint, env.get("SIMULADOR_PGP_SENHA_BANCO"))
    adaptador = AdaptadorSftp(config, inverter=True)
    try:
        cofre.importar_propria(_ler(env, "SIMULADOR_PGP_CHAVE_BANCO"))
        cofre.importar(_ler(env, "SIMULADOR_PGP_CHAVE_KIXI_PUBLICA"), fp_kixi)
        escritos = simular(
            adaptador,
            pgp_banco=cofre,
            fingerprint_kixi=fp_kixi,
            recusar=recusar,
            motivo=motivo,
            formato=formato_do_banco(config),
        )
    finally:
        adaptador.fechar()
        cofre.fechar()
    print(f"{len(escritos)} retorno(s) escrito(s) em {config.pasta_retorno}")
    for nome in escritos:
        print(f"  {nome}")


def _movimento(texto: str) -> Movimento:
    referencia, _, valor = texto.partition("=")
    if not RE_REFERENCIA.fullmatch(referencia):
        raise SystemExit(f"--movimento inválido: {referencia!r}")
    try:
        return Movimento(referencia, int(valor))
    except ValueError:
        raise SystemExit("--movimento tem de ser REFERENCIA=VALOR (cêntimos, com sinal)") from None


def _extrato(env: Mapping[str, str], args: argparse.Namespace) -> None:
    config = config_banco(env, args.banco, "dev")
    fp_kixi = _ler(env, "GATEWAY_PGP_FINGERPRINT_KIXI").replace(" ", "").upper()
    cofre = CofrePgp(config.pgp_fingerprint, env.get("SIMULADOR_PGP_SENHA_BANCO"))
    adaptador = AdaptadorSftp(config, inverter=True)
    try:
        cofre.importar_propria(_ler(env, "SIMULADOR_PGP_CHAVE_BANCO"))
        cofre.importar(_ler(env, "SIMULADOR_PGP_CHAVE_KIXI_PUBLICA"), fp_kixi)
        movimentos = []
        if args.movimentos_de_lotes:
            lotes = [adaptador.ler_processado(n) for n in adaptador.listar_processados()]
            movimentos = movimentos_de_lotes(
                lotes,
                pgp_banco=cofre,
                fingerprint_kixi=fp_kixi,
                banco=args.banco,
                data=args.data,
                excluir=args.excluir,
                formato=formato_do_banco(config),
            )
        movimentos += [_movimento(m) for m in args.movimento]
        nome, conteudo = gerar_extrato(
            pgp_banco=cofre,
            fingerprint_kixi=fp_kixi,
            banco=args.banco,
            data=args.data,
            saldo_inicial=args.saldo_inicial,
            movimentos=movimentos,
            formato=formato_do_banco(config),
        )
        adaptador.enviar(nome, conteudo)
    finally:
        adaptador.fechar()
        cofre.fechar()
    print(f"extrato {nome} com {len(movimentos)} movimento(s) em {config.pasta_retorno}")


def ler_ficheiro_env(caminho: Path) -> dict[str, str]:
    """`CHAVE=valor` por linha; ignora comentários e linhas vazias (sem aspas nem expansão)."""
    valores = {}
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if linha and not linha.startswith("#") and "=" in linha:
            chave, valor = linha.split("=", 1)
            if valor:
                valores[chave.strip()] = valor.strip()
    return valores


def main(argv: Sequence[str] | None = None) -> None:
    analisador = argparse.ArgumentParser(
        prog="python -m kixi_bank_gateway.simulador",
        description="Banco simulado (dev e UAT interna)",
    )
    analisador.add_argument("--env", type=Path, help="ficheiro KEY=VALOR (ex.: gateway.env)")
    sub = analisador.add_subparsers(dest="comando", required=True)
    g = sub.add_parser("gerar-chaves", help="gera chaves PGP de dev (Kixi e banco)")
    g.add_argument("--pasta", type=Path, required=True)
    g.add_argument("--banco", default="BAI")
    g.add_argument(
        "--caminho-env",
        help="pasta das chaves vista pelo gateway "
        "(por exemplo /run/segredos-dev no docker-compose)",
    )
    c = sub.add_parser("chave-host", help="mostra a chave de host SSH do servidor")
    c.add_argument("--host", default="localhost")
    c.add_argument("--porta", type=int, default=2222)
    sub.add_parser("preparar-arquivo", help="cria o bucket do arquivo com object lock")
    r = sub.add_parser("responder", help="responde aos lotes da pasta de entrada")
    r.add_argument("--banco", required=True)
    r.add_argument("--recusar", nargs="*", default=[], metavar="REFERENCIA")
    r.add_argument("--motivo", default=MOTIVO_POR_OMISSAO)
    e = sub.add_parser("extrato", help="escreve um extrato da conta FLG (banco de custódia)")
    e.add_argument("--banco", required=True)
    e.add_argument("--data", type=date.fromisoformat, required=True)
    e.add_argument("--saldo-inicial", type=int, default=0, help="cêntimos")
    e.add_argument(
        "--movimentos-de-lotes",
        action="store_true",
        help="um movimento por instrução dos lotes já tratados com esta data",
    )
    e.add_argument("--excluir", nargs="*", default=[], metavar="REFERENCIA")
    e.add_argument("--movimento", nargs="*", default=[], metavar="REF=VALOR")
    args = analisador.parse_args(argv)

    env = {**os.environ, **ler_ficheiro_env(args.env)} if args.env else dict(os.environ)
    _ambiente(env)
    try:
        if args.comando == "gerar-chaves":
            _gerar_chaves(args.pasta, args.banco, args.caminho_env)
        elif args.comando == "chave-host":
            _chave_host(args.host, args.porta)
        elif args.comando == "preparar-arquivo":
            _preparar_arquivo(env)
        elif args.comando == "extrato":
            _extrato(env, args)
        else:
            _responder(env, args.banco, args.recusar, args.motivo)
    except ErroConfiguracao as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
