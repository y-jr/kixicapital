"""Portal do banco e ordem de recebimento (S3).

RF-CAN-04, RF-BKO-01 (TC-17), RF-CAN-05 (TC-07), RF-ORD-01 (TC-08, agora em integração),
RF-ORD-02, RF-ORD-03, RF-ORD-04, RF-CAN-06 (TC-20 com uma ordem real) e RF-CAN-07.
RF-CAN-04, RF-CAN-07 e RF-ORD-02 a 04 não têm TC na secção 14; os testes têm o nome do RF.
"""

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from apoio import (
    KZ,
    cab,
    candidatar,
    codigo_sms,
    hoje_luanda,
    kixikila_publicada,
    operador,
    participante_com_sessao,
    validar,
)
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi
from kixi.core.security import Papel
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.mercado import service as mercado_service
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration


@pytest.fixture
async def criador(engine: AsyncEngine) -> dict[str, str]:
    return await operador(engine, Papel.KIXI_OPERADOR)


@pytest.fixture
async def publicador(engine: AsyncEngine) -> dict[str, str]:
    return await operador(engine, Papel.KIXI_OPERADOR)


@pytest.fixture
async def analista(engine: AsyncEngine, banco_id: uuid.UUID) -> dict[str, str]:
    return await operador(engine, Papel.BANCO_ANALISTA, banco_id)


async def _validado(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
    analista: dict[str, str],
) -> dict[str, Any]:
    p = await participante_com_sessao(api, mensageiro, banco_id)
    await validar(api, analista, p)
    return p


@pytest.fixture
async def ana(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
    analista: dict[str, str],
) -> dict[str, Any]:
    return await _validado(api, mensageiro, banco_id, analista)


@pytest.fixture
async def rui(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
    analista: dict[str, str],
) -> dict[str, Any]:
    return await _validado(api, mensageiro, banco_id, analista)


@pytest.fixture
async def kixikila(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    banco_id: uuid.UUID,
) -> dict[str, Any]:
    """2 participantes de 100.000 Kz, início daqui a 40 dias (dia 25)."""
    return await kixikila_publicada(api, criador, publicador, banco_id, participantes=2)


async def _decidir(
    api: httpx.AsyncClient, analista: dict[str, str], candidatura: str, **corpo: Any
) -> httpx.Response:
    return await api.post(
        f"/api/v1/banco/candidaturas/{candidatura}/decisao",
        headers=cab(analista),
        json={"aprovado": True, **corpo},
    )


async def _capacidade(api: httpx.AsyncClient, quem: dict[str, Any]) -> int:
    r = await api.get("/api/v1/me/capacidade", headers=cab(quem))
    compromisso: int = r.json()["compromisso_global"]
    return compromisso


async def _minha(api: httpx.AsyncClient, quem: dict[str, Any], candidatura: str) -> dict[str, Any]:
    minhas = (await api.get("/api/v1/me/participacoes", headers=cab(quem))).json()
    [minha] = [m for m in minhas if m["id"] == candidatura]
    return dict(minha)


async def _ordenada(
    api: httpx.AsyncClient,
    analista: dict[str, str],
    kixikila: dict[str, Any],
    ana: dict[str, Any],
    rui: dict[str, Any],
) -> tuple[str, str]:
    """As duas vagas aprovadas: a kixikila fica com a ordem sorteada."""
    a = (await candidatar(api, ana, kixikila["id"], preferencias=[1, 2])).json()["id"]
    r = (await candidatar(api, rui, kixikila["id"], preferencias=[1])).json()["id"]
    for c in (a, r):
        assert (await _decidir(api, analista, c)).status_code == 200
    return a, r


