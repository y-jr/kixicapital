"""Cursores de paginação opacos e assinados (RNF-16).

Um cursor é `base64url(JSON [contexto, valores...]) . base64url(HMAC-SHA256[:16])`. O HMAC
usa uma chave derivada do segredo do JWT (separação de domínio: nunca a chave em bruto), por
isso o cliente não consegue fabricar nem alterar um cursor; o contexto impede que o cursor de
uma lista sirva noutra. Quem chama converte e valida os valores (tipos), como defesa extra.
"""

import base64
import binascii
import hashlib
import hmac
import json

from kixi.config import get_settings
from kixi.core.excecoes import ErroNegocio

__all__ = ["codificar", "ler"]

_ROTULO = b"kixi:cursor:v1"
_TAMANHO_MAC = 16


def _chave() -> bytes:
    segredo = get_settings().jwt_segredo.get_secret_value().encode()
    return hmac.new(segredo, _ROTULO, hashlib.sha256).digest()


def _b64(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode("ascii")


def _de_b64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _mac(corpo: bytes) -> bytes:
    return hmac.new(_chave(), corpo, hashlib.sha256).digest()[:_TAMANHO_MAC]


def codificar(contexto: str, valores: list[str]) -> str:
    corpo = json.dumps([contexto, *valores], separators=(",", ":")).encode()
    return f"{_b64(corpo)}.{_b64(_mac(corpo))}"


def _invalido() -> ErroNegocio:
    return ErroNegocio("cursor_invalido", "Cursor inválido.", status=400)


def ler(contexto: str, cursor: str, quantos: int) -> list[str]:
    """Os `quantos` valores do cursor, se a assinatura e o contexto conferirem; senão 400."""
    try:
        corpo_b64, mac_b64 = cursor.split(".")
        corpo, mac = _de_b64(corpo_b64), _de_b64(mac_b64)
    except (ValueError, binascii.Error):
        raise _invalido() from None
    if not hmac.compare_digest(mac, _mac(corpo)):
        raise _invalido()
    try:
        dados = json.loads(corpo)
    except ValueError:
        raise _invalido() from None
    if (
        not isinstance(dados, list)
        or len(dados) != quantos + 1
        or dados[0] != contexto
        or not all(isinstance(v, str) for v in dados)
    ):
        raise _invalido()
    return dados[1:]
