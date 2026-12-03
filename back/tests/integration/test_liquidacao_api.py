"""CLKC: reconciliação, exceções, quatro olhos e portal do banco (S4).

TC-09 (reimportação), TC-10 (ficheiro inválido, lado do backend), TC-11 (contribuição em
falta), TC-12 (quatro olhos e step-up), TC-17 (isolamento entre bancos, B07/B08), regra 6.5
(incumprimento reportado pelo banco). Cada teste tem a sua BD (os jobs tratam todos os
ciclos devidos).
"""

import logging
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pyotp
import pytest
from apoio import (
    KZ,
    GatewaySimulado,
    cab,
    candidatar,
    correr,
    criar_banco,
    extrato_que_confere,
    kixikila_ativa,
    kixikila_publicada,
    operador,
    sessoes,
)
from apoio import mercado as mercado_da_api
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.fila import FilaMemoria
from kixi.core.security import Papel
from kixi.modules.liquidacao import clkc
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.liquidacao.models import Ciclo, Contribuicao, Excecao, Lote
from kixi.modules.mercado import service as mercado
from kixi.modules.notificacoes.service import MensageiroMemoria
from kixi.modules.razao.models import TransacaoRazao

pytestmark = pytest.mark.integration


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado


@pytest.fixture
async def cenario(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> dict[str, Any]:
    """Banco A (criador e custódia) e banco B, uma kixikila ativa com um participante de
    cada (100.000 Kz) e o primeiro ciclo."""
    a = await criar_banco(engine, custodia=True, nome="Banco A")
    b = await criar_banco(engine, nome="Banco B")
    ativa = await kixikila_ativa(
        api, engine, mensageiro, banco_criador=a["id"], bancos=[a["id"], b["id"]]
    )
    async with sessoes(engine)() as s:
        ciclos = await liquidacao.ciclos_da_kixikila(s, uuid.UUID(ativa["kixikila"]["id"]))
    return {**ativa, "a": a, "b": b, "ciclo": ciclos[0], "ciclos": ciclos}


async def _transacoes(engine: AsyncEngine) -> int:
    async with sessoes(engine)() as s:
        return int(await s.scalar(select(func.count()).select_from(TransacaoRazao)) or 0)


async def _cobrar(
    engine: AsyncEngine, fila: FilaMemoria, gateway: GatewaySimulado, ciclo: Ciclo
) -> dict[str, dict[str, Any]]:
    """D−5 e envio: devolve os lotes por código do banco."""
    await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    lotes = {lote["banco"]: lote for lote in gateway.novos_lotes()}
    for lote in lotes.values():
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
    return lotes


async def _excecoes(engine: AsyncEngine, tipo: str) -> list[Excecao]:
    async with sessoes(engine)() as s:
        return list((await s.scalars(select(Excecao).where(Excecao.tipo == tipo))).all())


async def _estado(engine: AsyncEngine, ciclo_id: uuid.UUID) -> tuple[str, str]:
    async with sessoes(engine)() as s:
        ciclo = await s.get(Ciclo, ciclo_id)
        assert ciclo is not None
        return ciclo.estado, (await mercado.obter(s, ciclo.kixikila_id)).estado


# --- TC-09 e TC-10 ------------------------------------------------------------------------------


async def test_tc09_retorno_reimportado_nao_lanca_outra_vez(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    gateway = GatewaySimulado(fila)
    lotes = await _cobrar(engine, fila, gateway, cenario["ciclo"])
    lote_a = lotes[cenario["a"]["codigo"]]
    # registar_envio repetido (acks_late): nada muda.
    await correr(engine, liquidacao.registar_envio, gateway.envio(lote_a))
    async with sessoes(engine)() as s:
        assert (await s.get(Lote, uuid.UUID(lote_a["lote_id"]))).estado == "enviado"  # type: ignore[union-attr]

    retorno = gateway.retorno(lote_a["banco"], gateway.executados(lote_a))
    primeiro = await correr(engine, liquidacao.importar_retorno, retorno)
    assert (primeiro.executados, primeiro.ja_importado) == (1, False)
    antes = await _transacoes(engine)
    # O mesmo ficheiro (mesmo SHA-256): nenhum efeito.
    assert (await correr(engine, liquidacao.importar_retorno, retorno)).ja_importado
    # Um ficheiro novo com referências já reconciliadas: também nenhum efeito.
    outro = await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(lote_a["banco"], gateway.executados(lote_a)),
    )
    assert (outro.executados, outro.ignorados, outro.excecoes) == (0, 1, 0)
    assert await _transacoes(engine) == antes
    assert (await _estado(engine, cenario["ciclo"].id))[0] == "em_cobranca"

    lote_b = lotes[cenario["b"]["codigo"]]
    await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(lote_b["banco"], gateway.executados(lote_b)),
    )
    assert await _estado(engine, cenario["ciclo"].id) == ("reconciliado", "ativa")
    async with sessoes(engine)() as s:
        lotes_bd = list((await s.scalars(select(Lote))).all())
    assert {lote.estado for lote in lotes_bd} == {"concluido"}


