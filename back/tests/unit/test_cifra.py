"""Cifragem por campo e hashes de pesquisa (RNF-07, RNF-13)."""

import secrets
import uuid
from types import SimpleNamespace

import pytest
from cryptography.exceptions import InvalidTag

from kixi.core import cifra
from kixi.core.cifra import ChaveInvalida, cifrar, decifrar, hash_pesquisa, precisa_recifrar
from kixi.core.ids import uuid7

BI = "004718263LA041"


@pytest.fixture
def linha() -> uuid.UUID:
    return uuid7()


def _legado(valor: str, campo: str) -> bytes:
    """O formato 1 (até ao pós-S6): versão da chave 1 + nonce + cifrado, AAD só o campo."""
    nonce = secrets.token_bytes(12)
    return bytes([1]) + nonce + cifra._aes(1).encrypt(nonce, valor.encode(), campo.encode())


def test_cifra_e_decifra(linha: uuid.UUID) -> None:
    assert (
        decifrar(cifrar(BI, "utilizador.bi", id_linha=linha), "utilizador.bi", id_linha=linha) == BI
    )


def test_formato_atual_no_cabecalho(linha: uuid.UUID) -> None:
    dados = cifrar(BI, "utilizador.bi", id_linha=linha)
    assert dados[:2] == bytes([cifra.FORMATO, cifra.VERSAO_CHAVE]) == bytes([2, 1])
    assert len(dados) == 2 + 12 + len(BI) + 16
    assert not precisa_recifrar(dados)


def test_mesmo_valor_cifra_diferente_de_cada_vez(linha: uuid.UUID) -> None:
    assert cifrar("5417000000", "utilizador.nif", id_linha=linha) != cifrar(
        "5417000000", "utilizador.nif", id_linha=linha
    )


def test_valor_nao_aparece_no_cifrado(linha: uuid.UUID) -> None:
    assert BI.encode() not in cifrar(BI, "utilizador.bi", id_linha=linha)


def test_cifrado_de_um_campo_nao_se_decifra_noutro(linha: uuid.UUID) -> None:
    # O nome do campo entra como dado associado: copiar o BI para a coluna do NIF falha.
    with pytest.raises(InvalidTag):
        decifrar(cifrar(BI, "utilizador.bi", id_linha=linha), "utilizador.nif", id_linha=linha)


def test_cifrado_de_uma_linha_nao_se_decifra_noutra() -> None:
    # O id da linha também: o BI do utilizador A copiado para o B não se decifra.
    a, b = uuid7(), uuid7()
    with pytest.raises(InvalidTag):
        decifrar(cifrar(BI, "utilizador.bi", id_linha=a), "utilizador.bi", id_linha=b)


def test_campo_com_separador_e_recusado(linha: uuid.UUID) -> None:
    # AAD = cabeçalho || campo || 0x00 || 16 bytes do id: sem 0x00 no campo e com o id de
    # tamanho fixo, pares (campo, id) diferentes nunca dão o mesmo AAD.
    with pytest.raises(ValueError, match="campo"):
        cifrar(BI, "utilizador.bi\x00", id_linha=linha)
    with pytest.raises(ValueError, match="campo"):
        cifrar(BI, "", id_linha=linha)


def test_id_da_linha_e_obrigatorio(linha: uuid.UUID) -> None:
    with pytest.raises(TypeError):
        cifrar(BI, "utilizador.bi")  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="id_linha"):
        cifrar(BI, "utilizador.bi", id_linha=None)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="id_linha"):
        cifrar(BI, "utilizador.bi", id_linha=str(linha))  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="id_linha"):
        decifrar(_legado(BI, "utilizador.bi"), "utilizador.bi", id_linha=None)  # type: ignore[arg-type]


def test_cifrado_adulterado_e_recusado(linha: uuid.UUID) -> None:
    dados = bytearray(cifrar(BI, "utilizador.bi", id_linha=linha))
    dados[-1] ^= 1
    with pytest.raises(InvalidTag):
        decifrar(bytes(dados), "utilizador.bi", id_linha=linha)


