"""Regras puras da selagem e da partição da auditoria (RNF-12). Sem SQLAlchemy nem FastAPI.

Selagem por hash encadeado (recomendação da revisão de segurança do S0): as linhas de
`auditoria` são seladas em blocos, por ordem de id (UUIDv7, ordenado pelo tempo). Cada selo
guarda o SHA-256 do bloco e um HMAC-SHA256 que encadeia o selo anterior:

    hash_bloco     = SHA-256( linha_canonica(l1) + "\\n" + ... + linha_canonica(ln) + "\\n" )
    hash_encadeado = HMAC(chave, mensagem_selo(numero, id_inicio, id_fim, n, hash_bloco,
                                               hash_anterior))

Quem altera, apaga ou acrescenta uma linha num intervalo já selado muda o `hash_bloco`; quem
refaz o selo sem a chave não consegue o HMAC; quem apaga ou troca um selo quebra a cadeia.
A serialização é a do formato 1 (`VERSAO_FORMATO`): mudar qualquer detalhe obriga a outra
versão, senão os selos antigos deixam de verificar.
"""

import hashlib
import hmac
import json
import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

VERSAO_FORMATO = 1
HASH_GENESE = bytes(32)  # hash_anterior do primeiro selo
UUID_ZERO = uuid.UUID(int=0)

# Colunas seladas, por esta ordem (a consulta tem de as devolver assim).
COLUNAS_SELADAS = (
    "id",
    "ator",
    "acao",
    "entidade",
    "entidade_id",
    "antes",  # texto do jsonb (saída canónica do PostgreSQL)
    "depois",
    "ip",  # texto do inet
    "id_correlacao",
    "em",
)

_PARTICAO = re.compile(r"auditoria_p(\d{4})_(\d{2})")


@dataclass(frozen=True, slots=True)
class LinhaAuditoria:
    """Uma linha tal como a BD a devolve: jsonb e inet em texto, `em` com fuso."""

    id: uuid.UUID
    ator: str
    acao: str
    entidade: str
    entidade_id: str
    antes: str | None
    depois: str | None
    ip: str | None
    id_correlacao: str | None
    em: datetime


@dataclass(frozen=True, slots=True)
class Selo:
    numero: int
    id_inicio: uuid.UUID
    id_fim: uuid.UUID
    n_linhas: int
    hash_bloco: bytes
    hash_anterior: bytes
    hash_encadeado: bytes
    chave_id: str
    versao_formato: int = VERSAO_FORMATO