async def test_tc10_ficheiro_invalido_abre_excecao_e_nao_reconcilia(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    gateway = GatewaySimulado(fila)
    lotes = await _cobrar(engine, fila, gateway, cenario["ciclo"])
    lote_a = lotes[cenario["a"]["codigo"]]
    resultado = await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(lote_a["banco"], [], lote_id=lote_a["lote_id"], valido=False),
    )
    assert (resultado.valido, resultado.excecoes) == (False, 1)
    [excecao] = await _excecoes(engine, "ficheiro_rejeitado")
    assert (excecao.banco_id, excecao.detalhe) == (cenario["a"]["id"], "assinatura_invalida")
    assert await _transacoes(engine) == 0
    async with sessoes(engine)() as s:
        estados = set((await s.scalars(select(Contribuicao.estado))).all())
    assert estados == {"pendente"}

    # Uma referência desconhecida, de outro banco, ou um valor diferente: exceção, sem lançar.
    [registo] = gateway.executados(lote_a)
    resultado = await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(
            lote_a["banco"],
            [
                {**registo, "referencia": "KXDESCONHECIDA"},
                {**registo, "valor": registo["valor"] - 1},
                *gateway.executados(lotes[cenario["b"]["codigo"]]),
            ],
        ),
    )
    assert (resultado.executados, resultado.excecoes) == (0, 3)
    assert len(await _excecoes(engine, "referencia_desconhecida")) == 2
    assert len(await _excecoes(engine, "valor_divergente")) == 1
    assert await _transacoes(engine) == 0


