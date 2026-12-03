"""TC-22 / RNF-02: 20.000 instruções geradas e reconciliadas em menos de 15 minutos.

Corre só com `pytest -m desempenho` (PostgreSQL real em Testcontainers, como os de
integração). Fica fora de `pytest -q` e de `pytest -q -m integration` (ver `addopts` em
`pyproject.toml`): demora minutos e mede a máquina, não só o código.

**Volume.** O dimensionamento da secção 7: 20.000 utilizadores, 6 por kixikila, cerca de
3.400 kixikilas e 20.000 contribuições por mês. Aqui vão todas no mesmo D−5 (o pior caso):
3.333 kixikilas de 6 e 1 de 2, com o primeiro ciclo devido no mesmo dia. A sementeira é em
massa (INSERT com várias linhas, sem a API) e não conta para o tempo.

**Distribuição, determinística (semente fixa).** 6 bancos com quotas de 30/25/15/12/10/8%; o
banco de cada participante é sorteado por essas quotas. A contribuição de cada kixikila cai
na faixa do seu nível (`faixas_contribuicao`): 70% terciário, 25% secundário, 5% primário,
em múltiplos de 1.000 Kz. Dá cerca de 3.500 milhões de Kz no D−5.

**Conflito com os limites da cobrança (M2, a confirmar com a equipa Kixi).** Com os valores
por omissão de `ParametrosLiquidacao` (500 milhões de Kz por lote e 2.000 milhões por dia e
por banco), os lotes dos bancos maiores ficam acima do limite do lote e nascem por aprovar,
com a exceção `cobranca_fora_do_padrao`. O job gera um só lote por banco e por dia, por isso
não há forma "realista" de partir o volume de um banco em vários lotes sem mudar o código.
O teste segue o caminho normal: o Financeiro aprova cada lote retido (`aprovar_lote`; o lote
é de um job, por isso basta um Financeiro, que é a outra pessoa dos quatro olhos), e esse
tempo entra no total. Os valores por omissão não mudam; quais lotes ficam retidos calcula-se
a partir dos parâmetros em vigor, por isso o teste continua certo se a equipa os mudar.

**Fases medidas.** Geração (job D−5: contribuições, instruções, lotes e envelopes), aprovação
dos lotes retidos, envio (recibo do gateway por lote), reconciliação (um retorno por banco
com todas executadas: contribuição creditada e lançada no razão, ciclo reconciliado). O
gateway e os bancos são simulados com os envelopes do contrato da fila.
"""

import random
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from apoio import GatewaySimulado, correr, criar_banco, operador, sessoes
from sqlalchemy import func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.cifra import cifrar, hash_pesquisa
from kixi.core.db import uuid7
from kixi.core.fila import FilaMemoria
from kixi.core.security import Papel
from kixi.modules.candidaturas.models import Participacao
from kixi.modules.identidade.models import ContaBancaria, Utilizador
from kixi.modules.liquidacao import clkc, lancamentos
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.liquidacao.models import Ciclo, Contribuicao, Excecao, Instrucao, Lote
from kixi.modules.mercado.models import Kixikila
from kixi.modules.parametros.domain import NivelMercado
from kixi.modules.parametros.service import (
    parametros_financeiros,
    parametros_liquidacao,
    parametros_ordem,
)
from kixi.modules.razao import service as razao
from kixi.modules.razao.models import TransacaoRazao

pytestmark = [pytest.mark.desempenho]

