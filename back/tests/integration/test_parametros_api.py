"""Parâmetros versionados no backoffice (O10, RF-BKO-03): proposta, quatro olhos com TOTP,
entrada em vigor numa data futura, rejeição e validação.

RF-BKO-03 não tem TC na secção 14; os testes têm o nome do RF. Cada teste tem a sua BD.
"""

from collections.abc import AsyncIterator
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
import pyotp
import pytest
from apoio import cab, operador, sessoes
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.security import Papel
from kixi.modules.parametros import service as parametros

pytestmark = pytest.mark.integration

URL = "/api/v1/admin/parametros"


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado


@pytest.fixture
async def ana(engine: AsyncEngine) -> dict[str, str]:
    return await operador(engine, Papel.KIXI_OPERADOR)


@pytest.fixture
async def bruno(engine: AsyncEngine) -> dict[str, str]:
    return await operador(engine, Papel.KIXI_OPERADOR)


def _data_futura() -> str:
    """Depois de amanhã: a aprovação fecha 10 min antes da meia-noite da véspera, e o teste
    não deve depender da hora a que corre."""
    return (parametros.hoje() + timedelta(days=2)).isoformat()


async def _propor(api: httpx.AsyncClient, quem: dict[str, str], **corpo: Any) -> httpx.Response:
    pedido = {
        "chave": "financeiros",
        "valores": {"comissao_sobre_cabeca": "0.012"},
        "vigente_desde": _data_futura(),
        "justificacao": "Alinhar com a resposta do inquérito financeiro.",
        **corpo,
    }
    return await api.put(URL, headers=cab(quem), json=pedido)


async def _aprovar(api: httpx.AsyncClient, quem: dict[str, str], ident: str) -> httpx.Response:
    return await api.post(
        f"{URL}/{ident}/aprovar",
        headers=cab(quem),
        json={"codigo_totp": pyotp.TOTP(quem["totp"]).now()},
    )


async def test_rf_bko_03_consultar_a_versao_em_vigor(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str]
) -> None:
    r = await api.get(URL, headers=cab(ana))
    assert r.status_code == 200, r.text
    corpo = r.json()
    financeiros = corpo["em_vigor"]["financeiros"]
    assert financeiros["versao"] == 1
    assert financeiros["vigente_desde"] is None
    assert financeiros["valores"]["comissao_sobre_cabeca"] == "0.01"
    assert financeiros["valores"]["faixas_contribuicao"]["terciario"] == [1_000_000, 10_000_000]
    assert corpo["em_vigor"]["liquidacao"]["valores"] == {
        "cobranca_max_por_lote": 50_000_000_000,
        "cobranca_max_diaria_por_banco": 200_000_000_000,
    }
    assert "taxa_anual" in corpo["campos"]["financeiros"]
    assert "palavra_passe_min" not in str(corpo)  # autenticação fica no código
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    assert (await api.get(URL, headers=cab(financeiro))).status_code == 403


