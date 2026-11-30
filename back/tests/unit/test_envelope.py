"""Envelope cifrado da fila com o gateway (docs/contrato-fila-gateway.md, RNF-07)."""

import base64

import pytest

from kixi.config import CHAVE_FILA_DEV
from kixi.core.envelope import EnvelopeInvalido, abrir, id_do_envelope, selar
from kixi.modules.liquidacao.clkc import nova_referencia

DADOS = {"lote_id": "0193-lote", "registos": [{"conta": "0040123", "valor": 25_000_000}]}


def test_ida_e_volta() -> None:
    envelope = selar("enviar_lote", "0193-lote", DADOS)
    assert set(envelope) == {"v", "id", "nonce", "dados"} and envelope["v"] == 1
    assert len(base64.b64decode(envelope["nonce"])) == 12
    assert "0040123" not in str(envelope)  # a conta não vai em claro
    assert abrir("enviar_lote", envelope, "lote_id") == DADOS
    assert id_do_envelope(envelope) == "0193-lote"


def test_compativel_com_a_chave_de_dev_do_gateway() -> None:
    chave = base64.b64decode(CHAVE_FILA_DEV)
    assert chave == b"kixi-dev-chave-fila-gateway-32b!"
    assert abrir("enviar_lote", selar("enviar_lote", "0193-lote", DADOS, chave), "lote_id")


def test_aad_trocado_nao_decifra() -> None:
    envelope = selar("enviar_lote", "0193-lote", DADOS)
    # Outra tarefa.
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        abrir("registar_envio", envelope, "lote_id")
    # Outro lote: o id em claro muda, o AAD deixa de conferir.
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        abrir("enviar_lote", {**envelope, "id": "outro-lote"}, "lote_id")


def test_id_do_conteudo_tem_de_ser_o_do_envelope() -> None:
    envelope = selar("enviar_lote", "outro", DADOS)  # selado com um id diferente do conteúdo
    with pytest.raises(EnvelopeInvalido, match="id_divergente"):
        abrir("enviar_lote", envelope, "lote_id")


@pytest.mark.parametrize(
    ("envelope", "codigo"),
    [
        ("x", "envelope_mal_formado"),
        ({"v": 2, "id": "a", "nonce": "", "dados": ""}, "versao_envelope"),
        ({"v": 1, "nonce": "", "dados": ""}, "sem_id"),
        ({"v": 1, "id": "a", "nonce": "!!", "dados": ""}, "envelope_mal_formado"),
        ({"v": 1, "id": "a", "nonce": base64.b64encode(b"123").decode(), "dados": ""}, "nonce"),
    ],
)
def test_envelopes_invalidos(envelope: object, codigo: str) -> None:
    with pytest.raises(EnvelopeInvalido, match=codigo):
        abrir("enviar_lote", envelope, "lote_id")


def test_referencia_curta_e_unica() -> None:
    referencias = {nova_referencia() for _ in range(1000)}
    assert len(referencias) == 1000
    assert all(len(r) <= 35 and r.isalnum() and r.isupper() for r in referencias)