def linha_canonica(linha: LinhaAuditoria) -> bytes:
    """JSON compacto de uma lista (ordem fixa), em UTF-8. O `em` vai em UTC com
    microssegundos; o JSON escapa as mudanças de linha, por isso "\\n" separa as linhas."""
    em = linha.em.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    valores = [
        str(linha.id),
        linha.ator,
        linha.acao,
        linha.entidade,
        linha.entidade_id,
        linha.antes,
        linha.depois,
        linha.ip,
        linha.id_correlacao,
        em,
    ]
    return json.dumps(valores, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def hash_bloco(linhas: Iterable[LinhaAuditoria]) -> bytes:
    soma = hashlib.sha256()
    for linha in linhas:
        soma.update(linha_canonica(linha))
        soma.update(b"\n")
    return soma.digest()


def mensagem_selo(
    numero: int,
    id_inicio: uuid.UUID,
    id_fim: uuid.UUID,
    n_linhas: int,
    hash_do_bloco: bytes,
    hash_anterior: bytes,
    versao_formato: int = VERSAO_FORMATO,
) -> bytes:
    campos = {
        "versao": versao_formato,
        "numero": numero,
        "id_inicio": str(id_inicio),
        "id_fim": str(id_fim),
        "n_linhas": n_linhas,
        "hash_bloco": hash_do_bloco.hex(),
        "hash_anterior": hash_anterior.hex(),
    }
    return json.dumps(campos, sort_keys=True, separators=(",", ":")).encode("ascii")


def hash_encadeado(chave: bytes, mensagem: bytes) -> bytes:
    return hmac.new(chave, mensagem, hashlib.sha256).digest()


def chave_id(chave: bytes) -> str:
    """Impressão digital da chave (não a revela): diz com que chave um selo foi feito."""
    return hmac.new(chave, b"kixi-selo-auditoria/id", hashlib.sha256).hexdigest()[:16]


def novo_selo(
    chave: bytes, numero: int, linhas: Sequence[LinhaAuditoria], hash_anterior: bytes
) -> Selo:
    if not linhas:
        raise ValueError("um selo tem pelo menos uma linha")
    bloco = hash_bloco(linhas)
    mensagem = mensagem_selo(numero, linhas[0].id, linhas[-1].id, len(linhas), bloco, hash_anterior)
    return Selo(
        numero=numero,
        id_inicio=linhas[0].id,
        id_fim=linhas[-1].id,
        n_linhas=len(linhas),
        hash_bloco=bloco,
        hash_anterior=hash_anterior,
        hash_encadeado=hash_encadeado(chave, mensagem),
        chave_id=chave_id(chave),
    )


def problema_do_selo(
    chave: bytes,
    selo: Selo,
    linhas: Sequence[LinhaAuditoria],
    hash_anterior_esperado: bytes,
    numero_esperado: int,
) -> str | None:
    """O primeiro problema de um selo face às linhas do seu intervalo (`id` entre o fim do
    selo anterior, exclusive, e `id_fim`, inclusive), ou None se estiver íntegro."""
    if selo.numero != numero_esperado:
        return f"cadeia interrompida: esperava o selo {numero_esperado}"
    if selo.versao_formato != VERSAO_FORMATO:
        return f"formato {selo.versao_formato} desconhecido"
    if selo.chave_id != chave_id(chave):
        return "selado com outra chave (KIXI_CHAVE_SELO_AUDITORIA)"
    if not hmac.compare_digest(selo.hash_anterior, hash_anterior_esperado):
        return "hash_anterior não é o do selo anterior"
    mensagem = mensagem_selo(
        selo.numero,
        selo.id_inicio,
        selo.id_fim,
        selo.n_linhas,
        selo.hash_bloco,
        selo.hash_anterior,
        selo.versao_formato,
    )
    if not hmac.compare_digest(selo.hash_encadeado, hash_encadeado(chave, mensagem)):
        return "HMAC do selo inválido (selo forjado ou alterado)"
    if len(linhas) != selo.n_linhas:
        return f"o bloco tem {len(linhas)} linhas; o selo diz {selo.n_linhas}"
    if linhas and (linhas[0].id != selo.id_inicio or linhas[-1].id != selo.id_fim):
        return "o intervalo de ids não coincide com o selo"
    if not hmac.compare_digest(hash_bloco(linhas), selo.hash_bloco):
        return "linhas alteradas (o hash do bloco não coincide)"
    return None


def limite_uuid7(instante: datetime) -> uuid.UUID:
    """O menor UUIDv7 do milissegundo de `instante`: os ids de antes ficam abaixo dele."""
    ms = int(instante.timestamp() * 1000)
    return uuid.UUID(int=ms << 80)


# --- Partições mensais ---------------------------------------------------------------------


def nome_particao(mes: date) -> str:
    return f"auditoria_p{mes.year:04d}_{mes.month:02d}"


def mes_da_particao(nome: str) -> date | None:
    correspondencia = _PARTICAO.fullmatch(nome)
    if correspondencia is None:
        return None
    return date(int(correspondencia.group(1)), int(correspondencia.group(2)), 1)


def fora_da_retencao(nomes: Iterable[str], hoje: date, anos: int) -> list[str]:
    """Partições cujo mês acabou há mais de `anos` anos (RNF-12): candidatas a desanexar
    e arquivar. Nunca se apagam linhas; é uma decisão operacional."""
    corte = date(hoje.year - anos, hoje.month, 1)
    fora = []
    for nome in nomes:
        mes = mes_da_particao(nome)
        if mes is not None and mes < corte:
            fora.append(nome)
    return sorted(fora)
