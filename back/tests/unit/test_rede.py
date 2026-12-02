"""IP para limites e bloqueios (RNF-09; M1 da revisão de segurança S6)."""

import pytest

from kixi.core.rede import chave_ip, normalizar_ip


@pytest.mark.parametrize(
    ("ip", "esperado"),
    [
        ("10.1.2.3", "10.1.2.3"),
        ("::ffff:10.1.2.3", "10.1.2.3"),  # IPv4 mapeado em IPv6 conta como o IPv4 (/32)
        ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1:2::/64"),
        ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
        (None, "?"),
        ("testclient", "?"),
    ],
)
def test_normalizar_ip(ip: str | None, esperado: str) -> None:
    assert normalizar_ip(ip, 64) == esperado


def test_mesmo_64_partilha_a_chave_e_outro_64_nao() -> None:
    a = chave_ip("2001:db8:1:2::1", 64)
    assert chave_ip("2001:db8:1:2:ffff:ffff:ffff:ffff", 64) == a
    assert chave_ip("2001:db8:1:3::1", 64) != a
    # IPv4 continua por endereço.
    assert chave_ip("10.0.0.1", 64) != chave_ip("10.0.0.2", 64)


def test_prefixo_configuravel() -> None:
    assert normalizar_ip("2001:db8:1:2::1", 48) == "2001:db8:1::/48"
    assert normalizar_ip("2001:db8:1:2::1", 128) == "2001:db8:1:2::1/128"


def test_chave_nao_tem_o_ip_em_claro() -> None:
    assert "10.1.2.3" not in chave_ip("10.1.2.3", 64)