async def _assinar(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    quem: dict[str, Any],
    candidatura: str,
    versao: str = "1.2",
) -> httpx.Response:
    """Ecrã 14: pede o código SMS (step-up) e assina com ele."""
    r = await api.post(f"/api/v1/candidaturas/{candidatura}/mandato/codigo", headers=cab(quem))
    assert r.status_code == 200, r.text
    return await api.post(
        f"/api/v1/candidaturas/{candidatura}/mandato",
        headers=cab(quem),
        json={
            "aceito": True,
            "versao_texto": versao,
            "desafio_id": r.json()["desafio_id"],
            "codigo": codigo_sms(mensageiro),
        },
    )


# --- RF-CAN-04, RF-BKO-01: fila e decisão do banco (B05, B06) -----------------------------------


async def test_fila_do_banco_com_compromisso_e_limite(
    api: httpx.AsyncClient, analista: dict[str, str], kixikila: dict[str, Any], ana: dict[str, Any]
) -> None:
    c = (await candidatar(api, ana, kixikila["id"])).json()
    fila = (await api.get("/api/v1/banco/candidaturas", headers=cab(analista))).json()
    [linha] = fila
    assert linha["id"] == c["id"]
    assert linha["cliente"] == ana["nome_completo"]
    assert linha["salario_validado"] == 850_000 * KZ
    assert linha["referencia"] == kixikila["referencia"] and linha["meses"] == 2
    # B05: "100.000,00 de 255.000,00" (terciário: 30% de 850.000; a confirmar).
    assert (linha["compromisso_global"], linha["limite"]) == (100_000 * KZ, 255_000 * KZ)
    assert linha["estado"] == "em_analise"
    # Só o nome: nada de BI, conta ou contactos (RNF-13).
    assert not {"bilhete_identidade", "telefone", "email", "numero_conta"} & set(linha)
    decididas = await api.get(
        "/api/v1/banco/candidaturas", headers=cab(analista), params={"filtro": "decididas"}
    )
    assert decididas.json() == []


async def test_rf_can_04_rejeitar_exige_motivo_e_liberta(
    api: httpx.AsyncClient, analista: dict[str, str], kixikila: dict[str, Any], ana: dict[str, Any]
) -> None:
    c = (await candidatar(api, ana, kixikila["id"])).json()["id"]
    r = await _decidir(api, analista, c, aprovado=False)
    assert (r.status_code, r.json()["code"]) == (422, "motivo_obrigatorio")
    r = await _decidir(api, analista, c, aprovado=False, motivo_codigo="outro")
    assert (r.status_code, r.json()["code"]) == (422, "mensagem_obrigatoria")
    # Revisão S3: sem dados pessoais nem ligações na mensagem (vai para a app e a auditoria),
    # e sem cortes silenciosos.
    for mensagem in (
        "Ligue para 923 555 121.",
        "Conta AO06 0040 0000 1234 5678 1019 7",
        "Veja https://exemplo.ao/x",
        "Escreva para gestor@banco.ao",
    ):
        r = await _decidir(
            api, analista, c, aprovado=False, motivo_codigo="outro", mensagem=mensagem
        )
        assert (r.status_code, r.json()["code"]) == (422, "mensagem_com_dados"), mensagem
    r = await _decidir(api, analista, c, aprovado=False, motivo_codigo="outro", mensagem="a" * 501)
    assert (r.status_code, r.json()["code"]) == (422, "mensagem_longa")

    r = await _decidir(
        api,
        analista,
        c,
        aprovado=False,
        motivo_codigo="situacao_de_credito",
        mensagem="Contacte o seu gestor de conta.‮",
    )
    assert r.status_code == 200 and r.json()["estado"] == "rejeitada"
    minha = await _minha(api, ana, c)
    assert minha["estado"] == "rejeitada"
    assert minha["motivo"] == "Contacte o seu gestor de conta."  # sem caracteres de controlo
    assert await _capacidade(api, ana) == 0
    # A vaga reabre: pode voltar a candidatar-se (a confirmar: secção 16, substituição).
    assert (await candidatar(api, ana, kixikila["id"])).status_code == 201

    # Decidida não muda; a mesma decisão outra vez devolve o mesmo (RNF-11).
    assert (await _decidir(api, analista, c)).json()["code"] == "ja_decidida"
    r = await _decidir(api, analista, c, aprovado=False, motivo_codigo="outro", mensagem="x")
    assert r.status_code == 200 and r.json()["motivo_codigo"] == "situacao_de_credito"


