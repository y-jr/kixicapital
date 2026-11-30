"""Identificadores (secção 10 dos requisitos)."""

import secrets
import time
import uuid


def uuid7() -> uuid.UUID:
    """UUID versão 7 (RFC 9562, secção 10 dos requisitos): 48 bits de milissegundos Unix
    seguidos de 74 bits aleatórios. Ordenável no tempo, o que mantém os índices B-tree
    compactos. O Python 3.12 ainda não tem `uuid.uuid7` (chega no 3.14)."""
    ms = time.time_ns() // 1_000_000
    aleatorio = int.from_bytes(secrets.token_bytes(10), "big")  # 80 bits, usamos 74
    valor = (
        (ms & ((1 << 48) - 1)) << 80
        | 0x7 << 76  # versão
        | (aleatorio >> 68) << 64  # rand_a, 12 bits
        | 0b10 << 62  # variante RFC 9562
        | aleatorio & ((1 << 62) - 1)  # rand_b, 62 bits
    )
    return uuid.UUID(int=valor)
