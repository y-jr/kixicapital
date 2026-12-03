"""Login com 2FA, bloqueio, sessões, operadores e recuperação (RF-AUT-03 a 05, RF-BKO-07,
RNF-08, RNF-09; TC-18, TC-19).

RF-AUT-03 e 04 não têm TC na secção 14; os testes têm o nome do RF.

TC-18 ("após 5 logins falhados a conta bloqueia") lê-se, desde o S6, por (conta, IP): 5
falhas do mesmo IP bloqueiam a conta para esse IP durante 15 min; os outros IPs continuam a
poder entrar, até ao teto por conta (20 falhas de qualquer IP em 15 min), que a bloqueia para
todos. Assim ninguém bloqueia a conta de outra pessoa só por saber o e-mail dela.
"""

import uuid
from typing import Any

import httpx
import pyotp
import pytest
from apoio import PALAVRA_PASSE, codigo_sms, pedido_registo
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from kixi.core.cifra import decifrar
from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi
from kixi.core.security import Papel, decodificar
from kixi.modules.identidade import service as identidade
from kixi.modules.identidade.service import criar_operador
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def esperas(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """O atraso progressivo fica registado em vez de esperar (testes rápidos)."""
    registadas: list[float] = []

    async def esperar(segundos: float) -> None:
        registadas.append(segundos)

    monkeypatch.setattr(identidade, "_esperar", esperar)
    return registadas


async def _desbloquear_ips(redis: Redis) -> None:
    """Simula o fim dos 15 minutos do bloqueio por (conta, IP)."""
    async for chave in redis.scan_iter("login_bloqueio:*"):
        await redis.delete(chave)


@pytest.fixture
async def participante(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, banco_id: uuid.UUID
) -> dict[str, Any]:
    """Participante registado com o telefone verificado."""
    pedido = pedido_registo(banco_id)
    corpo = (await api.post("/api/v1/auth/registo", json=pedido)).json()
    r = await api.post(
        "/api/v1/auth/otp/verificar",
        json={"desafio_id": corpo["desafio_id"], "codigo": codigo_sms(mensageiro)},
    )
    assert r.status_code == 204
    return {**pedido, "id": corpo["utilizador_id"]}


async def _login(api: httpx.AsyncClient, identificador: str, palavra_passe: str) -> httpx.Response:
    return await api.post(
        "/api/v1/auth/login",
        json={"identificador": identificador, "palavra_passe": palavra_passe},
    )


async def _entrar(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, identificador: str
) -> dict[str, Any]:
    r = await _login(api, identificador, PALAVRA_PASSE)
    assert r.status_code == 200, r.text
    r = await api.post(
        "/api/v1/auth/2fa",
        json={"desafio_id": r.json()["desafio_id"], "codigo": codigo_sms(mensageiro)},
    )
    assert r.status_code == 200, r.text
    tokens: dict[str, Any] = r.json()
    return tokens


async def _bloqueado_ate(engine: AsyncEngine, utilizador_id: str) -> Any:
    async with engine.connect() as conn:
        return await conn.scalar(
            text("SELECT bloqueado_ate FROM utilizador WHERE id = :id"), {"id": utilizador_id}
        )


# --- RF-AUT-03: login com 2FA ---------------------------------------------------------------


@pytest.mark.parametrize("por", ["email", "telefone"])
async def test_login_com_2fa_por_sms_devolve_tokens(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any], por: str
) -> None:
    r = await _login(api, participante[por], PALAVRA_PASSE)
    assert r.status_code == 200
    assert r.json()["metodo"] == "sms"
    tokens = await _entrar(api, mensageiro, participante[por])

    acesso = decodificar(tokens["access_token"])
    assert acesso["sub"] == participante["id"]
    assert acesso["papel"] == "participante"
    assert tokens["expira_em_segundos"] == 15 * 60  # RNF-08
    # O token abre os endpoints do participante.
    r = await api.get("/api/v1/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert r.status_code == 200
    assert r.json()["validacao"]["estado"] == "pendente"


async def test_conta_inexistente_e_palavra_passe_errada_dao_a_mesma_resposta(
    api: httpx.AsyncClient, participante: dict[str, Any]
) -> None:
    errada = await _login(api, participante["email"], "palavra-passe-errada")
    inexistente = await _login(api, "ninguem@exemplo.ao", "palavra-passe-errada")
    assert errada.status_code == inexistente.status_code == 401
    sem_instancia = [
        {k: v for k, v in r.json().items() if k != "instance"} for r in (errada, inexistente)
    ]
    assert sem_instancia[0] == sem_instancia[1]


async def test_participante_por_verificar_fica_verificado_ao_entrar(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
) -> None:
    pedido = pedido_registo(banco_id)
    corpo = (await api.post("/api/v1/auth/registo", json=pedido)).json()
    await _entrar(api, mensageiro, pedido["email"])
    async with engine.connect() as conn:
        estado = await conn.scalar(
            text("SELECT estado FROM utilizador WHERE id = :id"), {"id": corpo["utilizador_id"]}
        )
    assert estado == "ativo"


async def test_login_fica_auditado_com_o_ator_certo(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    await _entrar(api, mensageiro, participante["email"])
    async with engine.connect() as conn:
        registo = (
            await conn.execute(
                text(
                    "SELECT ator, depois::text AS depois FROM auditoria"
                    " WHERE acao = 'login' AND entidade = 'sessao'"
                    " AND depois ->> 'utilizador_id' = :id"
                ),
                {"id": participante["id"]},
            )
        ).one()
    assert registo.ator == f"participante:{participante['id']}"
    assert '"refresh_hash": "[omitido]"' in registo.depois


# --- RF-AUT-05, TC-18: bloqueio -------------------------------------------------------------


async def test_tc18_cinco_palavras_passe_erradas_bloqueiam_a_conta(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    redis: Redis,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    respostas = [
        (await _login(api, participante["email"], "palavra-passe-errada")).status_code
        for _ in range(5)
    ]
    assert respostas == [401, 401, 401, 401, 423]

    # Nem a palavra-passe certa entra durante o bloqueio.
    r = await _login(api, participante["email"], PALAVRA_PASSE)
    assert r.status_code == 423
    assert r.json()["code"] == "conta_bloqueada"
    assert 0 < int(r.headers["retry-after"]) <= 15 * 60

    # O bloqueio é do par (conta, IP): a conta em si não fica bloqueada na BD.
    assert await _bloqueado_ate(engine, participante["id"]) is None

    # Quando o bloqueio expira, volta a entrar.
    await _desbloquear_ips(redis)
    await _entrar(api, mensageiro, participante["email"])


async def test_tc18_codigos_2fa_errados_tambem_contam(
    api: httpx.AsyncClient, engine: AsyncEngine, participante: dict[str, Any]
) -> None:
    desafio = (await _login(api, participante["email"], PALAVRA_PASSE)).json()["desafio_id"]
    respostas = [
        (
            await api.post("/api/v1/auth/2fa", json={"desafio_id": desafio, "codigo": "000000"})
        ).status_code
        for _ in range(5)
    ]
    assert respostas[-1] == 423
    assert (await _login(api, participante["email"], PALAVRA_PASSE)).status_code == 423


async def test_bloqueio_de_um_ip_nao_bloqueia_os_outros(
    api: httpx.AsyncClient,
    api_outro_ip: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    # RNF-09 (revisão S0 passo 3): quem sabe o e-mail de alguém não lhe bloqueia a conta.
    for _ in range(5):
        await _login(api, participante["email"], "palavra-passe-errada")
    assert (await _login(api, participante["email"], PALAVRA_PASSE)).status_code == 423
    assert await _bloqueado_ate(engine, participante["id"]) is None
    await _entrar(api_outro_ip, mensageiro, participante["email"])


async def test_teto_por_conta_bloqueia_ataques_distribuidos(
    app_testes: Any,
    api_outro_ip: httpx.AsyncClient,
    engine: AsyncEngine,
    participante: dict[str, Any],
) -> None:
    # 4 falhas de cada um de 5 IPs (nenhum chega às 5) = 20: a conta bloqueia para todos.
    from conftest import cliente_de

    respostas = []
    for n in range(5):
        async with cliente_de(app_testes, f"10.20.0.{n + 1}") as cliente:
            for _ in range(4):
                r = await _login(cliente, participante["email"], "palavra-passe-errada")
                respostas.append(r.status_code)
    assert respostas[:-1] == [401] * 19
    assert respostas[-1] == 423
    assert await _bloqueado_ate(engine, participante["id"]) is not None
    r = await _login(api_outro_ip, participante["email"], PALAVRA_PASSE)
    assert r.status_code == 423
    assert 0 < int(r.headers["retry-after"]) <= 15 * 60


async def test_atraso_progressivo_entre_falhas(
    api: httpx.AsyncClient, esperas: list[float], participante: dict[str, Any]
) -> None:
    for _ in range(4):
        await _login(api, participante["email"], "palavra-passe-errada")
    assert esperas == [0.0, 0.25, 0.5, 1.0]


async def test_falhas_ficam_auditadas_sem_dados_pessoais(
    api: httpx.AsyncClient, engine: AsyncEngine, participante: dict[str, Any]
) -> None:
    for _ in range(5):
        await _login(api, participante["email"], "palavra-passe-errada")
    async with engine.connect() as conn:
        linhas = (
            await conn.execute(
                text(
                    "SELECT acao, host(ip) AS ip, coalesce(depois::text, '') AS detalhe"
                    " FROM auditoria WHERE entidade_id = :id"
                    " AND acao IN ('login_falhado', 'bloquear_login')"
                ),
                {"id": participante["id"]},
            )
        ).all()
    assert [linha.acao for linha in linhas].count("login_falhado") == 5
    assert [linha.acao for linha in linhas].count("bloquear_login") == 1
    assert {linha.ip for linha in linhas} == {"10.9.8.7"}
    assert all(participante["email"].lower() not in linha.detalhe for linha in linhas)


async def test_sucesso_volta_a_por_o_contador_a_zero(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    for _ in range(4):
        await _login(api, participante["email"], "palavra-passe-errada")
    await _entrar(api, mensageiro, participante["email"])
    for _ in range(4):
        assert (await _login(api, participante["email"], "palavra-passe-errada")).status_code == 401


async def test_login_limitado_por_ip(api: httpx.AsyncClient) -> None:
    # RNF-09: 20 por minuto por IP (a confirmar); o 21.º é recusado antes de ver a conta.
    for _ in range(20):
        await _login(api, "ninguem@exemplo.ao", "x")
    r = await _login(api, "ninguem@exemplo.ao", "x")
    assert r.status_code == 429


# --- RNF-08: rotação do refresh token e logout ----------------------------------------------


async def test_refresh_roda_o_token_e_detecta_reutilizacao(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    primeiro = (await _entrar(api, mensageiro, participante["email"]))["refresh_token"]

    r = await api.post("/api/v1/auth/refresh", json={"refresh_token": primeiro})
    assert r.status_code == 200
    segundo = r.json()["refresh_token"]
    assert segundo != primeiro
    assert decodificar(r.json()["access_token"])["sub"] == participante["id"]

    # Reutilizar o primeiro (já trocado) revoga a família: o segundo deixa de valer.
    assert (
        await api.post("/api/v1/auth/refresh", json={"refresh_token": primeiro})
    ).status_code == 401
    assert (
        await api.post("/api/v1/auth/refresh", json={"refresh_token": segundo})
    ).status_code == 401


async def test_sair_termina_a_sessao(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    refresh = (await _entrar(api, mensageiro, participante["email"]))["refresh_token"]
    assert (await api.post("/api/v1/auth/sair", json={"refresh_token": refresh})).status_code == 204
    assert (
        await api.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    ).status_code == 401
    # Idempotente.
    assert (await api.post("/api/v1/auth/sair", json={"refresh_token": refresh})).status_code == 204


async def test_refresh_token_guardado_so_como_hash(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    refresh = (await _entrar(api, mensageiro, participante["email"]))["refresh_token"]
    async with engine.connect() as conn:
        guardados = (
            (
                await conn.execute(
                    text("SELECT refresh_hash FROM sessao WHERE utilizador_id = :id"),
                    {"id": participante["id"]},
                )
            )
            .scalars()
            .all()
        )
    assert guardados and refresh not in guardados


# --- RF-BKO-07, TC-19: operadores com TOTP ------------------------------------------------


@pytest.fixture
async def operador(engine: AsyncEngine, banco_id: uuid.UUID) -> dict[str, Any]:
    sessoes = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
    email = f"analista.{uuid.uuid4().hex[:8]}@banco.ao"
    with em_contexto("cli:criar-operador"):
        async with sessoes() as session:
            operador_id, uri = await criar_operador(
                session,
                nome="Ana Analista",
                email=email,
                papel=Papel.BANCO_ANALISTA,
                palavra_passe=PALAVRA_PASSE,
                banco_id=banco_id,
            )
    segredo = pyotp.parse_uri(uri).secret
    return {"id": str(operador_id), "email": email, "totp": pyotp.TOTP(segredo)}


async def _login_operador(
    api: httpx.AsyncClient,
    operador: dict[str, Any],
    codigo: str,
    palavra_passe: str = PALAVRA_PASSE,
) -> httpx.Response:
    return await api.post(
        "/api/v1/auth/operador/login",
        json={"email": operador["email"], "palavra_passe": palavra_passe, "codigo_totp": codigo},
    )


async def test_operador_entra_com_palavra_passe_e_totp(
    api: httpx.AsyncClient, operador: dict[str, Any], banco_id: uuid.UUID
) -> None:
    r = await _login_operador(api, operador, operador["totp"].now())
    assert r.status_code == 200, r.text
    acesso = decodificar(r.json()["access_token"])
    assert acesso["papel"] == "banco_analista"
    assert acesso["banco"] == str(banco_id)  # TC-17: só vê o seu banco


async def test_tc19_operador_sem_codigo_certo_nao_entra(
    api: httpx.AsyncClient, operador: dict[str, Any]
) -> None:
    certo = operador["totp"].now()
    errado = f"{(int(certo) + 1) % 10**6:06d}"
    assert (await _login_operador(api, operador, errado)).status_code == 401
    r = await api.post(
        "/api/v1/auth/operador/login",
        json={"email": operador["email"], "palavra_passe": PALAVRA_PASSE},
    )
    assert r.status_code == 422


async def test_codigo_totp_so_serve_uma_vez(
    api: httpx.AsyncClient, operador: dict[str, Any]
) -> None:
    codigo = operador["totp"].now()
    assert (await _login_operador(api, operador, codigo)).status_code == 200
    assert (await _login_operador(api, operador, codigo)).status_code == 401


async def test_segredo_totp_cifrado(engine: AsyncEngine, operador: dict[str, Any]) -> None:
    async with engine.connect() as conn:
        cifrado = await conn.scalar(
            text("SELECT totp_segredo_cifrado FROM operador WHERE id = :id"), {"id": operador["id"]}
        )
    segredo = decifrar(cifrado, "operador.totp", id_linha=uuid.UUID(operador["id"]))
    assert segredo == operador["totp"].secret
    assert operador["totp"].secret.encode() not in cifrado


async def test_operador_bloqueado_apos_cinco_falhas(
    api: httpx.AsyncClient, operador: dict[str, Any]
) -> None:
    respostas = [
        (await _login_operador(api, operador, "000000", "errada-errada-errada")).status_code
        for _ in range(5)
    ]
    assert respostas == [401, 401, 401, 401, 423]
    assert (await _login_operador(api, operador, operador["totp"].now())).status_code == 423


async def test_operador_bloqueado_num_ip_entra_noutro(
    api: httpx.AsyncClient, api_outro_ip: httpx.AsyncClient, operador: dict[str, Any]
) -> None:
    # Os e-mails dos operadores adivinham-se (revisão S0 passo 3): o bloqueio é por IP.
    for _ in range(5):
        await _login_operador(api, operador, "000000", "errada-errada-errada")
    r = await _login_operador(api_outro_ip, operador, operador["totp"].now())
    assert r.status_code == 200, r.text


async def test_refresh_do_operador_mantem_papel_e_banco(
    api: httpx.AsyncClient, operador: dict[str, Any], banco_id: uuid.UUID
) -> None:
    refresh = (await _login_operador(api, operador, operador["totp"].now())).json()["refresh_token"]
    r = await api.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    acesso = decodificar(r.json()["access_token"])
    assert (acesso["papel"], acesso["banco"]) == ("banco_analista", str(banco_id))


# --- RF-AUT-04: recuperação da palavra-passe ------------------------------------------------


async def test_recuperacao_muda_a_palavra_passe_e_termina_sessoes(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    refresh_antigo = (await _entrar(api, mensageiro, participante["email"]))["refresh_token"]

    r = await api.post("/api/v1/auth/recuperar", json={"identificador": participante["telefone"]})
    assert r.status_code == 202
    nova = "uma-frase-nova-e-longa"
    r = await api.post(
        "/api/v1/auth/recuperar/concluir",
        json={
            "desafio_id": r.json()["desafio_id"],
            "codigo": codigo_sms(mensageiro),
            "nova_palavra_passe": nova,
        },
    )
    assert r.status_code == 204, r.text

    assert (await _login(api, participante["email"], PALAVRA_PASSE)).status_code == 401
    assert (await _login(api, participante["email"], nova)).status_code == 200
    r = await api.post("/api/v1/auth/refresh", json={"refresh_token": refresh_antigo})
    assert r.status_code == 401
    assert "A sua palavra-passe foi alterada" in {m.assunto for m in mensageiro.enviadas}


async def test_recuperacao_nao_revela_se_a_conta_existe(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria
) -> None:
    r = await api.post("/api/v1/auth/recuperar", json={"identificador": "ninguem@exemplo.ao"})
    assert r.status_code == 202
    assert set(r.json()) == {"desafio_id", "reenviar_em_segundos"}
    assert mensageiro.enviadas == []


async def test_palavra_passe_fraca_nao_gasta_o_codigo(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    desafio = (
        await api.post("/api/v1/auth/recuperar", json={"identificador": participante["email"]})
    ).json()["desafio_id"]
    codigo = codigo_sms(mensageiro)
    pedido = {"desafio_id": desafio, "codigo": codigo, "nova_palavra_passe": "curta"}
    r = await api.post("/api/v1/auth/recuperar/concluir", json=pedido)
    assert r.status_code == 422
    pedido["nova_palavra_passe"] = "agora-sim-uma-frase-longa"
    assert (await api.post("/api/v1/auth/recuperar/concluir", json=pedido)).status_code == 204


async def test_reenviar_serve_tambem_o_2fa(
    api: httpx.AsyncClient,
    redis: Redis,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    desafio = (await _login(api, participante["email"], PALAVRA_PASSE)).json()["desafio_id"]
    await redis.delete(f"otp_reenvio:{desafio}")
    assert (
        await api.post("/api/v1/auth/otp/reenviar", json={"desafio_id": desafio})
    ).status_code == 202
    r = await api.post(
        "/api/v1/auth/2fa", json={"desafio_id": desafio, "codigo": codigo_sms(mensageiro)}
    )
    assert r.status_code == 200


# --- Revisão de segurança S0 passo 3 ---------------------------------------------------------


async def test_esgotar_a_recuperacao_nao_impede_o_login(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    # A1: um desconhecido gasta a quota de SMS da recuperação; o login continua a funcionar.
    for _ in range(7):
        r = await api.post(
            "/api/v1/auth/recuperar", json={"identificador": participante["telefone"]}
        )
        assert r.status_code == 202  # nunca 429: não revela que a conta existe
    assert sum(m.canal == "sms" for m in mensageiro.enviadas) == 1 + 5  # registo + 5 por hora
    await _entrar(api, mensageiro, participante["email"])


async def test_reenviar_nao_repoe_as_tentativas(
    api: httpx.AsyncClient,
    redis: Redis,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    # A2: 3 erros, reenvio, 2 erros = 5 tentativas; o código certo já não serve.
    desafio = (await _login(api, participante["email"], PALAVRA_PASSE)).json()["desafio_id"]
    errado = {"desafio_id": desafio, "codigo": "000000"}
    for _ in range(3):
        await api.post("/api/v1/auth/2fa", json=errado)
    await redis.delete(f"otp_reenvio:{desafio}")
    await api.post("/api/v1/auth/otp/reenviar", json={"desafio_id": desafio})
    await redis.hset(f"otp:{desafio}", "tentativas", 5)  # sem chegar ao bloqueio da conta
    r = await api.post(
        "/api/v1/auth/2fa", json={"desafio_id": desafio, "codigo": codigo_sms(mensageiro)}
    )
    assert r.status_code == 400


async def test_falhas_de_otp_somam_entre_desafios(redis: Redis) -> None:
    # A2: 10 códigos errados em 24 h, em desafios diferentes, travam todos os códigos.
    from kixi.modules.identidade import otp
    from kixi.modules.parametros.service import parametros_autenticacao

    p = parametros_autenticacao()
    sujeito = str(uuid.uuid4())
    for _ in range(2):
        emitido = await otp.emitir(redis, "teste", sujeito, p)
        for _ in range(5):
            with pytest.raises(Exception, match="inválido"):
                await otp.verificar(redis, emitido.desafio_id, "teste", "000000", p)
    novo = await otp.emitir(redis, "teste", sujeito, p)
    with pytest.raises(Exception, match="inválido"):
        await otp.verificar(redis, novo.desafio_id, "teste", novo.codigo, p)


async def test_codigos_errados_da_recuperacao_contam_para_o_bloqueio(
    api: httpx.AsyncClient, engine: AsyncEngine, participante: dict[str, Any]
) -> None:
    desafio = (
        await api.post("/api/v1/auth/recuperar", json={"identificador": participante["email"]})
    ).json()["desafio_id"]
    pedido = {
        "desafio_id": desafio,
        "codigo": "000000",
        "nova_palavra_passe": "frase-nova-longa-ok",
    }
    respostas = [
        (await api.post("/api/v1/auth/recuperar/concluir", json=pedido)).status_code
        for _ in range(5)
    ]
    assert respostas[-1] == 423
    assert (await _login(api, participante["email"], PALAVRA_PASSE)).status_code == 423


async def test_token_de_acesso_deixa_de_valer_depois_de_sair(
    api: httpx.AsyncClient, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    # M2: não espera os 15 minutos de vida do token.
    tokens = await _entrar(api, mensageiro, participante["email"])
    cabecalho = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert (await api.get("/api/v1/me", headers=cabecalho)).status_code == 200
    await api.post("/api/v1/auth/sair", json={"refresh_token": tokens["refresh_token"]})
    assert (await api.get("/api/v1/me", headers=cabecalho)).status_code == 401


async def test_rotacao_nao_estica_o_prazo_da_sessao(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    participante: dict[str, Any],
) -> None:
    # M3: 7 dias desde o login, por mais rotações que haja.
    refresh = (await _entrar(api, mensageiro, participante["email"]))["refresh_token"]
    for _ in range(3):
        refresh = (await api.post("/api/v1/auth/refresh", json={"refresh_token": refresh})).json()[
            "refresh_token"
        ]
    async with engine.connect() as conn:
        prazos = (
            (
                await conn.execute(
                    text("SELECT DISTINCT expira_em FROM sessao WHERE utilizador_id = :id"),
                    {"id": participante["id"]},
                )
            )
            .scalars()
            .all()
        )
    assert len(prazos) == 1


async def test_sessao_de_operador_dura_12_horas(
    api: httpx.AsyncClient, engine: AsyncEngine, operador: dict[str, Any]
) -> None:
    await _login_operador(api, operador, operador["totp"].now())
    async with engine.connect() as conn:
        horas = await conn.scalar(
            text(
                "SELECT round(extract(epoch FROM expira_em - criado_em) / 3600)"
                " FROM sessao WHERE operador_id = :id"
            ),
            {"id": operador["id"]},
        )
    assert horas == 12


async def test_codigo_totp_de_passo_anterior_ao_ultimo_aceite_e_recusado(
    api: httpx.AsyncClient, operador: dict[str, Any]
) -> None:
    import time

    totp = operador["totp"]
    assert (await _login_operador(api, operador, totp.now())).status_code == 200
    anterior = totp.at(time.time() - totp.interval)
    assert (await _login_operador(api, operador, anterior)).status_code == 401


# --- Revisão de segurança S6 (M1, B1, B2) -----------------------------------------------------


async def test_m1_ipv6_do_mesmo_64_partilha_o_contador(
    app_testes: Any, mensageiro: MensageiroMemoria, participante: dict[str, Any]
) -> None:
    from conftest import cliente_de

    async with (
        cliente_de(app_testes, "2001:db8:1:2::1") as a,
        cliente_de(app_testes, "2001:db8:1:2:ffff::9") as b,
        cliente_de(app_testes, "2001:db8:1:3::1") as outro_64,
    ):
        respostas = []
        for cliente in (a, b, a, b, a):
            r = await _login(cliente, participante["email"], "palavra-passe-errada")
            respostas.append(r.status_code)
        assert respostas == [401, 401, 401, 401, 423]
        assert (await _login(b, participante["email"], PALAVRA_PASSE)).status_code == 423
        # Outro /64 não está bloqueado.
        await _entrar(outro_64, mensageiro, participante["email"])


async def test_m1_auditoria_guarda_o_ipv6_completo(
    app_testes: Any, engine: AsyncEngine, participante: dict[str, Any]
) -> None:
    from conftest import cliente_de

    async with cliente_de(app_testes, "2001:db8:1:2::abcd") as cliente:
        await _login(cliente, participante["email"], "palavra-passe-errada")
    async with engine.connect() as conn:
        ips = (
            (
                await conn.execute(
                    text(
                        "SELECT DISTINCT host(ip) FROM auditoria WHERE entidade_id = :id"
                        " AND acao = 'login_falhado'"
                    ),
                    {"id": participante["id"]},
                )
            )
            .scalars()
            .all()
        )
    assert ips == ["2001:db8:1:2::abcd"]


async def test_b1_conta_inexistente_tem_o_mesmo_atraso_e_bloqueio(
    api: httpx.AsyncClient, esperas: list[float], participante: dict[str, Any]
) -> None:
    for _ in range(2):
        await _login(api, participante["email"], "palavra-passe-errada")
    existente = list(esperas)
    esperas.clear()
    for _ in range(2):
        r = await _login(api, "ninguem.b1@exemplo.ao", "palavra-passe-errada")
        assert r.status_code == 401
    assert esperas == existente == [0.0, 0.25]

    # Também bloqueia à 5.ª, como uma conta real (o 423 não revela quem existe).
    respostas = [
        (await _login(api, "ninguem.b1@exemplo.ao", "palavra-passe-errada")).status_code
        for _ in range(3)
    ]
    assert respostas == [401, 401, 423]
    assert (await _login(api, "ninguem.b1@exemplo.ao", "x")).status_code == 423


async def test_b1_operador_inexistente_tambem_espera(
    api: httpx.AsyncClient, esperas: list[float]
) -> None:
    pedido = {"email": "ninguem.op@exemplo.ao", "palavra_passe": "errada", "codigo_totp": "000000"}
    for _ in range(3):
        r = await api.post("/api/v1/auth/operador/login", json=pedido)
        assert r.status_code == 401
    assert esperas == [0.0, 0.25, 0.5]


async def test_b2_pedidos_em_paralelo_nao_passam_o_bloqueio(
    api: httpx.AsyncClient, participante: dict[str, Any]
) -> None:
    import asyncio

    respostas = await asyncio.gather(
        *(_login(api, participante["email"], "palavra-passe-errada") for _ in range(8))
    )
    estados = sorted(r.status_code for r in respostas)
    assert estados.count(401) == 4
    assert estados.count(423) == 4


async def test_identificador_com_nul_da_422_e_nao_500(api: httpx.AsyncClient) -> None:
    # Encontrado pelo contrato OpenAPI (S6): o PostgreSQL recusa \x00 num texto (22021).
    r = await _login(api, "0@\x00", "x")
    assert (r.status_code, r.json()["code"]) == (422, "dados_invalidos")
