"""Envelope cifrado da fila com o gateway (docs/contrato-fila-gateway.md v1.1, RNF-07)."""

import base64
import hashlib
import os
from datetime import UTC, datetime, timedelta

import pytest

from kixi.config import CHAVE_FILA_DEV
from kixi.core import envelope as env
from kixi.core.envelope import EnvelopeInvalido, abrir, id_do_envelope, kid_de, selar
from kixi.modules.liquidacao.clkc import nova_referencia

DADOS = {"lote_id": "0193-lote", "registos": [{"conta": "0040123", "valor": 25_000_000}]}
DEV = base64.b64decode(CHAVE_FILA_DEV)


def test_ida_e_volta() -> None:
    envelope = selar("enviar_lote", "0193-lote", DADOS)
    assert set(envelope) == {"v", "kid", "id", "nonce", "dados"} and envelope["v"] == 1
    assert envelope["kid"] == hashlib.sha256(DEV).hexdigest()[:8]
    assert len(base64.b64decode(envelope["nonce"])) == 12
    assert "0040123" not in str(envelope)  # a conta não vai em claro
    aberto = abrir("enviar_lote", envelope, "lote_id")
    assert {k: aberto[k] for k in DADOS} == DADOS
    emitido = datetime.fromisoformat(aberto["emitido_em"])
    assert datetime.fromisoformat(aberto["expira_em"]) - emitido == timedelta(days=7)
    assert id_do_envelope(envelope) == "0193-lote"


def test_compativel_com_a_chave_de_dev_do_gateway() -> None:
    assert DEV == b"kixi-dev-chave-fila-gateway-32b!"
    assert abrir("enviar_lote", selar("enviar_lote", "0193-lote", DADOS, DEV), "lote_id")


def test_aad_trocado_nao_decifra() -> None:
    envelope = selar("enviar_lote", "0193-lote", DADOS)
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        abrir("registar_envio", envelope, "lote_id")
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        abrir("enviar_lote", {**envelope, "id": "outro-lote"}, "lote_id")


def test_id_do_conteudo_tem_de_ser_o_do_envelope() -> None:
    envelope = selar("enviar_lote", "outro", DADOS)
    with pytest.raises(EnvelopeInvalido, match="id_divergente"):
        abrir("enviar_lote", envelope, "lote_id")


def test_validade_cifrada() -> None:
    """v1.1: o `enviar_lote` expira em 2 h; recusa-se o expirado e o emitido no futuro."""
    agora = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)
    envelope = selar(
        "enviar_lote", "0193-lote", DADOS, validade=env.VALIDADE_ENVIAR_LOTE, agora=agora
    )
    assert abrir("enviar_lote", envelope, "lote_id", agora=agora + timedelta(hours=1))
    with pytest.raises(EnvelopeInvalido, match="expirada"):
        abrir("enviar_lote", envelope, "lote_id", agora=agora + timedelta(hours=2, seconds=1))
    with pytest.raises(EnvelopeInvalido, match="emitida_no_futuro"):
        abrir("enviar_lote", envelope, "lote_id", agora=agora - timedelta(minutes=6))
    # Os campos de validade vão dentro da parte cifrada: não se alteram sem a chave.
    assert "expira_em" not in envelope


def test_rotacao_da_chave(monkeypatch: pytest.MonkeyPatch) -> None:
    """v1.1: aceita a chave atual e a anterior (pelo `kid`); sela sempre com a atual."""
    nova, antiga = os.urandom(32), DEV
    monkeypatch.setattr(env, "_anel", lambda: (nova, antiga))
    antigo = selar("importar_retorno", "a" * 64, {"sha256": "a" * 64}, antiga)
    assert abrir("importar_retorno", antigo, "sha256")
    assert selar("enviar_lote", "x", {"lote_id": "x"})["kid"] == kid_de(nova)
    desconhecida = selar("importar_retorno", "a" * 64, {"sha256": "a" * 64}, os.urandom(32))
    with pytest.raises(EnvelopeInvalido, match="kid_desconhecido"):
        abrir("importar_retorno", desconhecida, "sha256")
    # Um kid falso de uma chave conhecida não engana: o GCM recusa.
    falso = {**desconhecida, "kid": kid_de(nova)}
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        abrir("importar_retorno", falso, "sha256")


@pytest.mark.parametrize(
    ("envelope", "codigo"),
    [
        ("x", "envelope_mal_formado"),
        ({"v": 2, "id": "a", "nonce": "", "dados": ""}, "versao_envelope"),
        ({"v": 1, "nonce": "", "dados": ""}, "sem_id"),
        ({"v": 1, "id": "a", "nonce": "!!", "dados": ""}, "envelope_mal_formado"),
        ({"v": 1, "id": "a", "nonce": base64.b64encode(b"123").decode(), "dados": ""}, "nonce"),
        (
            {"v": 1, "id": "a", "nonce": base64.b64encode(b"x" * 12).decode(), "dados": ""},
            "kid_desconhecido",
        ),
    ],
)
def test_envelopes_invalidos(envelope: object, codigo: str) -> None:
    with pytest.raises(EnvelopeInvalido, match=codigo):
        abrir("enviar_lote", envelope, "lote_id")


def test_referencia_curta_e_unica() -> None:
    referencias = {nova_referencia() for _ in range(1000)}
    assert len(referencias) == 1000
    assert all(len(r) <= 35 and r.isalnum() and r.isupper() for r in referencias)


def test_tarefas_do_gateway_repetem_os_erros_transitorios() -> None:
    """M1: `registar_envio`, `importar_retorno` e `importar_extrato` repetem até 5 vezes,
    com backoff, os erros transitórios de BD e de ligação; os outros não."""
    from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

    from kixi.workers import tarefas

    for tarefa in (tarefas.registar_envio, tarefas.importar_retorno, tarefas.importar_extrato):
        assert tarefa.max_retries == 5 and tarefa.retry_backoff
        assert tarefas.ErroTransitorio in tarefa.autoretry_for
        assert OperationalError in tarefa.autoretry_for

    class Pg(Exception):
        sqlstate = "40P01"  # deadlock

    assert tarefas.transitorio(OperationalError("x", {}, Exception()))
    assert tarefas.transitorio(ConnectionError())
    assert tarefas.transitorio(DBAPIError("x", {}, Pg()))
    assert not tarefas.transitorio(IntegrityError("x", {}, Exception()))
    assert not tarefas.transitorio(EnvelopeInvalido("nao_decifra"))
