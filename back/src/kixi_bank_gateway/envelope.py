"""Envelope cifrado das mensagens da fila (docs/contrato-fila-gateway.md, v1.1).

    {"v": 1, "kid": "<8 hex>", "id": "<id>", "nonce": "<base64, 12 bytes>",
     "dados": "<base64 de AES-256-GCM(json)>"}

- AES-256-GCM com a chave partilhada `GATEWAY_CHAVE_FILA` (32 bytes). O `kid` são os 8 primeiros
  caracteres hexadecimais do SHA-256 da chave. Para rodar a chave, aceita-se também a anterior
  (`GATEWAY_CHAVE_FILA_ANTERIOR`); sela-se sempre com a atual.
- AAD `"<tarefa>|<id>"`: um envelope copiado para outra tarefa ou outro lote não se decifra.
  O `id` vai em claro porque o recetor precisa dele para montar o AAD (uuid do lote ou sha256).
- O conteúdo cifrado leva `emitido_em` e `expira_em` (ISO 8601 com fuso). Recusa-se uma mensagem
  expirada ou emitida mais de 5 minutos no futuro. `gateway.enviar_lote` expira 2 h depois de
  emitido; as mensagens para o backend, 7 dias.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSAO_ENVELOPE = 1
TAMANHO_NONCE = 12
TAMANHO_CHAVE = 32
VALIDADE_ENVIAR_LOTE = timedelta(hours=2)
VALIDADE_PARA_O_BACKEND = timedelta(days=7)
TOLERANCIA_RELOGIO = timedelta(minutes=5)
CAMPOS_VALIDADE = ("emitido_em", "expira_em")


class EnvelopeInvalido(ValueError):
    """A mensagem é recusada e registada no log sem o conteúdo. `str(exc)` é um código curto."""


def kid_de(chave: bytes) -> str:
    return hashlib.sha256(chave).hexdigest()[:8]


@dataclass(frozen=True)
class AnelChaves:
    """A chave atual (sela e abre) e, durante uma rotação, a anterior (só abre)."""

    atual: bytes = field(repr=False)
    anterior: bytes | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        for chave in (self.atual, self.anterior):
            if chave is not None and len(chave) != TAMANHO_CHAVE:
                raise ValueError("a chave da fila tem de ter 32 bytes")
        if self.anterior is not None and self.anterior == self.atual:
            raise ValueError("a chave anterior tem de ser diferente da atual")

    @property
    def kid(self) -> str:
        return kid_de(self.atual)

    def por_kid(self, kid: object) -> bytes | None:
        if not isinstance(kid, str):
            return None
        for chave in (self.atual, self.anterior):
            if chave is not None and kid_de(chave) == kid:
                return chave
        return None


def aad(tarefa: str, id_: str) -> bytes:
    return f"{tarefa}|{id_}".encode()


def _iso(instante: datetime) -> str:
    return instante.replace(microsecond=0).isoformat()


def selar(
    anel: AnelChaves,
    tarefa: str,
    id_: str,
    dados: Mapping[str, Any],
    *,
    validade: timedelta = VALIDADE_PARA_O_BACKEND,
    agora: datetime | None = None,
) -> dict[str, Any]:
    emitido = (agora or datetime.now(UTC)).replace(microsecond=0)
    if emitido.tzinfo is None:
        raise ValueError("o instante de emissão tem de ter fuso")
    conteudo = {**dados, "emitido_em": _iso(emitido), "expira_em": _iso(emitido + validade)}
    nonce = secrets.token_bytes(TAMANHO_NONCE)
    claro = json.dumps(conteudo, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    cifrado = AESGCM(anel.atual).encrypt(nonce, claro, aad(tarefa, id_))
    return {
        "v": VERSAO_ENVELOPE,
        "kid": anel.kid,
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
    anel: AnelChaves,
    tarefa: str,
    envelope: object,
    id_: str | None = None,
    *,
    agora: datetime | None = None,
    idade_maxima: timedelta | None = None,
) -> dict[str, Any]:
    """Decifra, valida a validade e devolve o conteúdo SEM `emitido_em`/`expira_em`.

    `id_` explícito tem prioridade sobre o `id` do envelope. `idade_maxima` limita a idade da
    mensagem mesmo que o emissor tenha posto um `expira_em` mais largo.
    """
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
    chave = anel.por_kid(envelope.get("kid"))
    if chave is None:
        raise EnvelopeInvalido("kid_desconhecido")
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

    agora = agora or datetime.now(UTC)
    emitido = _instante(dados.pop("emitido_em", None))
    expira = _instante(dados.pop("expira_em", None))
    if emitido > agora + TOLERANCIA_RELOGIO:
        raise EnvelopeInvalido("emitido_no_futuro")
    if agora > expira or (idade_maxima is not None and agora - emitido > idade_maxima):
        raise EnvelopeInvalido("expirada")
    return dados


def id_do_envelope(envelope: object) -> str | None:
    """Para os logs: o id em claro, se existir (nunca o conteúdo)."""
    if isinstance(envelope, Mapping) and isinstance(envelope.get("id"), str):
        return str(envelope["id"])[:80]
    return None


def kid_do_envelope(envelope: object) -> str | None:
    if isinstance(envelope, Mapping) and isinstance(envelope.get("kid"), str):
        return str(envelope["kid"])[:16]
    return None
