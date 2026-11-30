"""Configuração do gateway, só do ambiente (RNF-10). Não usa `kixi.config`.

Em staging e produção os valores vêm do Vault (agente do Vault ou `env` injetado). As chaves
com várias linhas (PGP, SSH) podem vir no próprio valor ou num ficheiro: `X_FICHEIRO=/caminho`
(por exemplo, um ficheiro em tmpfs escrito pelo agente do Vault).

Globais:
    GATEWAY_AMBIENTE            dev | staging | producao (obrigatório)
    GATEWAY_CHAVE_FILA          32 bytes em base64; a mesma que KIXI_CHAVE_FILA_GATEWAY
    GATEWAY_REDIS_URL           broker Celery partilhado com o backend
    GATEWAY_BANCOS              códigos separados por vírgula, por exemplo "BAI,BFA"
    GATEWAY_PGP_CHAVE_KIXI      chave privada da Kixi (armored)       [ou _FICHEIRO]
    GATEWAY_PGP_SENHA_KIXI      frase-passe dessa chave
    GATEWAY_PGP_FINGERPRINT_KIXI
    GATEWAY_GPG_BINARIO         "gpg" por omissão
    GATEWAY_GNUPGHOME           opcional; por omissão, uma pasta temporária própria
    GATEWAY_S3_ENDPOINT / _ACESSO / _SEGREDO / _BUCKET / _TLS / _REGIAO
    GATEWAY_RETORNOS_SEGUNDOS   intervalo da recolha de retornos (300)    # a confirmar
    GATEWAY_TAMANHO_MAX_RETORNO bytes (64 MiB)

Por banco (`<B>` = código em GATEWAY_BANCOS):
    GATEWAY_BANCO_<B>_HOST / _PORTA / _UTILIZADOR
    GATEWAY_BANCO_<B>_CHAVE_SSH [ou _FICHEIRO] e _SENHA_CHAVE_SSH, ou _SENHA (só em dev)
    GATEWAY_BANCO_<B>_CHAVE_HOST       "ssh-ed25519 AAAA…" (obrigatória; sem confiança cega)
    GATEWAY_BANCO_<B>_PASTA_ENVIO / _PASTA_RETORNO / _PASTA_PROCESSADOS
    GATEWAY_BANCO_<B>_PGP_CHAVE_PUBLICA [ou _FICHEIRO] e _PGP_FINGERPRINT
    GATEWAY_BANCO_<B>_FORMATO          "csv-v1" por omissão
"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .formato import FORMATOS, RE_BANCO

Ambiente = Literal["dev", "staging", "producao"]
AMBIENTES: tuple[Ambiente, ...] = ("dev", "staging", "producao")

# Chave de exemplo só para dev (docker-compose e gateway.env.example). Fora de dev é recusada.
CHAVE_FILA_DEV = base64.b64encode(b"kixi-dev-chave-fila-gateway-32b!").decode("ascii")
_PALAVRAS_DE_EXEMPLO = ("trocar", "gerar", "exemplo", "changeme", "kixi-dev")

RE_FINGERPRINT = re.compile(r"[0-9A-F]{40}|[0-9A-F]{64}")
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
    chave_fila: bytes = field(repr=False)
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


def chave_fila(valor: str | None, ambiente: Ambiente) -> bytes:
    if not valor:
        raise ErroConfiguracao("GATEWAY_CHAVE_FILA em falta")
    try:
        chave = base64.b64decode(valor, validate=True)
    except (binascii.Error, ValueError):
        chave = b""
    if len(chave) != 32:
        raise ErroConfiguracao("GATEWAY_CHAVE_FILA tem de ter 32 bytes em base64")
    if ambiente != "dev" and chave_de_exemplo(valor, chave):
        raise ErroConfiguracao("GATEWAY_CHAVE_FILA é uma chave de exemplo; gerar uma aleatória")
    return chave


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
    )


def carregar_config(env: Mapping[str, str]) -> ConfigGateway:
    ambiente = env.get("GATEWAY_AMBIENTE")
    if ambiente not in AMBIENTES:
        raise ErroConfiguracao("GATEWAY_AMBIENTE tem de ser dev, staging ou producao")
    codigos = bancos_configurados(env)
    if not codigos:
        raise ErroConfiguracao("GATEWAY_BANCOS em falta")
    s3 = ConfigS3(
        endpoint=env.get("GATEWAY_S3_ENDPOINT") or "localhost:9000",
        acesso=_obrigatorio(env, "GATEWAY_S3_ACESSO"),
        segredo=_obrigatorio(env, "GATEWAY_S3_SEGREDO"),
        bucket=env.get("GATEWAY_S3_BUCKET") or "kixi-gateway-arquivo",
        tls=(env.get("GATEWAY_S3_TLS") or "false").lower() in ("1", "true", "sim"),
        regiao=env.get("GATEWAY_S3_REGIAO") or None,
    )
    return ConfigGateway(
        ambiente=ambiente,
        chave_fila=chave_fila(env.get("GATEWAY_CHAVE_FILA"), ambiente),
        redis_url=env.get("GATEWAY_REDIS_URL") or "redis://localhost:6379/0",
        bancos={c: config_banco(env, c, ambiente) for c in codigos},
        pgp_chave_kixi=_obrigatorio(env, "GATEWAY_PGP_CHAVE_KIXI"),
        pgp_senha_kixi=_valor(env, "GATEWAY_PGP_SENHA_KIXI"),
        pgp_fingerprint_kixi=_fingerprint(env, "GATEWAY_PGP_FINGERPRINT_KIXI"),
        s3=s3,
        gpg_binario=env.get("GATEWAY_GPG_BINARIO") or "gpg",
        gnupghome=env.get("GATEWAY_GNUPGHOME") or None,
        retornos_segundos=_inteiro(env, "GATEWAY_RETORNOS_SEGUNDOS", RETORNOS_SEGUNDOS),
        tamanho_max_retorno=_inteiro(env, "GATEWAY_TAMANHO_MAX_RETORNO", TAMANHO_MAX_RETORNO),
    )
