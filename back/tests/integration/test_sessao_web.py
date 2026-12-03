"""Refresh token das apps web num cookie HttpOnly (ASVS V3, RNF-08; pós-S6, com as correções
A1, M1 e B1 da revisão de segurança).

Com `X-Kixi-Cliente: web`, o refresh token nunca aparece no JSON: vai e vem no cookie
`__Host-kixi_refresh` (HttpOnly, Secure, SameSite=Strict, Path=/). O `Origin` é obrigatório e
tem de ser a app certa: as três apps são subdomínios do mesmo site, por isso o SameSite não as
separa. Sem o cabeçalho (app móvel), tudo fica como antes. Sem TC na secção 14: os testes têm
o nome do requisito ou do achado da revisão.

Em dev (estes testes), as apps estão em localhost:8080 (participante), 8081 (banco) e 8082
(backoffice) e chamam a API noutra porta. O modo de produção (a API na própria origem de cada
app) testa-se com as definições trocadas (`producao`). O cliente de testes fala por http, por
isso o cookie é enviado à mão no cabeçalho `Cookie`, como o browser o enviaria por https.
"""

import time
import uuid
from collections.abc import Iterator
from http.cookies import SimpleCookie
from typing import Any

import httpx
import pyotp
import pytest
from apoio import PALAVRA_PASSE, codigo_sms, pedido_registo
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from kixi.config import get_settings
from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi
from kixi.core.security import Papel, decodificar
from kixi.main import create_app
from kixi.modules.identidade.service import criar_operador
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration

COOKIE = "__Host-kixi_refresh"
APP, BANCO, BACKOFFICE = "http://localhost:8080", "http://localhost:8081", "http://localhost:8082"
SETE_DIAS = 7 * 24 * 3600


def web(origem: str = APP, **extra: str) -> dict[str, str]:
    return {"X-Kixi-Cliente": "web", "Origin": origem, **extra}


def com_cookie(valor: str, origem: str = APP, **extra: str) -> dict[str, str]:
    return {**web(origem), "Cookie": f"{COOKIE}={valor}", **extra}


@pytest.fixture
async def participante(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, banco_id: uuid.UUID
) -> dict[str, Any]:
    pedido = pedido_registo(banco_id)
    corpo = (await api.post("/api/v1/auth/registo", json=pedido)).json()
    r = await api.post(
        "/api/v1/auth/otp/verificar",
        json={"desafio_id": corpo["desafio_id"], "codigo": codigo_sms(mensageiro)},
    )
    assert r.status_code == 204
    return {**pedido, "id": corpo["utilizador_id"]}


async def _desafio(api: httpx.AsyncClient, participante: dict[str, Any]) -> str:
    r = await api.post(
        "/api/v1/auth/login",
        json={"identificador": participante["email"], "palavra_passe": PALAVRA_PASSE},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["desafio_id"])


async def _entrar(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
    cabecalhos: dict[str, str] | None = None,
) -> httpx.Response:
    r = await api.post(
        "/api/v1/auth/2fa",
        json={"desafio_id": await _desafio(api, participante), "codigo": codigo_sms(mensageiro)},
        headers=cabecalhos,
    )
    assert r.status_code == 200, r.text
    return r


def _cookie(r: httpx.Response) -> tuple[str, dict[str, str], str]:
    """(valor, atributos, cabeçalho em bruto) do `Set-Cookie: __Host-kixi_refresh=...`."""
    [bruto] = [c for c in r.headers.get_list("set-cookie") if c.startswith(f"{COOKIE}=")]
    cookie: SimpleCookie = SimpleCookie()
    cookie.load(bruto)
    morsel = cookie[COOKIE]
    return morsel.value, {k: v for k, v in morsel.items() if v}, bruto


async def _operador(
    engine: AsyncEngine, papel: Papel, banco_id: uuid.UUID | None
) -> dict[str, Any]:
    sessoes = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
    email = f"web.{uuid.uuid4().hex[:8]}@kixi.ao"
    with em_contexto("cli:criar-operador"):
        async with sessoes() as session:
            _, uri = await criar_operador(
                session,
                nome="Operador Web",
                email=email,
                papel=papel,
                palavra_passe=PALAVRA_PASSE,
                banco_id=banco_id,
            )
    return {"email": email, "totp": pyotp.parse_uri(uri)}


async def _login_operador(
    api: httpx.AsyncClient,
    operador: dict[str, Any],
    cabecalhos: dict[str, str],
    url: str = "",
    codigo: str | None = None,
) -> httpx.Response:
    return await api.post(
        f"{url}/api/v1/auth/operador/login",
        headers=cabecalhos,
        json={
            "email": operador["email"],
            "palavra_passe": PALAVRA_PASSE,
            "codigo_totp": codigo or operador["totp"].now(),
        },
    )


