"""RNF-18: os caminhos de erro da CLKC, como cenários de negócio (cada um com a sua BD).

O que vem de fora (gateway, banco) pode chegar mal formado, fora de ordem ou repetido. Em
todos estes casos nada se lança no razão, nada muda de estado sem razão e fica uma exceção
para uma pessoa ver (RF-LIQ-06, regra 6.5, contrato da fila v1.1):

- recibos do envio (`registar_envio`) inválidos, de outro banco, repetidos com outro
  ficheiro, ou a confirmar um envio incerto;
- extratos do FLG incompletos ou incoerentes (A2);
- retornos com o cabeçalho de outro banco;
- jobs de D0 e da repartição num dia em que não podem agir.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import httpx
import pytest
from apoio import GatewaySimulado, correr, criar_banco, kixikila_ativa, sessoes
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.envelope import abrir, selar
from kixi.core.fila import FilaMemoria
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.liquidacao.models import Ciclo, Excecao, ExtratoFlg, Lote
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


async def _transacoes(engine: AsyncEngine) -> int:
    async with sessoes(engine)() as s:
        return int(await s.scalar(select(func.count()).select_from(TransacaoRazao)) or 0)


async def _lotes_cobrados(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    gateway = GatewaySimulado(fila)
    ciclo: Ciclo = cenario["ciclo"]
    await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
    return {lote["banco"]: lote for lote in gateway.novos_lotes()}


def _recibo(lote: dict[str, Any], **alteracoes: Any) -> dict[str, Any]:
    """Um recibo `registar_envio` com o conteúdo mexido (como chegaria de um gateway com
    defeito), selado com a chave certa."""
    dados = abrir("registar_envio", GatewaySimulado.envio(lote), "lote_id")
    for chave in ("emitido_em", "expira_em"):
        dados.pop(chave)
    dados.update(alteracoes)
    return selar("registar_envio", str(dados.get("lote_id") or lote["lote_id"]), dados)


# --- registar_envio --------------------------------------------------------------------------


async def test_recibos_de_envio_invalidos_ou_inesperados_nao_mudam_o_lote(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    lote = (await _lotes_cobrados(engine, fila, cenario))[cenario["a"]["codigo"]]
    lote_id = lote["lote_id"]

    # O id do lote não é um UUID, ou não é de nenhum lote: mensagem recusada, sem efeito.
    await correr(engine, liquidacao.registar_envio, _recibo(lote, lote_id="nao-e-um-uuid"))
    await correr(engine, liquidacao.registar_envio, _recibo(lote, lote_id=str(uuid.uuid4())))
    # `enviado` sem o SHA-256 do ficheiro: não se sabe o que foi enviado.
    await correr(engine, liquidacao.registar_envio, _recibo(lote, sha256=None))
    motivos = sorted(
        e.detalhe.rsplit("motivo=", 1)[1] for e in await _excecoes(engine, "mensagem_recusada")
    )
    assert motivos == ["conteudo_invalido", "conteudo_invalido", "lote_desconhecido"]
    assert (await _lote(engine, lote_id)).estado == "aprovado"

    # Um recibo com o código de outro banco: não marca o lote como enviado.
    await correr(engine, liquidacao.registar_envio, _recibo(lote, banco=cenario["b"]["codigo"]))
    [inesperado] = await _excecoes(engine, "envio_inesperado")
    assert inesperado.detalhe == "banco_diferente;resultado=enviado"
    assert (await _lote(engine, lote_id)).estado == "aprovado"

    # O recibo certo marca-o; o mesmo recibo outra vez não muda nada (reenvio do gateway).
    certo = _recibo(lote)
    await correr(engine, liquidacao.registar_envio, certo)
    enviado = await _lote(engine, lote_id)
    assert enviado.estado == "enviado" and enviado.ficheiro_id is not None
    await correr(engine, liquidacao.registar_envio, certo)
    assert (await _lote(engine, lote_id)).ficheiro_id == enviado.ficheiro_id
    assert len(await _excecoes(engine, "envio_inesperado")) == 1
    # Outro ficheiro para o mesmo lote já enviado: pode ser um envio em duplicado ao banco.
    await correr(engine, liquidacao.registar_envio, _recibo(lote, sha256="e" * 64))
    detalhes = sorted(e.detalhe for e in await _excecoes(engine, "envio_inesperado"))
    assert detalhes == ["banco_diferente;resultado=enviado", "lote_ja_enviado;resultado=enviado"]
    assert (await _lote(engine, lote_id)).ficheiro_id == enviado.ficheiro_id
    assert await _transacoes(engine) == 0  # um envio nunca lança no razão


async def test_envio_incerto_confirmado_depois_resolve_a_excecao_sozinho(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    lote = (await _lotes_cobrados(engine, fila, cenario))[cenario["b"]["codigo"]]
    incerto = GatewaySimulado.envio(lote, resultado="incerto")
    await correr(engine, liquidacao.registar_envio, incerto)
    await correr(engine, liquidacao.registar_envio, incerto)  # repetido: nada muda
    [aberta] = await _excecoes(engine, "envio_incerto")
    assert aberta.estado == "aberta"
    assert (await _lote(engine, lote["lote_id"])).estado == "envio_incerto"

    # O gateway confirma depois que o ficheiro chegou ao banco.
    await correr(engine, liquidacao.registar_envio, GatewaySimulado.envio(lote))
    confirmado = await _lote(engine, lote["lote_id"])
    assert confirmado.estado == "enviado"
    [resolvida] = await _excecoes(engine, "envio_incerto")
    assert (resolvida.estado, resolvida.resolucao_automatica) == ("resolvida", True)
    assert resolvida.nota_resolucao == "envio_confirmado"
    # E as instruções seguem para o retorno: o lote reconcilia-se normalmente.
    retorno = GatewaySimulado.retorno(
        lote["banco"], GatewaySimulado.executados(lote), lote_id=lote["lote_id"]
    )
    assert (await correr(engine, liquidacao.importar_retorno, retorno)).executados == 1


# --- importar_extrato e importar_retorno (A2, L4) ------------------------------------------


def _extrato(banco: str, **dados: Any) -> dict[str, Any]:
    sha = uuid.uuid4().hex * 2
    base = {
        "banco": banco,
        "nome": "EXT.csv.pgp",
        "sha256": sha,
        "caminho_objeto": f"retorno/{banco}/ext",
        "recebido_em": "2026-12-05T10:00:00+01:00",
        "valido": True,
        "erro": None,
        "data": "2026-12-04",
        "saldo_inicial": 0,
        "saldo_final": 1_000,
        "movimentos": [{"referencia": "MOV", "valor": 1_000}],
    }
    return selar("importar_extrato", sha, {**base, **dados})


async def test_extratos_incompletos_ou_incoerentes_nao_contam_para_aprovar_saidas(
    engine: AsyncEngine,
) -> None:
    custodia = (await criar_banco(engine, custodia=True))["codigo"]
    casos = [
        ("extrato_incompleto", _extrato(custodia, data="ontem")),
        ("extrato_incompleto", _extrato(custodia, saldo_final="1000")),
        ("extrato_incoerente", _extrato(custodia, saldo_final=999)),  # 0 + 1.000 ≠ 999
        ("extrato_incoerente", _extrato(custodia, movimentos=[{"valor": "1000"}])),
    ]
    for _, envelope in casos:
        resultado = await correr(engine, liquidacao.importar_extrato, envelope)
        assert (resultado.valido, resultado.confere) == (False, None)
    # O SHA-256 em falta é uma mensagem mal formada, não um extrato.
    sem_sha = selar("importar_extrato", "nao-e-sha", {"banco": custodia, "sha256": "nao-e-sha"})
    assert (await correr(engine, liquidacao.importar_extrato, sem_sha)).valido is False

    rejeitados = sorted(e.detalhe for e in await _excecoes(engine, "ficheiro_rejeitado"))
    assert rejeitados == sorted(f"extrato:{erro}" for erro, _ in casos)
    [recusada] = await _excecoes(engine, "mensagem_recusada")
    assert recusada.detalhe.endswith("motivo=conteudo_invalido")
    async with sessoes(engine)() as s:
        validos = await s.scalar(select(func.count()).where(ExtratoFlg.valido.is_(True)))
        gravados = await s.scalar(select(func.count()).select_from(ExtratoFlg))
    assert (validos, gravados) == (0, len(casos))  # ficam para auditoria, mas inválidos
    assert await correr(engine, liquidacao.conferir_flg) is None


async def test_retorno_com_lote_de_outro_banco_ou_sha_invalido_nao_lanca(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    lotes = await _lotes_cobrados(engine, fila, cenario)
    lote_b = lotes[cenario["b"]["codigo"]]
    for lote in lotes.values():
        await correr(engine, liquidacao.registar_envio, GatewaySimulado.envio(lote))
    # O banco A devolve um ficheiro com o cabeçalho do lote do banco B.
    trocado = GatewaySimulado.retorno(
        cenario["a"]["codigo"], GatewaySimulado.executados(lote_b), lote_id=lote_b["lote_id"]
    )
    resultado = await correr(engine, liquidacao.importar_retorno, trocado)
    assert (resultado.valido, resultado.executados, resultado.excecoes) == (False, 0, 1)
    [divergente] = await _excecoes(engine, "retorno_divergente")
    assert (divergente.detalhe, divergente.banco_id) == ("lote_de_outro_banco", cenario["a"]["id"])
    # Um SHA-256 que não é um SHA-256: mensagem recusada, nem chega a gravar o ficheiro.
    sem_sha = selar("importar_retorno", "x", {"banco": lote_b["banco"], "sha256": "x"})
    assert (await correr(engine, liquidacao.importar_retorno, sem_sha)).valido is False
    [recusada] = await _excecoes(engine, "mensagem_recusada")
    assert recusada.detalhe.endswith("motivo=conteudo_invalido")
    assert await _transacoes(engine) == 0


# --- Jobs de D0 e da repartição fora do seu dia ------------------------------------------------


async def test_d0_e_reparticao_nao_agem_sem_dia_util_nem_banco_de_custodia(
    engine: AsyncEngine,
) -> None:
    sabado = date(2026, 12, 5)
    assert sabado.weekday() == 5
    resultado = await correr(engine, liquidacao.liquidar_ciclos_d0, sabado)
    assert (resultado.dia_util, resultado.lote_pagamentos) == (False, None)
    # Sem banco de custódia configurado não há FLG para pagar nem repartir.
    await criar_banco(engine)
    segunda = sabado + timedelta(days=2)
    resultado = await correr(engine, liquidacao.liquidar_ciclos_d0, segunda)
    assert (resultado.dia_util, resultado.liquidados, resultado.lote_pagamentos) == (True, 0, None)
    # A repartição só age a partir do primeiro dia útil do mês (1 de maio de 2027 é sábado
    # e feriado); antes disso nem calcula o período.
    assert (await correr(engine, liquidacao.reparticao_mensal, date(2027, 5, 1))).periodo is None
    primeiro = liquidacao.primeiro_dia_util(2027, 5)
    assert primeiro > date(2027, 5, 1)
    reparticao = await correr(engine, liquidacao.reparticao_mensal, primeiro)
    assert (reparticao.periodo, reparticao.lote_comissoes, reparticao.lote_receita) == (
        "2027-04",
        None,
        None,
    )
    async with sessoes(engine)() as s:
        assert await s.scalar(select(func.count()).select_from(Lote)) == 0


# --- M2: invariantes de um lote de cobrança antes de sair sem aprovação ------------------------


async def test_m2_debitos_que_nao_batem_com_a_origem_ficam_por_aprovar(
    engine: AsyncEngine, fila: FilaMemoria, cenario: dict[str, Any]
) -> None:
    """`_problemas_cobranca` é a última barreira antes de um lote sair sozinho: cada débito
    tem de corresponder a uma contribuição da participação, com o valor da kixikila e a conta
    do mandato, e nunca em duplicado. Aqui, débitos adulterados (como um defeito no código
    que os monta) são apanhados, cada um com o seu motivo."""
    from dataclasses import replace

    from kixi.modules.liquidacao import clkc
    from kixi.modules.liquidacao.models import Contribuicao, Instrucao

    await _lotes_cobrados(engine, fila, cenario)
    banco_a = cenario["a"]["id"]
    async with sessoes(engine)() as s:
        contribuicao = await s.scalar(select(Contribuicao).where(Contribuicao.banco_id == banco_a))
        assert contribuicao is not None
        instrucao = await s.scalar(
            select(Instrucao).where(Instrucao.contribuicao_id == contribuicao.id)
        )
        assert instrucao is not None
    certo = clkc._PorInstruir(
        tipo="debito",
        finalidade="contribuicao",
        valor=contribuicao.valor,
        destino="participante",
        conta_bancaria_id=instrucao.conta_bancaria_id,
        ciclo_id=contribuicao.ciclo_id,
        contribuicao_id=contribuicao.id,
        participacao_id=contribuicao.participacao_id,
        chave=f"contrib:{contribuicao.id}:teste",  # chave livre: só o que se muda conta
    )
    hoje = cenario["ciclo"].data_instrucao

    async def problemas(banco: uuid.UUID, *instrucoes: Any) -> list[str]:
        async def caso(session: Any) -> list[str]:
            return await clkc._problemas_cobranca(session, banco, list(instrucoes), hoje)

        return await correr(engine, caso)

    assert await problemas(banco_a, certo) == []
    assert await problemas(banco_a, replace(certo, valor=certo.valor - 1)) == [
        "valor_diferente_da_contribuicao"
    ]
    assert await problemas(banco_a, replace(certo, conta_bancaria_id=uuid.uuid4())) == [
        "conta_diferente_do_mandato"
    ]
    assert await problemas(cenario["b"]["id"], certo) == ["contribuicao_incoerente"]
    assert await problemas(banco_a, replace(certo, ciclo_id=None)) == ["instrucao_sem_origem"]
    # O mesmo débito duas vezes no lote, ou com a chave de uma instrução já ativa.
    assert await problemas(banco_a, certo, certo) == ["debito_duplicado"]
    assert await problemas(banco_a, replace(certo, chave=instrucao.chave)) == ["debito_duplicado"]
    # Uma taxa anual sem a taxa nem a participação de origem.
    taxa_solta = replace(
        certo, finalidade="taxa_anual", chave="taxa:solta", taxa_id=uuid.uuid4(), tentativa=1
    )
    assert await problemas(banco_a, taxa_solta) == ["taxa_sem_origem"]


# --- Fila em baixo: o lote aprovado não se perde -----------------------------------------------


class _FilaEmBaixo(FilaMemoria):
    def enviar(self, tarefa: str, args: list[Any], fila: str) -> None:
        raise ConnectionError("redis em baixo")


async def test_fila_em_baixo_o_lote_fica_aprovado_e_o_job_de_reenvio_manda_o(
    engine: AsyncEngine, cenario: dict[str, Any]
) -> None:
    """O commit do lote vem antes da fila: se o Redis falhar, o lote fica `aprovado` (nada
    se perde nem se duplica) e o job `enviar_lotes_aprovados` (de 10 em 10 min) volta a
    pô-lo na fila quando o lote já tem idade para isso. O gateway é idempotente pelo id."""
    from datetime import UTC, datetime

    ciclo: Ciclo = cenario["ciclo"]
    resultado = await correr(
        engine, liquidacao.gerar_lotes_cobranca, _FilaEmBaixo(), ciclo.data_instrucao
    )
    assert (len(resultado.lotes), resultado.enviados) == (2, 0)
    for lote_id in resultado.lotes:
        assert (await _lote(engine, lote_id)).estado == "aprovado"

    fila = FilaMemoria()
    agora = datetime.now(UTC)
    # Acabados de aprovar: ainda não se reenviam (o gateway pode estar a tratá-los).
    assert await correr(engine, liquidacao.enviar_lotes_aprovados, fila, agora) == 0
    depois = agora + timedelta(hours=1)
    assert await correr(engine, liquidacao.enviar_lotes_aprovados, fila, depois) == 2
    enviados = GatewaySimulado(fila).novos_lotes()
    assert sorted(lote["lote_id"] for lote in enviados) == sorted(map(str, resultado.lotes))
    # Confirmado pelo gateway, o lote sai da lista de reenvio.
    for lote in enviados:
        await correr(engine, liquidacao.registar_envio, GatewaySimulado.envio(lote))
    assert await correr(engine, liquidacao.enviar_lotes_aprovados, fila, depois) == 0
