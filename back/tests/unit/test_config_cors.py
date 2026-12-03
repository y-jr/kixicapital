"""B1 da revisão de segurança pós-S6: fora de dev, as origens CORS são só https públicas e o
valor de dev (localhost) nunca passa para staging/produção; o cookie é sempre `Secure`."""

import base64
import os
from typing import Any

import pytest
from pydantic import ValidationError

from kixi.config import Settings, origem_publica_https


def _chave() -> str:
    return base64.b64encode(os.urandom(32)).decode()


APPS = {
    "url_app": "https://app.kixicapital.ao",
    "url_portal_banco": "https://banco.kixicapital.ao",
    "url_backoffice": "https://backoffice.kixicapital.ao",
}


def _staging(**extra: Any) -> Settings:
    valores: dict[str, Any] = {
        "_env_file": None,
        "ambiente": "staging",
        "jwt_segredo": _chave(),
        "chave_cifragem_campos": _chave(),
        "chave_hmac_pesquisa": _chave(),
        "chave_fila_gateway": _chave(),
        "contas_destino": '{"KIXI": "000000000001"}',
        "sms_driver": "nenhum",
        **APPS,
        **extra,
    }
    return Settings(**valores)


def test_sem_valor_explicito_fora_de_dev_nao_ha_origens_cors() -> None:
    assert _staging().cors_origens == []


@pytest.mark.parametrize(
    "origem",
    [
        "http://localhost:8080",
        "http://app.kixicapital.ao",
        "https://localhost",
        "https://127.0.0.1",
        "https://[::1]",
        "https://10.0.0.5:8443",
        "https://app.kixicapital.ao/caminho",
        "https://intranet",
        "*",
    ],
)
def test_fora_de_dev_recusa_origens_que_nao_sao_https_publicas(origem: str) -> None:
    with pytest.raises(ValidationError, match="KIXI_CORS_ORIGENS"):
        _staging(cors_origens=[origem])


def test_fora_de_dev_aceita_as_apps_em_https() -> None:
    origens = ["https://app.kixicapital.ao", "https://backoffice.kixicapital.ao:8443"]
    assert _staging(cors_origens=origens).cors_origens == origens
    assert origem_publica_https("https://banco.kixicapital.ao/")


def test_cookie_sem_secure_so_em_dev() -> None:
    with pytest.raises(ValidationError, match="KIXI_COOKIE_REFRESH_SEGURO"):
        _staging(cookie_refresh_seguro=False)
    dev = Settings(_env_file=None, ambiente="dev", cookie_refresh_seguro=False)  # type: ignore[call-arg]
    assert dev.cors_origens == [
        "http://localhost:8080",
        "http://localhost:8081",
        "http://localhost:8082",
    ]


@pytest.mark.parametrize("campo", list(APPS))
@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8080",
        "http://app.kixicapital.ao",
        "https://127.0.0.1",
        "https://app.local",
        "https://app.kixicapital.ao/entrar",
    ],
)
def test_fora_de_dev_as_apps_web_sao_https_publicas(campo: str, url: str) -> None:
    with pytest.raises(ValidationError, match=f"KIXI_{campo.upper()}"):
        _staging(**{campo: url})


def test_fora_de_dev_as_apps_web_sao_distintas() -> None:
    with pytest.raises(ValidationError, match="distintas"):
        _staging(url_backoffice="https://APP.kixicapital.ao/")


def test_valores_de_dev_das_apps_nao_arrancam_em_staging() -> None:
    """Sem KIXI_URL_APP, fica o valor de dev (localhost): a app não arranca."""
    with pytest.raises(ValidationError, match="KIXI_URL_APP"):
        _staging(url_app=Settings.model_fields["url_app"].default)