async def test_tc17_banco_nao_decide_candidaturas_de_outro_banco(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    kixikila: dict[str, Any],
    ana: dict[str, Any],
) -> None:
    c = (await candidatar(api, ana, kixikila["id"])).json()["id"]
    outro_banco = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO banco (id, codigo, nome, dia_processamento_salarios, custodia_flg,"
                " ativo) VALUES (:id, :c, 'Outro', 25, false, true)"
            ),
            {"id": outro_banco, "c": outro_banco.hex[-8:]},
        )
    intruso = await operador(engine, Papel.BANCO_SUPERVISOR, outro_banco)
    assert (await api.get("/api/v1/banco/candidaturas", headers=cab(intruso))).json() == []
    painel = (await api.get("/api/v1/banco/painel", headers=cab(intruso))).json()
    assert (painel["candidaturas_pendentes"], painel["prazos"]) == (0, [])
    r = await _decidir(api, intruso, c)
    assert (r.status_code, r.json()["code"]) == (404, "nao_encontrado")
    # Um participante também não decide.
    assert (await _decidir(api, ana, c)).status_code == 403


async def test_aprovar_volta_a_verificar_a_validacao(
    api: httpx.AsyncClient, analista: dict[str, str], kixikila: dict[str, Any], ana: dict[str, Any]
) -> None:
    c = (await candidatar(api, ana, kixikila["id"])).json()["id"]
    # O banco pede uma revalidação e rejeita-a: o salário deixa de estar em vigor (S1).
    fila = (
        await api.get(
            "/api/v1/banco/validacoes", headers=cab(analista), params={"estado": "aprovada"}
        )
    ).json()
    [validacao] = [v for v in fila if v["cliente"] == ana["nome_completo"]]
    nova = (
        await api.post(
            f"/api/v1/banco/validacoes/{validacao['id']}/revalidar", headers=cab(analista)
        )
    ).json()
    r = await api.post(
        f"/api/v1/banco/validacoes/{nova['id']}/decisao",
        headers=cab(analista),
        json={"aprovado": False, "motivo": "Conta encerrada."},
    )
    assert r.status_code == 204, r.text

    r = await _decidir(api, analista, c)
    assert (r.status_code, r.json()["code"]) == (409, "validacao_caducada")
    r = await _decidir(api, analista, c, aprovado=False, motivo_codigo="dados_inconsistentes")
    assert r.status_code == 200


# --- RF-CAN-05: expiração (TC-07) -----------------------------------------------------------------


async def _vencer(engine: AsyncEngine, candidatura: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE participacao SET analise_ate = now() - interval '1 minute' WHERE id = :c"),
            {"c": candidatura},
        )


async def test_tc07_sem_resposta_no_prazo_expira_e_liberta(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    analista: dict[str, str],
    kixikila: dict[str, Any],
    ana: dict[str, Any],
    rui: dict[str, Any],
) -> None:
    c = (await candidatar(api, ana, kixikila["id"])).json()["id"]
    await _vencer(engine, c)
    # Antes de o job correr, já aparece expirada e o banco já não a decide.
    assert (await _minha(api, ana, c))["estado"] == "expirada"

    sessoes = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
    with em_contexto("job:expirar_candidaturas"):
        async with sessoes() as session:
            assert await candidaturas.expirar(session) >= 1
        async with sessoes() as session:
            # Reexecutar não muda nada (RF-LIQ-06).
            assert await candidaturas.expirar(session) == 0

    assert await _capacidade(api, ana) == 0
    r = await _decidir(api, analista, c)
    assert (r.status_code, r.json()["code"]) == (409, "ja_decidida")
    # A vaga ficou livre e fica na auditoria, com o job como ator.
    assert (await candidatar(api, rui, kixikila["id"])).status_code == 201
    async with engine.connect() as conn:
        atores = (
            await conn.execute(
                text(
                    "SELECT ator FROM auditoria WHERE entidade = 'participacao'"
                    " AND entidade_id = :c AND acao = 'expirar_candidatura'"
                ),
                {"c": c},
            )
        ).scalars()
        assert list(atores) == ["job:expirar_candidaturas"]