async def test_envio_falhado_rejeita_o_lote_e_volta_a_cobrar(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    gateway = GatewaySimulado(fila)
    ciclo = cenario["ciclo"]
    await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    lotes = gateway.novos_lotes()
    lote_a = next(lote for lote in lotes if lote["banco"] == cenario["a"]["codigo"])
    await correr(engine, liquidacao.registar_envio, gateway.envio(lote_a, ok=False))
    [excecao] = await _excecoes(engine, "envio_falhado")
    assert excecao.banco_id == cenario["a"]["id"]
    async with sessoes(engine)() as s:
        assert (await s.get(Lote, uuid.UUID(lote_a["lote_id"]))).estado == "rejeitado"  # type: ignore[union-attr]
    # O job seguinte volta a instruir a contribuição, com uma referência nova. É uma
    # recobrança (M2): fica por aprovar e não sai sozinha.
    resultado = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    assert resultado.contribuicoes == 1 and resultado.enviados == 0
    assert gateway.novos_lotes() == []
    [retido] = await _excecoes(engine, "cobranca_fora_do_padrao")
    assert retido.detalhe == "recobranca"
    # Reexecutar com a recobrança já instruída (por aprovar) não instrui outra vez: o ciclo
    # salta-se logo na leitura em conjunto (`_ciclos_por_recobrar`).
    de_novo = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    assert (de_novo.contribuicoes, de_novo.lotes) == (0, [])
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    await correr(
        engine, clkc.aprovar_lote, fila, retido.lote_id, uuid.UUID(financeiro["id"]), "chave-1234"
    )
    [novo] = gateway.novos_lotes()
    assert novo["banco"] == cenario["a"]["codigo"]
    assert novo["registos"][0]["referencia"] != lote_a["registos"][0]["referencia"]


# --- TC-11: contribuição em falta em D0 -----------------------------------------------------------


async def test_tc11_contribuicao_em_falta_suspende_e_o_credito_tardio_retoma(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    fila: FilaMemoria,
    mensageiro: MensageiroMemoria,
    cenario: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    gateway = GatewaySimulado(fila)
    ciclo = cenario["ciclo"]
    lotes = await _cobrar(engine, fila, gateway, ciclo)
    lote_a, lote_b = lotes[cenario["a"]["codigo"]], lotes[cenario["b"]["codigo"]]
    await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(lote_a["banco"], gateway.executados(lote_a)),
    )
    caplog.set_level(logging.WARNING, logger="kixi.clkc")
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    assert (d0.liquidados, d0.suspensos, d0.lote_pagamentos) == (0, 1, None)
    assert await _estado(engine, ciclo.id) == ("suspenso", "suspensa")
    [falta] = await _excecoes(engine, "contribuicao_em_falta")
    assert (falta.banco_id, falta.estado) == (cenario["b"]["id"], "aberta")  # contra o banco
    # O alerta (por agora, um log sem dados pessoais; TODO(RF-NOT)).
    [registo] = [r for r in caplog.records if r.message == "ciclo_suspenso"]
    assert registo.em_falta == 1  # type: ignore[attr-defined]
    assert ativa_nome(cenario) not in caplog.text
    # Repetir o D0 não abre outra exceção nem paga.
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    assert (d0.suspensos, d0.lote_pagamentos) == (0, None)

    # Visível no backoffice e no portal do banco B.
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    r = await api.get("/api/v1/admin/excecoes", headers=cab(financeiro))
    assert [e["tipo"] for e in r.json()] == ["contribuicao_em_falta"]
    analista_b = cenario["analistas"][cenario["b"]["id"]]
    r = await api.get(f"/api/v1/banco/ciclos/{ciclo.id}", headers=cab(analista_b))
    assert r.status_code == 200, r.text
    [contribuicao] = r.json()["contribuicoes"]
    assert contribuicao["estado"] == "pendente" and contribuicao["referencia"].startswith("KX")
    assert [e["tipo"] for e in contribuicao["excecoes"]] == ["contribuicao_em_falta"]

    # Regra 6.5: o banco B reporta o incumprimento do cliente: novas candidaturas bloqueadas.
    supervisor_b = await operador(engine, Papel.BANCO_SUPERVISOR, cenario["b"]["id"])
    supervisor_a = await operador(engine, Papel.BANCO_SUPERVISOR, cenario["a"]["id"])
    url = f"/api/v1/banco/contribuicoes/{contribuicao['contribuicao_id']}/incumprimento"
    chave = {"Idempotency-Key": uuid.uuid4().hex}
    assert (await api.post(url, headers={**cab(supervisor_a), **chave})).status_code == 404
    assert (await api.post(url, headers={**cab(analista_b), **chave})).status_code == 403
    r = await api.post(url, headers={**cab(supervisor_b), **chave})
    assert r.status_code == 200 and r.json()["excecao"]["tipo"] == "incumprimento_reportado"
    cliente_b = cenario["participantes"][1]
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    outra = await kixikila_publicada(
        api, criador, publicador, cenario["a"]["id"], contribuicao_mensal=10_000 * KZ
    )
    r = await candidatar(api, cliente_b, outra["id"])
    assert (r.status_code, r.json()["code"]) == (403, "incumprimento_reportado")
    mercado_b = await mercado_da_api(api, cliente_b)
    assert {k["motivo_bloqueio"] for k in mercado_b if k["id"] == outra["id"]} == {
        "incumprimento_reportado"
    }

    # O crédito chega num retorno posterior: exceção resolvida, ciclo e kixikila retomam.
    await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(lote_b["banco"], gateway.executados(lote_b)),
    )
    falta_depois = next(
        e for e in await _excecoes(engine, "contribuicao_em_falta") if e.id == falta.id
    )
    assert (falta_depois.estado, falta_depois.resolucao_automatica) == ("resolvida", True)
    assert await _estado(engine, ciclo.id) == ("reconciliado", "ativa")
    # O pagamento sai no job do dia útil seguinte.
    seguinte = liquidacao.somar_dias_uteis(ciclo.data_liquidacao, 1)
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, seguinte)
    assert d0.liquidados == 1 and d0.lote_pagamentos is not None
    r = await api.get(f"/api/v1/admin/excecoes/{falta.id}", headers=cab(financeiro))
    assert [e["evento"] for e in r.json()["cronologia"]] == ["aberta", "resolvida_auto"]


