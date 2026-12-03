"""Regras puras da selagem e das partições da auditoria (RNF-12, migração 0012)."""

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

import pytest

from kixi.config import CHAVE_SELO_DEV, Settings, chave_selo_valida
from kixi.core.ids import uuid7
from kixi.modules.auditoria import domain

CHAVE = b"k" * 32


def _linha(n: int, **alteracoes: object) -> domain.LinhaAuditoria:
    linha = domain.LinhaAuditoria(
        id=uuid.UUID(int=(1_800_000_000_000 + n) << 80 | 0x7000 << 64),
        ator="job:teste",
        acao="criar",
        entidade="banco",
        entidade_id=str(n),
        antes=None,
        depois='{"nome": "Banco\\nNovo", "valor": 1.10}',
        ip="10.0.0.1",
        id_correlacao=None,
        em=datetime(2026, 12, 3, 10, 0, n, 123456, tzinfo=UTC),
    )
    return replace(linha, **alteracoes)  # type: ignore[arg-type]


def test_linha_canonica_e_deterministica_e_independente_do_fuso() -> None:
    linha = _linha(1)
    luanda = replace(linha, em=linha.em.astimezone(timezone(timedelta(hours=1))))
    assert domain.linha_canonica(linha) == domain.linha_canonica(luanda)
    assert b"\n" not in domain.linha_canonica(linha)  # o JSON escapa as mudanças de linha
    assert b"2026-12-03T10:00:01.123456Z" in domain.linha_canonica(linha)


@pytest.mark.parametrize(
    "alteracao",
    [
        {"ator": "kixi_operador:outro"},
        {"depois": '{"nome": "Banco\\nNovo", "valor": 1.1}'},
        {"ip": None},
        {"em": datetime(2026, 12, 3, 10, 0, 1, 123457, tzinfo=UTC)},
    ],
)
def test_qualquer_alteracao_muda_o_hash_do_bloco(alteracao: dict[str, object]) -> None:
    linhas = [_linha(1), _linha(2)]
    adulteradas = [replace(linhas[0], **alteracao), linhas[1]]  # type: ignore[arg-type]
    assert domain.hash_bloco(linhas) != domain.hash_bloco(adulteradas)


def test_cadeia_valida_e_problemas_detetados() -> None:
    linhas = [_linha(n) for n in range(1, 4)]
    primeiro = domain.novo_selo(CHAVE, 1, linhas[:2], domain.HASH_GENESE)
    segundo = domain.novo_selo(CHAVE, 2, linhas[2:], primeiro.hash_encadeado)
    assert domain.problema_do_selo(CHAVE, primeiro, linhas[:2], domain.HASH_GENESE, 1) is None
    assert domain.problema_do_selo(CHAVE, segundo, linhas[2:], primeiro.hash_encadeado, 2) is None

    # Linha apagada, acrescentada ou alterada.
    assert "linhas" in (domain.problema_do_selo(CHAVE, primeiro, linhas[:1], bytes(32), 1) or "")
    alterada = [_linha(1, acao="apagar"), linhas[1]]
    assert "hash do bloco" in (
        domain.problema_do_selo(CHAVE, primeiro, alterada, domain.HASH_GENESE, 1) or ""
    )
    # Selo refeito sem a chave certa, ou fora da cadeia.
    forjado = domain.novo_selo(b"x" * 32, 1, alterada, domain.HASH_GENESE)
    assert "outra chave" in (
        domain.problema_do_selo(CHAVE, forjado, alterada, domain.HASH_GENESE, 1) or ""
    )
    sem_hmac = replace(forjado, chave_id=domain.chave_id(CHAVE))
    assert "HMAC" in (
        domain.problema_do_selo(CHAVE, sem_hmac, alterada, domain.HASH_GENESE, 1) or ""
    )
    assert "hash_anterior" in (
        domain.problema_do_selo(CHAVE, segundo, linhas[2:], domain.HASH_GENESE, 2) or ""
    )
    assert "cadeia" in (domain.problema_do_selo(CHAVE, segundo, linhas[2:], bytes(32), 3) or "")


def test_limite_uuid7_separa_por_milissegundo() -> None:
    antes = uuid7()
    limite = domain.limite_uuid7(datetime.now(UTC) + timedelta(milliseconds=5))
    assert antes < limite
    assert domain.limite_uuid7(datetime.now(UTC) - timedelta(seconds=1)) < antes