# --- Contrato ---------------------------------------------------------------------------------


async def test_login_web_poe_o_refresh_so_no_cookie_host(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    r = await _entrar(api, mensageiro, participante, web())
    corpo = r.json()
    assert corpo["refresh_token"] is None
    assert decodificar(corpo["access_token"])["sub"] == participante["id"]
    assert r.headers["cache-control"] == "no-store"
    valor, atributos, bruto = _cookie(r)
    assert len(valor) >= 40 and valor not in r.text
    # M1: prefixo __Host- (Secure, Path=/, sem Domain).
    assert atributos["path"] == "/" and "domain" not in atributos
    assert atributos["samesite"] == "Strict"
    assert "HttpOnly" in bruto and "Secure" in bruto
    assert SETE_DIAS - 60 <= int(atributos["max-age"]) <= SETE_DIAS


async def test_sem_cabecalho_fica_como_na_app_movel(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    r = await _entrar(api, mensageiro, participante)
    assert isinstance(r.json()["refresh_token"], str)
    assert not r.headers.get_list("set-cookie")
    r = await api.post("/api/v1/auth/refresh", json={"refresh_token": r.json()["refresh_token"]})
    assert r.status_code == 200 and isinstance(r.json()["refresh_token"], str)
    assert not r.headers.get_list("set-cookie")
    # Na app móvel, o corpo é obrigatório (e um cookie é ignorado).
    r = await api.post("/api/v1/auth/refresh")
    assert (r.status_code, r.json()["code"]) == (422, "dados_invalidos")


async def test_refresh_pelo_cookie_roda_e_reutilizar_revoga(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    primeiro, _, _ = _cookie(await _entrar(api, mensageiro, participante, web()))

    # Corpo vazio (como a app web o envia) e Content-Type JSON.
    r = await api.post(
        "/api/v1/auth/refresh",
        headers=com_cookie(primeiro, **{"Content-Type": "application/json"}),
    )
    assert r.status_code == 200, r.text
    assert r.json()["refresh_token"] is None
    segundo, atributos, _ = _cookie(r)
    assert segundo != primeiro
    assert int(atributos["max-age"]) <= SETE_DIAS  # não estica o prazo da sessão

    # Um refresh_token no corpo é ignorado na web: só o cookie conta.
    r = await api.post("/api/v1/auth/refresh", headers=web(), json={"refresh_token": segundo})
    assert (r.status_code, r.json()["code"]) == (401, "sessao_invalida")

    # Reutilizar o primeiro (já trocado) revoga a família e apaga o cookie.
    r = await api.post("/api/v1/auth/refresh", headers=com_cookie(primeiro))
    assert r.status_code == 401
    assert _cookie(r)[1]["max-age"] == "0"
    assert (await api.post("/api/v1/auth/refresh", headers=com_cookie(segundo))).status_code == 401


async def test_sair_apaga_o_cookie_e_termina_a_sessao(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    r = await _entrar(api, mensageiro, participante, web())
    refresh, _, _ = _cookie(r)
    acesso = {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = await api.post("/api/v1/auth/sair", headers=com_cookie(refresh))
    assert r.status_code == 204
    valor, atributos, _ = _cookie(r)
    assert (valor, atributos["max-age"], atributos["path"]) == ("", "0", "/")
    assert (await api.get("/api/v1/me", headers=acesso)).status_code == 401
    assert (await api.post("/api/v1/auth/refresh", headers=com_cookie(refresh))).status_code == 401
    # Sem cookie, sair continua a responder 204 (idempotente) e a apagar.
    r = await api.post("/api/v1/auth/sair", headers=web())
    assert r.status_code == 204 and _cookie(r)[1]["max-age"] == "0"


async def test_refresh_web_sem_cookie_da_401_e_apaga(api: httpx.AsyncClient) -> None:
    r = await api.post("/api/v1/auth/refresh", headers=web())
    assert (r.status_code, r.json()["code"]) == (401, "sessao_invalida")
    assert _cookie(r)[1]["max-age"] == "0"


async def test_cookie_noutros_caminhos_nao_autentica(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    """Com Path=/ o cookie vai a toda a API, mas só `/auth/refresh` e `/auth/sair` o leem."""
    refresh, _, _ = _cookie(await _entrar(api, mensageiro, participante, web()))
    assert (await api.get("/api/v1/me", headers=com_cookie(refresh))).status_code == 401


# --- A1: origem obrigatória, Sec-Fetch-Site e sessão ligada à app -------------------------------


async def test_a1_origin_ausente_em_modo_web_e_recusado(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    refresh, _, _ = _cookie(await _entrar(api, mensageiro, participante, web()))
    sem_origin = {"X-Kixi-Cliente": "web", "Cookie": f"{COOKIE}={refresh}"}
    for caminho in ("/api/v1/auth/refresh", "/api/v1/auth/sair"):
        r = await api.post(caminho, headers=sem_origin)
        assert (r.status_code, r.json()["code"]) == (403, "origem_invalida"), caminho
    # A sessão não foi tocada.
    assert (await api.post("/api/v1/auth/refresh", headers=com_cookie(refresh))).status_code == 200


@pytest.mark.parametrize("sitio", ["cross-site", "none"])
async def test_a1_sec_fetch_site_de_outro_sitio_e_recusado(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any], sitio: str
) -> None:
    refresh, _, _ = _cookie(await _entrar(api, mensageiro, participante, web()))
    r = await api.post(
        "/api/v1/auth/refresh", headers=com_cookie(refresh, **{"Sec-Fetch-Site": sitio})
    )
    assert (r.status_code, r.json()["code"]) == (403, "origem_invalida")
    # Em dev, as apps em localhost chamam a API noutra porta: same-site passa.
    r = await api.post(
        "/api/v1/auth/refresh", headers=com_cookie(refresh, **{"Sec-Fetch-Site": "same-site"})
    )
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("origem", ["https://atacante.example", "http://kixi.test", "null"])
async def test_a1_origem_que_nao_e_uma_app_e_recusada(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
    origem: str,
) -> None:
    refresh, _, _ = _cookie(await _entrar(api, mensageiro, participante, web()))
    r = await api.post("/api/v1/auth/refresh", headers=com_cookie(refresh, origem))
    assert (r.status_code, r.json()["code"]) == (403, "origem_invalida")


async def test_a1_cookie_do_participante_nao_serve_no_backoffice(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    refresh, _, _ = _cookie(await _entrar(api, mensageiro, participante, web()))
    for origem in (BACKOFFICE, BANCO):
        for caminho in ("/api/v1/auth/refresh", "/api/v1/auth/sair"):
            r = await api.post(caminho, headers=com_cookie(refresh, origem))
            assert (r.status_code, r.json()["code"]) == (403, "origem_invalida")
    # Recusado sem rodar nem revogar: na app certa continua a valer.
    assert (await api.post("/api/v1/auth/refresh", headers=com_cookie(refresh))).status_code == 200


async def test_a1_cada_app_so_abre_sessoes_dos_seus_papeis(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    # O participante não entra pelo backoffice nem pelo portal do banco (e o código não se gasta).
    desafio = await _desafio(api, participante)
    codigo = codigo_sms(mensageiro)
    for origem in (BACKOFFICE, BANCO):
        r = await api.post(
            "/api/v1/auth/2fa",
            headers=web(origem),
            json={"desafio_id": desafio, "codigo": codigo},
        )
        assert (r.status_code, r.json()["code"]) == (403, "origem_invalida")
        assert not r.headers.get_list("set-cookie")
    r = await api.post(
        "/api/v1/auth/2fa", headers=web(), json={"desafio_id": desafio, "codigo": codigo}
    )
    assert r.status_code == 200, r.text

    analista = await _operador(engine, Papel.BANCO_ANALISTA, banco_id)
    # Cada passo TOTP só serve uma vez e por ordem: o anterior, o atual e o seguinte.
    agora = time.time()
    anterior, atual, seguinte = (analista["totp"].at(agora + 30 * k) for k in (-1, 0, 1))
    for origem, codigo in ((APP, anterior), (BACKOFFICE, atual)):
        r = await _login_operador(api, analista, web(origem), codigo=codigo)
        assert (r.status_code, r.json()["code"]) == (403, "origem_invalida")
        assert not r.headers.get_list("set-cookie")
    r = await _login_operador(api, analista, web(BANCO), codigo=seguinte)
    assert r.status_code == 200, r.text
    refresh, atributos, _ = _cookie(r)
    assert 12 * 3600 - 60 <= int(atributos["max-age"]) <= 12 * 3600
    r = await api.post("/api/v1/auth/refresh", headers=com_cookie(refresh, BANCO))
    assert r.status_code == 200, r.text
    assert decodificar(r.json()["access_token"])["banco"] == str(banco_id)


# --- A1 em produção: a API na própria origem de cada app ----------------------------------------

APP_PROD = "https://app.kixi.test"
BANCO_PROD = "https://banco.kixi.test"
BACKOFFICE_PROD = "https://backoffice.kixi.test"


@pytest.fixture
def producao(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """As definições de produção que importam aqui: as apps em https, sem CORS."""
    s = get_settings()
    monkeypatch.setattr(s, "ambiente", "producao")
    monkeypatch.setattr(s, "url_app", APP_PROD)
    monkeypatch.setattr(s, "url_portal_banco", BANCO_PROD)
    monkeypatch.setattr(s, "url_backoffice", BACKOFFICE_PROD)
    monkeypatch.setattr(s, "cors_origens", [APP_PROD])
    yield


async def test_a1_xss_na_app_nao_renova_a_sessao_do_backoffice(
    api: httpx.AsyncClient, engine: AsyncEngine, producao: None
) -> None:
    """O ataque da revisão: um script na app do participante faz `fetch(credentials:
    'include')` a https://backoffice.../api/v1/auth/refresh com `X-Kixi-Cliente: web`. O
    browser mandaria o cookie do backoffice (mesmo site); a API recusa pela origem."""
    operador = await _operador(engine, Papel.KIXI_OPERADOR, None)
    mesma_origem = {**web(BACKOFFICE_PROD), "Sec-Fetch-Site": "same-origin"}
    r = await _login_operador(api, operador, mesma_origem, BACKOFFICE_PROD)
    assert r.status_code == 200, r.text
    refresh, _, _ = _cookie(r)
    url = f"{BACKOFFICE_PROD}/api/v1/auth/refresh"
    cookie = {"Cookie": f"{COOKIE}={refresh}"}

    for ataque in (
        {**web(APP_PROD), "Sec-Fetch-Site": "same-site", **cookie},
        {**web(APP_PROD), **cookie},  # sem Sec-Fetch-Site (browser antigo)
        {**web(BANCO_PROD), **cookie},
    ):
        r = await api.post(url, headers=ataque)
        assert (r.status_code, r.json()["code"]) == (403, "origem_invalida"), ataque
        assert "access_token" not in r.text
    # Em produção, same-site já não chega, mesmo com a origem certa.
    r = await api.post(
        url, headers={**web(BACKOFFICE_PROD), "Sec-Fetch-Site": "same-site", **cookie}
    )
    assert r.status_code == 403
    # Origem de uma app mas não a do pedido (a API noutro host): recusado.
    r = await api.post(
        f"{APP_PROD}/api/v1/auth/refresh", headers={**web(BACKOFFICE_PROD), **cookie}
    )
    assert r.status_code == 403
    # Na própria origem, renova.
    r = await api.post(url, headers={**mesma_origem, **cookie})
    assert r.status_code == 200, r.text


async def test_a1_fora_de_dev_o_cors_nao_tem_credenciais(producao: None) -> None:
    app = create_app()
    transporte = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transporte, base_url=BACKOFFICE_PROD) as cliente:
        r = await cliente.options(
            "/api/v1/auth/refresh",
            headers={
                "Origin": APP_PROD,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "x-kixi-cliente",
            },
        )
    assert r.headers.get("access-control-allow-origin") == APP_PROD
    assert "access-control-allow-credentials" not in r.headers


async def test_em_dev_o_cors_tem_credenciais_so_para_as_apps_em_localhost(
    api: httpx.AsyncClient,
) -> None:
    preflight = {
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "x-kixi-cliente,content-type",
    }
    r = await api.options("/api/v1/auth/refresh", headers={"Origin": APP, **preflight})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == APP
    assert r.headers["access-control-allow-credentials"] == "true"
    assert "x-kixi-cliente" in r.headers["access-control-allow-headers"].lower()
    r = await api.options(
        "/api/v1/auth/refresh", headers={"Origin": "https://atacante.example", **preflight}
    )
    assert "access-control-allow-origin" not in r.headers


# --- M1: cookie tossing ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "repetido",
    [
        f"{COOKIE}={'x' * 43}",  # dois __Host- (não devia acontecer)
        "kixi_refresh=" + "y" * 43,  # o de um subdomínio irmão, com Domain=kixicapital.ao
    ],
    ids=["dois-host", "sem-prefixo"],
)
async def test_m1_cookie_repetido_da_401_e_apaga(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
    repetido: str,
) -> None:
    refresh, _, _ = _cookie(await _entrar(api, mensageiro, participante, web()))
    cabecalhos = {**web(), "Cookie": f"{repetido}; {COOKIE}={refresh}"}
    r = await api.post("/api/v1/auth/refresh", headers=cabecalhos)
    assert (r.status_code, r.json()["code"]) == (401, "sessao_invalida")
    assert _cookie(r)[1]["max-age"] == "0"


async def test_m1_cookie_sem_prefixo_sozinho_e_ignorado(api: httpx.AsyncClient) -> None:
    """Só o `__Host-` conta: um `kixi_refresh` posto por outro subdomínio não abre sessão."""
    r = await api.post(
        "/api/v1/auth/refresh", headers={**web(), "Cookie": "kixi_refresh=" + "z" * 43}
    )
    assert (r.status_code, r.json()["code"]) == (401, "sessao_invalida")