def ativa_nome(cenario: dict[str, Any]) -> str:
    return str(cenario["participantes"][1]["nome_completo"])


# --- TC-12: quatro olhos e step-up ----------------------------------------------------------------


def _codigo(segredo: str, passos_a_frente: int = 0) -> str:
    return str(pyotp.TOTP(segredo).at(time.time() + 30 * passos_a_frente))


async def _ate_ao_d0(
    engine: AsyncEngine, fila: FilaMemoria, gateway: GatewaySimulado, ciclo: Ciclo
) -> uuid.UUID:
    for lote in (await _cobrar(engine, fila, gateway, ciclo)).values():
        await correr(
            engine,
            liquidacao.importar_retorno,
            gateway.retorno(lote["banco"], gateway.executados(lote)),
        )
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    assert d0.lote_pagamentos is not None
    return d0.lote_pagamentos  # type: ignore[no-any-return]


async def test_tc12_quatro_olhos_totp_e_nada_sai_sem_aprovacao(
    api: httpx.AsyncClient, engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    gateway = GatewaySimulado(fila)
    ciclo = cenario["ciclo"]
    lote_id = await _ate_ao_d0(engine, fila, gateway, ciclo)
    assert gateway.novos_lotes() == []  # o pagamento por aprovar não foi para a fila
    f1 = await operador(engine, Papel.KIXI_FINANCEIRO)
    f2 = await operador(engine, Papel.KIXI_FINANCEIRO)
    participante = cenario["participantes"][0]
    url = f"/api/v1/admin/lotes/{lote_id}"

    assert (await api.get("/api/v1/admin/lotes", headers=cab(participante))).status_code == 403
    lista = (
        await api.get("/api/v1/admin/lotes", headers=cab(f1), params={"estado": "gerado"})
    ).json()
    [linha] = lista
    assert (linha["id"], linha["tipo"], linha["pode_aprovar"]) == (
        str(lote_id),
        "pagamentos",
        True,
    )
    detalhe = (await api.get(url, headers=cab(f1))).json()
    [instrucao] = detalhe["instrucoes"]
    assert "•" in instrucao["conta_mascarada"] and detalhe["razao"]["confere"] is True
    assert instrucao["saldo_razao"] == 198_000 * KZ

    def aprovar(quem: dict[str, Any], codigo: str, chave: str | None = None) -> Any:
        return api.post(
            f"{url}/aprovar",
            headers={**cab(quem), "Idempotency-Key": chave or uuid.uuid4().hex},
            json={"codigo_totp": codigo},
        )

    r = await aprovar(f1, "000000")
    assert (r.status_code, r.json()["code"]) == (400, "codigo_invalido")
    r = await api.post(f"{url}/aprovar", headers=cab(f1), json={"codigo_totp": "123456"})
    assert r.status_code == 422  # sem Idempotency-Key
    assert gateway.novos_lotes() == []
    # A2: sem o extrato do FLG do banco de custódia, não se aprova.
    r = await aprovar(f1, _codigo(f1["totp"]))
    assert (r.status_code, r.json()["code"]) == (409, "extrato_em_falta")
    assert (await api.get(url, headers=cab(f1))).json()["extrato"] is None
    await extrato_que_confere(engine, cenario["a"]["codigo"], ciclo.data_liquidacao)
    extrato = (await api.get(url, headers=cab(f1))).json()["extrato"]
    assert extrato["confere"] is True and extrato["data"] == ciclo.data_liquidacao.isoformat()
    chave = uuid.uuid4().hex
    r = await aprovar(f1, _codigo(f1["totp"], 1), chave)
    assert r.status_code == 200, r.text
    assert r.json()["lote"]["estado"] == "aprovado"
    [enviado] = gateway.novos_lotes()
    assert (enviado["lote_id"], enviado["tipo"]) == (str(lote_id), "pagamentos")
    # O mesmo pedido outra vez devolve o lote (RNF-11), sem gastar outro código.
    r = await aprovar(f1, "000000", chave)
    assert r.status_code == 200 and gateway.novos_lotes() == []
    # O código já usado não serve outra vez (nem para outra aprovação).
    r = await aprovar(f2, "999999")
    assert r.status_code == 400

    # O banco recusa o pagamento: exceção; o valor fica em "A pagar ao participante".
    await correr(engine, liquidacao.registar_envio, gateway.envio(enviado))
    [registo] = enviado["registos"]
    await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(
            enviado["banco"],
            [{**registo, "estado": "recusado", "motivo": "AC04"}],
        ),
    )
    [falhado] = await _excecoes(engine, "pagamento_falhado")
    assert falhado.banco_id == cenario["a"]["id"]
    # F2 resolve: gera um lote novo, gerado por F2. F2 não o pode aprovar (quatro olhos).
    r = await api.post(
        f"/api/v1/admin/excecoes/{falhado.id}/resolver",
        headers={**cab(f2), "Idempotency-Key": uuid.uuid4().hex},
        json={"nota": "Conta corrigida pelo banco; reemitir."},
    )
    assert r.status_code == 200, r.text
    assert [e["evento"] for e in r.json()["cronologia"]] == ["aberta", "resolvida"]
    async with sessoes(engine)() as s:
        novo = await s.scalar(select(Lote).where(Lote.estado == "gerado"))
    assert novo is not None and str(novo.gerado_por_operador_id) == f2["id"]
    url = f"/api/v1/admin/lotes/{novo.id}"
    r = await aprovar(f2, _codigo(f2["totp"]))
    assert (r.status_code, r.json()["code"]) == (403, "quatro_olhos")
    lista = (await api.get("/api/v1/admin/lotes", headers=cab(f2))).json()
    assert {x["id"]: x["pode_aprovar"] for x in lista}[str(novo.id)] is False
    # A BD também o recusa.
    with pytest.raises(IntegrityError, match="quatro_olhos"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE lote SET estado = 'aprovado', aprovado_por = gerado_por_operador_id,"
                    " aprovado_em = now() WHERE id = :l"
                ),
                {"l": novo.id},
            )
    # F1 recusa (com motivo): o job do D0 seguinte gera outro, com referências novas.
    r = await api.post(
        f"{url}/recusar", headers={**cab(f1), "Idempotency-Key": uuid.uuid4().hex}, json={}
    )
    assert r.status_code == 422
    r = await api.post(
        f"{url}/recusar",
        headers={**cab(f1), "Idempotency-Key": uuid.uuid4().hex},
        json={"motivo": "Confirmar o IBAN com o banco."},
    )
    assert r.status_code == 200 and r.json()["lote"]["estado"] == "recusado"
    seguinte = liquidacao.somar_dias_uteis(ciclo.data_liquidacao, 1)
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, seguinte)
    assert (d0.pagamentos_regenerados, d0.liquidados) == (1, 0)
    url = f"/api/v1/admin/lotes/{d0.lote_pagamentos}"
    await extrato_que_confere(engine, cenario["a"]["codigo"], seguinte)
    r = await aprovar(f2, _codigo(f2["totp"], 1))  # gerado por um job: basta um Financeiro
    assert r.status_code == 200, r.text
    [reemitido] = gateway.novos_lotes()
    assert reemitido["registos"][0]["referencia"] not in {
        registo["referencia"],
        *(i["referencia"] for i in detalhe["instrucoes"]),
    }

    painel = (await api.get("/api/v1/admin/painel", headers=cab(f1))).json()
    assert painel["balancete"]["equilibrado"] is True
    assert painel["lotes_por_aprovar"] == 0