def test_cabecalho_adulterado_e_recusado(linha: uuid.UUID, monkeypatch: pytest.MonkeyPatch) -> None:
    # O cabeçalho entra no AAD: trocar a versão da chave não passa, mesmo que exista.
    monkeypatch.setattr(
        cifra, "_CHAVES_POR_VERSAO", {1: "chave_cifragem_campos", 2: "chave_cifragem_campos"}
    )
    cifra._aes.cache_clear()
    dados = bytearray(cifrar(BI, "utilizador.bi", id_linha=linha))
    dados[1] = 2
    try:
        with pytest.raises(InvalidTag):
            decifrar(bytes(dados), "utilizador.bi", id_linha=linha)
    finally:
        cifra._aes.cache_clear()


@pytest.mark.parametrize(
    "dados", [b"", b"\x02", b"\x02\x01" + b"\x00" * 20, b"\x07" + b"\x00" * 40]
)
def test_formato_desconhecido_ou_truncado(dados: bytes, linha: uuid.UUID) -> None:
    with pytest.raises(ChaveInvalida):
        decifrar(dados, "utilizador.bi", id_linha=linha)


def test_versao_de_chave_desconhecida(linha: uuid.UUID) -> None:
    dados = bytearray(cifrar(BI, "utilizador.bi", id_linha=linha))
    dados[1] = 9
    with pytest.raises(ChaveInvalida, match="versão"):
        decifrar(bytes(dados), "utilizador.bi", id_linha=linha)


# --- Formato antigo (AAD só com o campo): só em dev ---------------------------------------


def test_formato_antigo_aceite_em_dev(linha: uuid.UUID) -> None:
    antigo = _legado(BI, "utilizador.bi")
    assert precisa_recifrar(antigo)
    assert decifrar(antigo, "utilizador.bi", id_linha=linha) == BI
    with pytest.raises(InvalidTag):  # o campo continua a contar
        decifrar(antigo, "utilizador.nif", id_linha=linha)


@pytest.mark.parametrize("ambiente", ["staging", "producao"])
def test_formato_antigo_recusado_fora_de_dev(
    ambiente: str, linha: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    antigo = _legado(BI, "utilizador.bi")
    novo = cifrar(BI, "utilizador.bi", id_linha=linha)
    monkeypatch.setattr(cifra, "get_settings", lambda: SimpleNamespace(ambiente=ambiente))
    with pytest.raises(ChaveInvalida, match="recifrar-campos"):
        decifrar(antigo, "utilizador.bi", id_linha=linha)
    assert decifrar(novo, "utilizador.bi", id_linha=linha) == BI


# --- Rotação da chave ---------------------------------------------------------------------


def test_rotacao_da_chave(linha: uuid.UUID, monkeypatch: pytest.MonkeyPatch) -> None:
    da_versao_1 = cifrar(BI, "utilizador.bi", id_linha=linha)
    # Versão 2 com outra chave (aqui, a do HMAC: só importa que seja diferente).
    monkeypatch.setattr(
        cifra, "_CHAVES_POR_VERSAO", {1: "chave_cifragem_campos", 2: "chave_hmac_pesquisa"}
    )
    monkeypatch.setattr(cifra, "VERSAO_CHAVE", 2)
    cifra._aes.cache_clear()
    try:
        da_versao_2 = cifrar(BI, "utilizador.bi", id_linha=linha)
        assert da_versao_2[:2] == bytes([2, 2])
        assert precisa_recifrar(da_versao_1) and not precisa_recifrar(da_versao_2)
        # Os antigos decifram-se pela versão que trazem.
        assert decifrar(da_versao_1, "utilizador.bi", id_linha=linha) == BI
        assert decifrar(da_versao_2, "utilizador.bi", id_linha=linha) == BI
        # A chave é mesmo outra: forçar a versão 1 no cabeçalho não decifra.
        trocado = bytes([2, 1]) + da_versao_2[2:]
        with pytest.raises(InvalidTag):
            decifrar(trocado, "utilizador.bi", id_linha=linha)
    finally:
        cifra._aes.cache_clear()


def test_campos_cifrados_cobrem_todas_as_colunas_cifradas() -> None:
    """`recifrar-campos` tem de conhecer todas as colunas `*_cifrado` dos modelos."""
    import kixi.modelos  # noqa: F401  (regista todos os modelos)
    from kixi.cli import CAMPOS_CIFRADOS
    from kixi.core.db import Base

    colunas = {
        (t.name, c.name)
        for t in Base.metadata.tables.values()
        for c in t.columns
        if c.name.endswith("_cifrado")
    }
    registadas = [(c.tabela, c.coluna) for c in CAMPOS_CIFRADOS]
    assert sorted(registadas) == sorted(colunas)
    assert len({c.campo for c in CAMPOS_CIFRADOS}) == len(CAMPOS_CIFRADOS)


def test_hash_de_pesquisa_e_estavel_e_depende_do_campo() -> None:
    assert hash_pesquisa("004718263LA041", "bi") == hash_pesquisa("004718263LA041", "bi")
    assert hash_pesquisa("004718263LA041", "bi") != hash_pesquisa("004718263LA041", "conta")
    assert len(hash_pesquisa("x", "bi")) == 64


# --- C1 da revisão de segurança S0 passo 3: segredos fora de dev ------------------------


def _settings(**valores: str) -> object:
    from kixi.config import Settings

    return Settings(_env_file=None, **valores)  # type: ignore[arg-type]


def test_producao_nao_arranca_com_segredos_de_exemplo() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="KIXI_JWT_SEGREDO"):
        _settings(ambiente="producao", sms_driver="nenhum")


