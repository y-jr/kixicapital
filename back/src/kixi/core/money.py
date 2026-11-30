"""Dinheiro em cêntimos de Kz (RF-RAZ-03).

Todos os valores monetários do sistema são inteiros em cêntimos. Percentagens são
`Decimal` e o arredondamento é sempre meio para cima, ao cêntimo (regra 6.1).
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import NewType

Centimos = NewType("Centimos", int)

UM_KZ = 100


def kz(valor: int | str | Decimal) -> Centimos:
    """Converte Kz (aceita casas decimais em string/Decimal) para cêntimos."""
    centimos = (Decimal(valor) * UM_KZ).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return Centimos(int(centimos))


def percentagem(valor: int, taxa: Decimal) -> Centimos:
    """Aplica `taxa` (ex.: Decimal("0.01") para 1%) a `valor` em cêntimos."""
    if valor < 0:
        raise ValueError("valor negativo")
    resultado = (Decimal(valor) * taxa).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return Centimos(int(resultado))


def imposto_incluido(valor: int, taxa: Decimal) -> Centimos:
    """O imposto contido num valor que já o inclui: round(valor × taxa / (1 + taxa)).
    Ex.: IVA de 14% em 10.500,00 Kz = round(1.050.000 × 14/114) = 128.947 cêntimos."""
    if valor < 0:
        raise ValueError("valor negativo")
    if taxa < 0:
        raise ValueError("taxa negativa")
    resultado = (Decimal(valor) * taxa / (1 + taxa)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return Centimos(int(resultado))


def formatar_kz(valor: int) -> str:
    """Formato pt-AO: 1500000000 -> '1.500.000,00 Kz' (RNF-17)."""
    sinal = "-" if valor < 0 else ""
    inteiro, decimais = divmod(abs(valor), UM_KZ)
    milhares = f"{inteiro:,}".replace(",", ".")
    return f"{sinal}{milhares},{decimais:02d} Kz"
