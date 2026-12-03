"""TC-15: a taxa anual num ciclo simulado (S5, RF-FAT-01, RF-FAT-02, regra 6.6, RF-BKO-05).

O relógio é a data `hoje` passada aos jobs (taxa anual, D−5, D0, repartição), como no TC-16.
A kixikila ativa hoje e começa depois do 1.º aniversário da ativação: o lote de cobrança
(D−5) do ciclo 1 leva a contribuição e a taxa de cada participante. O banco B recusa o
débito da taxa do seu cliente: a candidatura nova dele é recusada, mas o ciclo em curso
liquida na mesma; no ciclo 2 a tentativa seguinte é executada e desbloqueia. No fim, a
repartição transfere a receita das comissões e das taxas e o FLG fica a zero.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from apoio import (
    KZ,
    GatewaySimulado,
    _primeiro_dia_depois,
    cab,
    candidatar,
    correr,
    criar_banco,
    extrato_que_confere,
    hoje_luanda,
    kixikila_ativa,
    kixikila_publicada,
    operador,
    sem_dados_pessoais,
    sessoes,
)
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.config import get_settings
from kixi.core.fila import FilaMemoria
from kixi.core.money import imposto_incluido, kz
from kixi.core.security import Papel
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.faturacao import service as faturacao
from kixi.modules.faturacao import taxa_anual
from kixi.modules.faturacao.domain import aniversario
from kixi.modules.faturacao.models import TaxaAnual
from kixi.modules.liquidacao import clkc, lancamentos
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.liquidacao.models import Excecao, Instrucao, Lote
from kixi.modules.mercado import service as mercado
from kixi.modules.notificacoes.models import Notificacao
from kixi.modules.notificacoes.service import MensageiroMemoria
from kixi.modules.parametros.domain import (
    PARAMETROS_PADRAO,
    ParametrosFinanceiros,
    ParametrosTaxaAnual,
)
from kixi.modules.razao import service as razao

pytestmark = [pytest.mark.integration, pytest.mark.ciclo]

TAXA = 1_000 * KZ  # 100.000 cêntimos, IVA incluído
IVA_TAXA = 12_281
CONTRIBUICAO = 100_000 * KZ


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    """BD só deste teste: os jobs tratam todos os ciclos e taxas e o FLG é global."""
    yield engine_isolado


def _inicio_depois_do_aniversario() -> str:
    """Começa depois do 1.º aniversário da ativação (hoje): o primeiro D−5 já o apanha."""
    return _primeiro_dia_depois(hoje_luanda() + timedelta(days=380)).isoformat()


async def _cenario(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria, bancos: int = 2
) -> dict[str, Any]:
    a = await criar_banco(engine, custodia=True, nome="Banco A")
    b = await criar_banco(engine, nome="Banco B", dia_salario=10)
    lista = [a["id"], b["id"], a["id"]][:bancos]
    ativa = await kixikila_ativa(
        api,
        engine,
        mensageiro,
        banco_criador=a["id"],
        bancos=lista,
        contribuicao=CONTRIBUICAO,
        data_inicio=_inicio_depois_do_aniversario(),
    )
    kixikila_id = uuid.UUID(ativa["kixikila"]["id"])
    async with sessoes(engine)() as s:
        ciclos = await liquidacao.ciclos_da_kixikila(s, kixikila_id)
        k = await mercado.obter(s, kixikila_id)
    assert k.ativada_em is not None
    primeira = k.ativada_em.astimezone(ZoneInfo(get_settings().fuso_horario)).date()
    return {
        **ativa,
        "a": a,
        "b": b,
        "kixikila_id": kixikila_id,
        "ciclos": ciclos,
        "aniversario": aniversario(primeira, primeira.year + 1),
    }


async def _avisos(engine: AsyncEngine, evento: str, quem: dict[str, Any]) -> list[Notificacao]:
    async with sessoes(engine)() as s:
        return list(
            (
                await s.scalars(
                    select(Notificacao).where(
                        Notificacao.evento == evento,
                        Notificacao.utilizador_id == uuid.UUID(quem["id"]),
                    )
                )
            ).all()
        )


async def _taxa(engine: AsyncEngine, quem: dict[str, Any]) -> TaxaAnual:
    async with sessoes(engine)() as s:
        taxa = await s.scalar(
            select(TaxaAnual).where(TaxaAnual.utilizador_id == uuid.UUID(quem["id"]))
        )
    assert taxa is not None
    return taxa


async def _responder(
    engine: AsyncEngine, gateway: GatewaySimulado, recusar: frozenset[str] = frozenset()
) -> list[dict[str, Any]]:
    """O gateway envia cada lote novo; o banco executa tudo, menos as referências a recusar."""
    lotes = gateway.novos_lotes()
    for lote in lotes:
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
        registos = [
            {
                "referencia": r["referencia"],
                "estado": "recusado" if r["referencia"] in recusar else "executado",
                "valor": r["valor"],
                "motivo": "saldo_insuficiente" if r["referencia"] in recusar else "",
            }
            for r in lote["registos"]
        ]
        resultado = await correr(
            engine,
            liquidacao.importar_retorno,
            gateway.retorno(lote["banco"], registos, lote_id=lote["lote_id"]),
        )
        assert resultado.excecoes == 0
    return lotes


async def _aprovar(
    engine: AsyncEngine, fila: FilaMemoria, lote_id: uuid.UUID, custodia: str, dia: date
) -> None:
    assert (await extrato_que_confere(engine, custodia, dia)).confere
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    await correr(
        engine,
        clkc.aprovar_lote,
        fila,
        lote_id,
        uuid.UUID(financeiro["id"]),
        uuid.uuid4().hex,
        ator=f"kixi_financeiro:{financeiro['id']}",
    )


async def _liquidar_e_pagar(
    engine: AsyncEngine, fila: FilaMemoria, gateway: GatewaySimulado, ciclo: Any, custodia: str
) -> None:
    d0 = await correr(engine, liquidacao.liquidar_ciclos_d0, ciclo.data_liquidacao)
    assert d0.liquidados == 1 and d0.lote_pagamentos is not None
    await _aprovar(engine, fila, d0.lote_pagamentos, custodia, ciclo.data_liquidacao)
    [pagamento] = await _responder(engine, gateway)
    assert pagamento["tipo"] == "pagamentos"


async def test_tc15_taxa_anual_no_lote_bloqueio_e_desbloqueio(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    c = await _cenario(api, engine, mensageiro)
    p1, p2 = c["participantes"]  # p1 no banco A (custódia), p2 no banco B
    ciclo1, ciclo2 = c["ciclos"]
    aniv: date = c["aniversario"]
    assert ciclo1.data_instrucao > aniv
    fila = FilaMemoria()
    gateway = GatewaySimulado(fila)

    # --- O job das 05:30: nada antes do aniversário; no aniversário, uma por pessoa ---
    antes = await correr(engine, faturacao.gerar_taxas_vencidas, aniv - timedelta(days=1))
    assert antes.geradas == 0
    geradas = await correr(engine, faturacao.gerar_taxas_vencidas, aniv)
    assert (geradas.geradas, geradas.consideradas) == (2, 2)
    # RF-NOT-01: o aviso de que a taxa vai ser debitada (um por taxa, também ao reexecutar).
    a_debitar = await _avisos(engine, "taxa_anual_a_debitar", p1)
    assert a_debitar and all(a.obrigatoria for a in a_debitar)
    assert a_debitar[0].parametros["valor"] == TAXA
    assert (await correr(engine, faturacao.gerar_taxas_vencidas, aniv)).geradas == 0  # idem.
    taxa1 = await _taxa(engine, p1)
    assert (taxa1.estado, taxa1.valor, taxa1.iva, taxa1.vence_em) == (
        "pendente",
        TAXA,
        IVA_TAXA,
        aniv,
    )
    assert taxa1.ano == aniv.year

    # RF-FAT-02: cada um vê só as suas.
    r = await api.get("/api/v1/me/taxas", headers=cab(p1))
    assert r.status_code == 200, r.text
    [minha] = r.json()
    assert minha["id"] == str(taxa1.id)
    assert (minha["valor"], minha["base"], minha["iva"]) == (TAXA, 87_719, IVA_TAXA)
    assert (minha["estado"], minha["tentativas"], minha["referencia"]) == ("pendente", 0, None)
    outra = (await api.get("/api/v1/me/taxas", headers=cab(p2))).json()
    assert [t["id"] for t in outra] != [minha["id"]] and len(outra) == 1
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    assert (await api.get("/api/v1/me/taxas", headers=cab(financeiro))).status_code == 403

    # --- D−5 do ciclo 1: a contribuição e a taxa no lote do banco de cada um, sem aprovação ---
    cobranca = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo1.data_instrucao)
    assert (cobranca.contribuicoes, len(cobranca.lotes), cobranca.enviados) == (2, 2, 2)
    de_novo = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo1.data_instrucao)
    assert (de_novo.contribuicoes, de_novo.lotes) == (0, [])  # RF-LIQ-06
    async with sessoes(engine)() as s:
        lotes = list((await s.scalars(select(Lote).where(Lote.id.in_(cobranca.lotes)))).all())
        taxas = list(
            (await s.scalars(select(Instrucao).where(Instrucao.finalidade == "taxa_anual"))).all()
        )
    assert {lote.estado for lote in lotes} == {"aprovado"} and all(
        lote.aprovado_por is None for lote in lotes
    )
    assert {lote.total for lote in lotes} == {CONTRIBUICAO + TAXA}
    assert sorted(t.chave for t in taxas) == sorted(
        f"taxa:{p['id']}:{aniv.year}:1" for p in (p1, p2)
    )
    taxa2 = await _taxa(engine, p2)
    assert (taxa2.tentativas, taxa2.estado) == (1, "pendente") and taxa2.referencia

    # O05: o débito da taxa confere com a taxa.
    detalhe = (
        await api.get(f"/api/v1/admin/lotes/{cobranca.lotes[0]}", headers=cab(financeiro))
    ).json()
    linhas = {i["finalidade"]: i for i in detalhe["instrucoes"]}
    assert (linhas["taxa_anual"]["saldo_razao"], linhas["taxa_anual"]["confere"]) == (TAXA, True)
    assert detalhe["razao"]["confere"] is True

    # O banco A executa tudo; o banco B executa a contribuição e recusa a taxa.
    await _responder(engine, gateway, recusar=frozenset({taxa2.referencia or ""}))
    taxa1, taxa2 = await _taxa(engine, p1), await _taxa(engine, p2)
    assert (taxa1.estado, taxa1.paga_em is not None) == ("paga", True)
    assert (taxa2.estado, taxa2.tentativas, taxa2.falhas) == ("falhou", 1, 1)
    async with sessoes(engine)() as s:
        linhas_razao = await razao.linhas_da_transacao(
            s, lancamentos.chave_taxa_anual(p1["id"], aniv.year)
        )
    assert linhas_razao == {
        "flg_custodia": TAXA,
        "receita_taxa_anual": -87_719,
        "iva_a_pagar": -IVA_TAXA,
    }

    # RF-NOT-01: p1 recebe a cobrança; p2 a falha (obrigatória). Sem dados pessoais.
    cobrada = await _avisos(engine, "taxa_anual_cobrada", p1)
    assert cobrada and cobrada[0].parametros["taxa_id"] == str(taxa1.id)
    assert await _avisos(engine, "taxa_anual_cobrada", p2) == []
    falhou = await _avisos(engine, "taxa_anual_falhou", p2)
    assert falhou and all(a.obrigatoria for a in falhou)
    assert falhou[0].parametros == {"valor": TAXA, "ano": aniv.year, "taxa_id": str(taxa2.id)}
    assert await _avisos(engine, "taxa_anual_falhou", p1) == []
    sem_dados_pessoais(a_debitar + cobrada + falhou, [p1, p2])

    # --- Regra 6.6: p2 não se candidata; p1 sim ---
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    nova = await kixikila_publicada(api, criador, publicador, c["a"]["id"], participantes=2)
    r = await candidatar(api, p2, nova["id"])
    assert (r.status_code, r.json()["code"]) == (403, "taxa_anual_em_atraso"), r.text
    assert (await candidatar(api, p1, nova["id"])).status_code == 201
    # O mercado também o diz: nenhuma kixikila é compatível, com o motivo.
    mercado_p2 = (await api.get(f"/api/v1/kixikilas/{nova['id']}", headers=cab(p2))).json()
    assert (mercado_p2["compativel"], mercado_p2["motivo_bloqueio"]) == (
        False,
        "taxa_anual_em_atraso",
    )
    compativeis = await api.get("/api/v1/kixikilas", headers=cab(p2), params={"compativeis": True})
    assert compativeis.json() == {"itens": [], "proximo_cursor": None}

    # ... mas o ciclo em curso liquida na mesma (as participações em curso não são afetadas).
    await _liquidar_e_pagar(engine, fila, gateway, ciclo1, c["a"]["codigo"])

    # --- D−5 do ciclo 2: a tentativa 2 da taxa de p2, executada, desbloqueia ---
    cobranca = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo2.data_instrucao)
    lotes = {lote["banco"]: lote for lote in gateway.novos_lotes()}
    gateway.lidos -= len(lotes)  # o _responder volta a lê-los
    assert sorted(r["valor"] for r in lotes[c["a"]["codigo"]]["registos"]) == [CONTRIBUICAO]
    assert sorted(r["valor"] for r in lotes[c["b"]["codigo"]]["registos"]) == [TAXA, CONTRIBUICAO]
    taxa2 = await _taxa(engine, p2)
    assert (taxa2.tentativas, taxa2.estado) == (2, "falhou")  # bloqueia até ser executada
    await _responder(engine, gateway)
    taxa2 = await _taxa(engine, p2)
    assert (taxa2.estado, taxa2.tentativas, taxa2.falhas) == ("paga", 2, 1)
    mercado_p2 = (await api.get(f"/api/v1/kixikilas/{nova['id']}", headers=cab(p2))).json()
    assert (mercado_p2["compativel"], mercado_p2["motivo_bloqueio"]) == (True, None)
    assert (await candidatar(api, p2, nova["id"])).status_code == 201
    assert len(await _avisos(engine, "taxa_anual_cobrada", p2)) >= 1
    r = await api.get("/api/v1/me/taxas", headers=cab(p2))
    [comprovativo] = r.json()
    assert (comprovativo["estado"], comprovativo["tentativas"]) == ("paga", 2)
    assert comprovativo["referencia"] == taxa2.referencia and comprovativo["paga_em"]
    assert "••••" in comprovativo["conta_mascarada"]

    # Reexecutar o job não duplica (nem a taxa, nem o débito).
    assert (
        await correr(engine, faturacao.gerar_taxas_vencidas, ciclo2.data_instrucao)
    ).geradas == 0
    async with sessoes(engine)() as s:
        assert await s.scalar(text("SELECT count(*) FROM taxa_anual")) == 2
        assert (
            await s.scalar(text("SELECT count(*) FROM instrucao WHERE finalidade = 'taxa_anual'"))
            == 3
        )

    await _liquidar_e_pagar(engine, fila, gateway, ciclo2, c["a"]["codigo"])

    # --- Repartição: a receita leva as comissões e as taxas (com o IVA); o FLG fica a zero ---
    ultimo = ciclo2.data_liquidacao
    ano, mes = (ultimo.year + 1, 1) if ultimo.month == 12 else (ultimo.year, ultimo.month + 1)
    dia = liquidacao.primeiro_dia_util(ano, mes)
    reparticao = await correr(engine, liquidacao.reparticao_mensal, dia)
    assert reparticao.lote_comissoes is not None and reparticao.lote_receita is not None
    await _aprovar(engine, fila, reparticao.lote_comissoes, c["a"]["codigo"], dia)
    await _aprovar(engine, fila, reparticao.lote_receita, c["a"]["codigo"], dia)
    saidas = {lote["tipo"]: lote for lote in await _responder(engine, gateway)}
    k = 140_000  # parte Kixi de cada ciclo: 0,7% de 200.000 Kz, com o IVA
    assert [r["valor"] for r in saidas["receita"]["registos"]] == [2 * k + 2 * TAXA]

    iva_k = imposto_incluido(k, PARAMETROS_PADRAO.iva_taxa)
    async with sessoes(engine)() as s:
        verificacao = await razao.verificar_equilibrio(s)
        saldos = {conta.codigo: conta.saldo for conta in (await razao.balancete(s)).contas}
        excecoes = list((await s.scalars(select(Excecao))).all())
    assert verificacao.equilibrado and not verificacao.contas_com_natureza_errada
    assert saldos[str(lancamentos.FLG)] == 0
    assert saldos[str(lancamentos.em_liquidacao(str(c["kixikila_id"])))] == 0
    assert saldos["receita_taxa_anual"] == -2 * 87_719
    assert saldos["iva_a_pagar"] == -(2 * iva_k + 2 * IVA_TAXA)
    assert saldos["operacional_kixi"] == 2 * k + 2 * TAXA
    assert excecoes == []  # a taxa recusada não abre exceção contra o banco

    # --- O01 (RF-BKO-05): receitas do mês e cabeças pagas ---
    r = await api.get("/api/v1/admin/painel", headers=cab(financeiro))
    assert r.status_code == 200, r.text
    painel = r.json()
    atual = painel["receitas"]["mes_atual"]
    assert atual["mes"] == f"{mercado.hoje():%Y-%m}"
    assert (atual["taxas_liquidas"], atual["iva_taxas"]) == (2 * 87_719, 2 * IVA_TAXA)
    assert (atual["comissoes_liquidas"], atual["iva_comissoes"]) == (2 * (k - iva_k), 2 * iva_k)
    assert painel["receitas"]["mes_anterior"]["taxas_liquidas"] == 0
    serie = painel["cabecas_por_mes"]
    assert len(serie) == 6 and serie[-1]["mes"] == atual["mes"]
    assert (serie[-1]["cabecas_pagas"], serie[-1]["valor_pago"]) == (2, 2 * 19_800_000)
    assert "rendimento" not in r.text and "desempenho" not in r.text


async def test_tres_recusas_deixam_a_taxa_em_atraso(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    """Decisão 5 (a confirmar): à 3.ª recusa, `em_atraso`; não volta a entrar num lote. A BD
    não deixa o estado recuar nem apagar a taxa."""
    c = await _cenario(api, engine, mensageiro, bancos=3)
    p_b = c["participantes"][1]  # o cliente do banco B
    fila = FilaMemoria()
    gateway = GatewaySimulado(fila)
    await correr(engine, faturacao.gerar_taxas_vencidas, c["aniversario"])
    for numero, ciclo in enumerate(c["ciclos"], start=1):
        await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo.data_instrucao)
        taxa = await _taxa(engine, p_b)
        if numero <= 3:
            assert (taxa.tentativas, taxa.falhas) == (numero, numero - 1)
        await _responder(engine, gateway, recusar=frozenset({taxa.referencia or ""}))
        taxa = await _taxa(engine, p_b)
        assert taxa.estado == ("em_atraso" if numero == 3 else "falhou")
        assert taxa.falhas == numero
    # Um aviso de falha por tentativa recusada (as referências são por tentativa).
    falhas = await _avisos(engine, "taxa_anual_falhou", p_b)
    assert {a.referencia.rsplit(":", 1)[1] for a in falhas} == {"1", "2", "3"}
    async with sessoes(engine)() as s:
        assert await faturacao.taxa_anual_em_atraso(s, uuid.UUID(p_b["id"]))
        assert await faturacao.bloquear_cobraveis(s, {uuid.UUID(p_b["id"])}) == []
    async with engine.connect() as conn:
        for sql in (
            "UPDATE taxa_anual SET estado = 'pendente', falhas = 0 WHERE estado = 'em_atraso'",
            "UPDATE taxa_anual SET valor = 1 WHERE estado = 'em_atraso'",
            "DELETE FROM taxa_anual",
        ):
            with pytest.raises(IntegrityError):
                async with conn.begin():
                    await conn.execute(text(sql))


async def test_taxa_fora_do_padrao_ou_sem_mandato_que_a_autorize(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Revisão S5:

    - ponto 3: sem um mandato que autorize a taxa no aniversário, a taxa não nasce nem se
      avisa;
    - M2: um débito com um valor que o mandato não autoriza dá
      `valor_nao_autorizado_pelo_mandato` (o lote ficaria por aprovar) e a CLKC nem o põe no
      lote; com o parâmetro diferente da taxa, o lote fica por aprovar."""
    c = await _cenario(api, engine, mensageiro)
    p1, _ = c["participantes"]
    ciclo1, ciclo2 = c["ciclos"]
    fila = FilaMemoria()

    # Ponto 3: só mandatos que não autorizam a taxa (como os v1.1) → nenhuma taxa, nenhum aviso.
    so_v11 = ParametrosTaxaAnual(taxa_autorizada_por_versao={"1.1": TAXA})
    monkeypatch.setattr(taxa_anual, "parametros_taxa_anual", lambda: so_v11)
    sem = await correr(engine, faturacao.gerar_taxas_vencidas, c["aniversario"])
    assert (sem.geradas, sem.sem_mandato_que_autorize) == (0, 2)
    assert await _avisos(engine, "taxa_anual_a_debitar", p1) == []
    monkeypatch.undo()
    com = await correr(engine, faturacao.gerar_taxas_vencidas, c["aniversario"])
    assert (com.geradas, com.sem_mandato_que_autorize) == (2, 0)

    # M2: o invariante do lote, para o débito de p1 tal como a CLKC o faria.
    taxa1 = await _taxa(engine, p1)
    async with sessoes(engine)() as s:
        [participacao] = [
            p
            for p in await candidaturas.ativas_da_kixikila(s, c["kixikila_id"])
            if p.utilizador_id == taxa1.utilizador_id
        ]
        debito = clkc._PorInstruir(
            tipo="debito",
            finalidade="taxa_anual",
            valor=TAXA,
            destino="participante",
            conta_bancaria_id=participacao.conta_bancaria_id,
            participacao_id=participacao.id,
            chave=faturacao.chave_instrucao(str(taxa1.utilizador_id), taxa1.ano, 1),
            taxa_id=taxa1.id,
            tentativa=1,
        )
        assert await clkc._problemas_taxas(s, participacao.banco_id, [debito]) == set()
        outro_valor = ParametrosTaxaAnual(taxa_autorizada_por_versao={"1.2": kz(900)})
        monkeypatch.setattr(clkc, "parametros_taxa_anual", lambda: outro_valor)
        assert await clkc._problemas_taxas(s, participacao.banco_id, [debito]) == {
            "valor_nao_autorizado_pelo_mandato"
        }
        sem_versao = ParametrosTaxaAnual(taxa_autorizada_por_versao={})
        monkeypatch.setattr(clkc, "parametros_taxa_anual", lambda: sem_versao)
        assert await clkc._problemas_taxas(s, participacao.banco_id, [debito]) == {
            "taxa_sem_mandato"
        }

    # ... e a cobrança, com o mandato a autorizar outro valor, nem põe a taxa no lote.
    monkeypatch.setattr(clkc, "parametros_taxa_anual", lambda: outro_valor)
    cobranca = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo1.data_instrucao)
    async with sessoes(engine)() as s:
        lotes = list((await s.scalars(select(Lote).where(Lote.id.in_(cobranca.lotes)))).all())
    assert {lote.total for lote in lotes} == {CONTRIBUICAO}  # sem a taxa
    assert {lote.estado for lote in lotes} == {"aprovado"}
    assert (await _taxa(engine, p1)).tentativas == 0

    monkeypatch.undo()
    monkeypatch.setattr(
        clkc, "parametros_financeiros", lambda: ParametrosFinanceiros(taxa_anual=kz(1_500))
    )
    cobranca = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, ciclo2.data_instrucao)
    async with sessoes(engine)() as s:
        lotes = list((await s.scalars(select(Lote).where(Lote.id.in_(cobranca.lotes)))).all())
        excecoes = list(
            (
                await s.scalars(select(Excecao).where(Excecao.tipo == "cobranca_fora_do_padrao"))
            ).all()
        )
    assert {lote.estado for lote in lotes} == {"gerado"}  # por aprovar
    assert {lote.total for lote in lotes} == {CONTRIBUICAO + TAXA}
    assert len(excecoes) == 2
    assert all("valor_diferente_da_taxa" in (e.detalhe or "") for e in excecoes)