async def test_tc07_decidir_depois_do_prazo_expira(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    analista: dict[str, str],
    kixikila: dict[str, Any],
    ana: dict[str, Any],
) -> None:
    c = (await candidatar(api, ana, kixikila["id"])).json()["id"]
    await _vencer(engine, c)
    r = await _decidir(api, analista, c)
    assert (r.status_code, r.json()["code"]) == (409, "prazo_esgotado")
    assert (await _minha(api, ana, c))["estado"] == "expirada"
    assert await _capacidade(api, ana) == 0


# --- RF-ORD-01 a 03: sorteio, calendário e imutabilidade (TC-08) -------------------------------


async def test_tc08_ultima_aprovacao_sorteia_a_ordem(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    criador: dict[str, str],
    analista: dict[str, str],
    kixikila: dict[str, Any],
    ana: dict[str, Any],
    rui: dict[str, Any],
) -> None:
    a = (await candidatar(api, ana, kixikila["id"], preferencias=[1, 2])).json()["id"]
    r_ = (await candidatar(api, rui, kixikila["id"], preferencias=[1])).json()["id"]
    mercado = (await api.get(f"/api/v1/kixikilas/{kixikila['id']}", headers=cab(ana))).json()
    compromisso_publicado = mercado["compromisso_sorteio"]
    assert len(compromisso_publicado) == 64
    assert (await _decidir(api, analista, a)).json()["estado"] == "aprovada"
    assert (await _minha(api, ana, a))["posicao"] is None  # ainda falta uma vaga
    assert (await _decidir(api, analista, r_)).status_code == 200

    minha_a, minha_r = await _minha(api, ana, a), await _minha(api, rui, r_)
    assert minha_a["kixikila_estado"] == "ordem_definida"
    assert {minha_a["posicao"], minha_r["posicao"]} == {1, 2}

    ordem = (
        await api.get(f"/api/v1/admin/kixikilas/{kixikila['id']}/ordem", headers=cab(criador))
    ).json()
    fecho = date.fromisoformat(ordem["fechada_em"])
    # Regra 6.4 com compromisso e revelação: o compromisso estava publicado no mercado
    # antes do sorteio; o segredo revelado confere e dá a semente.
    segredo = ordem["segredo"]
    assert ordem["compromisso"] == compromisso_publicado
    assert hashlib.sha256(bytes.fromhex(segredo)).hexdigest() == compromisso_publicado
    semente = hashlib.sha256(
        f"{kixikila['referencia']}|{fecho.isoformat()}|{segredo}".encode()
    ).hexdigest()
    assert ordem["semente"] == semente
    assert ordem["assinar_ate"] is not None
    assert [linha["posicao"] for linha in ordem["linhas"]] == [1, 2]
    assert sorted(ordem["ordem_sorteio"]) == sorted([ana["nome_completo"], rui["nome_completo"]])
    assert ordem["mandatos_aceites"] == 0
    assert ordem["comissao_bancos_por_ciclo"] == 600 * KZ  # 30% de 1% de 200.000
    # Calendário (RF-ORD-02, regra 6.2 do S4): D0 = D-salário do banco criador (25) + 2 dias
    # úteis, o primeiro não antes do início, um por mês.
    datas = [date.fromisoformat(linha["recebe_em"]) for linha in ordem["linhas"]]
    inicio = date.fromisoformat(kixikila["data_inicio"])
    assert kixikila["dia_salario"] == 25
    assert datas == [c.data_liquidacao for c in liquidacao.calendario(inicio, 25, 2)]
    assert datas[0] >= inicio and datas[0].weekday() < 5 and datas[1] > datas[0]

    # Reproduzível a partir da semente (regra 6.4.4) e na auditoria.
    r = await api.get(
        f"/api/v1/admin/kixikilas/{kixikila['id']}/ordem/reproducao", headers=cab(criador)
    )
    assert r.json() == {"coincide": True, "semente": semente, "segredo": segredo}
    async with engine.connect() as conn:
        acoes = set(
            (
                await conn.execute(
                    text("SELECT acao FROM auditoria WHERE entidade_id = :k"),
                    {"k": kixikila["id"]},
                )
            ).scalars()
        )
    assert {"kixikila_completa", "sortear_ordem"} <= acoes
    # O segredo nunca vai em claro para a auditoria (só o compromisso e a semente).
    async with engine.connect() as conn:
        registos = (
            await conn.execute(
                text("SELECT depois::text FROM auditoria WHERE entidade_id = :k"),
                {"k": kixikila["id"]},
            )
        ).scalars()
        assert not any(segredo in (r or "") for r in registos)

    # TC-20: com a ordem definida, já não se desiste.
    r = await api.delete(f"/api/v1/candidaturas/{a}", headers=cab(ana))
    assert (r.status_code, r.json()["code"]) == (409, "desistencia_recusada")


