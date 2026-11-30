"""Envelope cifrado das mensagens da fila (docs/contrato-fila-gateway.md).

    {"v": 1, "id": "<id>", "nonce": "<base64, 12 bytes>", "dados": "<base64 de AES-256-GCM(json)>"}

- AES-256-GCM com a chave partilhada `GATEWAY_CHAVE_FILA` (32 bytes).
- AAD `"<tarefa>|<id>"`: um envelope copiado para outra tarefa ou outro lote não se decifra.
- `id` vai em claro porque o recetor precisa dele para montar o AAD antes de decifrar
  (é o uuid do lote ou o sha256 do ficheiro; não é dado pessoal). Ver nota no relatório do S4:
  o contrato v1 não diz onde o recetor obtém o `<id>`.
"""

from __future__ import annotations

import base64
import binascii
import json
import secrets
from collections.abc import Mapping
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSAO_ENVELOPE = 1
TAMANHO_NONCE = 12
TAMANHO_CHAVE = 32


class EnvelopeInvalido(ValueError):
    """A mensagem é recusada e registada no log sem o conteúdo. `str(exc)` é um código curto."""


def aad(tarefa: str, id_: str) -> bytes:
    return f"{tarefa}|{id_}".encode()


def selar(chave: bytes, tarefa: str, id_: str, dados: Mapping[str, Any]) -> dict[str, Any]:
    if len(chave) != TAMANHO_CHAVE:
        raise ValueError("a chave da fila tem de ter 32 bytes")
    nonce = secrets.token_bytes(TAMANHO_NONCE)
    claro = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    cifrado = AESGCM(chave).encrypt(nonce, claro, aad(tarefa, id_))
    return {
        "v": VERSAO_ENVELOPE,
        "id": id_,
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


def abrir(chave: bytes, tarefa: str, envelope: object, id_: str | None = None) -> dict[str, Any]:
    """Decifra e devolve o conteúdo. `id_` explícito tem prioridade sobre o `id` do envelope."""
    if not isinstance(envelope, Mapping):
        raise EnvelopeInvalido("envelope_mal_formado")
    versao = envelope.get("v")
    if type(versao) is not int or versao != VERSAO_ENVELOPE:
        raise EnvelopeInvalido("versao_envelope")
    ident = id_ if id_ is not None else envelope.get("id")
    if not isinstance(ident, str) or not ident:
        raise EnvelopeInvalido("sem_id")
    if id_ is not None and envelope.get("id") not in (None, id_):
        raise EnvelopeInvalido("id_divergente")
    nonce = _b64(envelope.get("nonce"))
    if len(nonce) != TAMANHO_NONCE:
        raise EnvelopeInvalido("nonce_invalido")
    cifrado = _b64(envelope.get("dados"))
    try:
        claro = AESGCM(chave).decrypt(nonce, cifrado, aad(tarefa, ident))
    except InvalidTag as exc:
        raise EnvelopeInvalido("nao_decifra") from exc
    try:
        dados = json.loads(claro.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise EnvelopeInvalido("conteudo_invalido") from exc
    if not isinstance(dados, dict):
        raise EnvelopeInvalido("conteudo_invalido")
    return dados


def id_do_envelope(envelope: object) -> str | None:
    """Para os logs: o id em claro, se existir (nunca o conteúdo)."""
    if isinstance(envelope, Mapping) and isinstance(envelope.get("id"), str):
        return str(envelope["id"])[:80]
    return None
