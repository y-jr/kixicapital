"""Atribuição da ordem de recebimento (regra 6.4, RF-ORD-01).

1. Cada candidato ordena as posições que prefere (pelo menos uma).
2. Os candidatos são ordenados por sorteio auditável: semente = SHA-256 da referência da
   kixikila e da data de fecho, publicada antes do sorteio.
3. Pela ordem do sorteio, cada candidato recebe a posição livre mais alta da sua lista;
   sem nenhuma livre, recebe a primeira posição livre.
4. O resultado e a semente ficam na auditoria; qualquer pessoa pode reproduzi-lo.
"""

import hashlib
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class ResultadoOrdem:
    semente: str
    ordem_sorteio: tuple[str, ...]
    posicoes: dict[str, int]  # candidato -> posição (1 = recebe no 1.º ciclo)


def semente_para(referencia_kixikila: str, data_fecho: date) -> str:
    return hashlib.sha256(f"{referencia_kixikila}|{data_fecho.isoformat()}".encode()).hexdigest()


def atribuir_posicoes(
    referencia_kixikila: str,
    data_fecho: date,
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

    semente = semente_para(referencia_kixikila, data_fecho)
    sorteio = sorted(preferencias)  # ordem base estável, independente da inserção
    # Sorteio auditável (TC-08): tem de ser reproduzível a partir da semente publicada, por
    # isso usa um gerador determinístico e não um criptográfico.
    random.Random(semente).shuffle(sorteio)  # noqa: S311  # nosec B311

    livres = set(range(1, n + 1))
    posicoes: dict[str, int] = {}
    for candidato in sorteio:
        escolhida = next((p for p in preferencias[candidato] if p in livres), min(livres))
        posicoes[candidato] = escolhida
        livres.remove(escolhida)

    return ResultadoOrdem(semente=semente, ordem_sorteio=tuple(sorteio), posicoes=posicoes)