async def test_rf_ord_03_ordem_e_calendario_imutaveis_na_bd(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    analista: dict[str, str],
    kixikila: dict[str, Any],
    ana: dict[str, Any],
    rui: dict[str, Any],
) -> None:
    a, _ = await _ordenada(api, analista, kixikila, ana, rui)
    for sql in (
        "UPDATE participacao SET posicao = 3 - posicao WHERE id = :p",
        "UPDATE participacao SET preferencias = '{2}' WHERE id = :p",
        "UPDATE kixikila SET semente_sorteio = repeat('0', 64) WHERE id = :k",
        "UPDATE kixikila SET data_inicio = data_inicio + 7 WHERE id = :k",
        "UPDATE ciclo SET data_liquidacao = data_liquidacao + 1 WHERE kixikila_id = :k",
        "UPDATE ciclo SET beneficiario_id = :p WHERE kixikila_id = :k",
        "DELETE FROM ciclo WHERE kixikila_id = :k",
    ):
        with pytest.raises(DBAPIError, match=r"imutáve|não se apaga|não muda"):
            async with engine.begin() as conn:
                await conn.execute(text(sql), {"p": a, "k": kixikila["id"]})
    # O que o S4 vai mudar (o estado do ciclo) continua livre.
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE ciclo SET estado = 'agendado' WHERE kixikila_id = :k"),
            {"k": kixikila["id"]},
        )


async def test_bd_exige_autor_da_decisao_e_motivo(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    kixikila: dict[str, Any],
    ana: dict[str, Any],
) -> None:
    c = (await candidatar(api, ana, kixikila["id"])).json()["id"]
    for sql, restricao in (
        ("UPDATE participacao SET estado = 'aprovada' WHERE id = :c", "aprovada_com_autor"),
        ("UPDATE participacao SET estado = 'rejeitada' WHERE id = :c", "rejeitada_com_motivo"),
        ("UPDATE kixikila SET estado = 'ordem_definida' WHERE id = :k", "ordem_com_sorteio"),
    ):
        with pytest.raises(IntegrityError, match=restricao):
            async with engine.begin() as conn:
                await conn.execute(text(sql), {"c": c, "k": kixikila["id"]})


# --- RF-CAN-07: mandato e ativação ----------------------------------------------------------------