KZ = 100
INSTRUCOES = 20_000
POR_KIXIKILA = 6
LIMITE_SEGUNDOS = 15 * 60  # RNF-02
# Reexecução do job D−5 logo a seguir à geração (acks_late): nada a fazer, por isso tem de
# ser rápida. Antes da leitura em conjunto (`clkc._ciclos_por_recobrar`) demorava ~100 s.
LIMITE_REEXECUCAO_SEGUNDOS = 15
# O balancete (TC-14) corre de 2 em 2 min: uma fração pequena desse intervalo.
LIMITE_BALANCETE_SEGUNDOS = 10
QUOTAS_BANCOS = (30, 25, 15, 12, 10, 8)
NIVEIS = (
    (NivelMercado.TERCIARIO, 70),
    (NivelMercado.SECUNDARIO, 25),
    (NivelMercado.PRIMARIO, 5),
)
DATA_INICIO = date(2027, 2, 1)
DIA_SALARIO = 25
LOTE_INSERCAO = 2_000  # linhas por INSERT na sementeira


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    """BD só deste teste: o job trata todos os ciclos devidos e o FLG é global."""
    yield engine_isolado


def _tamanhos() -> list[int]:
    completas, resto = divmod(INSTRUCOES, POR_KIXIKILA)
    tamanhos = [POR_KIXIKILA] * completas
    if resto:
        tamanhos.append(max(resto, parametros_financeiros().min_participantes))
    assert sum(tamanhos) == INSTRUCOES
    return tamanhos