async def test_rf_bko_03_quatro_olhos_e_entrada_em_vigor(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    r = await _propor(api, ana)
    assert r.status_code == 201, r.text
    ident = r.json()["id"]

    [proposta] = (await api.get(URL, headers=cab(bruno))).json()["propostas"]
    assert proposta["versao"]["versao"] == 2
    assert proposta["versao"]["proposto_por"]["nome"] == "Operador de teste"
    assert proposta["alteracoes"] == [
        {"campo": "comissao_sobre_cabeca", "atual": "0.01", "proposto": "0.012"}
    ]

    # Quem propõe não aprova; com outra proposta pendente não há segunda.
    r = await _aprovar(api, ana, ident)
    assert (r.status_code, r.json()["code"]) == (403, "quatro_olhos")
    r = await _propor(api, bruno, valores={"iva_taxa": "0.15"})
    assert (r.status_code, r.json()["code"]) == (409, "proposta_pendente")

    r = await _aprovar(api, bruno, ident)
    assert r.status_code == 204, r.text

    corpo = (await api.get(URL, headers=cab(ana))).json()
    assert corpo["propostas"] == []
    assert corpo["em_vigor"]["financeiros"]["versao"] == 1  # só depois de amanhã
    [agendada] = corpo["agendadas"]
    assert agendada["versao"] == 2
    assert agendada["aprovado_por"]["id"] == bruno["id"]

    async with sessoes(engine)() as s:
        await parametros.recarregar(s)
    amanha = parametros.hoje() + timedelta(days=2)
    assert parametros.parametros_financeiros().comissao_sobre_cabeca == Decimal("0.01")
    assert parametros.parametros_financeiros(amanha).comissao_sobre_cabeca == Decimal("0.012")
    assert parametros.parametros_financeiros(amanha).iva_taxa == Decimal("0.14")  # herdado
    assert parametros.parametros_financeiros_da_versao(2).versao == 2

    # Uma versão aprovada é imutável (trigger da 0001/0016).
    async with sessoes(engine)() as s:
        with pytest.raises(Exception, match="imutável"):
            await s.execute(
                text("UPDATE parametro SET justificacao = 'outra' WHERE id = :id"), {"id": ident}
            )


async def test_rf_bko_03_codigo_totp_errado(
    api: httpx.AsyncClient, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    ident = (await _propor(api, ana)).json()["id"]
    r = await api.post(f"{URL}/{ident}/aprovar", headers=cab(bruno), json={"codigo_totp": "000000"})
    assert (r.status_code, r.json()["code"]) == (400, "codigo_invalido")


@pytest.mark.parametrize(
    ("corpo", "codigo"),
    [
        ({"vigente_desde": "2020-01-01"}, "data_invalida"),
        ({"chave": "autenticacao", "valores": {"palavra_passe_min": 4}}, "grupo_invalido"),
        ({"valores": {"palavra_passe_min": 4}}, "parametros_invalidos"),
        ({"valores": {"comissao_sobre_cabeca": 0.012}}, "parametros_invalidos"),  # float
        ({"valores": {"comissao_sobre_cabeca": "0.5"}}, "parametros_invalidos"),
        ({"valores": {"min_participantes": 7}}, "parametros_invalidos"),  # > máximo (6)
        (
            {"valores": {"faixas_contribuicao": {"terciario": [1_000_000, 20_000_000]}}},
            "parametros_invalidos",  # sobrepõe-se ao secundário
        ),
        ({"valores": {"taxa_anual": 50_000}}, "parametros_invalidos"),  # o mandato diz 1.000 Kz
        ({"valores": {"comissao_sobre_cabeca": "0.01"}}, "sem_alteracoes"),
        (
            {"chave": "liquidacao", "valores": {"cobranca_max_diaria_por_banco": 1}},
            "parametros_invalidos",
        ),
    ],
)
async def test_rf_bko_03_propostas_invalidas(
    api: httpx.AsyncClient, ana: dict[str, str], corpo: dict[str, Any], codigo: str
) -> None:
    r = await _propor(api, ana, **corpo)
    assert r.status_code == 422, r.text
    assert r.json()["code"] == codigo


async def test_rf_bko_03_rejeitar_e_retirar_ficam_na_auditoria(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    ident = (await _propor(api, ana)).json()["id"]
    r = await api.post(f"{URL}/{ident}/rejeitar", headers=cab(bruno), json={"nota": "Ainda não."})
    assert r.status_code == 204, r.text
    ident2 = (await _propor(api, ana, valores={"iva_taxa": "0.15"})).json()["id"]
    r = await api.post(f"{URL}/{ident2}/rejeitar", headers=cab(ana), json={"nota": "Engano."})
    assert r.status_code == 204, r.text
    assert (await api.get(URL, headers=cab(ana))).json()["propostas"] == []

    async with sessoes(engine)() as s:
        acoes = (
            await s.execute(
                text(
                    "SELECT acao, ator FROM auditoria WHERE entidade = 'parametro' "
                    "AND acao IN ('propor_parametros', 'rejeitar_parametros', "
                    "'retirar_parametros') ORDER BY em, id"
                )
            )
        ).all()
    nomes = [a for a, _ in acoes]
    assert "rejeitar_parametros" in nomes and "retirar_parametros" in nomes
    assert (f"kixi_operador:{bruno['id']}") in {
        ator for a, ator in acoes if a == "rejeitar_parametros"
    }


async def test_rf_bko_03_proposta_com_data_passada_nao_se_aprova(
    api: httpx.AsyncClient,
    ana: dict[str, str],
    bruno: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ident = (await _propor(api, ana)).json()["id"]
    depois = parametros.agora() + timedelta(days=3)
    monkeypatch.setattr(parametros, "agora", lambda: depois)
    r = await _aprovar(api, bruno, ident)
    assert (r.status_code, r.json()["code"]) == (409, "proposta_expirada")


async def test_rf_bko_03_aprovacao_fecha_10_min_antes_da_meia_noite(
    api: httpx.AsyncClient,
    ana: dict[str, str],
    bruno: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Revisão B3: os outros processos releem as versões a cada 30 s; aprovar às 23:55 da
    véspera deixava uma janela em que uns usavam a versão nova e outros não."""
    ident = (await _propor(api, ana)).json()["id"]
    vespera = parametros.agora().replace(hour=23, minute=55) + timedelta(days=1)
    monkeypatch.setattr(parametros, "agora", lambda: vespera)
    r = await _aprovar(api, bruno, ident)
    assert (r.status_code, r.json()["code"]) == (409, "proposta_expirada")


async def test_rf_bko_03_versao_antes_de_outra_ja_agendada(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    """Revisão M4: cada versão guarda o grupo inteiro; uma que entrasse antes de outra já
    aprovada seria desfeita por ela."""
    daqui_a_10 = (parametros.hoje() + timedelta(days=10)).isoformat()
    ident = (await _propor(api, ana, vigente_desde=daqui_a_10)).json()["id"]
    assert (await _aprovar(api, bruno, ident)).status_code == 204

    r = await _propor(api, ana, valores={"taxa_anual": 50_000})
    assert (r.status_code, r.json()["code"]) == (409, "versao_agendada_posterior")
    # Na mesma data ou depois, parte da versão agendada (e não a desfaz).
    r = await _propor(api, ana, valores={"iva_taxa": "0.15"}, vigente_desde=daqui_a_10)
    assert r.status_code == 201, r.text
    [proposta] = (await api.get(URL, headers=cab(ana))).json()["propostas"]
    assert proposta["versao"]["valores"]["comissao_sobre_cabeca"] == "0.012"


async def test_rf_bko_03_quem_propos_ja_nao_e_operador(
    api: httpx.AsyncClient, engine: AsyncEngine, ana: dict[str, str], bruno: dict[str, str]
) -> None:
    """Revisão B2: a proposta de um operador entretanto desativado não se aprova."""
    ident = (await _propor(api, ana)).json()["id"]
    async with sessoes(engine)() as s:
        await s.execute(text("UPDATE operador SET ativo = false WHERE id = :id"), {"id": ana["id"]})
        await s.commit()
    r = await _aprovar(api, bruno, ident)
    assert (r.status_code, r.json()["code"]) == (409, "proponente_inativo")


@pytest.mark.parametrize(
    ("corpo", "codigo"),
    [
        # Revisão B5: um nível esquecido ficava sem salário mínimo.
        (
            {"valores": {"salario_minimo_por_nivel": {"primario": 50_000_000}}},
            "parametros_invalidos",
        ),
        (
            {
                "chave": "liquidacao",
                "valores": {"cobranca_max_diaria_por_banco": 100_000_000_000 * 100 + 1},
            },
            "parametros_invalidos",
        ),
    ],
)
async def test_rf_bko_03_limites_da_revisao(
    api: httpx.AsyncClient, ana: dict[str, str], corpo: dict[str, Any], codigo: str
) -> None:
    r = await _propor(api, ana, **corpo)
    assert (r.status_code, r.json()["code"]) == (422, codigo)