def test_producao_exige_chaves_diferentes_de_32_bytes() -> None:
    import base64
    import os

    from pydantic import ValidationError

    chave = base64.b64encode(os.urandom(32)).decode()
    with pytest.raises(ValidationError, match="diferentes"):
        _settings(
            ambiente="producao",
            sms_driver="nenhum",
            jwt_segredo=chave,
            chave_cifragem_campos=chave,
            chave_hmac_pesquisa=chave,
        )
    chaves = {
        "jwt_segredo": base64.b64encode(os.urandom(32)).decode(),
        "chave_cifragem_campos": base64.b64encode(os.urandom(32)).decode(),
        "chave_hmac_pesquisa": base64.b64encode(os.urandom(32)).decode(),
    }
    # S4: a chave do envelope da fila do gateway também é obrigatória e diferente.
    with pytest.raises(ValidationError, match="KIXI_CHAVE_FILA_GATEWAY"):
        _settings(ambiente="producao", sms_driver="nenhum", **chaves)
    with pytest.raises(ValidationError, match="fila tem de ser diferente"):
        _settings(
            ambiente="producao",
            sms_driver="nenhum",
            chave_fila_gateway=chaves["jwt_segredo"],
            **chaves,
        )
    fila = base64.b64encode(os.urandom(32)).decode()
    # S4 (M3): as contas de destino validam-se no arranque, com a conta da Kixi.
    with pytest.raises(ValidationError, match="KIXI"):
        _settings(ambiente="producao", sms_driver="nenhum", chave_fila_gateway=fila, **chaves)
    with pytest.raises(ValidationError, match="não é válida"):
        _settings(
            ambiente="producao",
            sms_driver="nenhum",
            chave_fila_gateway=fila,
            contas_destino='{"KIXI": "12-34"}',
            **chaves,
        )
    with pytest.raises(ValidationError, match="ANTERIOR"):
        _settings(
            ambiente="producao",
            sms_driver="nenhum",
            chave_fila_gateway=fila,
            chave_fila_gateway_anterior=fila,
            contas_destino='{"KIXI": "004000001234567"}',
            **chaves,
        )
    _settings(
        ambiente="producao",
        sms_driver="nenhum",
        chave_fila_gateway=fila,
        chave_fila_gateway_anterior=base64.b64encode(os.urandom(32)).decode(),
        contas_destino='{"KIXI": "004000001234567", "BAI": "004000009876543"}',
        url_app="https://app.kixicapital.ao",
        url_portal_banco="https://banco.kixicapital.ao",
        url_backoffice="https://backoffice.kixicapital.ao",
        **chaves,
    )


def test_ambiente_e_obrigatorio(monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import ValidationError

    monkeypatch.delenv("KIXI_AMBIENTE", raising=False)
    with pytest.raises(ValidationError, match="ambiente"):
        _settings()
