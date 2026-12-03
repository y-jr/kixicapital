"""Cifragem por campo e hashes de pesquisa (RNF-07, RNF-13)."""

import pytest
from cryptography.exceptions import InvalidTag

from kixi.core.cifra import cifrar, decifrar, hash_pesquisa


def test_cifra_e_decifra() -> None:
    assert decifrar(cifrar("004718263LA041", "utilizador.bi"), "utilizador.bi") == "004718263LA041"


def test_mesmo_valor_cifra_diferente_de_cada_vez() -> None:
    assert cifrar("5417000000", "utilizador.nif") != cifrar("5417000000", "utilizador.nif")


def test_valor_nao_aparece_no_cifrado() -> None:
    assert b"004718263LA041" not in cifrar("004718263LA041", "utilizador.bi")


def test_cifrado_de_um_campo_nao_se_decifra_noutro() -> None:
    # O nome do campo entra como dado associado: copiar o BI para a coluna do NIF falha.
    with pytest.raises(InvalidTag):
        decifrar(cifrar("004718263LA041", "utilizador.bi"), "utilizador.nif")


def test_cifrado_adulterado_e_recusado() -> None:
    dados = bytearray(cifrar("004718263LA041", "utilizador.bi"))
    dados[-1] ^= 1
    with pytest.raises(InvalidTag):
        decifrar(bytes(dados), "utilizador.bi")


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
