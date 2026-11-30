"""Envelope cifrado das mensagens com o gateway bancário (docs/contrato-fila-gateway.md).

    {"v": 1, "id": "<id>", "nonce": "<base64, 12 bytes>", "dados": "<base64 de AES-256-GCM(json)>"}

- AES-256-GCM com a chave `KIXI_CHAVE_FILA_GATEWAY` (a mesma que `GATEWAY_CHAVE_FILA`).
- AAD `"<tarefa>|<id>"`, com `<id>` o uuid do lote ou o SHA-256 do ficheiro: um envelope
  copiado para outra tarefa ou para outro lote não se decifra.
- `id` vai também em claro (não é dado pessoal): o recetor precisa dele para montar o AAD
  antes de decifrar, e o contrato v1 não diz onde o obter. O gateway faz o mesmo. Depois de
  decifrar, confirma-se que o `id` do conteúdo é o do envelope.

Nunca registar o conteúdo em logs: leva números de conta (regra 7, RNF-07).
"""

import base64
import binascii
import json
import secrets
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from kixi.config import get_settings

VERSAO = 1
_TAMANHO_NONCE = 12


class EnvelopeInvalido(ValueError):
    """Mensagem recusada. `str(exc)` é um código curto, sem o conteúdo."""


def _chave_de(valor: str) -> bytes:
    try:
        chave = base64.b64decode(valor, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise EnvelopeInvalido("chave_invalida") from exc
    if len(chave) != 32:
        raise EnvelopeInvalido("chave_invalida")
    return chave


@lru_cache
def _chave() -> bytes:
    return _chave_de(get_settings().chave_fila_gateway.get_secret_value())


def _aad(tarefa: str, ident: str) -> bytes:
    return f"{tarefa}|{ident}".encode()


def selar(
    tarefa: str, ident: str, dados: Mapping[str, Any], chave: bytes | None = None
) -> dict[str, Any]:
    nonce = secrets.token_bytes(_TAMANHO_NONCE)
    claro = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).encode()
    cifrado = AESGCM(chave or _chave()).encrypt(nonce, claro, _aad(tarefa, ident))
    return {
        "v": VERSAO,
        "id": ident,
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "dados": base64.b64encode(cifrado).decode("ascii"),
    }


def _b64(valor: object) -> bytes:
    if not isinstance(valor, str):
        raise EnvelopeInvalido("envelope_mal_formado")
    try:
        return base64.b64decode(valor, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise EnvelopeInvalido("envelope_mal_formado") from exc


def id_do_envelope(envelope: object) -> str | None:
    """Para os logs: só o id em claro (nunca o conteúdo)."""
    if isinstance(envelope, Mapping) and isinstance(envelope.get("id"), str):
        return str(envelope["id"])[:80]
    return None


def abrir(
    tarefa: str, envelope: object, campo_id: str, chave: bytes | None = None
) -> dict[str, Any]:
    """Decifra e devolve o conteúdo. `campo_id` é o campo do conteúdo que tem de ser igual
    ao `id` do envelope (`lote_id` ou `sha256`)."""
    if not isinstance(envelope, Mapping):
        raise EnvelopeInvalido("envelope_mal_formado")
    versao = envelope.get("v")
    if type(versao) is not int or versao != VERSAO:
        raise EnvelopeInvalido("versao_envelope")
    ident = envelope.get("id")
    if not isinstance(ident, str) or not ident:
        raise EnvelopeInvalido("sem_id")
    nonce = _b64(envelope.get("nonce"))
    if len(nonce) != _TAMANHO_NONCE:
        raise EnvelopeInvalido("nonce_invalido")
    try:
        claro = AESGCM(chave or _chave()).decrypt(
            nonce, _b64(envelope.get("dados")), _aad(tarefa, ident)
        )
    except InvalidTag as exc:
        raise EnvelopeInvalido("nao_decifra") from exc
    try:
        dados = json.loads(claro.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise EnvelopeInvalido("conteudo_invalido") from exc
    if not isinstance(dados, dict) or str(dados.get(campo_id)) != ident:
        raise EnvelopeInvalido("id_divergente")
    return dados