async def test_rf_can_07_mandatos_ativam_a_kixikila(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    analista: dict[str, str],
    kixikila: dict[str, Any],
    ana: dict[str, Any],
    rui: dict[str, Any],
) -> None:
    a, r_ = await _ordenada(api, analista, kixikila, ana, rui)

    m = (await api.get(f"/api/v1/candidaturas/{a}/mandato", headers=cab(ana))).json()
    assert m["referencia"] == kixikila["referencia"]
    assert (m["contribuicao_mensal"], m["debitos"], m["total"]) == (
        100_000 * KZ,
        2,
        200_000 * KZ,
    )
    assert m["recebes"] == 198_000 * KZ  # cabeça − 1%
    assert "•" in m["conta_mascarada"]
    assert [c["meu"] for c in m["calendario"]].count(True) == 1
    assert m["calendario"][m["posicao"] - 1]["meu"]
    assert m["escolha"] == m["posicao"]  # escolheu [1, 2]: a posição 1 é a 1.ª escolha
    assert m["aceite_em"] is None
    # Sem nomes dos outros participantes (RNF-13).
    assert rui["nome_completo"] not in str(m)

    # O texto vem do servidor, com os valores deste mandato.
    assert "100.000,00 Kz" in m["texto"] and kixikila["referencia"] in m["texto"]
    assert m["assinar_ate"] is not None

    # Outra pessoa não vê nem assina (IDOR: 404).
    url = f"/api/v1/candidaturas/{a}/mandato"
    assert (await api.get(url, headers=cab(rui))).status_code == 404
    assert (await api.post(f"{url}/codigo", headers=cab(rui))).status_code == 404
    assert (await _assinar(api, mensageiro, rui, r_)).status_code == 200  # o próprio, sim
    # Sem o código SMS certo não se assina (step-up, revisão S3).
    desafio = (await api.post(f"{url}/codigo", headers=cab(ana))).json()["desafio_id"]
    errado = {"aceito": True, "versao_texto": "1.2", "desafio_id": desafio, "codigo": "000000"}
    r = await api.post(url, headers=cab(ana), json=errado)
    assert (r.status_code, r.json()["code"]) == (400, "codigo_invalido")
    r = await api.post(url, headers=cab(ana), json={**errado, "aceito": False})
    assert r.status_code == 422
    # A versão do texto tem de ser a que se mostrou.
    r = await _assinar(api, mensageiro, ana, a, versao="0.9")
    assert (r.status_code, r.json()["code"]) == (409, "versao_desatualizada")

    r = await _assinar(api, mensageiro, ana, a)
    assert r.status_code == 200 and r.json()["aceite_em"] is not None
    # Repetir não muda nada (RNF-11), mesmo sem novo código.
    r2 = await api.post(url, headers=cab(ana), json=errado)
    assert r2.json()["aceite_em"] == r.json()["aceite_em"]
    assert (await api.post(f"{url}/codigo", headers=cab(ana))).json()["code"] == "ja_assinado"
    async with engine.connect() as conn:
        sha = await conn.scalar(
            text("SELECT mandato_texto_sha256 FROM participacao WHERE id = :p"), {"p": a}
        )
    assert sha == hashlib.sha256(m["texto"].encode()).hexdigest()

    minha = await _minha(api, ana, a)
    assert (minha["estado"], minha["kixikila_estado"]) == ("ativa", "ativa")
    assert minha["recebe_em"] is not None
    # A capacidade continua comprometida, agora com a reserva ativa (regra 6.3).
    assert await _capacidade(api, ana) == 100_000 * KZ
    async with engine.connect() as conn:
        estados = set(
            (
                await conn.execute(
                    text(
                        "SELECT r.estado FROM reserva_capacidade r JOIN participacao p"
                        " ON p.id = r.participacao_id WHERE p.kixikila_id = :k"
                    ),
                    {"k": kixikila["id"]},
                )
            ).scalars()
        )
    assert estados == {"ativa"}


async def test_mandato_so_depois_do_sorteio(
    api: httpx.AsyncClient, analista: dict[str, str], kixikila: dict[str, Any], ana: dict[str, Any]
) -> None:
    c = (await candidatar(api, ana, kixikila["id"])).json()["id"]
    assert (await _decidir(api, analista, c)).status_code == 200
    r = await api.get(f"/api/v1/candidaturas/{c}/mandato", headers=cab(ana))
    assert (r.status_code, r.json()["code"]) == (409, "mandato_indisponivel")
    r = await api.post(f"/api/v1/candidaturas/{c}/mandato/codigo", headers=cab(ana))
    assert (r.status_code, r.json()["code"]) == (409, "mandato_indisponivel")


