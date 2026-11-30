"""Envelope da fila: AES-256-GCM com AAD "<tarefa>|<id>" (docs/contrato-fila-gateway.md)."""

import base64

import pytest

from kixi_bank_gateway.config import CHAVE_FILA_DEV, ErroConfiguracao, chave_fila
from kixi_bank_gateway.envelope import EnvelopeInvalido, abrir, selar

CHAVE = bytes(range(32))
DADOS = {"lote_id": "L-1", "registos": [{"referencia": "KX1", "valor": 25_000_000}]}


def test_ida_e_volta() -> None:
    envelope = selar(CHAVE, "enviar_lote", "L-1", DADOS)
    assert set(envelope) == {"v", "id", "nonce", "dados"}
    assert envelope["v"] == 1 and envelope["id"] == "L-1"
    assert len(base64.b64decode(envelope["nonce"])) == 12
    assert abrir(CHAVE, "enviar_lote", envelope) == DADOS
    assert abrir(CHAVE, "enviar_lote", envelope, "L-1") == DADOS


def test_nada_em_claro() -> None:
    envelope = selar(CHAVE, "enviar_lote", "L-1", {"conta": "004000001234567890123"})
    assert "0040000012" not in str(envelope)
    assert b"0040000012" not in base64.b64decode(envelope["dados"])


def test_nonce_novo_em_cada_mensagem() -> None:
    a = selar(CHAVE, "enviar_lote", "L-1", DADOS)
    b = selar(CHAVE, "enviar_lote", "L-1", DADOS)
    assert a["nonce"] != b["nonce"] and a["dados"] != b["dados"]


@pytest.mark.parametrize(
    ("tarefa", "id_"),
    [("registar_envio", "L-1"), ("enviar_lote", "L-2")],
    ids=["outra-tarefa", "outro-lote"],
)
def test_aad_trocado_e_recusado(tarefa: str, id_: str) -> None:
    envelope = selar(CHAVE, "enviar_lote", "L-1", DADOS)
    copiado = {**envelope, "id": id_}
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        abrir(CHAVE, tarefa, copiado)


def test_id_explicito_diferente_do_envelope_e_recusado() -> None:
    envelope = selar(CHAVE, "enviar_lote", "L-1", DADOS)
    with pytest.raises(EnvelopeInvalido, match="id_divergente"):
        abrir(CHAVE, "enviar_lote", envelope, "L-2")


def test_nonce_adulterado_e_recusado() -> None:
    envelope = selar(CHAVE, "enviar_lote", "L-1", DADOS)
    nonce = bytearray(base64.b64decode(envelope["nonce"]))
    nonce[0] ^= 0x01
    adulterado = {**envelope, "nonce": base64.b64encode(bytes(nonce)).decode()}
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        abrir(CHAVE, "enviar_lote", adulterado)


def test_dados_adulterados_e_recusados() -> None:
    envelope = selar(CHAVE, "enviar_lote", "L-1", DADOS)
    dados = bytearray(base64.b64decode(envelope["dados"]))
    dados[-1] ^= 0x01
    adulterado = {**envelope, "dados": base64.b64encode(bytes(dados)).decode()}
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        abrir(CHAVE, "enviar_lote", adulterado)


def test_outra_chave_e_recusada() -> None:
    envelope = selar(CHAVE, "enviar_lote", "L-1", DADOS)
    with pytest.raises(EnvelopeInvalido):
        abrir(bytes(32), "enviar_lote", envelope)


@pytest.mark.parametrize(
    ("alteracao", "codigo"),
    [
        ({"v": 2}, "versao_envelope"),
        ({"v": True}, "versao_envelope"),
        ({"v": "1"}, "versao_envelope"),
        ({"id": None}, "sem_id"),
        ({"nonce": "@@@"}, "envelope_mal_formado"),
        ({"nonce": base64.b64encode(b"curto").decode()}, "nonce_invalido"),
        ({"dados": 123}, "envelope_mal_formado"),
    ],
)
def test_envelope_mal_formado(alteracao: dict[str, object], codigo: str) -> None:
    envelope = {**selar(CHAVE, "enviar_lote", "L-1", DADOS), **alteracao}
    with pytest.raises(EnvelopeInvalido, match=codigo):
        abrir(CHAVE, "enviar_lote", envelope)


def test_envelope_que_nao_e_objeto() -> None:
    with pytest.raises(EnvelopeInvalido):
        abrir(CHAVE, "enviar_lote", ["nao", "e", "objeto"])


# --- chave da fila --------------------------------------------------------------------------


def test_chave_de_exemplo_aceite_so_em_dev() -> None:
    assert len(chave_fila(CHAVE_FILA_DEV, "dev")) == 32
    for ambiente in ("staging", "producao"):
        with pytest.raises(ErroConfiguracao, match="exemplo"):
            chave_fila(CHAVE_FILA_DEV, ambiente)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "valor",
    [
        base64.b64encode(bytes(32)).decode(),  # zeros
        base64.b64encode(b"trocar-gerar-com-o-comando-acima").decode(),
    ],
)
def test_chaves_fracas_recusadas_fora_de_dev(valor: str) -> None:
    with pytest.raises(ErroConfiguracao):
        chave_fila(valor, "producao")


@pytest.mark.parametrize("valor", [None, "", "curta", base64.b64encode(b"x" * 16).decode()])
def test_chave_tem_de_ter_32_bytes(valor: str | None) -> None:
    with pytest.raises(ErroConfiguracao):
        chave_fila(valor, "dev")


def test_chave_aleatoria_aceite_em_producao() -> None:
    import os

    assert len(chave_fila(base64.b64encode(os.urandom(32)).decode(), "producao")) == 32
