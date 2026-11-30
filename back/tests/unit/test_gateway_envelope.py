"""Envelope da fila v1.1: AES-256-GCM, AAD "<tarefa>|<id>", kid, anel de chaves e validade."""

import base64
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from kixi_bank_gateway.config import CHAVE_FILA_DEV, ErroConfiguracao, anel_chaves, chave_fila
from kixi_bank_gateway.envelope import AnelChaves, EnvelopeInvalido, abrir, kid_de, selar

CHAVE = bytes(range(32))
ANEL = AnelChaves(CHAVE)
AGORA = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)
DADOS = {"lote_id": "L-1", "registos": [{"referencia": "KX1", "valor": 25_000_000}]}


def _selar(
    tarefa: str = "enviar_lote", id_: str = "L-1", anel: AnelChaves = ANEL, **kw: object
) -> dict[str, object]:
    return selar(anel, tarefa, id_, DADOS, agora=AGORA, **kw)  # type: ignore[arg-type]


def _abrir(envelope: object, tarefa: str = "enviar_lote", **kw: object) -> dict[str, object]:
    kw.setdefault("agora", AGORA)
    return abrir(ANEL, tarefa, envelope, **kw)  # type: ignore[arg-type]


def test_ida_e_volta() -> None:
    envelope = _selar()
    assert set(envelope) == {"v", "kid", "id", "nonce", "dados"}
    assert envelope["v"] == 1 and envelope["id"] == "L-1"
    assert envelope["kid"] == hashlib.sha256(CHAVE).hexdigest()[:8] == kid_de(CHAVE)
    assert len(base64.b64decode(str(envelope["nonce"]))) == 12
    assert _abrir(envelope) == DADOS  # sem emitido_em/expira_em
    assert abrir(ANEL, "enviar_lote", envelope, "L-1", agora=AGORA) == DADOS


def test_validade_vai_cifrada() -> None:
    envelope = _selar(validade=timedelta(hours=2))
    claro = AESGCM(CHAVE).decrypt(
        base64.b64decode(str(envelope["nonce"])),
        base64.b64decode(str(envelope["dados"])),
        b"enviar_lote|L-1",
    )
    assert b'"emitido_em":"2026-12-04T06:00:00+00:00"' in claro
    assert b'"expira_em":"2026-12-04T08:00:00+00:00"' in claro
    assert "emitido_em" not in str(envelope)


def test_nada_em_claro() -> None:
    envelope = selar(ANEL, "enviar_lote", "L-1", {"conta": "004000001234567890123"})
    assert "0040000012" not in str(envelope)


def test_nonce_novo_em_cada_mensagem() -> None:
    a, b = _selar(), _selar()
    assert a["nonce"] != b["nonce"] and a["dados"] != b["dados"]


@pytest.mark.parametrize(
    ("tarefa", "id_"),
    [("registar_envio", "L-1"), ("enviar_lote", "L-2")],
    ids=["outra-tarefa", "outro-lote"],
)
def test_aad_trocado_e_recusado(tarefa: str, id_: str) -> None:
    copiado = {**_selar(), "id": id_}
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        _abrir(copiado, tarefa)


def test_id_explicito_diferente_do_envelope_e_recusado() -> None:
    with pytest.raises(EnvelopeInvalido, match="id_divergente"):
        abrir(ANEL, "enviar_lote", _selar(), "L-2", agora=AGORA)


def test_nonce_adulterado_e_recusado() -> None:
    envelope = _selar()
    nonce = bytearray(base64.b64decode(str(envelope["nonce"])))
    nonce[0] ^= 0x01
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        _abrir({**envelope, "nonce": base64.b64encode(bytes(nonce)).decode()})


def test_dados_adulterados_e_recusados() -> None:
    envelope = _selar()
    dados = bytearray(base64.b64decode(str(envelope["dados"])))
    dados[-1] ^= 0x01
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        _abrir({**envelope, "dados": base64.b64encode(bytes(dados)).decode()})


# --- kid e rotação ------------------------------------------------------------------------------


def test_kid_desconhecido_e_recusado() -> None:
    with pytest.raises(EnvelopeInvalido, match="kid_desconhecido"):
        _abrir(_selar(anel=AnelChaves(os.urandom(32))))
    with pytest.raises(EnvelopeInvalido, match="kid_desconhecido"):
        _abrir({k: v for k, v in _selar().items() if k != "kid"})


def test_kid_certo_com_chave_errada_nao_decifra() -> None:
    outra = AnelChaves(os.urandom(32))
    envelope = {**selar(outra, "enviar_lote", "L-1", DADOS, agora=AGORA), "kid": ANEL.kid}
    with pytest.raises(EnvelopeInvalido, match="nao_decifra"):
        _abrir(envelope)


