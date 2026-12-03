"""Arquivo de todos os ficheiros enviados e recebidos durante 10 anos (RF-BAN-04).

Guarda o ficheiro tal como saiu ou chegou (cifrado com PGP para o banco e para a Kixi), com a
chave `envio|retorno/<banco>/<aaaa>/<mm>/<nome>`. Os ficheiros inválidos também se guardam.

O arquivo é só de escrita única: guardar outra vez o mesmo conteúdo não faz nada; um conteúdo
diferente na mesma chave é recusado (`ObjetoJaExiste`).

MinIO/S3 com object lock em modo COMPLIANCE (ninguém, nem o administrador, apaga ou encurta a
retenção antes dos 10 anos). O object lock só se ativa ao criar o bucket:

    mc alias set kixi http://localhost:9000 <acesso> <segredo>
    mc mb --with-lock kixi/kixi-gateway-arquivo
    mc retention set --default COMPLIANCE 10y kixi/kixi-gateway-arquivo   # rede de segurança

ou `python -m kixi_bank_gateway.simulador preparar-arquivo` (dev). Mesmo sem a retenção por
omissão do bucket, cada objeto é escrito com `Retention(COMPLIANCE, +10 anos)`. Fora de dev, o
gateway recusa arrancar se o bucket não tiver object lock. Em dev avisa e guarda sem retenção.
"""

from __future__ import annotations

import hashlib
import io
import logging
from datetime import UTC, date, datetime
from typing import Literal, Protocol

from .formato import RE_BANCO

RETENCAO_ANOS = 10
log = logging.getLogger("kixi_bank_gateway.arquivo")

Sentido = Literal["envio", "retorno"]


class ObjetoJaExiste(RuntimeError):
    """Já existe outro conteúdo nesta chave; o arquivo nunca substitui."""


class ErroArquivo(RuntimeError):
    """O armazenamento falhou (indisponível, sem permissões). Código curto em `str(exc)`."""


class Arquivo(Protocol):
    def guardar(
        self, chave: str, conteudo: bytes, tipo_conteudo: str = "application/octet-stream"
    ) -> None: ...

    def ler(self, chave: str) -> bytes | None: ...


def chave_objeto(sentido: Sentido, banco: str, quando: date, nome: str) -> str:
    if sentido not in ("envio", "retorno") or not RE_BANCO.fullmatch(banco) or "/" in nome:
        raise ValueError("chave de objeto inválida")
    return f"{sentido}/{banco}/{quando:%Y}/{quando:%m}/{nome}"


def reter_ate(agora: datetime, anos: int = RETENCAO_ANOS) -> datetime:
    """Mesmo dia e hora daqui a `anos` anos (29/02 passa a 28/02)."""
    try:
        return agora.replace(year=agora.year + anos)
    except ValueError:
        return agora.replace(year=agora.year + anos, day=28)


class ArquivoMemoria:
    """Para testes: guarda também a retenção pedida, para se poder verificar."""

    def __init__(self) -> None:
        self.objetos: dict[str, bytes] = {}
        self.retencao: dict[str, datetime] = {}

    def guardar(
        self, chave: str, conteudo: bytes, tipo_conteudo: str = "application/octet-stream"
    ) -> None:
        atual = self.objetos.get(chave)
        if atual is not None:
            if atual != conteudo:
                raise ObjetoJaExiste(chave)
            return
        self.objetos[chave] = conteudo
        self.retencao[chave] = reter_ate(datetime.now(UTC))

    def ler(self, chave: str) -> bytes | None:
        return self.objetos.get(chave)


class ArquivoS3:
    """MinIO/S3 com o cliente `minio` (mais leve do que o boto3)."""

    def __init__(
        self,
        endpoint: str,
        acesso: str,
        segredo: str,
        bucket: str,
        *,
        tls: bool = True,
        regiao: str | None = None,
    ) -> None:
        from minio import Minio  # importado só aqui: os testes usam o ArquivoMemoria

        self.bucket = bucket
        self._cliente = Minio(
            endpoint, access_key=acesso, secret_key=segredo, secure=tls, region=regiao
        )
        self.com_bloqueio = False

    def __repr__(self) -> str:
        return f"ArquivoS3(bucket={self.bucket!r})"

    def verificar(self, *, exigir_bloqueio: bool) -> None:
        """No arranque: o bucket existe e tem object lock (obrigatório fora de dev)."""
        from minio.error import S3Error

        try:
            if not self._cliente.bucket_exists(self.bucket):
                raise ErroArquivo("bucket_inexistente")
            self._cliente.get_object_lock_config(self.bucket)
            self.com_bloqueio = True
        except S3Error as exc:
            if exc.code != "ObjectLockConfigurationNotFoundError":
                raise ErroArquivo("arquivo_indisponivel") from exc
            self.com_bloqueio = False
        except OSError as exc:
            raise ErroArquivo("arquivo_indisponivel") from exc
        if not self.com_bloqueio:
            if exigir_bloqueio:
                raise ErroArquivo("bucket_sem_object_lock")
            log.warning("arquivo_sem_object_lock", extra={"bucket": self.bucket})

    def guardar(
        self, chave: str, conteudo: bytes, tipo_conteudo: str = "application/octet-stream"
    ) -> None:
        from minio.commonconfig import COMPLIANCE
        from minio.error import S3Error
        from minio.retention import Retention

        resumo = hashlib.sha256(conteudo).hexdigest()
        try:
            existente = self._cliente.stat_object(self.bucket, chave)
        except S3Error as exc:
            if exc.code not in ("NoSuchKey", "NoSuchObject", "ResourceNotFound"):
                raise ErroArquivo("arquivo_indisponivel") from exc
            existente = None
        except OSError as exc:
            raise ErroArquivo("arquivo_indisponivel") from exc
        if existente is not None:
            metadados = {k.lower(): v for k, v in (existente.metadata or {}).items()}
            if metadados.get("x-amz-meta-sha256") == resumo:
                return
            raise ObjetoJaExiste(chave)
        retencao = (
            Retention(COMPLIANCE, reter_ate(datetime.now(UTC))) if self.com_bloqueio else None
        )
        try:
            self._cliente.put_object(
                self.bucket,
                chave,
                io.BytesIO(conteudo),
                len(conteudo),
                content_type=tipo_conteudo,
                metadata={"sha256": resumo},
                retention=retencao,
            )
        except (S3Error, OSError) as exc:
            raise ErroArquivo("arquivo_indisponivel") from exc

    def ler(self, chave: str) -> bytes | None:
        from minio.error import S3Error

        try:
            resposta = self._cliente.get_object(self.bucket, chave)
        except S3Error as exc:
            if exc.code in ("NoSuchKey", "NoSuchObject"):
                return None
            raise ErroArquivo("arquivo_indisponivel") from exc
        except OSError as exc:
            raise ErroArquivo("arquivo_indisponivel") from exc
        try:
            return bytes(resposta.read())
        finally:
            resposta.close()
            resposta.release_conn()