def test_particoes_fora_da_retencao_de_10_anos() -> None:
    nomes = [
        "auditoria_p2016_10",
        "auditoria_p2016_11",
        "auditoria_p2016_12",
        "auditoria_p2026_12",
        "auditoria_padrao",
    ]
    assert domain.fora_da_retencao(nomes, date(2026, 12, 3), 10) == [
        "auditoria_p2016_10",
        "auditoria_p2016_11",
    ]
    assert domain.mes_da_particao("auditoria_padrao") is None
    assert domain.nome_particao(date(2027, 1, 1)) == "auditoria_p2027_01"


def test_chave_do_selo_fora_de_dev() -> None:
    import base64
    import os

    def chave() -> str:
        return base64.b64encode(os.urandom(32)).decode()

    assert not chave_selo_valida(CHAVE_SELO_DEV)
    assert not chave_selo_valida("trocar-em-dev")
    boa = chave()
    assert chave_selo_valida(boa)
    assert not chave_selo_valida(boa, (boa,))  # igual a outra chave

    base = {
        "_env_file": None,  # sem o .env de dev (as origens CORS de localhost não passam, B1)
        "ambiente": "staging",
        "jwt_segredo": chave(),
        "chave_cifragem_campos": chave(),
        "chave_hmac_pesquisa": chave(),
        "chave_fila_gateway": chave(),
        "contas_destino": '{"KIXI": "000000000001"}',
        "sms_driver": "nenhum",
        "cors_origens": ["https://app.kixi.test"],
        "url_app": "https://app.kixi.test",
        "url_portal_banco": "https://banco.kixi.test",
        "url_backoffice": "https://backoffice.kixi.test",
    }
    Settings(**base)  # sem a chave do selo, a API arranca (só o worker a usa)
    Settings(**base, chave_selo_auditoria=boa)
    with pytest.raises(ValueError, match="KIXI_CHAVE_SELO_AUDITORIA"):
        Settings(**base, chave_selo_auditoria=CHAVE_SELO_DEV)
    with pytest.raises(ValueError, match="KIXI_CHAVE_SELO_AUDITORIA"):
        Settings(**base, chave_selo_auditoria=base["jwt_segredo"])


def _base_fora_de_dev() -> dict[str, Any]:
    import base64
    import os

    def chave() -> str:
        return base64.b64encode(os.urandom(32)).decode()

    return {
        "ambiente": "staging",
        "jwt_segredo": chave(),
        "chave_cifragem_campos": chave(),
        "chave_hmac_pesquisa": chave(),
        "chave_fila_gateway": chave(),
        "contas_destino": '{"KIXI": "000000000001"}',
        "sms_driver": "nenhum",
        "cors_origens": ["https://app.kixi.test"],
        "url_app": "https://app.kixi.test",
        "url_portal_banco": "https://banco.kixi.test",
        "url_backoffice": "https://backoffice.kixi.test",
    }


def test_m2_api_arranca_sem_nada_da_selagem_e_valida_o_que_receber() -> None:
    # A API não recebe a chave, a ligação do kixi_selador nem a âncora (só o worker).
    base = _base_fora_de_dev()
    Settings(**base)
    with pytest.raises(ValueError, match="KIXI_DATABASE_URL_SELO"):
        Settings(**base, database_url_selo=Settings(**base).database_url)
    with pytest.raises(ValueError, match="HTTPS"):
        Settings(**base, ancora_auditoria_url="http://ancora.test/kixi")
    Settings(**base, ancora_auditoria_url="https://ancora.test/kixi")


def test_m2_ligacao_da_selagem(monkeypatch: pytest.MonkeyPatch) -> None:
    from kixi.modules.auditoria import service

    base = _base_fora_de_dev()
    monkeypatch.setattr(service, "get_settings", lambda: Settings(**base))
    with pytest.raises(service.ChaveSeloEmFalta, match="KIXI_DATABASE_URL_SELO"):
        service.url_bd_selo()
    with pytest.raises(service.ChaveSeloEmFalta, match="KIXI_CHAVE_SELO_AUDITORIA"):
        service.chave_do_selo()
    url = "postgresql+asyncpg://kixi_selador:x@postgres/kixi"
    monkeypatch.setattr(service, "get_settings", lambda: Settings(**base, database_url_selo=url))
    assert service.url_bd_selo() == url
    dev = Settings(ambiente="dev")
    monkeypatch.setattr(service, "get_settings", lambda: dev)
    assert service.url_bd_selo() == dev.database_url  # em dev, a ligação normal
