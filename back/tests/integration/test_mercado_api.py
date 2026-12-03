"""Mercado e candidaturas (RF-MKT-01 a 06, RF-CAN-01 a 03 e 06; TC-04, TC-05, TC-06, TC-20).

RF-MKT-01 a 06 e RF-CAN-01 não têm TC na secção 14; os testes têm o nome do RF.
"""

import asyncio
import uuid
from datetime import date
from typing import Any

import httpx
import pytest
from apoio import cab, hoje_luanda, operador, participante_com_sessao, validar
from apoio import candidatar as _candidatar
from apoio import kixikila_nova as _nova
from apoio import kixikila_publicada as _publicada
from apoio import mercado as _mercado
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.cursor import codificar
from kixi.core.db import uuid7
from kixi.core.security import Papel
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration

KZ = 100  # cêntimos


@pytest.fixture
async def criador(engine: AsyncEngine) -> dict[str, str]:
    return await operador(engine, Papel.KIXI_OPERADOR)


@pytest.fixture
async def publicador(engine: AsyncEngine) -> dict[str, str]:
    return await operador(engine, Papel.KIXI_OPERADOR)


@pytest.fixture
async def analista(engine: AsyncEngine, banco_id: uuid.UUID) -> dict[str, str]:
    return await operador(engine, Papel.BANCO_ANALISTA, banco_id)


@pytest.fixture
async def validado(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
    analista: dict[str, str],
) -> dict[str, Any]:
    """Participante com salário validado de 850.000 Kz: capacidade terciária 255.000 Kz."""
    p = await participante_com_sessao(api, mensageiro, banco_id)
    await validar(api, analista, p)
    return p


async def _capacidade(api: httpx.AsyncClient, quem: dict[str, Any]) -> dict[str, Any]:
    r = await api.get("/api/v1/me/capacidade", headers=cab(quem))
    assert r.status_code == 200, r.text
    corpo: dict[str, Any] = r.json()
    return corpo


# --- RF-MKT-01, 02: criação e publicação com quatro olhos -------------------------------------


async def test_quem_cria_nao_publica(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    criador: dict[str, str],
    publicador: dict[str, str],
    banco_id: uuid.UUID,
) -> None:
    r = await api.post("/api/v1/admin/kixikilas", headers=cab(criador), json=_nova(banco_id))
    assert r.status_code == 201
    k = r.json()
    assert k["estado"] == "rascunho" and k["referencia"].startswith("K-")

    r = await api.post(f"/api/v1/admin/kixikilas/{k['id']}/publicar", headers=cab(criador))
    assert (r.status_code, r.json()["code"]) == (403, "quatro_olhos")
    r = await api.post(f"/api/v1/admin/kixikilas/{k['id']}/publicar", headers=cab(publicador))
    assert r.json()["estado"] == "publicada"

    # Também na BD (regra 6).
    with pytest.raises(IntegrityError, match="ck_kixikila_quatro_olhos"):
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE kixikila SET publicada_por = criada_por WHERE id = :k"),
                {"k": k["id"]},
            )


@pytest.mark.parametrize(
    ("alteracao", "codigo"),
    [
        ({"participantes": 7}, "participantes_invalidos"),
        ({"candidaturas_ate": "2001-01-01"}, "datas_invalidas"),
        ({"banco_criador_id": str(uuid.UUID(int=7))}, "banco_invalido"),
    ],
    ids=["7-participantes", "prazo-passado", "banco"],
)
async def test_criacao_valida_os_dados(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    banco_id: uuid.UUID,
    alteracao: dict[str, Any],
    codigo: str,
) -> None:
    r = await api.post(
        "/api/v1/admin/kixikilas", headers=cab(criador), json=_nova(banco_id, **alteracao)
    )
    assert (r.status_code, r.json()["code"]) == (422, codigo)


async def test_participante_nao_entra_no_backoffice(
    api: httpx.AsyncClient, validado: dict[str, Any], banco_id: uuid.UUID
) -> None:
    r = await api.post("/api/v1/admin/kixikilas", headers=cab(validado), json=_nova(banco_id))
    assert r.status_code == 403


