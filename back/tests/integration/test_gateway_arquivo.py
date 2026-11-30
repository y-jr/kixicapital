"""Arquivo de 10 anos em MinIO real, com object lock COMPLIANCE (RF-BAN-04)."""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from minio import Minio
from minio.commonconfig import COMPLIANCE
from testcontainers.minio import MinioContainer

from kixi_bank_gateway.arquivo import ArquivoS3, ErroArquivo, ObjetoJaExiste

pytestmark = pytest.mark.integration

# A imagem minio/minio deixou de estar disponível no Docker Hub; usa-se a da Chainguard
# (o mesmo servidor MinIO). Pode trocar-se com GATEWAY_TESTE_IMAGEM_S3.
IMAGEM_MINIO = os.environ.get(
    "GATEWAY_TESTE_IMAGEM_S3",
    "cgr.dev/chainguard/minio:latest"
    "@sha256:fdbc0d5b977a24ad86a8525f49c6bec64fe869742f92b9009957e67f80729ae4",
)


@pytest.fixture(scope="module")
def minio() -> Iterator[tuple[str, Minio]]:
    with MinioContainer(IMAGEM_MINIO, access_key="kixi", secret_key="kixi-teste-123") as c:  # noqa: S106
        endpoint = f"{c.get_container_host_ip()}:{c.get_exposed_port(9000)}"
        yield endpoint, Minio(endpoint, "kixi", "kixi-teste-123", secure=False)


def _arquivo(endpoint: str, bucket: str) -> ArquivoS3:
    return ArquivoS3(endpoint, "kixi", "kixi-teste-123", bucket, tls=False)


def test_objeto_fica_com_retencao_compliance_de_10_anos(minio: tuple[str, Minio]) -> None:
    endpoint, cliente = minio
    bucket = f"arquivo-{secrets.token_hex(4)}"
    cliente.make_bucket(bucket, object_lock=True)
    arquivo = _arquivo(endpoint, bucket)
    arquivo.verificar(exigir_bloqueio=True)

    arquivo.guardar("envio/BAI/2026/12/X.csv.pgp", b"conteudo")
    arquivo.guardar("envio/BAI/2026/12/X.csv.pgp", b"conteudo")  # idempotente
    with pytest.raises(ObjetoJaExiste):
        arquivo.guardar("envio/BAI/2026/12/X.csv.pgp", b"outro")
    assert arquivo.ler("envio/BAI/2026/12/X.csv.pgp") == b"conteudo"
    assert arquivo.ler("envio/BAI/2026/12/nao-existe") is None

    retencao = cliente.get_object_retention(bucket, "envio/BAI/2026/12/X.csv.pgp")
    assert retencao is not None and retencao.mode == COMPLIANCE
    ate = retencao.retain_until_date
    assert ate is not None and ate.year == datetime.now(UTC).year + 10

    # Em COMPLIANCE ninguém apaga a versão antes do fim da retenção.
    stat = cliente.stat_object(bucket, "envio/BAI/2026/12/X.csv.pgp")
    with pytest.raises(Exception, match=r"(?i)retention|locked|WORM|AccessDenied"):
        cliente.remove_object(bucket, "envio/BAI/2026/12/X.csv.pgp", version_id=stat.version_id)


def test_fora_de_dev_exige_object_lock(minio: tuple[str, Minio]) -> None:
    endpoint, cliente = minio
    bucket = f"sem-lock-{secrets.token_hex(4)}"
    cliente.make_bucket(bucket)
    with pytest.raises(ErroArquivo, match="bucket_sem_object_lock"):
        _arquivo(endpoint, bucket).verificar(exigir_bloqueio=True)
    arquivo = _arquivo(endpoint, bucket)
    arquivo.verificar(exigir_bloqueio=False)  # em dev só avisa
    arquivo.guardar("retorno/BAI/2026/12/R.csv.pgp", b"x")
    assert arquivo.ler("retorno/BAI/2026/12/R.csv.pgp") == b"x"


def test_bucket_inexistente(minio: tuple[str, Minio]) -> None:
    endpoint, _ = minio
    with pytest.raises(ErroArquivo, match="bucket_inexistente"):
        _arquivo(endpoint, "nao-existe").verificar(exigir_bloqueio=False)