# --- TC-17: o banco só vê os seus clientes (B02, B07, B08) ----------------------------------------


async def test_tc17_banco_nao_ve_ciclos_so_de_outro_banco(
    api: httpx.AsyncClient, engine: AsyncEngine, fila: FilaMemoria, mensageiro: MensageiroMemoria
) -> None:
    a = await criar_banco(engine, custodia=True, nome="Banco A")
    b = await criar_banco(engine, nome="Banco B")
    # Criada pelo banco A, mas só com clientes do banco B.
    ativa = await kixikila_ativa(
        api, engine, mensageiro, banco_criador=a["id"], bancos=[b["id"], b["id"]]
    )
    async with sessoes(engine)() as s:
        [ciclo, _] = await liquidacao.ciclos_da_kixikila(s, uuid.UUID(ativa["kixikila"]["id"]))
    await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    analista_a = await operador(engine, Papel.BANCO_ANALISTA, a["id"])
    analista_b = ativa["analistas"][b["id"]]

    r = await api.get(f"/api/v1/banco/ciclos/{ciclo.id}", headers=cab(analista_a))
    assert r.status_code == 404
    assert (await api.get("/api/v1/banco/ciclos", headers=cab(analista_a))).json()["ciclos"] == []
    r = await api.get(f"/api/v1/banco/ciclos/{ciclo.id}", headers=cab(analista_b))
    assert r.status_code == 200
    contribuicoes = r.json()["contribuicoes"]
    assert len(contribuicoes) == 2 and {c["valor"] for c in contribuicoes} == {100_000 * KZ}
    supervisor_a = await operador(engine, Papel.BANCO_SUPERVISOR, a["id"])
    r = await api.post(
        f"/api/v1/banco/contribuicoes/{contribuicoes[0]['contribuicao_id']}/incumprimento",
        headers={**cab(supervisor_a), "Idempotency-Key": uuid.uuid4().hex},
    )
    assert r.status_code == 404

    b07 = (await api.get("/api/v1/banco/ciclos", headers=cab(analista_b))).json()
    assert [c["ciclo_id"] for c in b07["ciclos"]][:1] == [str(ciclo.id)]
    assert b07["ciclos"][0]["clientes"] == 2 and b07["kpis"]["proximo_d0"] is not None
    painel = (await api.get("/api/v1/banco/painel", headers=cab(analista_b))).json()
    assert painel["proximo_ciclo"]["ciclo_id"] == str(ciclo.id)
    assert painel["proximo_ciclo"]["contribuicoes"] == 2
    painel_a = (await api.get("/api/v1/banco/painel", headers=cab(analista_a))).json()
    assert painel_a["proximo_ciclo"] is None
    assert painel_a["contribuicoes_mes"]["total"] == 0