# --- RF-MKT-03 a 05: mercado ------------------------------------------------------------------


async def test_mercado_mostra_vagas_valor_a_receber_e_compatibilidade(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    lista = await _mercado(api, validado)
    [item] = [i for i in lista if i["id"] == k["id"]]
    assert item["vagas"] == 4
    assert item["duracao_meses"] == 4
    assert item["recebes"] == 4 * 100_000 * KZ * 99 // 100  # cabeça − 1%
    assert item["compativel"] is True
    assert item["capacidade_disponivel"] == 255_000 * KZ  # 30% × 850.000
    assert item["banco_criador"] == "Banco Teste"


async def test_sem_validacao_tudo_aparece_bloqueado(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    criador: dict[str, str],
    publicador: dict[str, str],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    p = await participante_com_sessao(api, mensageiro, banco_id)  # sem validação
    [item] = [i for i in await _mercado(api, p) if i["id"] == k["id"]]
    assert (item["compativel"], item["motivo_bloqueio"]) == (False, "sem_salario_validado")
    r = await _candidatar(api, p, k["id"])
    assert (r.status_code, r.json()["code"]) == (403, "sem_salario_validado")


async def test_filtro_de_compativeis_esconde_as_que_excedem(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    # S4: secundária de 400.000 (faixa 100.001 a 500.000) > 40% × 850.000 = 340.000.
    grande = await _publicada(
        api, criador, publicador, banco_id, nivel="secundario", contribuicao_mensal=400_000 * KZ
    )
    todas = await _mercado(api, validado)
    [item] = [i for i in todas if i["id"] == grande["id"]]
    assert (item["compativel"], item["motivo_bloqueio"]) == (False, "excede_limite")
    compativeis = await _mercado(api, validado, compativeis=True)
    assert grande["id"] not in {i["id"] for i in compativeis}


# --- RF-CAN-01 a 03: candidatura --------------------------------------------------------------


async def test_candidatura_reserva_vaga_e_capacidade(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    r = await _candidatar(api, validado, k["id"], preferencias=[3, 1])
    assert r.status_code == 201, r.text
    c = r.json()
    assert (c["estado"], c["preferencias"], c["banco"]) == ("em_analise", [3, 1], "Banco Teste")

    capacidade = await _capacidade(api, validado)
    assert capacidade["compromisso_global"] == 100_000 * KZ
    assert capacidade["disponivel_por_nivel"]["terciario"] == 155_000 * KZ
    [item] = [i for i in await _mercado(api, validado) if i["id"] == k["id"]]
    assert item["vagas"] == 3 and item["minha_candidatura"] == c["id"]

    # Uma só candidatura viva por kixikila.
    r = await _candidatar(api, validado, k["id"])
    assert (r.status_code, r.json()["code"]) == (409, "ja_candidato")


async def test_mesma_chave_de_idempotencia_nao_duplica(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    chave = uuid.uuid4().hex
    primeira = await _candidatar(api, validado, k["id"], chave)
    segunda = await _candidatar(api, validado, k["id"], chave)
    assert primeira.json()["id"] == segunda.json()["id"]
    assert (await _capacidade(api, validado))["compromisso_global"] == 100_000 * KZ


async def test_tc05_excede_a_capacidade_mostra_os_valores(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    # TC-03 em integração: 200.000 numa secundária; a terciária de 100.000 usa min(L) = 30%.
    a = await _publicada(
        api, criador, publicador, banco_id, nivel="secundario", contribuicao_mensal=200_000 * KZ
    )
    b = await _publicada(api, criador, publicador, banco_id, contribuicao_mensal=100_000 * KZ)
    assert (await _candidatar(api, validado, a["id"])).status_code == 201
    r = await _candidatar(api, validado, b["id"])
    assert r.status_code == 422
    erro = r.json()
    assert erro["code"] == "fora_da_capacidade"
    assert (erro["compromisso_atual"], erro["total"], erro["limite"]) == (
        200_000 * KZ,
        300_000 * KZ,
        255_000 * KZ,
    )


async def test_tc04_compromisso_soma_todos_os_bancos(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    outro = uuid7()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO banco (id, codigo, nome, dia_processamento_salarios, custodia_flg,"
                " ativo) VALUES (:id, :c, 'Outro Banco', 25, false, true)"
            ),
            {"id": outro, "c": outro.hex[-8:]},
        )
    # 200.000 + 200.000 > 340.000 (secundário), em bancos diferentes.
    a = await _publicada(
        api, criador, publicador, banco_id, nivel="secundario", contribuicao_mensal=200_000 * KZ
    )
    b = await _publicada(
        api, criador, publicador, outro, nivel="secundario", contribuicao_mensal=200_000 * KZ
    )
    assert (await _candidatar(api, validado, a["id"])).status_code == 201
    r = await _candidatar(api, validado, b["id"])
    assert (r.status_code, r.json()["code"]) == (422, "fora_da_capacidade")


async def test_tc05_candidaturas_em_simultaneo_nao_passam_a_capacidade(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    # 200.000 + 200.000 > 340.000 (secundário): só uma pode passar, mesmo ao mesmo tempo.
    ks = [
        await _publicada(
            api, criador, publicador, banco_id, nivel="secundario", contribuicao_mensal=200_000 * KZ
        )
        for _ in range(3)
    ]
    respostas = await asyncio.gather(*(_candidatar(api, validado, k["id"]) for k in ks))
    assert sorted(r.status_code for r in respostas) == [201, 422, 422]
    assert (await _capacidade(api, validado))["compromisso_global"] == 200_000 * KZ


async def test_tc06_a_ultima_vaga_so_vai_para_um(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    criador: dict[str, str],
    publicador: dict[str, str],
    analista: dict[str, str],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(
        api, criador, publicador, banco_id, participantes=2, contribuicao_mensal=10_000 * KZ
    )
    pessoas = []
    for _ in range(4):
        p = await participante_com_sessao(api, mensageiro, banco_id)
        await validar(api, analista, p)
        pessoas.append(p)
    respostas = await asyncio.gather(
        *(_candidatar(api, p, k["id"], preferencias=[1]) for p in pessoas)
    )
    codigos = sorted(r.status_code for r in respostas)
    assert codigos == [201, 201, 409, 409]
    assert {r.json()["code"] for r in respostas if r.status_code == 409} == {"sem_vagas"}


async def test_preferencias_invalidas(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    for preferencias in ([5], [1, 1]):
        r = await _candidatar(api, validado, k["id"], preferencias=preferencias)
        assert (r.status_code, r.json()["code"]) == (422, "preferencias_invalidas")


async def test_prazo_das_candidaturas_passado(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE kixikila SET candidaturas_ate = current_date - 1 WHERE id = :k"),
            {"k": k["id"]},
        )
    r = await _candidatar(api, validado, k["id"])
    assert (r.status_code, r.json()["code"]) == (409, "candidaturas_fechadas")
    assert k["id"] not in {i["id"] for i in await _mercado(api, validado)}


# --- RF-CAN-06: desistência; RF-MKT-06: cancelamento ------------------------------------------


async def test_desistir_liberta_e_permite_voltar_a_candidatar(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    c = (await _candidatar(api, validado, k["id"])).json()
    r = await api.delete(f"/api/v1/candidaturas/{c['id']}", headers=cab(validado))
    assert r.status_code == 204
    assert (await _capacidade(api, validado))["compromisso_global"] == 0
    assert (await _candidatar(api, validado, k["id"])).status_code == 201


async def test_nao_se_desiste_por_outra_pessoa_nem_depois_da_ordem(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    criador: dict[str, str],
    publicador: dict[str, str],
    analista: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    c = (await _candidatar(api, validado, k["id"])).json()
    outro = await participante_com_sessao(api, mensageiro, banco_id)
    r = await api.delete(f"/api/v1/candidaturas/{c['id']}", headers=cab(outro))
    assert r.status_code == 404

    # TC-20: com a posição atribuída (ordem definida, S3), já não se desiste.
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE participacao SET estado = 'aprovada', posicao = 1,"
                " decidido_por = :a, decidido_em = now() WHERE id = :c"
            ),
            {"c": c["id"], "a": analista["id"]},
        )
    r = await api.delete(f"/api/v1/candidaturas/{c['id']}", headers=cab(validado))
    assert (r.status_code, r.json()["code"]) == (409, "desistencia_recusada")


async def test_cancelar_liberta_as_candidaturas(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    c = (await _candidatar(api, validado, k["id"])).json()
    r = await api.post(
        f"/api/v1/admin/kixikilas/{k['id']}/cancelar",
        headers=cab(criador),
        json={"motivo": "Sem candidatos suficientes."},
    )
    assert r.status_code == 200 and r.json()["estado"] == "cancelada"
    assert (await _capacidade(api, validado))["compromisso_global"] == 0
    minhas = (await api.get("/api/v1/me/participacoes", headers=cab(validado))).json()
    assert [m["estado"] for m in minhas if m["id"] == c["id"]] == ["cancelada"]
    r = await api.get(f"/api/v1/kixikilas/{k['id']}", headers=cab(validado))
    assert r.status_code == 404


async def test_simulacao_do_ciclo_no_backoffice(
    api: httpx.AsyncClient, criador: dict[str, str]
) -> None:
    # O03: 6 × 100.000 = 600.000; comissão 6.000 (Kixi 4.200 com o IVA de 515,79, bancos
    # 1.800); recebe 594.000.
    r = await api.get(
        "/api/v1/admin/kixikilas/simulacao",
        headers=cab(criador),
        params={"contribuicao_mensal": 100_000 * KZ, "participantes": 6},
    )
    assert r.json() == {
        "cabeca": 600_000 * KZ,
        "comissao": 6_000 * KZ,
        "parte_kixi": 4_200 * KZ,
        "parte_bancos": 1_800 * KZ,
        "liquido_beneficiario": 594_000 * KZ,
        "iva": 51_579,  # round(420.000 × 14/114)
        "receita_kixi": 368_421,
    }


# --- Revisão de segurança S2 ------------------------------------------------------------------


async def test_mesma_chave_em_paralelo_da_a_mesma_candidatura(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    chave = "x" * 128  # o máximo do cabeçalho: guarda-se o SHA-256, cabe sempre
    respostas = await asyncio.gather(
        *(_candidatar(api, validado, k["id"], chave) for _ in range(3))
    )
    assert {r.status_code for r in respostas} == {201}
    assert len({r.json()["id"] for r in respostas}) == 1
    assert (await _capacidade(api, validado))["compromisso_global"] == 100_000 * KZ


async def test_candidaturas_e_desistencias_limitadas_por_hora(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    codigos = []
    for _ in range(11):  # 11 × (candidatar + desistir) = 22 > 20 por hora (a confirmar)
        r = await _candidatar(api, validado, k["id"])
        codigos.append(r.status_code)
        if r.status_code == 201:
            d = await api.delete(f"/api/v1/candidaturas/{r.json()['id']}", headers=cab(validado))
            codigos.append(d.status_code)
    assert codigos[:20] == [201, 204] * 10
    assert codigos[20] == 429


async def test_repetir_o_mesmo_pedido_nao_gasta_a_quota(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    """RNF-11: uma repetição (rede fraca, reenvio do cliente) recebe sempre a resposta original,
    mesmo depois de passar o número de pedidos por hora; nunca 429."""
    k = await _publicada(api, criador, publicador, banco_id)
    chave = uuid.uuid4().hex
    respostas = [await _candidatar(api, validado, k["id"], chave) for _ in range(25)]
    assert {r.status_code for r in respostas} == {201}
    assert len({r.json()["id"] for r in respostas}) == 1


async def test_desistir_duas_vezes_diz_que_ja_terminou(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    c = (await _candidatar(api, validado, k["id"])).json()
    await api.delete(f"/api/v1/candidaturas/{c['id']}", headers=cab(validado))
    r = await api.delete(f"/api/v1/candidaturas/{c['id']}", headers=cab(validado))
    assert (r.status_code, r.json()["code"]) == (409, "ja_terminada")


async def test_cancelar_e_candidatar_em_simultaneo_fica_coerente(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(api, criador, publicador, banco_id)
    cancelar = api.post(
        f"/api/v1/admin/kixikilas/{k['id']}/cancelar",
        headers=cab(criador),
        json={"motivo": "Teste de concorrência."},
    )
    candidatura, cancelamento = await asyncio.gather(_candidatar(api, validado, k["id"]), cancelar)
    assert cancelamento.status_code == 200
    # Seja qual for a ordem, nada fica reservado numa kixikila cancelada.
    assert candidatura.status_code in (201, 409)
    assert (await _capacidade(api, validado))["compromisso_global"] == 0


async def test_bd_garante_autor_da_publicacao_e_dono_da_reserva(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    rascunho = (
        await api.post("/api/v1/admin/kixikilas", headers=cab(criador), json=_nova(banco_id))
    ).json()
    with pytest.raises(IntegrityError, match="ck_kixikila_publicada_com_autor"):
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE kixikila SET estado = 'publicada' WHERE id = :k"),
                {"k": rascunho["id"]},
            )
    k = await _publicada(api, criador, publicador, banco_id)
    c = (await _candidatar(api, validado, k["id"])).json()
    outro = await participante_com_sessao(api, mensageiro, banco_id)
    with pytest.raises(IntegrityError, match="fk_reserva_capacidade_participacao_dono"):
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE reserva_capacidade SET utilizador_id = :u WHERE participacao_id = :p"),
                {"u": outro["id"], "p": c["id"]},
            )


async def test_compromisso_conta_a_participacao_viva_mesmo_com_a_reserva_libertada(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    # Um caminho (S3) que liberte só a reserva não pode baixar G (regra 6.3).
    k = await _publicada(api, criador, publicador, banco_id)
    c = (await _candidatar(api, validado, k["id"])).json()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE reserva_capacidade SET estado = 'libertada' WHERE participacao_id = :p"),
            {"p": c["id"]},
        )
    assert (await _capacidade(api, validado))["compromisso_global"] == 100_000 * KZ


# --- S4: faixas de contribuição e D-salário do banco criador (regras 6.2 e 6.3) -----------------


async def test_criacao_valida_a_faixa_e_copia_o_dia_de_salarios(
    api: httpx.AsyncClient, criador: dict[str, str], banco_id: uuid.UUID
) -> None:
    for nivel, valor in (("terciario", 100_001), ("secundario", 100_000), ("primario", 2_000_001)):
        r = await api.post(
            "/api/v1/admin/kixikilas",
            headers=cab(criador),
            json=_nova(banco_id, nivel=nivel, contribuicao_mensal=valor * KZ),
        )
        assert (r.status_code, r.json()["code"]) == (422, "contribuicao_fora_da_faixa"), nivel
    # O operador já não escolhe o dia: um `dia_liquidacao` enviado é ignorado.
    r = await api.post(
        "/api/v1/admin/kixikilas",
        headers=cab(criador),
        json={
            **_nova(banco_id, nivel="secundario", contribuicao_mensal=100_001 * KZ),
            "dia_liquidacao": 3,
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["dia_salario"] == 25  # o do banco criador (fixture `banco_id`)


# --- RNF-16: mercado por páginas (pós-S6) -------------------------------------------------------


async def _pagina(api: httpx.AsyncClient, quem: dict[str, Any], **params: Any) -> httpx.Response:
    return await api.get("/api/v1/kixikilas", headers=cab(quem), params=params)


async def test_rnf16_mercado_por_paginas_com_cursor(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    """Páginas de `limite`, sem repetir nem saltar, pela ordem (data de início, id)."""
    inicios = [_inicio(hoje_luanda(), meses) for meses in (4, 3, 3, 5, 3)]
    criadas = [
        await _publicada(api, criador, publicador, banco_id, data_inicio=d.isoformat())
        for d in inicios
    ]
    vistas: list[dict[str, Any]] = []
    cursor = None
    paginas = 0
    while True:
        r = await _pagina(
            api, validado, banco=str(banco_id), limite=2, **({"cursor": cursor} if cursor else {})
        )
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert set(corpo) == {"itens", "proximo_cursor"}
        vistas += corpo["itens"]
        paginas += 1
        cursor = corpo["proximo_cursor"]
        if cursor is None:
            break
        assert len(corpo["itens"]) == 2  # páginas cheias até à última
    assert paginas == 3
    assert sorted(i["id"] for i in vistas) == sorted(k["id"] for k in criadas)
    chaves = [(i["data_inicio"], i["id"]) for i in vistas]
    assert chaves == sorted(chaves)


async def test_rnf16_filtro_de_compativeis_antes_de_paginar(
    api: httpx.AsyncClient,
    criador: dict[str, str],
    publicador: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    """As incompatíveis vêm primeiro na ordem: com o filtro em Python depois da consulta, a
    1.ª página vinha vazia. Agora vem cheia com as compatíveis."""
    for _ in range(3):  # 400.000 > 40% × 850.000: incompatíveis
        await _publicada(
            api, criador, publicador, banco_id, nivel="secundario", contribuicao_mensal=400_000 * KZ
        )
    boas = [await _publicada(api, criador, publicador, banco_id) for _ in range(2)]
    r = await _pagina(api, validado, banco=str(banco_id), compativeis=True, limite=2)
    assert r.status_code == 200, r.text
    assert {i["id"] for i in r.json()["itens"]} == {k["id"] for k in boas}
    assert all(i["compativel"] for i in r.json()["itens"])
    assert r.json()["proximo_cursor"] is None
    # Filtro por nível também na consulta.
    r = await _pagina(api, validado, banco=str(banco_id), nivel="secundario")
    assert len(r.json()["itens"]) == 3


async def test_rnf16_cheia_so_aparece_a_quem_la_esta(
    api: httpx.AsyncClient,
    mensageiro: MensageiroMemoria,
    criador: dict[str, str],
    publicador: dict[str, str],
    analista: dict[str, str],
    validado: dict[str, Any],
    banco_id: uuid.UUID,
) -> None:
    k = await _publicada(
        api, criador, publicador, banco_id, participantes=2, contribuicao_mensal=10_000 * KZ
    )
    outro = await participante_com_sessao(api, mensageiro, banco_id)
    await validar(api, analista, outro)
    assert (await _candidatar(api, validado, k["id"], preferencias=[1])).status_code == 201
    assert (await _candidatar(api, outro, k["id"], preferencias=[2])).status_code == 201
    terceiro = await participante_com_sessao(api, mensageiro, banco_id)
    await validar(api, analista, terceiro)
    assert k["id"] not in {i["id"] for i in await _mercado(api, terceiro, banco=str(banco_id))}
    [minha] = [i for i in await _mercado(api, validado, banco=str(banco_id)) if i["id"] == k["id"]]
    assert minha["vagas"] == 0 and minha["minha_candidatura"]


@pytest.mark.parametrize(
    "cursor",
    [
        "lixo",
        "a.b",
        codificar("mercado", ["2027-01-01", str(uuid.UUID(int=1))]) + "x",
        codificar("movimentos", ["2027-01-01", str(uuid.UUID(int=1))]),
        codificar("mercado", ["2027-01-01"]),
        codificar("mercado", ["2027-01-01' OR 1=1 --", str(uuid.UUID(int=1))]),
    ],
    ids=["lixo", "sem-base64", "assinatura", "outro-contexto", "valores-a-menos", "injecao"],
)
async def test_rnf16_cursor_alterado_e_recusado(
    api: httpx.AsyncClient, validado: dict[str, Any], cursor: str
) -> None:
    r = await _pagina(api, validado, cursor=cursor)
    assert (r.status_code, r.json()["code"]) == (400, "cursor_invalido")


@pytest.mark.parametrize("limite", [0, 101])
async def test_rnf16_limite_entre_1_e_100(
    api: httpx.AsyncClient, validado: dict[str, Any], limite: int
) -> None:
    assert (await _pagina(api, validado, limite=limite)).status_code == 422


def _inicio(hoje: date, meses: int) -> date:
    """Dia 1 daqui a `meses` meses (com folga para o primeiro D−5, como no O03)."""
    mes = hoje.month - 1 + meses
    return date(hoje.year + mes // 12, mes % 12 + 1, 1)