def test_rotacao_aceita_a_anterior_e_sela_com_a_atual() -> None:
    nova = os.urandom(32)
    rodado = AnelChaves(nova, anterior=CHAVE)
    antigo = _selar()  # selado ainda com a chave anterior
    assert abrir(rodado, "enviar_lote", antigo, agora=AGORA) == DADOS
    novo = selar(rodado, "enviar_lote", "L-1", DADOS, agora=AGORA)
    assert novo["kid"] == kid_de(nova)
    with pytest.raises(EnvelopeInvalido, match="kid_desconhecido"):
        _abrir(novo)  # quem só tem a chave antiga já não abre


def test_anel_recusa_anterior_igual_a_atual() -> None:
    with pytest.raises(ValueError):
        AnelChaves(CHAVE, CHAVE)


# --- validade -----------------------------------------------------------------------------------


def test_expirada_e_recusada() -> None:
    envelope = _selar(validade=timedelta(hours=2))
    assert _abrir(envelope, agora=AGORA + timedelta(hours=2)) == DADOS
    with pytest.raises(EnvelopeInvalido, match="expirada"):
        _abrir(envelope, agora=AGORA + timedelta(hours=2, seconds=1))


def test_idade_maxima_limita_uma_validade_larga() -> None:
    envelope = _selar(validade=timedelta(days=30))
    with pytest.raises(EnvelopeInvalido, match="expirada"):
        _abrir(envelope, agora=AGORA + timedelta(hours=3), idade_maxima=timedelta(hours=2))


def test_emitida_no_futuro_e_recusada() -> None:
    envelope = _selar()
    assert _abrir(envelope, agora=AGORA - timedelta(minutes=5)) == DADOS  # tolerância
    with pytest.raises(EnvelopeInvalido, match="emitido_no_futuro"):
        _abrir(envelope, agora=AGORA - timedelta(minutes=5, seconds=1))


@pytest.mark.parametrize(
    "dados_extra",
    [{"emitido_em": None}, {"expira_em": "amanhã"}, {"expira_em": "2026-12-05T00:00:00"}],
    ids=["sem-emitido", "lixo", "sem-fuso"],
)
def test_validade_mal_formada(dados_extra: dict[str, object]) -> None:
    conteudo = {
        **DADOS,
        "emitido_em": "2026-12-04T06:00:00+00:00",
        "expira_em": "2026-12-04T08:00:00+00:00",
        **dados_extra,
    }
    conteudo = {k: v for k, v in conteudo.items() if v is not None}
    nonce = os.urandom(12)
    cifrado = AESGCM(CHAVE).encrypt(nonce, json.dumps(conteudo).encode(), b"enviar_lote|L-1")
    envelope = {
        "v": 1,
        "kid": ANEL.kid,
        "id": "L-1",
        "nonce": base64.b64encode(nonce).decode(),
        "dados": base64.b64encode(cifrado).decode(),
    }
    with pytest.raises(EnvelopeInvalido, match="sem_validade"):
        _abrir(envelope)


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
    with pytest.raises(EnvelopeInvalido, match=codigo):
        _abrir({**_selar(), **alteracao})


def test_envelope_que_nao_e_objeto() -> None:
    with pytest.raises(EnvelopeInvalido):
        _abrir(["nao", "e", "objeto"])


# --- chaves da configuração ---------------------------------------------------------------------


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


def test_anel_da_configuracao() -> None:
    atual, anterior = (base64.b64encode(os.urandom(32)).decode() for _ in range(2))
    anel = anel_chaves(
        {"GATEWAY_CHAVE_FILA": atual, "GATEWAY_CHAVE_FILA_ANTERIOR": anterior}, "producao"
    )
    assert anel.atual == base64.b64decode(atual) and anel.anterior == base64.b64decode(anterior)
    assert anel_chaves({"GATEWAY_CHAVE_FILA": atual}, "producao").anterior is None
    with pytest.raises(ErroConfiguracao, match="diferente"):
        anel_chaves({"GATEWAY_CHAVE_FILA": atual, "GATEWAY_CHAVE_FILA_ANTERIOR": atual}, "dev")
    with pytest.raises(ErroConfiguracao, match="ANTERIOR"):
        anel_chaves(
            {"GATEWAY_CHAVE_FILA": atual, "GATEWAY_CHAVE_FILA_ANTERIOR": CHAVE_FILA_DEV}, "producao"
        )
