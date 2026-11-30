"""UUIDv7 dos ids (secção 10 dos requisitos, RFC 9562)."""

import time
import uuid

from kixi.core.db import uuid7


def test_versao_e_variante() -> None:
    u = uuid7()
    assert u.version == 7
    assert u.variant == uuid.RFC_4122


def test_prefixo_e_o_instante_em_milissegundos() -> None:
    antes = time.time_ns() // 1_000_000
    u = uuid7()
    depois = time.time_ns() // 1_000_000
    assert antes <= u.int >> 80 <= depois


def test_ordenavel_no_tempo() -> None:
    primeiro = uuid7()
    time.sleep(0.002)
    assert uuid7() > primeiro


def test_unicos() -> None:
    assert len({uuid7() for _ in range(10_000)}) == 10_000