# --- Migração 0007: regras que a BD garante -------------------------------------------------------


async def test_bd_protege_instrucoes_lotes_e_estados(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    gateway = GatewaySimulado(fila)
    lotes = await _cobrar(engine, fila, gateway, cenario["ciclo"])
    lote = lotes[cenario["a"]["codigo"]]
    parametros = {"l": lote["lote_id"], "c": cenario["ciclo"].id}
    for sql, erro in (
        ("UPDATE instrucao SET valor = valor + 1 WHERE lote_id = :l", "imutáveis"),
        ("UPDATE instrucao SET referencia = 'KXOUTRA' WHERE lote_id = :l", "imutáveis"),
        ("UPDATE instrucao SET estado = 'pendente' WHERE lote_id = :l", "o estado não passa"),
        ("DELETE FROM instrucao WHERE lote_id = :l", "não se apaga"),
        ("UPDATE lote SET total = total + 1 WHERE id = :l", "imutáveis"),
        ("UPDATE lote SET estado = 'gerado' WHERE id = :l", "o estado não passa"),
        ("UPDATE ciclo SET estado = 'agendado' WHERE id = :c", "o estado não passa"),
        ("UPDATE contribuicao SET valor = 1 WHERE ciclo_id = :c", "imutáveis"),
        ("DELETE FROM ficheiro_bancario", "só de acrescento"),
        ("TRUNCATE lote CASCADE", "só de acrescento"),
    ):
        with pytest.raises(DBAPIError, match=erro):
            async with engine.begin() as conn:
                await conn.execute(text(sql), parametros)
    # Uma instrução acrescentada a um lote fechado: o total deixa de bater e o COMMIT falha.
    with pytest.raises(DBAPIError, match="instruções que somam"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO instrucao (id, lote_id, tipo, finalidade, valor, destino,"
                    " conta_bancaria_id, ciclo_id, contribuicao_id, referencia, chave, estado,"
                    " criado_em, atualizado_em)"
                    " SELECT :id, lote_id, tipo, finalidade, valor, destino, conta_bancaria_id,"
                    " ciclo_id, contribuicao_id, 'KXEXTRA', 'extra', 'pendente', now(), now()"
                    " FROM instrucao WHERE lote_id = :l LIMIT 1"
                ),
                {"id": uuid.uuid4(), "l": lote["lote_id"]},
            )