def _contribuicao(sorte: random.Random) -> tuple[str, int]:
    nivel = sorte.choices([n for n, _ in NIVEIS], weights=[p for _, p in NIVEIS])[0]
    minimo, maximo = parametros_financeiros().faixas_contribuicao[nivel]
    milhares = sorte.randint(-(-minimo // (1_000 * KZ)), maximo // (1_000 * KZ))
    return nivel.value, milhares * 1_000 * KZ


async def _inserir(engine: AsyncEngine, tabela: Any, linhas: list[dict[str, Any]]) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('kixi.ator', 'teste:sementeira', true)"))
        for inicio in range(0, len(linhas), LOTE_INSERCAO):
            await conn.execute(insert(tabela), linhas[inicio : inicio + LOTE_INSERCAO])


async def _semear(engine: AsyncEngine) -> dict[str, Any]:
    """Bancos, operadores, 20.000 participantes com conta e mandato, kixikilas ativas com a
    ordem sorteada e os ciclos (o primeiro D−5 é o mesmo para todas)."""
    sorte = random.Random(22)  # noqa: S311 - sementeira determinística (TC-22), não é cripto
    bancos = []
    for n, _ in enumerate(QUOTAS_BANCOS):
        bancos.append(
            await criar_banco(
                engine, dia_salario=DIA_SALARIO, custodia=n == 0, nome=f"Banco {n + 1}"
            )
        )
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    analista = await operador(engine, Papel.BANCO_ANALISTA, bancos[0]["id"])
    agora = datetime.now(UTC)
    versao_mandato = parametros_ordem().versao_texto_mandato
    tamanhos = _tamanhos()
    datas = liquidacao.calendario(DATA_INICIO, DIA_SALARIO, max(tamanhos))

    utilizadores: list[dict[str, Any]] = []
    contas: list[dict[str, Any]] = []
    kixikilas: list[dict[str, Any]] = []
    participacoes: list[dict[str, Any]] = []
    ciclos: list[dict[str, Any]] = []
    por_banco: Counter[uuid.UUID] = Counter()
    total_por_banco: Counter[uuid.UUID] = Counter()
    bi_cifrado = cifrar("000000000LA000", "utilizador.bi")  # nunca se decifra neste fluxo
    nif_cifrado = cifrar("5400000000", "utilizador.nif")
    n = 0
    for tamanho in tamanhos:
        nivel, contribuicao = _contribuicao(sorte)
        kixikila_id = uuid7()
        ids = [uuid7() for _ in range(tamanho)]
        for posicao, participacao_id in enumerate(ids, start=1):
            n += 1
            banco = sorte.choices(bancos, weights=QUOTAS_BANCOS)[0]
            utilizador_id, conta_id = uuid7(), uuid7()
            numero = f"0040{bancos.index(banco):04d}{n:011d}17"
            utilizadores.append(
                {
                    "id": utilizador_id,
                    "nome_completo": f"Participante {n}",
                    "data_nascimento": date(1990, 1, 1),
                    "bi_cifrado": bi_cifrado,
                    "bi_hash": hash_pesquisa(f"{n:09d}LA042", "bi"),
                    "nif_cifrado": nif_cifrado,
                    "telefone": f"+2449{n:08d}",
                    "email": f"p{n}@desempenho.ao",
                    "hash_palavra_passe": "x",
                    "estado": "ativo",
                    "telefone_verificado_em": agora,
                    "termos_versao": "1.0",
                    "termos_aceites_em": agora,
                    "consentimento_partilha_banco_em": agora,
                    "consentimento_debito_em": agora,
                }
            )
            contas.append(
                {
                    "id": conta_id,
                    "utilizador_id": utilizador_id,
                    "banco_id": banco["id"],
                    "numero_cifrado": cifrar(numero, "conta_bancaria.numero"),
                    "numero_hash": hash_pesquisa(numero, "conta"),
                }
            )
            participacoes.append(
                {
                    "id": participacao_id,
                    "kixikila_id": kixikila_id,
                    "utilizador_id": utilizador_id,
                    "banco_id": banco["id"],
                    "estado": "ativa",
                    "preferencias": [posicao],
                    "posicao": posicao,
                    "analise_ate": agora + timedelta(days=2),
                    "decidido_por": uuid.UUID(analista["id"]),
                    "decidido_em": agora,
                    "mandato_aceite_em": agora,
                    "mandato_versao": versao_mandato,
                    "mandato_texto_sha256": "a" * 64,
                    "conta_bancaria_id": conta_id,
                    "chave_idempotencia": uuid7().hex + uuid7().hex,
                }
            )
            ciclos.append(
                {
                    "id": uuid7(),
                    "kixikila_id": kixikila_id,
                    "numero": posicao,
                    "data_instrucao": datas[posicao - 1].data_instrucao,
                    "data_liquidacao": datas[posicao - 1].data_liquidacao,
                    "beneficiario_id": participacao_id,
                    "estado": "agendado",
                }
            )
            por_banco[banco["id"]] += 1
            total_por_banco[banco["id"]] += contribuicao
        kixikilas.append(
            {
                "id": kixikila_id,
                "banco_criador_id": bancos[0]["id"],
                "nivel": nivel,
                "contribuicao_mensal": contribuicao,
                "participantes": tamanho,
                "data_inicio": DATA_INICIO,
                "candidaturas_ate": DATA_INICIO - timedelta(days=40),
                "dia_salario": DIA_SALARIO,
                "estado": "ativa",
                "parametros_versao": parametros_financeiros().versao,
                "criada_por": uuid.UUID(criador["id"]),
                "publicada_por": uuid.UUID(publicador["id"]),
                "compromisso_sorteio": "c" * 64,
                "segredo_sorteio_cifrado": b"segredo",
                "semente_sorteio": "s" * 64,
                "fechada_em": DATA_INICIO - timedelta(days=40),
                "ordem_sorteio": ids,
                "ordem_definida_em": agora,
                "mandatos_ate": DATA_INICIO - timedelta(days=30),
                "ativada_em": agora,
            }
        )
    for tabela, linhas in (
        (Utilizador.__table__, utilizadores),
        (ContaBancaria.__table__, contas),
        (Kixikila.__table__, kixikilas),
        (Participacao.__table__, participacoes),
        (Ciclo.__table__, ciclos),
    ):
        await _inserir(engine, tabela, linhas)
    async with engine.connect() as conn:
        await conn.execute(text("ANALYZE"))
    return {
        "bancos": bancos,
        "kixikilas": len(kixikilas),
        "d5": datas[0].data_instrucao,
        "por_banco": por_banco,
        "total_por_banco": total_por_banco,
        "total": sum(total_por_banco.values()),
    }


async def _contar(engine: AsyncEngine) -> dict[str, int]:
    """O que um reprocessamento não pode mudar (RF-LIQ-06, TC-09)."""
    async with sessoes(engine)() as s:
        return {
            "transacoes": await s.scalar(select(func.count()).select_from(TransacaoRazao)),
            "instrucoes": await s.scalar(select(func.count()).select_from(Instrucao)),
            "contribuicoes": await s.scalar(select(func.count()).select_from(Contribuicao)),
            "lotes": await s.scalar(select(func.count()).select_from(Lote)),
            "creditadas": await s.scalar(
                select(func.count()).where(Contribuicao.estado == "creditada")
            ),
        }


async def test_tc22_lote_mensal_de_20000_instrucoes(engine: AsyncEngine, capsys: Any) -> None:
    semente = await _semear(engine)
    d5 = semente["d5"]
    p = parametros_liquidacao()
    retidos_esperados = {
        b["codigo"]
        for b in semente["bancos"]
        if semente["total_por_banco"][b["id"]] > p.cobranca_max_por_lote
        or semente["total_por_banco"][b["id"]] > p.cobranca_max_diaria_por_banco
    }
    codigo_do_banco = {b["id"]: b["codigo"] for b in semente["bancos"]}
    fila = FilaMemoria()
    gateway = GatewaySimulado(fila)
    tempos: dict[str, float] = {}

    # 1. Geração (D−5): contribuições, instruções, lotes por banco e envelopes na fila.
    inicio = time.perf_counter()
    cobranca = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, d5)
    tempos["geracao"] = time.perf_counter() - inicio
    assert (cobranca.ciclos, cobranca.contribuicoes) == (semente["kixikilas"], INSTRUCOES)
    assert len(cobranca.lotes) == len(semente["bancos"])
    assert cobranca.enviados == len(semente["bancos"]) - len(retidos_esperados)

    # Reexecutar o job (acks_late) não cria nada (RF-LIQ-06).
    antes = await _contar(engine)
    inicio = time.perf_counter()
    de_novo = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, d5)
    reexecucao = time.perf_counter() - inicio
    assert (de_novo.contribuicoes, de_novo.lotes) == (0, [])
    assert await _contar(engine) == antes

    # 2. Aprovação dos lotes retidos (M2: acima do limite do lote ou do dia), pelo Financeiro.
    async with sessoes(engine)() as s:
        lotes = {
            lote.id: lote
            for lote in await s.scalars(select(Lote).where(Lote.id.in_(cobranca.lotes)))
        }
        retidos = {lote.id for lote in lotes.values() if lote.estado == "gerado"}
        excecoes = Counter(
            (await s.scalars(select(Excecao.tipo).where(Excecao.estado != "resolvida"))).all()
        )
    assert {codigo_do_banco[lotes[i].banco_id] for i in retidos} == retidos_esperados
    assert excecoes == (
        Counter({"cobranca_fora_do_padrao": len(retidos)}) if retidos else Counter()
    )
    financeiro = await operador(engine, Papel.KIXI_FINANCEIRO)
    inicio = time.perf_counter()
    for lote_id in sorted(retidos):
        await correr(
            engine,
            clkc.aprovar_lote,
            fila,
            lote_id,
            uuid.UUID(financeiro["id"]),
            uuid.uuid4().hex,
            ator=f"kixi_financeiro:{financeiro['id']}",
        )
    tempos["aprovacao"] = time.perf_counter() - inicio

    # 3. Envio: o gateway confirma cada lote (registar_envio).
    enviados = gateway.novos_lotes()
    assert len(enviados) == len(semente["bancos"])
    assert sum(len(lote["registos"]) for lote in enviados) == INSTRUCOES
    for lote in enviados:
        banco = next(b for b in semente["bancos"] if b["codigo"] == lote["banco"])
        assert len(lote["registos"]) == semente["por_banco"][banco["id"]]
        assert sum(r["valor"] for r in lote["registos"]) == semente["total_por_banco"][banco["id"]]
    inicio = time.perf_counter()
    for lote in enviados:
        await correr(engine, liquidacao.registar_envio, gateway.envio(lote))
    tempos["envio"] = time.perf_counter() - inicio

    # 4. Reconciliação: um retorno por banco, todas as instruções executadas.
    retornos = [
        gateway.retorno(lote["banco"], gateway.executados(lote), lote_id=lote["lote_id"])
        for lote in enviados
    ]
    inicio = time.perf_counter()
    resultados = [await correr(engine, liquidacao.importar_retorno, r) for r in retornos]
    tempos["reconciliacao"] = time.perf_counter() - inicio
    tempos["total"] = sum(tempos.values())
    assert sum(r.executados for r in resultados) == INSTRUCOES
    assert sum(r.excecoes + r.recusados + r.ignorados for r in resultados) == 0

    with capsys.disabled():
        linhas = "\n".join(f"  {fase:<14} {segundos:8.1f} s" for fase, segundos in tempos.items())
        print(
            f"\nTC-22: {INSTRUCOES} instruções, {semente['kixikilas']} kixikilas, "
            f"{len(semente['bancos'])} bancos ({len(retidos)} lotes retidos para aprovação)\n"
            f"{linhas}\n"
            f"  {'reexecucao D-5':<14} {reexecucao:8.1f} s (fora do total)"
        )
    assert tempos["total"] < LIMITE_SEGUNDOS, tempos
    assert reexecucao < LIMITE_REEXECUCAO_SEGUNDOS, reexecucao

    # Reimportar o mesmo ficheiro (SHA-256) e um ficheiro novo com as mesmas referências, e
    # voltar a correr o job: nenhum movimento novo (RF-LIQ-06, TC-09).
    antes = await _contar(engine)
    assert antes["creditadas"] == INSTRUCOES
    assert (await correr(engine, liquidacao.importar_retorno, retornos[0])).ja_importado
    lote = enviados[0]
    outro = await correr(
        engine,
        liquidacao.importar_retorno,
        gateway.retorno(lote["banco"], gateway.executados(lote), lote_id=lote["lote_id"]),
    )
    assert (outro.executados, outro.ignorados) == (0, len(lote["registos"]))
    de_novo = await correr(engine, liquidacao.gerar_lotes_cobranca, fila, d5)
    assert (de_novo.contribuicoes, de_novo.lotes) == (0, [])
    assert await _contar(engine) == antes

    # O balancete fecha: o razão soma zero, o FLG tem o que entrou e cada kixikila em
    # liquidação tem as contribuições do seu ciclo.
    async with sessoes(engine)() as s:
        verificacao = await razao.verificar_equilibrio(s)
        balancete = await razao.balancete(s)
        estados = Counter((await s.scalars(select(Ciclo.estado).where(Ciclo.numero == 1))).all())
        lotes_concluidos = await s.scalar(
            select(func.count()).where(Lote.id.in_(cobranca.lotes), Lote.estado == "concluido")
        )
    saldos = {c.codigo: c.saldo for c in balancete.contas}
    assert verificacao.equilibrado and balancete.total == 0
    assert not verificacao.contas_com_natureza_errada
    assert saldos[str(lancamentos.FLG)] == semente["total"]
    em_liquidacao: defaultdict[str, int] = defaultdict(int)
    for codigo, saldo in saldos.items():
        if codigo.startswith("kixikila_em_liquidacao:"):
            em_liquidacao["soma"] += saldo
            em_liquidacao["contas"] += 1
    assert em_liquidacao == {"soma": -semente["total"], "contas": semente["kixikilas"]}
    assert estados == Counter({"reconciliado": semente["kixikilas"]})
    assert lotes_concluidos == len(semente["bancos"])

    # TC-14 / RNF-14: o job do balancete (razão, FLG, exceções e métricas) corre de 2 em 2
    # min; com o razão de um mês inteiro tem de custar pouco face a esse intervalo.
    inicio = time.perf_counter()
    assert (await correr(engine, liquidacao.verificar_balancete)).equilibrado
    custo_balancete = time.perf_counter() - inicio
    with capsys.disabled():
        print(f"  {'balancete':<14} {custo_balancete:8.1f} s (job de 2 em 2 min)")
    assert custo_balancete < LIMITE_BALANCETE_SEGUNDOS, custo_balancete
