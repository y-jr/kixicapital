"""Cifragem por campo (RNF-07) e hashes de pesquisa (RNF-13).

- `cifrar`/`decifrar`: AES-256-GCM, com o cifrado preso ao campo E à linha dona. Formato 2
  (o atual):

      byte 0      FORMATO (0x02)
      byte 1      versão da chave (VERSAO_CHAVE ao cifrar)
      bytes 2-13  nonce (12 bytes aleatórios)
      resto       texto cifrado + etiqueta GCM (16 bytes)

  Dado associado (AAD): `cabeçalho (bytes 0-1) || campo (UTF-8) || 0x00 || id_linha (16
  bytes do UUID)`. O campo não pode ter 0x00 e o id tem tamanho fixo, por isso a separação
  é inequívoca; o cabeçalho também fica autenticado. Assim um BI cifrado não se decifra
  como NIF (campo) nem noutra linha (o BI do utilizador A copiado para o B falha com
  `InvalidTag`).

- Formato 1 (antigo, até ao pós-S6): byte 0 = versão da chave 1, sem byte de formato, e
  AAD só com o campo. Distingue-se pelo byte 0 (0x01). Só se aceita para leitura com
  `KIXI_AMBIENTE=dev`; fora de dev, `ChaveInvalida`. `python -m kixi.cli recifrar-campos`
  passa as colunas cifradas para o formato atual (e para a versão de chave atual).

- `hash_pesquisa`: HMAC-SHA256 com uma chave própria, para procurar e garantir unicidade
  sem decifrar. Um SHA-256 simples de um BI ou n.º de conta partia-se por enumeração.

As chaves vêm da configuração (Vault em produção). Rotação: cada versão de chave tem a sua
configuração em `_CHAVES_POR_VERSAO`; dados novos usam `VERSAO_CHAVE`, os antigos decifram-se
pela versão que trazem, e `recifrar-campos` passa-os à atual.
"""

import base64
import binascii
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from functools import lru_cache

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from kixi.config import get_settings

FORMATO = 2
_FORMATO_LEGADO = 1  # no formato 1, o byte 0 era a versão da chave (sempre 1)
VERSAO_CHAVE = 1
# Versão da chave -> atributo da configuração com o segredo.
_CHAVES_POR_VERSAO: dict[int, str] = {1: "chave_cifragem_campos"}
_TAMANHO_NONCE = 12
_TAMANHO_ETIQUETA = 16
_CABECALHO = 2


class ChaveInvalida(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class CampoCifrado:
    """Uma coluna cifrada: `campo` é o nome que entra no AAD. `gatilhos_a_suspender`: triggers
    de imutabilidade que recusam reescrever a coluna e que o `recifrar-campos` desliga só
    durante a transação (exige o dono da tabela)."""

    tabela: str
    coluna: str
    campo: str
    gatilhos_a_suspender: tuple[str, ...] = ()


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
def _aes(versao: int) -> AESGCM:
    nome = _CHAVES_POR_VERSAO.get(versao)
    if nome is None:
        raise ChaveInvalida("versão de chave desconhecida")
    segredo = getattr(get_settings(), nome).get_secret_value()
    return AESGCM(_chave(segredo, nome))


@lru_cache
def _chave_hmac() -> bytes:
    return _chave(get_settings().chave_hmac_pesquisa.get_secret_value(), "chave_hmac_pesquisa")


def _aad(cabecalho: bytes, campo: str, id_linha: uuid.UUID) -> bytes:
    if not isinstance(id_linha, uuid.UUID):  # sem omissão silenciosa (None, str, int)
        raise TypeError("id_linha tem de ser o UUID da linha dona do valor")
    if not campo or "\x00" in campo:
        raise ValueError("nome de campo inválido")
    return cabecalho + campo.encode() + b"\x00" + id_linha.bytes


def cifrar(valor: str, campo: str, *, id_linha: uuid.UUID) -> bytes:
    """Cifra `valor` preso ao `campo` e à linha `id_linha` (o id tem de existir antes do
    INSERT: gerá-lo com `uuid7()` em vez de esperar pelo flush)."""
    cabecalho = bytes([FORMATO, VERSAO_CHAVE])
    aad = _aad(cabecalho, campo, id_linha)
    nonce = secrets.token_bytes(_TAMANHO_NONCE)
    return cabecalho + nonce + _aes(VERSAO_CHAVE).encrypt(nonce, valor.encode(), aad)


def _decifrar_legado(dados: bytes, campo: str) -> str:
    # REMOVER ANTES DE PRODUÇÃO (com o ramo do formato 1 em `decifrar`): o formato 1 só existe
    # em bases de dev, e fora de dev já é recusado (back/migrations/versions/README.md).
    if get_settings().ambiente != "dev":
        raise ChaveInvalida("cifrado no formato antigo: correr `kixi.cli recifrar-campos`")
    nonce, cifrado = dados[1 : 1 + _TAMANHO_NONCE], dados[1 + _TAMANHO_NONCE :]
    return _aes(1).decrypt(nonce, cifrado, campo.encode()).decode()


def decifrar(dados: bytes, campo: str, *, id_linha: uuid.UUID) -> str:
    """O inverso de `cifrar`. Um cifrado de outra linha ou de outro campo, ou adulterado,
    falha com `cryptography.exceptions.InvalidTag`; um formato ou versão desconhecidos, com
    `ChaveInvalida`."""
    dados = bytes(dados)
    if not dados:
        raise ChaveInvalida("cifrado vazio")
    if dados[0] == _FORMATO_LEGADO:
        _aad(b"", campo, id_linha)  # os mesmos argumentos obrigatórios que no formato atual
        return _decifrar_legado(dados, campo)
    if dados[0] != FORMATO or len(dados) < _CABECALHO + _TAMANHO_NONCE + _TAMANHO_ETIQUETA:
        raise ChaveInvalida("formato de cifrado desconhecido")
    cabecalho = dados[:_CABECALHO]
    nonce = dados[_CABECALHO : _CABECALHO + _TAMANHO_NONCE]
    cifrado = dados[_CABECALHO + _TAMANHO_NONCE :]
    aad = _aad(cabecalho, campo, id_linha)
    return _aes(dados[1]).decrypt(nonce, cifrado, aad).decode()


def precisa_recifrar(dados: bytes) -> bool:
    """Verdadeiro se o cifrado não está no formato atual com a versão de chave atual."""
    dados = bytes(dados)
    return dados[:_CABECALHO] != bytes([FORMATO, VERSAO_CHAVE])


def cabecalho_atual() -> bytes:
    """Os 2 primeiros bytes de um cifrado já no formato e na versão de chave atuais."""
    return bytes([FORMATO, VERSAO_CHAVE])


def hash_pesquisa(valor: str, campo: str) -> str:
    """O valor deve vir normalizado (ex.: BI em maiúsculas, conta só com dígitos)."""
    return hmac.new(_chave_hmac(), f"{campo}\x00{valor}".encode(), hashlib.sha256).hexdigest()


def comparar(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
