"""Monta o `Contexto` real (PGP, MinIO, SFTP) a partir da configuração, no arranque."""

from __future__ import annotations

import contextlib
import functools
from collections.abc import Iterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .adaptadores import AdaptadorSftp, chave_host_de_texto
from .arquivo import ArquivoS3
from .config import ConfigGateway, ErroConfiguracao
from .formato import criar_formato
from .pgp import CofrePgp, ErroPgp
from .servico import Contexto, EnviarTarefa, LigacaoBanco, Trinco, sem_trinco

FUSO = ZoneInfo("Africa/Luanda")


def relogio() -> datetime:
    return datetime.now(FUSO)


def trinco_redis(cliente: Any, *, segundos: int = 900) -> Trinco:
    """Trinco por nome no Redis do gateway: dois processos não tratam o mesmo lote/banco."""
    from redis.exceptions import LockError

    @contextlib.contextmanager
    def trinco(nome: str) -> Iterator[bool]:
        bloqueio = cliente.lock(f"gateway:trinco:{nome}", timeout=segundos, blocking=False)
        obtido = bool(bloqueio.acquire(blocking=False))
        try:
            yield obtido
        finally:
            if obtido:
                with contextlib.suppress(LockError):
                    bloqueio.release()

    return trinco


def montar_cofre(config: ConfigGateway) -> CofrePgp:
    cofre = CofrePgp(
        config.pgp_fingerprint_kixi,
        config.pgp_senha_kixi,
        gnupghome=config.gnupghome,
        binario=config.gpg_binario,
    )
    try:
        cofre.importar_propria(config.pgp_chave_kixi)
        for banco in config.bancos.values():
            cofre.importar(banco.pgp_chave_publica, banco.pgp_fingerprint)
    except ErroPgp as exc:
        cofre.fechar()
        raise ErroConfiguracao(f"chaves PGP: {exc}") from exc
    return cofre


def montar_contexto(
    config: ConfigGateway, *, enviar_tarefa: EnviarTarefa, trinco: Trinco = sem_trinco
) -> Contexto:
    for banco in config.bancos.values():
        try:
            chave_host_de_texto(banco.chave_host)
        except ValueError as exc:
            raise ErroConfiguracao(f"GATEWAY_BANCO_{banco.codigo}_CHAVE_HOST inválida") from exc
    arquivo = ArquivoS3(
        config.s3.endpoint,
        config.s3.acesso,
        config.s3.segredo,
        config.s3.bucket,
        tls=config.s3.tls,
        regiao=config.s3.regiao,
    )
    arquivo.verificar(exigir_bloqueio=config.ambiente != "dev")
    ligacoes = {
        codigo: LigacaoBanco(
            codigo=codigo,
            formato=criar_formato(banco.formato, conta_flg=banco.conta_flg, bic=banco.bic),
            fingerprint_pgp=banco.pgp_fingerprint,
            abrir_adaptador=functools.partial(
                AdaptadorSftp, banco, tamanho_max=config.tamanho_max_retorno
            ),
        )
        for codigo, banco in config.bancos.items()
    }
    return Contexto(
        chave_fila=config.chave_fila,
        arquivo=arquivo,
        pgp=montar_cofre(config),
        bancos=ligacoes,
        enviar_tarefa=enviar_tarefa,
        relogio=relogio,
        trinco=trinco,
        tamanho_max_retorno=config.tamanho_max_retorno,
    )
