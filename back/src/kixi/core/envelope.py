"""Envelope cifrado das mensagens com o gateway bancário (docs/contrato-fila-gateway.md, v1.1).

    {"v": 1, "kid": "<8 hex>", "id": "<id>", "nonce": "<base64, 12 bytes>",
     "dados": "<base64 de AES-256-GCM(json)>"}

- AES-256-GCM com a chave `KIXI_CHAVE_FILA_GATEWAY` (a mesma que `GATEWAY_CHAVE_FILA`). O
  `kid` são os 8 primeiros caracteres hexadecimais do SHA-256 da chave. Para rodar a chave,
  aceita-se também a anterior (`KIXI_CHAVE_FILA_GATEWAY_ANTERIOR`); sela-se sempre com a atual.
- AAD `"<tarefa>|<id>"`, com `<id>` o uuid do lote ou o SHA-256 do ficheiro: um envelope
  copiado para outra tarefa ou para outro lote não se decifra. O `id` vai em claro (o recetor
  precisa dele para o AAD); depois de decifrar, confirma-se que é o do conteúdo.
- O conteúdo leva `emitido_em` e `expira_em` (ISO 8601 com fuso), dentro da parte cifrada.
  Recusa-se uma mensagem expirada ou emitida mais de 5 minutos no futuro. O
  `gateway.enviar_lote` expira 2 h depois; as mensagens para o backend, 7 dias.

Nunca registar o conteúdo em logs: leva números de conta (regra 7, RNF-07).
"""

import base64
import binascii
import hashlib
import json
import secrets
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from kixi.config import get_settings

VERSAO = 1
_TAMANHO_NONCE = 12
VALIDADE_ENVIAR_LOTE = timedelta(hours=2)
VALIDADE_PARA_O_BACKEND = timedelta(days=7)
_TOLERANCIA_RELOGIO = timedelta(minutes=5)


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


def kid_de(chave: bytes) -> str:
    return hashlib.sha256(chave).hexdigest()[:8]


@lru_cache
def _anel() -> tuple[bytes, ...]:
    """A chave atual primeiro e, se existir, a anterior (rotação)."""
    settings = get_settings()
    chaves = [_chave_de(settings.chave_fila_gateway.get_secret_value())]
    anterior = settings.chave_fila_gateway_anterior
    if anterior is not None and anterior.get_secret_value():
        chaves.append(_chave_de(anterior.get_secret_value()))
    return tuple(chaves)


def _aad(tarefa: str, ident: str) -> bytes:
    return f"{tarefa}|{ident}".encode()


def selar(
    tarefa: str,
    ident: str,
    dados: Mapping[str, Any],
    chave: bytes | None = None,
    validade: timedelta = VALIDADE_PARA_O_BACKEND,
    agora: datetime | None = None,
) -> dict[str, Any]:
    chave = chave or _anel()[0]
    emitido = (agora or datetime.now(UTC)).replace(microsecond=0)
    conteudo = {
        **dados,
        "emitido_em": emitido.isoformat(),
        "expira_em": (emitido + validade).isoformat(),
    }
    nonce = secrets.token_bytes(_TAMANHO_NONCE)
    claro = json.dumps(conteudo, ensure_ascii=False, separators=(",", ":")).encode()
    cifrado = AESGCM(chave).encrypt(nonce, claro, _aad(tarefa, ident))
    return {
        "v": VERSAO,
        "kid": kid_de(chave),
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
    """Para os logs e as exceções: só o id em claro (nunca o conteúdo)."""
    if isinstance(envelope, Mapping) and isinstance(envelope.get("id"), str):
        return str(envelope["id"])[:80]
    return None


def kid_do_envelope(envelope: object) -> str | None:
    if isinstance(envelope, Mapping) and isinstance(envelope.get("kid"), str):
        return str(envelope["kid"])[:16]
    return None


def _instante(valor: object) -> datetime:
    if not isinstance(valor, str):
        raise EnvelopeInvalido("sem_validade")
    try:
        instante = datetime.fromisoformat(valor)
    except ValueError as exc:
        raise EnvelopeInvalido("sem_validade") from exc
    if instante.tzinfo is None:
        raise EnvelopeInvalido("sem_validade")
    return instante


def abrir(
    tarefa: str,
    envelope: object,
    campo_id: str,
    chave: bytes | None = None,
    agora: datetime | None = None,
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
    cifrado = _b64(envelope.get("dados"))
    anel = (chave,) if chave is not None else _anel()
    kid = envelope.get("kid")
    candidatas = [c for c in anel if kid_de(c) == kid] if isinstance(kid, str) else []
    if not candidatas:
        raise EnvelopeInvalido("kid_desconhecido")
    try:
        claro = AESGCM(candidatas[0]).decrypt(nonce, cifrado, _aad(tarefa, ident))
    except InvalidTag as exc:
        raise EnvelopeInvalido("nao_decifra") from exc
    try:
        dados = json.loads(claro.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise EnvelopeInvalido("conteudo_invalido") from exc
    if not isinstance(dados, dict) or str(dados.get(campo_id)) != ident:
        raise EnvelopeInvalido("id_divergente")
    agora = agora or datetime.now(UTC)
    if _instante(dados.get("expira_em")) < agora:
        raise EnvelopeInvalido("expirada")
    if _instante(dados.get("emitido_em")) > agora + _TOLERANCIA_RELOGIO:
        raise EnvelopeInvalido("emitida_no_futuro")
    return dados
