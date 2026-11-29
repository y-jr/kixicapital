"""Cifragem por campo (RNF-07) e hashes de pesquisa (RNF-13).

- `cifrar`/`decifrar`: AES-256-GCM. O nome do campo entra como dado associado (AAD): um BI
  cifrado não pode ser copiado para a coluna do NIF e decifrado como NIF. Formato:
  versão da chave (1 byte) + nonce (12 bytes) + texto cifrado com etiqueta.
- `hash_pesquisa`: HMAC-SHA256 com uma chave própria, para procurar e garantir unicidade
  sem decifrar. Um SHA-256 simples de um BI ou n.º de conta partia-se por enumeração.

As chaves vêm da configuração (Vault em produção). A versão permite rodar a chave: dados
novos usam a versão atual, os antigos decifram-se pela versão que trazem.
"""

import base64
import binascii
import hashlib
import hmac
import secrets
from functools import lru_cache

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from kixi.config import get_settings

VERSAO_CHAVE = 1
_TAMANHO_NONCE = 12


class ChaveInvalida(RuntimeError):
    pass


def _chave(segredo: str, nome: str) -> bytes:
    try:
        chave = base64.b64decode(segredo, validate=True)
    except (binascii.Error, ValueError):
        chave = b""
    if len(chave) == 32:
        return chave
    if get_settings().ambiente != "dev":
        raise ChaveInvalida(f"KIXI_{nome.upper()} tem de ter 32 bytes em base64")
    return hashlib.sha256(f"kixi-dev:{nome}:{segredo}".encode()).digest()


@lru_cache
def _aes() -> AESGCM:
    segredo = get_settings().chave_cifragem_campos.get_secret_value()
    return AESGCM(_chave(segredo, "chave_cifragem_campos"))


@lru_cache
def _chave_hmac() -> bytes:
    return _chave(get_settings().chave_hmac_pesquisa.get_secret_value(), "chave_hmac_pesquisa")


def cifrar(valor: str, campo: str) -> bytes:
    nonce = secrets.token_bytes(_TAMANHO_NONCE)
    return bytes([VERSAO_CHAVE]) + nonce + _aes().encrypt(nonce, valor.encode(), campo.encode())


def decifrar(dados: bytes, campo: str) -> str:
    if not dados or dados[0] != VERSAO_CHAVE:
        raise ChaveInvalida("versão de chave desconhecida")
    nonce, cifrado = dados[1 : 1 + _TAMANHO_NONCE], dados[1 + _TAMANHO_NONCE :]
    return _aes().decrypt(nonce, cifrado, campo.encode()).decode()


def hash_pesquisa(valor: str, campo: str) -> str:
    """O valor deve vir normalizado (ex.: BI em maiúsculas, conta só com dígitos)."""
    return hmac.new(_chave_hmac(), f"{campo}\x00{valor}".encode(), hashlib.sha256).hexdigest()


def comparar(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
