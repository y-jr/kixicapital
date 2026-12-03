"""Atribuição da ordem de recebimento (regra 6.4, RF-ORD-01).

1. Cada candidato ordena as posições que prefere (pelo menos uma).
2. Os candidatos são ordenados por sorteio auditável. Com compromisso e revelação (revisão
   de segurança S3; a confirmar com a equipa Kixi, porque a regra 6.4 só fala da referência
   e da data de fecho):
   - na publicação gera-se um segredo aleatório e publica-se `compromisso = SHA-256(segredo)`;
   - semente = SHA-256(referência | data de fecho | segredo);
   - o segredo é revelado depois do sorteio. Antes, ninguém consegue prever a semente;
     depois, qualquer pessoa verifica o compromisso e reproduz o sorteio.
3. A ordem base não depende da chegada: os candidatos são ordenados por
   SHA-256(semente | candidato) e depois baralhados com a semente.
4. Pela ordem do sorteio, cada candidato recebe a posição livre mais alta da sua lista;
   sem nenhuma livre, recebe a primeira posição livre.
5. O resultado e a semente ficam na auditoria; qualquer pessoa pode reproduzi-lo.
"""

import hashlib
import random
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class ResultadoOrdem:
    semente: str
    ordem_sorteio: tuple[str, ...]
    posicoes: dict[str, int]  # candidato -> posição (1 = recebe no 1.º ciclo)


def novo_segredo() -> str:
    """32 bytes aleatórios (hex), gerados na publicação."""
    return secrets.token_hex(32)


def compromisso_de(segredo: str) -> str:
    """O que se publica antes do sorteio."""
    return hashlib.sha256(bytes.fromhex(segredo)).hexdigest()


def semente_para(referencia_kixikila: str, data_fecho: date, segredo: str) -> str:
    return hashlib.sha256(
        f"{referencia_kixikila}|{data_fecho.isoformat()}|{segredo}".encode()
    ).hexdigest()


def atribuir_posicoes(
    referencia_kixikila: str,
    data_fecho: date,
    segredo: str,
    preferencias: Mapping[str, Sequence[int]],
) -> ResultadoOrdem:
    n = len(preferencias)
    if n == 0:
        raise ValueError("sem candidatos")
    for candidato, lista in preferencias.items():
        if not lista:
            raise ValueError(f"{candidato}: indique pelo menos uma posição")
        if any(not 1 <= p <= n for p in lista):
            raise ValueError(f"{candidato}: posição fora de 1..{n}")

    semente = semente_para(referencia_kixikila, data_fecho, segredo)
    # Ordem base independente da inserção e do momento da candidatura (os ids são UUIDv7,
    # ordenados pelo tempo): pelo hash de cada candidato com a semente.
    sorteio = sorted(
        preferencias, key=lambda c: hashlib.sha256(f"{semente}|{c}".encode()).hexdigest()
    )
    # Sorteio auditável (TC-08): tem de ser reproduzível a partir da semente revelada, por
    # isso usa um gerador determinístico e não um criptográfico (a imprevisibilidade vem
    # do segredo).
    random.Random(semente).shuffle(sorteio)  # noqa: S311  # nosec B311

    livres = set(range(1, n + 1))
    posicoes: dict[str, int] = {}
    for candidato in sorteio:
        escolhida = next((p for p in preferencias[candidato] if p in livres), min(livres))
        posicoes[candidato] = escolhida
        livres.remove(escolhida)

    return ResultadoOrdem(semente=semente, ordem_sorteio=tuple(sorteio), posicoes=posicoes)