async def test_sem_todos_os_mandatos_no_prazo_o_operador_cancela(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    monkeypatch: pytest.MonkeyPatch,
    criador: dict[str, str],
    analista: dict[str, str],
    kixikila: dict[str, Any],
    ana: dict[str, Any],
    rui: dict[str, Any],
) -> None:
    """Revisão S3: quem não assina não prende a kixikila nem a capacidade dos outros."""
    a, r_ = await _ordenada(api, analista, kixikila, ana, rui)
    assert (await _assinar(api, mensageiro, ana, a)).status_code == 200
    url = f"/api/v1/admin/kixikilas/{kixikila['id']}/cancelar"
    motivo = {"motivo": "Mandato por assinar no prazo."}
    r = await api.post(url, headers=cab(criador), json=motivo)
    assert r.status_code == 409  # ainda dentro do prazo

    depois = hoje_luanda() + timedelta(days=30)
    monkeypatch.setattr(mercado_service, "_hoje", lambda: depois)
    r = await _assinar(api, mensageiro, rui, r_)
    assert (r.status_code, r.json()["code"]) == (409, "prazo_mandato_esgotado")
    lista = (await api.get("/api/v1/admin/kixikilas", headers=cab(criador))).json()
    [linha] = [k for k in lista if k["id"] == kixikila["id"]]
    assert linha["precisa_decisao"] is True

    r = await api.post(url, headers=cab(criador), json=motivo)
    assert r.status_code == 200 and r.json()["estado"] == "cancelada"
    assert await _capacidade(api, ana) == 0
    assert await _capacidade(api, rui) == 0
    async with engine.connect() as conn:
        estados = set(
            (
                await conn.execute(
                    text("SELECT estado FROM ciclo WHERE kixikila_id = :k"),
                    {"k": kixikila["id"]},
                )
            ).scalars()
        )
    assert estados == {"cancelado"}


# --- RF-ORD-04: não encheu ------------------------------------------------------------------------


async def test_rf_ord_04_adiar_a_kixikila_que_nao_encheu(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    criador: dict[str, str],
    kixikila: dict[str, Any],
) -> None:
    def _admin() -> Any:
        return api.get("/api/v1/admin/kixikilas", headers=cab(criador))

    [linha] = [k for k in (await _admin()).json() if k["id"] == kixikila["id"]]
    assert linha["precisa_decisao"] is False
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE kixikila SET candidaturas_ate = current_date - 1 WHERE id = :k"),
            {"k": kixikila["id"]},
        )
    [linha] = [k for k in (await _admin()).json() if k["id"] == kixikila["id"]]
    assert linha["precisa_decisao"] is True

    url = f"/api/v1/admin/kixikilas/{kixikila['id']}/adiar"
    hoje = hoje_luanda()
    r = await api.post(
        url,
        headers=cab(criador),
        json={
            "data_inicio": kixikila["data_inicio"],
            "candidaturas_ate": (hoje + timedelta(days=5)).isoformat(),
            "motivo": "Sem candidatos suficientes.",
        },
    )
    assert (r.status_code, r.json()["code"]) == (422, "datas_invalidas")  # tem de ser depois
    nova = date.fromisoformat(kixikila["data_inicio"]) + timedelta(days=31)
    r = await api.post(
        url,
        headers=cab(criador),
        json={
            "data_inicio": nova.isoformat(),
            "candidaturas_ate": (hoje + timedelta(days=10)).isoformat(),
            "motivo": "Sem candidatos suficientes.",
        },
    )
    assert r.status_code == 200, r.text
    assert (r.json()["data_inicio"], r.json()["precisa_decisao"]) == (nova.isoformat(), False)


