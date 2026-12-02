"""Avisos da CLKC (S5, RF-NOT-01, regra 6.5, RF-BAN-03): o pagamento recebido, a
contribuição em falta e a suspensão, as exceções aos operadores e o ficheiro inválido.

Cada aviso fica no outbox (`notificacao`) na transação do evento. Confere-se o evento, o
destinatário e que os parâmetros não levam dados pessoais nem quem falhou.
"""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from apoio import (
    GatewaySimulado,
    correr,
    criar_banco,
    extrato_que_confere,
    kixikila_ativa,
    operador,
    sem_dados_pessoais,
    sessoes,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.fila import FilaMemoria
from kixi.core.security import Papel
from kixi.modules.liquidacao import clkc
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.liquidacao.models import Excecao
from kixi.modules.notificacoes.models import Notificacao
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado


async def _avisos(engine: AsyncEngine, evento: str) -> list[Notificacao]:
    async with sessoes(engine)() as s:
        return list(
            (await s.scalars(select(Notificacao).where(Notificacao.evento == evento))).all()
        )


def _de(avisos: list[Notificacao], utilizador: dict[str, Any]) -> list[Notificacao]:
    return [a for a in avisos if a.utilizador_id == uuid.UUID(utilizador["id"])]


async def _cenario(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> dict[str, Any]:
    a = await criar_banco(engine, custodia=True, nome="Banco A")
    b = await criar_banco(engine, nome="Banco B")
    ativa = await kixikila_ativa(
        api, engine, mensageiro, banco_criador=a["id"], bancos=[a["id"], b["id"]]
    )
    async with sessoes(engine)() as s:
        ciclos = await liquidacao.ciclos_da_kixikila(s, uuid.UUID(ativa["kixikila"]["id"]))
    return {
        **ativa,
        "a": a,
        "b": b,
        "ciclo": ciclos[0],
        "financeiro": await operador(engine, Papel.KIXI_FINANCEIRO),
        "supervisor_a": await operador(engine, Papel.BANCO_SUPERVISOR, a["id"]),
        "supervisor_b": await operador(engine, Papel.BANCO_SUPERVISOR, b["id"]),
    }


async def test_pagamento_confirmado_avisa_o_beneficiario(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    c = await _cenario(api, engine, mensageiro)
    fila = FilaMemoria()
    gateway = GatewaySimulado(fila)
    ciclo = c["ciclo"]
    await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    for lote in gateway.novos_lotes():
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
        await correr(
            engine,
            liquidacao.importar_retorno,
            gateway.retorno(lote["banco"], gateway.executados(lote), lote_id=lote["lote_id"]),
        )
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    assert await _avisos(engine, "pagamento_recebido") == []  # só com o pagamento confirmado
    assert (await extrato_que_confere(engine, c["a"]["codigo"], ciclo.data_liquidacao)).confere
    await correr(
        engine,
        clkc.aprovar_lote,
        fila,
        d0.lote_pagamentos,
        uuid.UUID(c["financeiro"]["id"]),
        uuid.uuid4().hex,
        ator=f"kixi_financeiro:{c['financeiro']['id']}",
    )
    [pagamento] = gateway.novos_lotes()
    await correr(engine, liquidacao.registar_envio, gateway.envio(pagamento))
    retorno = gateway.retorno(
        pagamento["banco"], gateway.executados(pagamento), lote_id=pagamento["lote_id"]
    )
    await correr(engine, liquidacao.importar_retorno, retorno)

    avisos = await _avisos(engine, "pagamento_recebido")
    beneficiario = c["participantes"][0]  # posição 1 recebe no ciclo 1
    assert avisos and _de(avisos, beneficiario) == avisos  # só o beneficiário
    parametros = avisos[0].parametros
    assert (parametros["valor"], parametros["comissao"]) == (19_800_000, 200_000)
    assert parametros["ciclo_id"] == str(ciclo.id)
    assert {a.canal for a in avisos} >= {"sms", "email", "inapp"}
    sem_dados_pessoais(avisos, c["participantes"])


async def test_contribuicao_em_falta_avisa_o_faltoso_os_outros_e_os_operadores(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    c = await _cenario(api, engine, mensageiro)
    pa, pb = c["participantes"]
    fila = FilaMemoria()
    gateway = GatewaySimulado(fila)
    ciclo = c["ciclo"]
    await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    for lote in gateway.novos_lotes():
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
        if lote["banco"] == c["a"]["codigo"]:  # o banco B não credita a contribuição de pb
            retorno = gateway.retorno(
                lote["banco"], gateway.executados(lote), lote_id=lote["lote_id"]
            )
            await correr(engine, liquidacao.importar_retorno, retorno)
    resultado = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    assert resultado.suspensos == 1

    # Regra 6.5: o faltoso recebe a falta; o outro, só a suspensão (sem saber quem falhou).
    falta = await _avisos(engine, "contribuicao_em_falta")
    assert falta and _de(falta, pb) == falta and all(a.obrigatoria for a in falta)
    suspensa = await _avisos(engine, "kixikila_suspensa")
    assert suspensa and _de(suspensa, pa) == suspensa and all(a.obrigatoria for a in suspensa)
    for aviso in suspensa:
        assert pb["id"] not in json.dumps(aviso.parametros)
        assert aviso.parametros["participacao_id"] != falta[0].parametros["participacao_id"]
    sem_dados_pessoais(falta + suspensa, c["participantes"])

    # Os operadores: o Financeiro, o supervisor e o analista do banco B; nunca o banco A.
    async with sessoes(engine)() as s:
        [excecao] = (
            await s.scalars(select(Excecao).where(Excecao.tipo == "contribuicao_em_falta"))
        ).all()
    operadores = [
        a
        for a in await _avisos(engine, "excecao_aberta")
        if a.referencia == f"excecao:{excecao.id}"
    ]
    destinos = {str(a.operador_id) for a in operadores}
    analista_b = c["analistas"][c["b"]["id"]]
    assert {c["financeiro"]["id"], c["supervisor_b"]["id"], analista_b["id"]} <= destinos
    assert c["supervisor_a"]["id"] not in destinos
    assert c["analistas"][c["a"]["id"]]["id"] not in destinos
    assert {a.canal for a in operadores} == {"email"}
    assert all(a.utilizador_id is None for a in operadores)
    assert operadores[0].parametros["tipo"] == "contribuicao_em_falta"
    sem_dados_pessoais(operadores, c["participantes"])

    # Reexecutar o D0 não repete os avisos.
    antes = len(await _avisos(engine, "excecao_aberta"))
    await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    assert len(await _avisos(engine, "excecao_aberta")) == antes


async def test_ficheiro_invalido_e_excecao_com_banco_avisam_os_operadores(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    c = await _cenario(api, engine, mensageiro)
    banco_b = c["b"]["codigo"]

    # RF-BAN-03: retorno inválido → `ficheiro_invalido` ao Financeiro, sem `excecao_aberta`.
    invalido = await correr(
        engine, liquidacao.importar_retorno, GatewaySimulado.retorno(banco_b, [], valido=False)
    )
    avisos = await _avisos(engine, "ficheiro_invalido")
    assert avisos and {str(a.operador_id) for a in avisos} >= {c["financeiro"]["id"]}
    assert c["supervisor_b"]["id"] not in {str(a.operador_id) for a in avisos}
    assert avisos[0].parametros["ficheiro_id"] == str(invalido.ficheiro_id)
    assert avisos[0].parametros["erro"] == "assinatura_invalida"
    assert await _avisos(engine, "excecao_aberta") == []

    # Outra exceção com banco responsável → `excecao_aberta` ao Financeiro e ao supervisor
    # desse banco (não ao analista, nem ao outro banco).
    registo = {"referencia": "KXDESCONHECIDA", "estado": "executado", "valor": 1, "motivo": ""}
    await correr(engine, liquidacao.importar_retorno, GatewaySimulado.retorno(banco_b, [registo]))
    operadores = await _avisos(engine, "excecao_aberta")
    destinos = {str(a.operador_id) for a in operadores}
    assert {c["financeiro"]["id"], c["supervisor_b"]["id"]} <= destinos
    assert c["supervisor_a"]["id"] not in destinos
    assert c["analistas"][c["b"]["id"]]["id"] not in destinos
    assert {a.parametros["tipo"] for a in operadores} == {"referencia_desconhecida"}
    sem_dados_pessoais(avisos + operadores, c["participantes"])


def _retorno_invalido(banco: str, erro: str) -> dict[str, Any]:
    import secrets

    from kixi.core.envelope import selar

    sha = secrets.token_hex(32)
    return selar(
        "importar_retorno",
        sha,
        {
            "banco": banco,
            "nome": "RET.csv.pgp",
            "sha256": sha,
            "caminho_objeto": f"retorno/{banco}/x",
            "recebido_em": "2026-12-05T10:00:00+01:00",
            "valido": False,
            "erro": erro,
            "lote_id": None,
            "registos": [],
        },
    )


async def test_aviso_recusado_nao_desfaz_o_registo_do_ficheiro(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B5 (revisão S5): um código de erro com 9 algarismos vai para o aviso como
    `codigo_omitido`, e um aviso recusado pela minimização (`DadosInvalidos`) não impede o
    registo do ficheiro rejeitado nem a exceção."""
    from kixi.modules.liquidacao.models import FicheiroBancario
    from kixi.modules.notificacoes import service as notificacoes

    c = await _cenario(api, engine, mensageiro)
    banco_b = c["b"]["codigo"]

    resultado = await correr(
        engine, liquidacao.importar_retorno, _retorno_invalido(banco_b, "rejeitado_123456789")
    )
    [aviso, *_] = await _avisos(engine, "ficheiro_invalido")
    assert aviso.parametros["erro"] == "codigo_omitido"
    assert "123456789" not in json.dumps(aviso.parametros)

    # Mesmo que a minimização recuse o aviso, o ficheiro e a exceção ficam.
    async def recusa(*_: Any, **__: Any) -> int:
        raise notificacoes.DadosInvalidos("campo recusado")

    monkeypatch.setattr(notificacoes, "notificar", recusa)
    outro = await correr(
        engine, liquidacao.importar_retorno, _retorno_invalido(banco_b, "assinatura_invalida")
    )
    async with sessoes(engine)() as s:
        ficheiros = {
            f.id: f
            for f in await s.scalars(
                select(FicheiroBancario).where(
                    FicheiroBancario.id.in_([resultado.ficheiro_id, outro.ficheiro_id])
                )
            )
        }
        excecoes = list(
            (await s.scalars(select(Excecao).where(Excecao.ficheiro_id == outro.ficheiro_id))).all()
        )
    assert {f.valido for f in ficheiros.values()} == {False} and len(ficheiros) == 2
    assert [e.tipo for e in excecoes] == ["ficheiro_rejeitado"]
