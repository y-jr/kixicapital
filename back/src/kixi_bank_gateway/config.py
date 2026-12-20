"""Configuração do gateway, só do ambiente (RNF-10). Não usa `kixi.config`.

Em staging e produção os valores vêm do Vault (agente do Vault ou `env` injetado). As chaves
com várias linhas (PGP, SSH) podem vir no próprio valor ou num ficheiro: `X_FICHEIRO=/caminho`
(por exemplo, um ficheiro em tmpfs escrito pelo agente do Vault).

Globais:
    GATEWAY_AMBIENTE            dev | staging | producao (obrigatório)
    GATEWAY_CHAVE_FILA          32 bytes em base64; a mesma que KIXI_CHAVE_FILA_GATEWAY
    GATEWAY_CHAVE_FILA_ANTERIOR opcional, durante a rotação (só para abrir mensagens)
    GATEWAY_REDIS_URL           broker Celery partilhado com o backend
    GATEWAY_BANCOS              códigos separados por vírgula, por exemplo "BAI,BFA"
    GATEWAY_PGP_CHAVE_KIXI      chave privada da Kixi (armored)       [ou _FICHEIRO]
    GATEWAY_PGP_SENHA_KIXI      frase-passe dessa chave
    GATEWAY_PGP_FINGERPRINT_KIXI
    GATEWAY_GPG_BINARIO         "gpg" por omissão
    GATEWAY_GNUPGHOME           opcional; por omissão, uma pasta temporária própria
    GATEWAY_S3_ENDPOINT / _ACESSO / _SEGREDO / _BUCKET / _TLS / _REGIAO
                                fora de dev: TLS obrigatório e credenciais de exemplo recusadas
    GATEWAY_RETORNOS_SEGUNDOS   intervalo da recolha de retornos (300)    # a confirmar
    GATEWAY_TAMANHO_MAX_RETORNO bytes (64 MiB)

Por banco (`<B>` = código em GATEWAY_BANCOS):
    GATEWAY_BANCO_<B>_HOST / _PORTA / _UTILIZADOR
    GATEWAY_BANCO_<B>_CHAVE_SSH [ou _FICHEIRO] e _SENHA_CHAVE_SSH, ou _SENHA (só em dev)
    GATEWAY_BANCO_<B>_CHAVE_HOST       "ssh-ed25519 AAAA…" (obrigatória; sem confiança cega)
    GATEWAY_BANCO_<B>_PASTA_ENVIO / _PASTA_RETORNO / _PASTA_PROCESSADOS
    GATEWAY_BANCO_<B>_PGP_CHAVE_PUBLICA [ou _FICHEIRO] e _PGP_FINGERPRINT
    GATEWAY_BANCO_<B>_FORMATO          "csv-v1" por omissão, ou "iso20022-v1"
    GATEWAY_BANCO_<B>_CONTA_FLG        conta FLG no banco (IBAN ou n.º); obrigatória no iso20022-v1
    GATEWAY_BANCO_<B>_BIC              opcional (iso20022-v1); sem ele, o agente vai pelo código
"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from .envelope import AnelChaves
from .formato import FORMATOS, ISO20022_V1, RE_BANCO, RE_CONTA

Ambiente = Literal["dev", "staging", "producao"]
AMBIENTES: tuple[Ambiente, ...] = ("dev", "staging", "producao")

# Chave de exemplo só para dev (docker-compose e gateway.env.example). Fora de dev é recusada.
CHAVE_FILA_DEV = base64.b64encode(b"kixi-dev-chave-fila-gateway-32b!").decode("ascii")
_PALAVRAS_DE_EXEMPLO = ("trocar", "gerar", "exemplo", "changeme", "kixi-dev")
# Credenciais S3 de exemplo (docker-compose, MinIO por omissão, documentação).
_S3_DE_EXEMPLO = ("kixi", "minioadmin", "minio", "admin", "kixi-dev-123", "password", "segredo")
_PALAVRAS_S3_DE_EXEMPLO = (*_PALAVRAS_DE_EXEMPLO, "dev", "teste", "minioadmin", "password")

RE_FINGERPRINT = re.compile(r"[0-9A-F]{40}|[0-9A-F]{64}")
RE_BIC = re.compile(r"[A-Z0-9]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?")  # ISO 9362
RETORNOS_SEGUNDOS = 300  # a confirmar: de 5 em 5 minutos, por banco
TAMANHO_MAX_RETORNO = 64 * 1024 * 1024


class ErroConfiguracao(RuntimeError):
    """O gateway recusa arrancar. A mensagem diz a variável, nunca o valor."""


@dataclass(frozen=True, slots=True)
class ConfigBanco:
    codigo: str
    host: str
    porta: int
    utilizador: str
    chave_host: str
    pgp_chave_publica: str = field(repr=False)
    pgp_fingerprint: str
    senha: str | None = field(default=None, repr=False)
    chave_ssh: str | None = field(default=None, repr=False)
    senha_chave_ssh: str | None = field(default=None, repr=False)
    pasta_envio: str = "/entrada"
    pasta_retorno: str = "/saida"
    pasta_processados: str = "/saida/processados"
    formato: str = "csv-v1"
    # Só no iso20022-v1 (credor dos débitos, devedor dos créditos); fora dos repr e dos logs.
    conta_flg: str | None = field(default=None, repr=False)
    bic: str | None = None


@dataclass(frozen=True, slots=True)
class ConfigS3:
    endpoint: str
    acesso: str = field(repr=False)
    segredo: str = field(repr=False)
    bucket: str = "kixi-gateway-arquivo"
    tls: bool = False
    regiao: str | None = None


@dataclass(frozen=True, slots=True)
class ConfigGateway:
    ambiente: Ambiente
    chave_fila: AnelChaves = field(repr=False)
    redis_url: str = field(repr=False)
    bancos: Mapping[str, ConfigBanco]
    pgp_chave_kixi: str = field(repr=False)
    pgp_senha_kixi: str | None = field(repr=False)
    pgp_fingerprint_kixi: str
    s3: ConfigS3
    gpg_binario: str = "gpg"
    gnupghome: str | None = None
    retornos_segundos: int = RETORNOS_SEGUNDOS
    tamanho_max_retorno: int = TAMANHO_MAX_RETORNO


def chave_de_exemplo(valor: str, chave: bytes) -> bool:
    """Chave publicada, com palavras de exemplo ou com pouca variedade (zeros, repetições)."""
    if valor == CHAVE_FILA_DEV or any(p in valor.lower() for p in _PALAVRAS_DE_EXEMPLO):
        return True
    return any(p.encode() in chave.lower() for p in _PALAVRAS_DE_EXEMPLO) or len(set(chave)) < 16


def chave_fila(valor: str | None, ambiente: Ambiente, nome: str = "GATEWAY_CHAVE_FILA") -> bytes:
    if not valor:
        raise ErroConfiguracao(f"{nome} em falta")
    try:
        chave = base64.b64decode(valor, validate=True)
    except (binascii.Error, ValueError):
        chave = b""
    if len(chave) != 32:
        raise ErroConfiguracao(f"{nome} tem de ter 32 bytes em base64")
    if ambiente != "dev" and chave_de_exemplo(valor, chave):
        raise ErroConfiguracao(f"{nome} é uma chave de exemplo; gerar uma aleatória")
    return chave


def anel_chaves(env: Mapping[str, str], ambiente: Ambiente) -> AnelChaves:
    atual = chave_fila(env.get("GATEWAY_CHAVE_FILA"), ambiente)
    texto_anterior = env.get("GATEWAY_CHAVE_FILA_ANTERIOR")
    anterior = (
        chave_fila(texto_anterior, ambiente, "GATEWAY_CHAVE_FILA_ANTERIOR")
        if texto_anterior
        else None
    )
    if anterior == atual:
        raise ErroConfiguracao("GATEWAY_CHAVE_FILA_ANTERIOR tem de ser diferente da atual")
    return AnelChaves(atual, anterior)


def credencial_s3_de_exemplo(valor: str) -> bool:
    baixo = valor.lower()
    return baixo in _S3_DE_EXEMPLO or any(p in baixo for p in _PALAVRAS_S3_DE_EXEMPLO)


def config_s3(env: Mapping[str, str], ambiente: Ambiente) -> ConfigS3:
    s3 = ConfigS3(
        endpoint=env.get("GATEWAY_S3_ENDPOINT") or "localhost:9000",
        acesso=_obrigatorio(env, "GATEWAY_S3_ACESSO"),
        segredo=_obrigatorio(env, "GATEWAY_S3_SEGREDO"),
        bucket=env.get("GATEWAY_S3_BUCKET") or "kixi-gateway-arquivo",
        tls=(env.get("GATEWAY_S3_TLS") or "false").lower() in ("1", "true", "sim"),
        regiao=env.get("GATEWAY_S3_REGIAO") or None,
    )
    if ambiente != "dev":
        if not s3.tls:
            raise ErroConfiguracao("GATEWAY_S3_TLS é obrigatório fora de dev")
        if credencial_s3_de_exemplo(s3.acesso):
            raise ErroConfiguracao("GATEWAY_S3_ACESSO é uma credencial de exemplo")
        if credencial_s3_de_exemplo(s3.segredo) or len(s3.segredo) < 20:
            raise ErroConfiguracao("GATEWAY_S3_SEGREDO é de exemplo ou curto (mínimo 20)")
    return s3


def redis_url(env: Mapping[str, str], ambiente: Ambiente) -> str:
    url = env.get("GATEWAY_REDIS_URL") or "redis://localhost:6379/0"
    if ambiente != "dev" and not urlsplit(url).password:
        raise ErroConfiguracao(
            "GATEWAY_REDIS_URL tem de ter utilizador e palavra-passe fora de dev"
        )
    return url


def bancos_configurados(env: Mapping[str, str]) -> list[str]:
    """Só os códigos (sem segredos): usado também para montar o beat."""
    codigos = [c.strip() for c in env.get("GATEWAY_BANCOS", "").split(",") if c.strip()]
    for codigo in codigos:
        if not RE_BANCO.fullmatch(codigo):
            raise ErroConfiguracao("GATEWAY_BANCOS tem um código inválido (A-Z, 0-9)")
    return codigos


def _valor(env: Mapping[str, str], nome: str, *, obrigatorio: bool = False) -> str | None:
    """`NOME` ou o conteúdo do ficheiro em `NOME_FICHEIRO`."""
    valor = env.get(nome)
    caminho = env.get(f"{nome}_FICHEIRO")
    if not valor and caminho:
        try:
            valor = Path(caminho).read_text(encoding="utf-8")
        except OSError as exc:
            raise ErroConfiguracao(f"{nome}_FICHEIRO não se consegue ler") from exc
    if obrigatorio and not valor:
        raise ErroConfiguracao(f"{nome} em falta")
    return valor or None


def _obrigatorio(env: Mapping[str, str], nome: str) -> str:
    valor = _valor(env, nome, obrigatorio=True)
    if valor is None:  # _valor já o recusou; isto é só para o verificador de tipos
        raise ErroConfiguracao(f"{nome} em falta")
    return valor


def _fingerprint(env: Mapping[str, str], nome: str) -> str:
    fp = _obrigatorio(env, nome).replace(" ", "").upper()
    if not RE_FINGERPRINT.fullmatch(fp):
        raise ErroConfiguracao(f"{nome} tem de ser a fingerprint completa (40 ou 64 hex)")
    return fp


def _inteiro(env: Mapping[str, str], nome: str, omissao: int) -> int:
    texto = env.get(nome)
    if not texto:
        return omissao
    try:
        valor = int(texto)
    except ValueError as exc:
        raise ErroConfiguracao(f"{nome} tem de ser um inteiro") from exc
    if valor <= 0:
        raise ErroConfiguracao(f"{nome} tem de ser positivo")
    return valor


def _pasta(env: Mapping[str, str], nome: str, omissao: str) -> str:
    pasta = env.get(nome) or omissao
    if not pasta.startswith("/") or ".." in pasta.split("/"):
        raise ErroConfiguracao(f"{nome} tem de ser um caminho absoluto")
    return pasta.rstrip("/") or "/"


def config_banco(env: Mapping[str, str], codigo: str, ambiente: Ambiente) -> ConfigBanco:
    p = f"GATEWAY_BANCO_{codigo}_"
    senha = _valor(env, p + "SENHA")
    chave_ssh = _valor(env, p + "CHAVE_SSH")
    if not senha and not chave_ssh:
        raise ErroConfiguracao(f"{p}CHAVE_SSH (ou {p}SENHA em dev) em falta")
    if ambiente != "dev" and not chave_ssh:
        # Fora de dev, autenticação SFTP só por chave.  # a confirmar com o banco piloto
        raise ErroConfiguracao(f"{p}CHAVE_SSH é obrigatória fora de dev")
    chave_host = _obrigatorio(env, p + "CHAVE_HOST").strip()
    formato = env.get(p + "FORMATO") or "csv-v1"
    if formato not in FORMATOS:
        raise ErroConfiguracao(f"{p}FORMATO desconhecido")
    conta_flg = (env.get(p + "CONTA_FLG") or "").replace(" ", "").upper() or None
    bic = (env.get(p + "BIC") or "").strip().upper() or None
    if formato == ISO20022_V1 and conta_flg is None:
        raise ErroConfiguracao(f"{p}CONTA_FLG é obrigatória no formato {ISO20022_V1}")
    if conta_flg is not None and not RE_CONTA.fullmatch(conta_flg):
        raise ErroConfiguracao(f"{p}CONTA_FLG inválida")
    if bic is not None and not RE_BIC.fullmatch(bic):
        raise ErroConfiguracao(f"{p}BIC inválido")
    return ConfigBanco(
        codigo=codigo,
        host=_obrigatorio(env, p + "HOST"),
        porta=_inteiro(env, p + "PORTA", 22),
        utilizador=_obrigatorio(env, p + "UTILIZADOR"),
        chave_host=chave_host,
        pgp_chave_publica=_obrigatorio(env, p + "PGP_CHAVE_PUBLICA"),
        pgp_fingerprint=_fingerprint(env, p + "PGP_FINGERPRINT"),
        senha=senha,
        chave_ssh=chave_ssh,
        senha_chave_ssh=_valor(env, p + "SENHA_CHAVE_SSH"),
        pasta_envio=_pasta(env, p + "PASTA_ENVIO", "/entrada"),
        pasta_retorno=_pasta(env, p + "PASTA_RETORNO", "/saida"),
        pasta_processados=_pasta(env, p + "PASTA_PROCESSADOS", "/saida/processados"),
        formato=formato,
        conta_flg=conta_flg,
        bic=bic,
    )


def carregar_config(env: Mapping[str, str]) -> ConfigGateway:
    ambiente = env.get("GATEWAY_AMBIENTE")
    if ambiente not in AMBIENTES:
        raise ErroConfiguracao("GATEWAY_AMBIENTE tem de ser dev, staging ou producao")
    codigos = bancos_configurados(env)
    if not codigos:
        raise ErroConfiguracao("GATEWAY_BANCOS em falta")
    return ConfigGateway(
        ambiente=ambiente,
        chave_fila=anel_chaves(env, ambiente),
        redis_url=redis_url(env, ambiente),
        bancos={c: config_banco(env, c, ambiente) for c in codigos},
        pgp_chave_kixi=_obrigatorio(env, "GATEWAY_PGP_CHAVE_KIXI"),
        pgp_senha_kixi=_valor(env, "GATEWAY_PGP_SENHA_KIXI"),
        pgp_fingerprint_kixi=_fingerprint(env, "GATEWAY_PGP_FINGERPRINT_KIXI"),
        s3=config_s3(env, ambiente),
        gpg_binario=env.get("GATEWAY_GPG_BINARIO") or "gpg",
        gnupghome=env.get("GATEWAY_GNUPGHOME") or None,
        retornos_segundos=_inteiro(env, "GATEWAY_RETORNOS_SEGUNDOS", RETORNOS_SEGUNDOS),
        tamanho_max_retorno=_inteiro(env, "GATEWAY_TAMANHO_MAX_RETORNO", TAMANHO_MAX_RETORNO),
    )
