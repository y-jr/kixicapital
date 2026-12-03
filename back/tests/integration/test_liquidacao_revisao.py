"""Correções da revisão de segurança do S4 (contrato da fila v1.1), uma por achado.

A1 envio incerto e recibos inesperados; mensagens recusadas; A2 extrato do FLG; M2 cobrança
fora do padrão e conta do mandato; M3 contas de destino; L3 idempotência e quatro olhos;
L4 cabeçalho do retorno; L6 painel com a verificação guardada. Cada teste tem a sua BD.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pyotp
import pytest
from apoio import (
    GatewaySimulado,
    cab,
    correr,
    criar_banco,
    extrato_que_confere,
    kixikila_ativa,
    operador,
    sessoes,
)
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.cifra import cifrar, hash_pesquisa
from kixi.core.db import uuid7
from kixi.core.envelope import selar
from kixi.core.fila import FilaMemoria
from kixi.core.security import Papel
from kixi.modules.liquidacao import clkc
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.liquidacao.models import Ciclo, Excecao, Lote
from kixi.modules.notificacoes.service import MensageiroMemoria
from kixi.modules.parametros.domain import ParametrosLiquidacao
from kixi.modules.razao.models import TransacaoRazao

pytestmark = pytest.mark.integration


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado


@pytest.fixture
async def cenario(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> dict[str, Any]:
    a = await criar_banco(engine, custodia=True, nome="Banco A")
    b = await criar_banco(engine, nome="Banco B")
    ativa = await kixikila_ativa(
        api, engine, mensageiro, banco_criador=a["id"], bancos=[a["id"], b["id"]]
    )
    async with sessoes(engine)() as s:
        ciclos = await liquidacao.ciclos_da_kixikila(s, uuid.UUID(ativa["kixikila"]["id"]))
    return {**ativa, "a": a, "b": b, "ciclo": ciclos[0]}


async def _excecoes(engine: AsyncEngine, tipo: str) -> list[Excecao]:
    async with sessoes(engine)() as s:
        return list((await s.scalars(select(Excecao).where(Excecao.tipo == tipo))).all())


async def _lote(engine: AsyncEngine, lote_id: Any) -> Lote:
    async with sessoes(engine)() as s:
        lote = await s.get(Lote, uuid.UUID(str(lote_id)))
        assert lote is not None
        return lote


async def _cobrar(
    engine: AsyncEngine, fila: FilaMemoria, gateway: GatewaySimulado, ciclo: Ciclo
) -> dict[str, dict[str, Any]]:
    await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    return {lote["banco"]: lote for lote in gateway.novos_lotes()}


def _resolver(api: httpx.AsyncClient, quem: dict[str, Any], excecao: Any, **corpo: Any) -> Any:
    chave = corpo.pop("chave", None) or uuid.uuid4().hex
    return api.post(
        f"/api/v1/admin/excecoes/{excecao}/resolver",
        headers={**cab(quem), "Idempotency-Key": chave},
        json={"nota": "Confirmado com o banco por telefone.", **corpo},
    )


# --- A1: envio incerto, recibos inesperados e mensagens recusadas ----------------------------


async def test_a1_envio_incerto_nao_regenera_ate_um_financeiro_decidir(
    api: httpx.AsyncClient, engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    gateway = GatewaySimulado(fila)
    ciclo = cenario["ciclo"]
    lotes = await _cobrar(engine, fila, gateway, ciclo)
    lote_a, lote_b = lotes[cenario["a"]["codigo"]], lotes[cenario["b"]["codigo"]]
    await correr(engine, liquidacao.registar_envio, gateway.envio(lote_a, resultado="incerto"))
    # Um `ok: false` sem `resultado` (contrato v1) também conta como incerto.
    sem_resultado = gateway.envio(lote_b, resultado="falhado")
    from kixi.core.envelope import abrir

    dados = abrir("registar_envio", sem_resultado, "lote_id")
    dados.pop("resultado")
    for chave in ("emitido_em", "expira_em"):
        dados.pop(chave)
    await correr(
        engine, liquidacao.registar_envio, selar("registar_envio", dados["lote_id"], dados)
    )
    assert (await _lote(engine, lote_a["lote_id"])).estado == "envio_incerto"
    assert (await _lote(engine, lote_b["lote_id"])).estado == "envio_incerto"
    incertas = {e.lote_id: e for e in await _excecoes(engine, "envio_incerto")}
    assert set(incertas) == {uuid.UUID(lote_a["lote_id"]), uuid.UUID(lote_b["lote_id"])}

    # Nada se regenera enquanto não se sabe (não há duplo débito).
    resultado = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    assert (resultado.contribuicoes, resultado.lotes) == (0, [])

    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    excecao_a = incertas[uuid.UUID(lote_a["lote_id"])]
    r = await _resolver(api, financeiro, excecao_a.id)
    assert (r.status_code, r.json()["code"]) == (422, "decisao_obrigatoria")
    r = await _resolver(api, financeiro, excecao_a.id, decisao="chegou")
    assert r.status_code == 200, r.text
    assert (await _lote(engine, lote_a["lote_id"])).estado == "enviado"
    excecao_b = incertas[uuid.UUID(lote_b["lote_id"])]
    r = await _resolver(api, financeiro, excecao_b.id, decisao="nao_chegou")
    assert r.status_code == 200 and r.json()["nota_resolucao"].startswith("[nao_chegou]")
    assert (await _lote(engine, lote_b["lote_id"])).estado == "rejeitado"
    # Só agora se gera outro lote para o banco B (recobrança, por aprovar).
    resultado = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    assert resultado.contribuicoes == 1 and resultado.enviados == 0

    # Um recibo para o lote rejeitado não passa despercebido.
    await correr(engine, liquidacao.registar_envio, gateway.envio(lote_b))
    [inesperado] = await _excecoes(engine, "envio_inesperado")
    assert inesperado.lote_id == uuid.UUID(lote_b["lote_id"])
    assert (await _lote(engine, lote_b["lote_id"])).estado == "rejeitado"


async def test_mensagens_recusadas_abrem_excecao_so_com_metadados(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    gateway = GatewaySimulado(fila)
    lote_a = (await _cobrar(engine, fila, gateway, cenario["ciclo"]))[cenario["a"]["codigo"]]
    expirado = selar(
        "registar_envio",
        lote_a["lote_id"],
        {"lote_id": lote_a["lote_id"], "banco": lote_a["banco"], "ok": True},
        agora=datetime.now(UTC) - timedelta(days=8),
    )
    await correr(engine, liquidacao.registar_envio, expirado)
    outra_chave = selar("importar_retorno", "b" * 64, {"sha256": "b" * 64}, b"x" * 32)
    resultado = await correr(engine, liquidacao.importar_retorno, outra_chave)
    assert resultado.valido is False
    recusadas = {e.detalhe for e in await _excecoes(engine, "mensagem_recusada")}
    assert recusadas == {
        f"tarefa=registar_envio;id={lote_a['lote_id']};kid={expirado['kid']};motivo=expirada",
        f"tarefa=importar_retorno;id={'b' * 64};kid={outra_chave['kid']};motivo=kid_desconhecido",
    }
    assert (await _lote(engine, lote_a["lote_id"])).estado == "aprovado"  # sem efeito


# --- A2: o extrato do FLG tem de conferir antes de pagar -------------------------------------


async def test_a2_retorno_executado_falso_nao_chega_para_pagar(
    api: httpx.AsyncClient, engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    """O banco B diz que debitou e creditou o FLG (retorno `executado`), mas o dinheiro não
    chegou: o razão fica reconciliado e liquida, mas o extrato do banco de custódia não
    confere e o pagamento não se aprova."""
    gateway = GatewaySimulado(fila)
    ciclo = cenario["ciclo"]
    lotes = await _cobrar(engine, fila, gateway, ciclo)
    for lote in lotes.values():
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
        await correr(
            engine,
            liquidacao.importar_retorno,
            gateway.retorno(lote["banco"], gateway.executados(lote), lote_id=lote["lote_id"]),
        )
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    assert d0.lote_pagamentos is not None
    contribuicao_b = lotes[cenario["b"]["codigo"]]["registos"][0]["valor"]
    importado = await extrato_que_confere(
        engine, cenario["a"]["codigo"], ciclo.data_liquidacao, diferenca=-contribuicao_b
    )
    assert importado.confere is False
    f1 = await operador(engine, Papel.KIXI_FINANCEIRO)
    url = f"/api/v1/admin/lotes/{d0.lote_pagamentos}"
    extrato = (await api.get(url, headers=cab(f1))).json()["extrato"]
    assert extrato["confere"] is False
    assert extrato["saldo_razao"] - extrato["saldo_final"] == contribuicao_b
    r = await api.post(
        f"{url}/aprovar",
        headers={**cab(f1), "Idempotency-Key": uuid.uuid4().hex},
        json={"codigo_totp": pyotp.TOTP(f1["totp"]).now()},
    )
    assert (r.status_code, r.json()["code"]) == (409, "flg_nao_confere")
    assert gateway.novos_lotes() == []
    balancete = (
        await api.get(
            "/api/v1/admin/razao/balancete",
            headers=cab(f1),
            params={"data": ciclo.data_liquidacao.isoformat()},
        )
    ).json()
    verificacoes = {v["codigo"]: v["ok"] for v in balancete["verificacoes"]}
    assert verificacoes["flg_confere"] is False
    # Um extrato de outro banco que não o de custódia não conta (fica inválido).
    errado = await correr(
        engine,
        liquidacao.importar_extrato,
        GatewaySimulado.extrato(cenario["b"]["codigo"], ciclo.data_liquidacao, 0),
    )
    assert errado.valido is False
    # O mesmo extrato outra vez não tem efeito (idempotente pelo SHA-256).
    repetido = GatewaySimulado.extrato(cenario["a"]["codigo"], ciclo.data_liquidacao, 1)
    await correr(engine, liquidacao.importar_extrato, repetido)
    assert (await correr(engine, liquidacao.importar_extrato, repetido)).ja_importado


# --- M2: cobrança fora do padrão e conta do mandato -------------------------------------------


async def test_m2_cobranca_acima_do_limite_fica_por_aprovar(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    fila: FilaMemoria,
    cenario: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway = GatewaySimulado(fila)
    monkeypatch.setattr(
        clkc, "parametros_liquidacao", lambda: ParametrosLiquidacao(cobranca_max_por_lote=1)
    )
    resultado = await correr(
        engine, liquidacao.gerar_lotes_cobranca, fila, cenario["ciclo"].data_instrucao
    )
    assert (len(resultado.lotes), resultado.enviados) == (2, 0)
    assert gateway.novos_lotes() == []
    retidos = await _excecoes(engine, "cobranca_fora_do_padrao")
    assert {e.detalhe for e in retidos} == {"acima_do_limite_do_lote"}
    f1 = await operador(engine, Papel.KIXI_FINANCEIRO)
    lista = (
        await api.get("/api/v1/admin/lotes", headers=cab(f1), params={"tipo": "contribuicoes"})
    ).json()
    assert {(x["estado"], x["por_aprovar"]) for x in lista} == {("gerado", True)}
    r = await api.post(
        f"/api/v1/admin/lotes/{retidos[0].lote_id}/aprovar",
        headers={**cab(f1), "Idempotency-Key": uuid.uuid4().hex},
        json={"codigo_totp": pyotp.TOTP(f1["totp"]).now()},
    )
    assert r.status_code == 200, r.text  # cobrança: não precisa de extrato
    [enviado] = gateway.novos_lotes()
    assert enviado["lote_id"] == str(retidos[0].lote_id)


async def test_m2_a_cobranca_usa_a_conta_do_mandato(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    """Depois do mandato, o participante muda a conta principal: o débito vai para a conta
    autorizada no mandato, e não para a principal nova."""
    gateway = GatewaySimulado(fila)
    p = cenario["participantes"][0]
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE conta_bancaria SET principal = false WHERE utilizador_id = :u"),
            {"u": p["id"]},
        )
        await conn.execute(
            text(
                "INSERT INTO conta_bancaria (id, utilizador_id, banco_id, numero_cifrado,"
                " numero_hash, principal) VALUES (:id, :u, :b, :n, :h, true)"
            ),
            {
                "id": (conta_id := uuid7()),
                "u": p["id"],
                "b": cenario["a"]["id"],
                "n": cifrar("99990000111122223", "conta_bancaria.numero", id_linha=conta_id),
                "h": hash_pesquisa("99990000111122223", "conta_bancaria.numero"),
            },
        )
        # A conta do mandato é imutável depois de aceite (trigger da 0008).
        with pytest.raises(IntegrityError, match="já foi aceite"):
            async with conn.begin_nested():
                await conn.execute(
                    text("UPDATE participacao SET conta_bancaria_id = NULL WHERE id = :p"),
                    {"p": p["candidatura"]},
                )
    lote_a = (await _cobrar(engine, fila, gateway, cenario["ciclo"]))[cenario["a"]["codigo"]]
    mandato = p["numero_conta"].replace(" ", "").upper().removeprefix("AO06")
    assert [r["conta"] for r in lote_a["registos"]] == [mandato]


# --- M3: contas de destino --------------------------------------------------------------------


async def test_m3_conta_de_destino_em_falta_nao_gera_o_lote(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    fila: FilaMemoria,
    cenario: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway = GatewaySimulado(fila)
    ciclo = cenario["ciclo"]
    for lote in (await _cobrar(engine, fila, gateway, ciclo)).values():
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
        await correr(
            engine,
            liquidacao.importar_retorno,
            gateway.retorno(lote["banco"], gateway.executados(lote)),
        )
    await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    # Só a conta da Kixi e a do banco A estão configuradas.
    contas = {"KIXI": "004000001111111", cenario["a"]["codigo"]: "004000002222222"}
    monkeypatch.setattr(clkc, "_contas_destino", lambda: contas)
    async with sessoes(engine)() as s:
        assert await liquidacao.contas_destino_em_falta(s) == [cenario["b"]["codigo"]]
    ano, mes = ciclo.data_liquidacao.year, ciclo.data_liquidacao.month
    ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    dia = liquidacao.primeiro_dia_util(ano, mes)
    reparticao = await correr(engine, liquidacao.reparticao_mensal, dia)
    [falta] = await _excecoes(engine, "conta_destino_em_falta")
    assert (falta.banco_id, falta.detalhe) == (
        cenario["b"]["id"],
        f"destino={cenario['b']['codigo']}",
    )
    f1 = await operador(engine, Papel.KIXI_FINANCEIRO)
    detalhe = (
        await api.get(f"/api/v1/admin/lotes/{reparticao.lote_comissoes}", headers=cab(f1))
    ).json()
    [comissao] = detalhe["instrucoes"]  # só a do banco A; a do B fica para quando houver conta
    assert (comissao["banco_destino"], comissao["conta_mascarada"]) == ("Banco A", "0040 •••• 2222")
    receita = (
        await api.get(f"/api/v1/admin/lotes/{reparticao.lote_receita}", headers=cab(f1))
    ).json()
    assert (
        receita["instrucoes"][0]["banco_destino"],
        receita["instrucoes"][0]["conta_mascarada"],
    ) == (
        "Kixi Capital",
        "0040 •••• 1111",
    )


# --- L3: idempotência e quatro olhos ----------------------------------------------------------


async def test_l3_idempotencia_e_quatro_olhos_no_desbloqueio(
    api: httpx.AsyncClient, engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    gateway = GatewaySimulado(fila)
    ciclo = cenario["ciclo"]
    await _cobrar(engine, fila, gateway, ciclo)
    supervisor_b = await operador(engine, Papel.BANCO_SUPERVISOR, cenario["b"]["id"])
    analista_b = cenario["analistas"][cenario["b"]["id"]]
    b08 = (await api.get(f"/api/v1/banco/ciclos/{ciclo.id}", headers=cab(analista_b))).json()
    contribuicao = b08["contribuicoes"][0]["contribuicao_id"]
    r = await api.post(
        f"/api/v1/banco/contribuicoes/{contribuicao}/incumprimento",
        headers={**cab(supervisor_b), "Idempotency-Key": uuid.uuid4().hex},
    )
    excecao = r.json()["excecao"]["id"]
    f1 = await operador(engine, Papel.KIXI_FINANCEIRO)
    f2 = await operador(engine, Papel.KIXI_FINANCEIRO)

    chave = uuid.uuid4().hex
    url = f"/api/v1/admin/excecoes/{excecao}/escalar"
    corpo = {"nota": "Pedir ao banco o comprovativo."}
    r1 = await api.post(url, headers={**cab(f1), "Idempotency-Key": chave}, json=corpo)
    r2 = await api.post(url, headers={**cab(f1), "Idempotency-Key": chave}, json=corpo)
    assert (r1.status_code, r2.status_code) == (200, 200) and r1.json() == r2.json()
    r = await api.post(url, headers={**cab(f1), "Idempotency-Key": uuid.uuid4().hex}, json=corpo)
    assert r.status_code == 409
    # Quem escalou não desbloqueia o cliente (quatro olhos).
    r = await _resolver(api, f1, excecao)
    assert (r.status_code, r.json()["code"]) == (403, "quatro_olhos")
    chave = uuid.uuid4().hex
    r1 = await _resolver(api, f2, excecao, chave=chave)
    r2 = await _resolver(api, f2, excecao, chave=chave)
    assert (r1.status_code, r2.status_code) == (200, 200) and r1.json() == r2.json()
    r = await _resolver(api, f2, excecao)
    assert (r.status_code, r.json()["code"]) == (409, "ja_resolvida")
    # A BD também o garante: resolvida por quem a abriu é recusada.
    with pytest.raises(IntegrityError, match="quatro_olhos"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO excecao (id, tipo, estado, chave, utilizador_id, aberta_por,"
                    " resolvida_por, resolvida_em, nota_resolucao, resolucao_automatica,"
                    " criado_em, atualizado_em) SELECT :id, 'incumprimento_reportado',"
                    " 'resolvida', 'teste', utilizador_id, aberta_por, aberta_por, now(), 'x',"
                    " false, now(), now() FROM excecao WHERE id = :e"
                ),
                {"id": uuid7(), "e": excecao},
            )


async def test_l3_recusa_idempotente(
    api: httpx.AsyncClient, engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    gateway = GatewaySimulado(fila)
    ciclo = cenario["ciclo"]
    for lote in (await _cobrar(engine, fila, gateway, ciclo)).values():
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
        await correr(
            engine,
            liquidacao.importar_retorno,
            gateway.retorno(lote["banco"], gateway.executados(lote)),
        )
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    f1 = await operador(engine, Papel.KIXI_FINANCEIRO)
    url = f"/api/v1/admin/lotes/{d0.lote_pagamentos}/recusar"
    chave = uuid.uuid4().hex
    corpo = {"motivo": "Confirmar a conta do beneficiário."}
    r1 = await api.post(url, headers={**cab(f1), "Idempotency-Key": chave}, json=corpo)
    r2 = await api.post(url, headers={**cab(f1), "Idempotency-Key": chave}, json=corpo)
    assert (r1.status_code, r2.status_code) == (200, 200)
    assert r1.json()["lote"] == r2.json()["lote"]
    r = await api.post(url, headers={**cab(f1), "Idempotency-Key": uuid.uuid4().hex}, json=corpo)
    assert (r.status_code, r.json()["code"]) == (409, "ja_recusado")


# --- L4: o cabeçalho do retorno tem de bater com o lote ---------------------------------------


async def test_l4_retorno_com_lote_ou_tipo_divergente_nao_lanca(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    gateway = GatewaySimulado(fila)
    lotes = await _cobrar(engine, fila, gateway, cenario["ciclo"])
    lote_a = lotes[cenario["a"]["codigo"]]
    for lote in lotes.values():
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
    # Os registos do lote A num ficheiro que diz ser de outro lote (de outro banco).
    resultado = await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(
            lote_a["banco"],
            gateway.executados(lote_a),
            lote_id=lotes[cenario["b"]["codigo"]]["lote_id"],
        ),
    )
    assert (resultado.valido, resultado.executados) == (False, 0)
    # O tipo do cabeçalho diferente do do lote.
    from kixi.core.envelope import abrir

    envelope = gateway.retorno(
        lote_a["banco"], gateway.executados(lote_a), lote_id=lote_a["lote_id"]
    )
    dados = abrir("importar_retorno", envelope, "sha256")
    dados["tipo"] = "pagamentos"
    for campo in ("emitido_em", "expira_em"):
        dados.pop(campo)
    resultado = await correr(
        engine, liquidacao.importar_retorno, selar("importar_retorno", dados["sha256"], dados)
    )
    assert (resultado.valido, resultado.executados) == (False, 0)
    detalhes = {e.detalhe for e in await _excecoes(engine, "retorno_divergente")}
    assert detalhes == {"lote_de_outro_banco", "tipo_diferente_do_lote"}
    async with sessoes(engine)() as s:
        assert await s.scalar(select(func.count()).select_from(TransacaoRazao)) == 0
    # Com o cabeçalho certo, reconcilia.
    certo = await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(lote_a["banco"], gateway.executados(lote_a), lote_id=lote_a["lote_id"]),
    )
    assert certo.executados == 1


# --- L6: o painel lê a última verificação guardada --------------------------------------------


async def test_l6_painel_usa_a_verificacao_guardada(
    api: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    f1 = await operador(engine, Papel.KIXI_FINANCEIRO)
    primeiro = (await api.get("/api/v1/admin/painel", headers=cab(f1))).json()
    assert primeiro["balancete"]["equilibrado"] is True  # sem nenhuma, verifica uma vez
    # Um resultado guardado mais recente (como o do job) é o que aparece, sem recalcular.
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO verificacao_razao (id, em, equilibrado, total,"
                " transacoes_desequilibradas, contas_com_natureza_errada, flg_confere)"
                " VALUES (:id, now() + interval '1 minute', false, 7, 1, 0, false)"
            ),
            {"id": uuid7()},
        )
    painel = (await api.get("/api/v1/admin/painel", headers=cab(f1))).json()["balancete"]
    assert (painel["equilibrado"], painel["total"], painel["flg_confere"]) == (False, 7, False)
    # O job guarda o seu resultado.
    async with sessoes(engine)() as s:
        await clkc.verificar_balancete(s)
        await s.commit()
        assert (await clkc.ultima_verificacao(s)) is not None