async def test_nao_se_adia_depois_da_ordem(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    analista: dict[str, str],
    kixikila: dict[str, Any],
    ana: dict[str, Any],
    rui: dict[str, Any],
) -> None:
    await _ordenada(api, analista, kixikila, ana, rui)
    r = await api.post(
        f"/api/v1/admin/kixikilas/{kixikila['id']}/adiar",
        headers=cab(criador),
        json={
            "data_inicio": (hoje_luanda() + timedelta(days=90)).isoformat(),
            "candidaturas_ate": (hoje_luanda() + timedelta(days=60)).isoformat(),
            "motivo": "Teste.",
        },
    )
    assert (r.status_code, r.json()["code"]) == (409, "estado_invalido")
    r = await api.post(
        f"/api/v1/admin/kixikilas/{kixikila['id']}/cancelar",
        headers=cab(criador),
        json={"motivo": "Já não se cancela."},
    )
    assert r.status_code == 409


async def test_sorteio_espera_se_ja_nao_ha_tempo_ate_ao_primeiro_debito(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    criador: dict[str, str],
    analista: dict[str, str],
    kixikila: dict[str, Any],
    ana: dict[str, Any],
    rui: dict[str, Any],
) -> None:
    """Revisão S3: a última aprovação chegou tarde demais para os mandatos antes do
    primeiro D−5. Não se sorteia; a kixikila fica por decidir e o adiamento sorteia."""
    a = (await candidatar(api, ana, kixikila["id"], preferencias=[1])).json()["id"]
    r_ = (await candidatar(api, rui, kixikila["id"], preferencias=[2])).json()["id"]
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE kixikila SET dia_salario = 1,"
                " data_inicio = date_trunc('month', current_date)::date,"
                " candidaturas_ate = date_trunc('month', current_date)::date - 1"
                " WHERE id = :k"
            ),
            {"k": kixikila["id"]},
        )
    for c in (a, r_):
        assert (await _decidir(api, analista, c)).json()["estado"] == "aprovada"
    minha = await _minha(api, ana, a)
    assert (minha["kixikila_estado"], minha["posicao"]) == ("publicada", None)
    lista = (await api.get("/api/v1/admin/kixikilas", headers=cab(criador))).json()
    [linha] = [k for k in lista if k["id"] == kixikila["id"]]
    assert linha["precisa_decisao"] is True

    hoje = hoje_luanda()
    inicio = date(hoje.year + (hoje.month + 1) // 12, (hoje.month + 1) % 12 + 1, 1)
    r = await api.post(
        f"/api/v1/admin/kixikilas/{kixikila['id']}/adiar",
        headers=cab(criador),
        json={
            "data_inicio": inicio.isoformat(),
            "candidaturas_ate": hoje.isoformat(),
            "motivo": "Encheu tarde para o primeiro débito.",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "ordem_definida"
    assert (await _minha(api, ana, a))["posicao"] == 1


# --- B02: painel do banco ------------------------------------------------------------------------


async def test_painel_do_banco(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
    analista: dict[str, str],
    kixikila: dict[str, Any],
    ana: dict[str, Any],
) -> None:
    await participante_com_sessao(api, mensageiro, banco_id)  # validação por decidir
    await candidatar(api, ana, kixikila["id"])
    painel = (await api.get("/api/v1/banco/painel", headers=cab(analista))).json()
    assert painel["validacoes_pendentes"] == 1
    assert painel["candidaturas_pendentes"] == 1
    assert painel["clientes_ativos"] == 0
    assert {p["tipo"] for p in painel["prazos"]} == {"validacao", "candidatura"}
    [cand] = [p for p in painel["prazos"] if p["tipo"] == "candidatura"]
    assert (cand["cliente"], cand["referencia"]) == (ana["nome_completo"], kixikila["referencia"])
    assert datetime.fromisoformat(cand["pedido_em"]) <= datetime.now(UTC)
