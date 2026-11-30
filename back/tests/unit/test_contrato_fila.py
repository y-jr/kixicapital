"""Contrato da fila v1.1 (docs/contrato-fila-gateway.md): o que um lado sela, o outro abre.

Os dois pacotes não se importam um ao outro (lint-imports); só este teste os junta, para
apanhar divergências de AAD, `kid`, validade ou formato do envelope.
"""

import base64
import os
from datetime import UTC, datetime, timedelta

import pytest

from kixi.core import envelope as backend
from kixi_bank_gateway import envelope as gateway

CHAVE = os.urandom(32)
AGORA = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _chave_do_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    from kixi.config import get_settings

    monkeypatch.setenv("KIXI_CHAVE_FILA_GATEWAY", base64.b64encode(CHAVE).decode())
    get_settings.cache_clear()
    backend._anel.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()
    backend._anel.cache_clear()


def test_backend_sela_o_lote_e_o_gateway_abre() -> None:
    dados = {"lote_id": "L1", "banco": "BAI", "tipo": "contribuicoes", "registos": []}
    env = backend.selar(
        "enviar_lote", "L1", dados, validade=backend.VALIDADE_ENVIAR_LOTE, agora=AGORA
    )
    aberto = gateway.abrir(
        gateway.AnelChaves(CHAVE),
        "enviar_lote",
        env,
        agora=AGORA + timedelta(minutes=1),
        idade_maxima=timedelta(hours=2),
    )
    assert aberto["lote_id"] == "L1"
    assert env["kid"] == gateway.kid_de(CHAVE) == backend.kid_de(CHAVE)


def test_gateway_sela_o_retorno_e_o_backend_abre() -> None:
    sha = "ab" * 32
    env = gateway.selar(
        gateway.AnelChaves(CHAVE),
        "importar_retorno",
        sha,
        {"sha256": sha, "registos": []},
        agora=AGORA,
    )
    aberto = backend.abrir("importar_retorno", env, "sha256", agora=AGORA + timedelta(days=1))
    assert aberto["sha256"] == sha


def test_aad_de_outra_tarefa_nao_abre_do_outro_lado() -> None:
    env = backend.selar("enviar_lote", "L1", {"lote_id": "L1"}, agora=AGORA)
    with pytest.raises(gateway.EnvelopeInvalido):
        gateway.abrir(gateway.AnelChaves(CHAVE), "registar_envio", env, agora=AGORA)


def test_lote_expirado_nao_e_aceite_pelo_gateway() -> None:
    env = backend.selar(
        "enviar_lote", "L1", {"lote_id": "L1"}, validade=backend.VALIDADE_ENVIAR_LOTE, agora=AGORA
    )
    with pytest.raises(gateway.EnvelopeInvalido):
        gateway.abrir(
            gateway.AnelChaves(CHAVE),
            "enviar_lote",
            env,
            agora=AGORA + timedelta(hours=3),
            idade_maxima=timedelta(hours=2),
        )
