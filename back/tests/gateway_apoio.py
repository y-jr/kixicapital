"""Apoio aos testes do gateway: chaves PGP geradas no momento (nunca guardadas no repositório).

Gera três pares (Kixi, banco e um intruso) uma vez por processo, numa pasta temporária que se
apaga no fim. Sem o binário `gpg`, os testes que precisam de PGP são ignorados.
"""

from __future__ import annotations

import atexit
import functools
import secrets
import shutil
import tempfile
from dataclasses import dataclass
from datetime import date

import pytest

from kixi_bank_gateway.envelope import AnelChaves
from kixi_bank_gateway.formato import Lote, RegistoInstrucao
from kixi_bank_gateway.pgp import CofrePgp

CHAVE_FILA = AnelChaves(secrets.token_bytes(32))


@dataclass(frozen=True)
class ParPgp:
    fingerprint: str
    senha: str
    publica: str
    privada: str


@dataclass(frozen=True)
class ChavesTeste:
    kixi: ParPgp
    banco: ParPgp
    intruso: ParPgp


_pastas: list[str] = []


@atexit.register
def _limpar() -> None:
    for pasta in _pastas:
        shutil.rmtree(pasta, ignore_errors=True)


def novo_cofre(par: ParPgp, *publicas: ParPgp) -> CofrePgp:
    cofre = CofrePgp(par.fingerprint, par.senha)
    _pastas.append(cofre.home)
    cofre.importar_propria(par.privada)
    for outro in publicas:
        cofre.importar(outro.publica, outro.fingerprint)
    return cofre


@functools.cache
def _gerar() -> ChavesTeste | None:
    if shutil.which("gpg") is None:
        return None
    import gnupg

    from kixi_bank_gateway.pgp import ambiente_gpg

    casa = tempfile.mkdtemp(prefix="kixi-gnupg-teste-")
    _pastas.append(casa)
    gpg = gnupg.GPG(env=ambiente_gpg(casa, "gpg"))
    pares = []
    for quem in ("kixi", "banco", "intruso"):
        senha = secrets.token_urlsafe(16)
        chave = gpg.gen_key(
            gpg.gen_key_input(
                key_type="EDDSA",
                key_curve="ed25519",
                subkey_type="ECDH",
                subkey_curve="cv25519",
                name_real=f"{quem} teste",
                name_email=f"{quem}@teste.invalid",
                passphrase=senha,
                expire_date="1d",
            )
        )
        assert chave.fingerprint, "gpg não gerou a chave de teste"
        pares.append(
            ParPgp(
                chave.fingerprint,
                senha,
                gpg.export_keys(chave.fingerprint),
                gpg.export_keys(chave.fingerprint, secret=True, passphrase=senha),
            )
        )
    return ChavesTeste(*pares)


def chaves() -> ChavesTeste:
    gerado = _gerar()
    if gerado is None:
        pytest.skip("binário gpg indisponível")
    return gerado


def lote_exemplo(lote_id: str = "0193a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b", banco: str = "BAI") -> Lote:
    return Lote(
        lote_id,
        banco,
        "contribuicoes",
        date(2026, 12, 4),
        (
            RegistoInstrucao("KXAB12C3", "debito", "004000001234567890123", 25_000_000),
            RegistoInstrucao("KXAB12C4", "debito", "004000009876543210987", 25_000_000),
            RegistoInstrucao("KXAB12C5", "debito", "AO06004000005555555555512", 10_000_000),
        ),
    )


def mensagem_lote(lote: Lote) -> dict[str, object]:
    """O JSON de `gateway.enviar_lote` (contrato da fila)."""
    return {
        "lote_id": lote.lote_id,
        "banco": lote.banco,
        "tipo": lote.tipo,
        "data": lote.data.isoformat(),
        "registos": [
            {"referencia": r.referencia, "tipo": r.tipo, "conta": r.conta, "valor": r.valor}
            for r in lote.registos
        ],
    }
