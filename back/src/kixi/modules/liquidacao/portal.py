"""Consultas da CLKC para o Portal do Banco (B07, B08) e o Backoffice (O01, O05, O07).

Ficheiro interno do módulo (usado por `liquidacao/api.py`). Só lê. Nada de dados pessoais
além do nome do cliente para o seu próprio banco (como no B05) e das contas mascaradas.
O banco vem sempre do token (TC-17): um ciclo em que o banco não tem clientes dá 404.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.excecoes import ErroNegocio
from kixi.modules.candidaturas import service as candidaturas
from kixi.modules.faturacao import service as faturacao
from kixi.modules.identidade import service as identidade
from kixi.modules.liquidacao import clkc, lancamentos
from kixi.modules.liquidacao.models import (
    TIPOS_COM_APROVACAO,
    Ciclo,
    Contribuicao,
    Excecao,
    ExcecaoEvento,
    Instrucao,
    Lote,
    VerificacaoRazao,
)
from kixi.modules.mercado import service as mercado
from kixi.modules.onboarding import service as onboarding
from kixi.modules.parametros.service import parametros_liquidacao
from kixi.modules.razao import service as razao

_POR_PAGINA = 100


def _mes(hoje: date) -> tuple[datetime, datetime]:
    zona = ZoneInfo(get_settings().fuso_horario)
    inicio = hoje.replace(day=1)
    fim = (inicio + timedelta(days=32)).replace(day=1)
    return datetime.combine(inicio, time(0), tzinfo=zona), datetime.combine(fim, time(0), zona)


# --- B07, B08: ciclos do banco -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LinhaCiclo:
    ciclo: Ciclo
    referencia: str
    clientes: int
    valor: int
    creditadas: int
    em_falta: int
    excecoes_abertas: int


@dataclass(frozen=True, slots=True)
class KpisBanco:
    proximo_d5: date | None
    proximo_d0: date | None
    comissao_mes: int
    falhas_ultimos_ciclos: int
    ciclos_considerados: int


async def _participacoes_por_kixikila(
    session: AsyncSession, banco_id: uuid.UUID
) -> dict[uuid.UUID, list[candidaturas.Participacao]]:
    por_kixikila: dict[uuid.UUID, list[candidaturas.Participacao]] = defaultdict(list)
    for p in await candidaturas.participacoes_do_banco(session, banco_id):
        por_kixikila[p.kixikila_id].append(p)
    return por_kixikila


async def _linhas(
    session: AsyncSession,
    banco_id: uuid.UUID,
    ciclos: list[Ciclo],
    clientes: dict[uuid.UUID, int],
    kixikilas: dict[uuid.UUID, mercado.Kixikila],
    hoje: date,
) -> list[LinhaCiclo]:
    ids = [c.id for c in ciclos]
    contagens: dict[uuid.UUID, dict[str, int]] = defaultdict(dict)
    if ids:
        for ciclo_id, estado, n in (
            await session.execute(
                select(Contribuicao.ciclo_id, Contribuicao.estado, func.count())
                .where(Contribuicao.ciclo_id.in_(ids), Contribuicao.banco_id == banco_id)
                .group_by(Contribuicao.ciclo_id, Contribuicao.estado)
            )
        ).all():
            contagens[ciclo_id][estado] = int(n)
    abertas: dict[uuid.UUID, int] = {}
    if ids:
        abertas = {
            ciclo_id: int(n)
            for ciclo_id, n in (
                await session.execute(
                    select(Excecao.ciclo_id, func.count())
                    .where(
                        Excecao.ciclo_id.in_(ids),
                        Excecao.banco_id == banco_id,
                        Excecao.estado != "resolvida",
                    )
                    .group_by(Excecao.ciclo_id)
                )
            ).all()
        }
    linhas = []
    for c in ciclos:
        k = kixikilas[c.kixikila_id]
        n = clientes.get(c.kixikila_id, 0)
        estados = contagens.get(c.id, {})
        falha = estados.get("falha", 0)
        pendentes = estados.get("pendente", 0)
        linhas.append(
            LinhaCiclo(
                ciclo=c,
                referencia=k.referencia,
                clientes=n,
                valor=n * k.contribuicao_mensal,
                creditadas=estados.get("creditada", 0),
                em_falta=falha + (pendentes if c.data_liquidacao < hoje else 0),
                excecoes_abertas=abertas.get(c.id, 0),
            )
        )
    return linhas


async def ciclos_do_banco(
    session: AsyncSession, banco_id: uuid.UUID, hoje: date
) -> tuple[KpisBanco, list[LinhaCiclo]]:
    """B07: os ciclos das kixikilas com clientes do banco, dos últimos 6 meses e seguintes."""
    por_kixikila = await _participacoes_por_kixikila(session, banco_id)
    clientes = {k: len(ps) for k, ps in por_kixikila.items()}
    ciclos: list[Ciclo] = []
    if por_kixikila:
        ciclos = list(
            (
                await session.scalars(
                    select(Ciclo)
                    .where(
                        Ciclo.kixikila_id.in_(set(por_kixikila)),
                        Ciclo.estado != "cancelado",
                        Ciclo.data_liquidacao >= hoje - timedelta(days=190),
                    )
                    .order_by(Ciclo.data_liquidacao, Ciclo.id)
                    .limit(500)
                )
            ).all()
        )
    kixikilas = await mercado.por_ids(session, {c.kixikila_id for c in ciclos})
    linhas = await _linhas(session, banco_id, ciclos, clientes, kixikilas, hoje)
    futuros = [c for c in ciclos if c.estado == "agendado" and c.data_instrucao >= hoje]
    passados = [linha for linha in linhas if linha.ciclo.data_liquidacao <= hoje]
    considerados = passados[-parametros_liquidacao().ciclos_no_kpi_de_falhas :]
    desde, ate = _mes(hoje)
    comissao = await razao.soma_creditos(
        session, lancamentos.comissao_do_banco(str(banco_id)), desde, ate
    )
    proximos_d0 = [c.data_liquidacao for c in ciclos if c.data_liquidacao >= hoje]
    kpis = KpisBanco(
        proximo_d5=min((c.data_instrucao for c in futuros), default=None),
        proximo_d0=min(proximos_d0, default=None),
        comissao_mes=comissao,
        falhas_ultimos_ciclos=sum(linha.em_falta for linha in considerados),
        ciclos_considerados=len(considerados),
    )
    return kpis, linhas


@dataclass(frozen=True, slots=True)
class ContribuicaoDoBanco:
    participacao_id: uuid.UUID
    cliente: str
    contribuicao: Contribuicao | None
    instrucao: Instrucao | None
    excecoes: list[Excecao] = field(default_factory=list)


async def ciclo_do_banco(
    session: AsyncSession, banco_id: uuid.UUID, ciclo_id: uuid.UUID, hoje: date
) -> tuple[LinhaCiclo, list[ContribuicaoDoBanco]]:
    """B08: as contribuições dos clientes do banco num ciclo. Sem clientes do banco: 404."""
    ciclo = await session.get(Ciclo, ciclo_id)
    if ciclo is None:
        raise ErroNegocio("nao_encontrado", "Ciclo não encontrado.", status=404)
    participacoes = await candidaturas.participacoes_do_banco(session, banco_id, ciclo.kixikila_id)
    if not participacoes:
        raise ErroNegocio("nao_encontrado", "Ciclo não encontrado.", status=404)
    kixikilas = await mercado.por_ids(session, {ciclo.kixikila_id})
    [linha] = await _linhas(
        session, banco_id, [ciclo], {ciclo.kixikila_id: len(participacoes)}, kixikilas, hoje
    )
    contribuicoes = {
        c.participacao_id: c
        for c in await session.scalars(
            select(Contribuicao).where(
                Contribuicao.ciclo_id == ciclo.id, Contribuicao.banco_id == banco_id
            )
        )
    }
    instrucoes: dict[uuid.UUID, Instrucao] = {}
    if contribuicoes:
        # A instrução mais recente de cada contribuição (há outra se um lote foi rejeitado).
        for i in await session.scalars(
            select(Instrucao)
            .where(Instrucao.contribuicao_id.in_([c.id for c in contribuicoes.values()]))
            .order_by(Instrucao.criado_em)
        ):
            if i.contribuicao_id is not None:
                instrucoes[i.contribuicao_id] = i
    excecoes: dict[uuid.UUID, list[Excecao]] = defaultdict(list)
    for e in await session.scalars(
        select(Excecao)
        .where(Excecao.ciclo_id == ciclo.id, Excecao.banco_id == banco_id)
        .order_by(Excecao.criado_em)
    ):
        if e.contribuicao_id is not None:
            excecoes[e.contribuicao_id].append(e)
    nomes = await identidade.nomes_dos_participantes(
        session, {p.utilizador_id for p in participacoes}
    )
    linhas = []
    for p in participacoes:
        contribuicao = contribuicoes.get(p.id)
        linhas.append(
            ContribuicaoDoBanco(
                participacao_id=p.id,
                cliente=nomes.get(p.utilizador_id, ""),
                contribuicao=contribuicao,
                instrucao=instrucoes.get(contribuicao.id) if contribuicao else None,
                excecoes=excecoes.get(contribuicao.id, []) if contribuicao else [],
            )
        )
    return linha, linhas


# --- O05: lotes ---------------------------------------------------------------------------------


async def listar_lotes(
    session: AsyncSession, estado: str | None, tipo: str | None, pagina: int
) -> list[Lote]:
    consulta = select(Lote).order_by(Lote.criado_em.desc(), Lote.id)
    if estado:
        consulta = consulta.where(Lote.estado == estado)
    if tipo:
        consulta = consulta.where(Lote.tipo == tipo)
    return list(
        (await session.scalars(consulta.offset(pagina * _POR_PAGINA).limit(_POR_PAGINA))).all()
    )


async def obter_lote(session: AsyncSession, lote_id: uuid.UUID) -> Lote:
    lote = await session.get(Lote, lote_id)
    if lote is None:
        raise ErroNegocio("nao_encontrado", "Lote não encontrado.", status=404)
    return lote


@dataclass(frozen=True, slots=True)
class InstrucaoDoLote:
    instrucao: Instrucao
    conta_mascarada: str | None
    banco_destino: str | None
    referencia_kixikila: str | None
    ciclo_numero: int | None
    saldo_razao: int | None  # o que o razão diz que se deve a este destino
    confere: bool | None  # o lote não paga mais do que o razão deve (créditos)


async def instrucoes_do_lote(session: AsyncSession, lote: Lote) -> list[InstrucaoDoLote]:
    """O05: as instruções com a conta mascarada e a comparação com o razão. Num crédito, o
    total do lote para cada conta do razão (beneficiário, banco ou Kixi) não pode passar o
    saldo dessa conta; num débito, o valor tem de ser o da contribuição ou o da taxa anual."""
    instrucoes = list(
        (
            await session.scalars(
                select(Instrucao)
                .where(Instrucao.lote_id == lote.id)
                .order_by(Instrucao.referencia)
                .limit(25_000)
            )
        ).all()
    )
    mascaradas = await identidade.contas_mascaradas(
        session, {i.conta_bancaria_id for i in instrucoes if i.conta_bancaria_id}
    )
    destinos = await onboarding.bancos_por_ids(
        session, {i.banco_destino_id for i in instrucoes if i.banco_destino_id}
    )
    bancos = {b.id: b.nome for b in destinos.values()}

    def destino_mascarado(i: Instrucao) -> str | None:
        """M3: também a conta configurada de um banco (comissões) ou da Kixi (receita)."""
        if i.conta_bancaria_id:
            return mascaradas.get(i.conta_bancaria_id)
        codigo = (
            destinos[i.banco_destino_id].codigo
            if i.banco_destino_id in destinos
            else (clkc.CONTA_KIXI if i.destino == "kixi" else None)
        )
        conta = clkc._conta_destino(codigo) if codigo else None
        return identidade.mascarar_conta(conta) if conta else None

    ciclos = {
        c.id: c
        for c in await session.scalars(
            select(Ciclo).where(Ciclo.id.in_({i.ciclo_id for i in instrucoes if i.ciclo_id}))
        )
    }
    kixikilas = await mercado.por_ids(session, {c.kixikila_id for c in ciclos.values()})
    beneficiarios = await candidaturas.participacoes_por_ids(
        session, {c.beneficiario_id for c in ciclos.values()}
    )
    contribuicoes = {
        c.id: c
        for c in await session.scalars(
            select(Contribuicao).where(
                Contribuicao.id.in_({i.contribuicao_id for i in instrucoes if i.contribuicao_id})
            )
        )
    }

    def conta_razao(i: Instrucao) -> razao.CodigoConta | None:
        if i.finalidade == "pagamento" and i.ciclo_id in ciclos:
            p = beneficiarios.get(ciclos[i.ciclo_id].beneficiario_id)
            return lancamentos.a_pagar(str(p.utilizador_id)) if p else None
        if i.finalidade == "comissao" and i.banco_destino_id:
            return lancamentos.comissao_do_banco(str(i.banco_destino_id))
        return None

    taxas = await faturacao.taxas_por_instrucoes(
        session, {i.id for i in instrucoes if i.finalidade == "taxa_anual"}
    )
    contas = {i.id: conta_razao(i) for i in instrucoes}
    saldos = await razao.saldos(session, [c for c in contas.values() if c is not None])
    devido: dict[str, int] = {codigo: -valor for codigo, valor in saldos.items()}
    receita = [i for i in instrucoes if i.finalidade == "receita"]
    if receita:
        # A receita das comissões, a da taxa anual (RF-FAT-01) e o IVA de ambas.
        k = await razao.saldos(
            session, [lancamentos.RECEITA, lancamentos.RECEITA_TAXA, lancamentos.IVA]
        )
        transferido = await session.scalar(
            select(func.coalesce(func.sum(Instrucao.valor), 0)).where(
                Instrucao.finalidade == "receita", Instrucao.estado == "executada"
            )
        )
        devido["receita"] = -sum(k.values()) - int(transferido or 0)
    em_aberto: dict[str, int] = defaultdict(int)
    for i in instrucoes:
        chave = "receita" if i.finalidade == "receita" else str(contas[i.id] or "")
        if i.estado in ("pendente", "enviada"):
            em_aberto[chave] += i.valor

    linhas = []
    for i in instrucoes:
        ciclo = ciclos.get(i.ciclo_id) if i.ciclo_id else None
        saldo_razao: int | None = None
        confere: bool | None = None
        if i.tipo == "credito":
            chave = "receita" if i.finalidade == "receita" else str(contas[i.id] or "")
            saldo_razao = devido.get(chave)
            confere = saldo_razao is not None and em_aberto[chave] <= saldo_razao
        elif i.contribuicao_id in contribuicoes:
            saldo_razao = contribuicoes[i.contribuicao_id].valor
            confere = saldo_razao == i.valor
        elif i.finalidade == "taxa_anual":
            # O valor da taxa, se esta instrução for a da última tentativa (uma tentativa
            # anterior, recusada ou revogada, já não tem taxa: fica por comparar).
            taxa = taxas.get(i.id)
            saldo_razao = taxa.valor if taxa else None
            confere = taxa.valor == i.valor if taxa else None
        linhas.append(
            InstrucaoDoLote(
                instrucao=i,
                conta_mascarada=destino_mascarado(i),
                banco_destino=(
                    bancos.get(i.banco_destino_id)
                    if i.banco_destino_id
                    else ("Kixi Capital" if i.destino == "kixi" else None)
                ),
                referencia_kixikila=kixikilas[ciclo.kixikila_id].referencia if ciclo else None,
                ciclo_numero=ciclo.numero if ciclo else None,
                saldo_razao=saldo_razao,
                confere=confere,
            )
        )
    return linhas


# --- O07: exceções -------------------------------------------------------------------------------


async def listar_excecoes(
    session: AsyncSession,
    estado: str | None,
    tipo: str | None,
    banco_id: uuid.UUID | None,
    pagina: int,
) -> list[Excecao]:
    consulta = select(Excecao).order_by(Excecao.criado_em.desc(), Excecao.id)
    if estado == "por_resolver":
        consulta = consulta.where(Excecao.estado != "resolvida")
    elif estado:
        consulta = consulta.where(Excecao.estado == estado)
    if tipo:
        consulta = consulta.where(Excecao.tipo == tipo)
    if banco_id:
        consulta = consulta.where(Excecao.banco_id == banco_id)
    return list(
        (await session.scalars(consulta.offset(pagina * _POR_PAGINA).limit(_POR_PAGINA))).all()
    )


async def obter_excecao(
    session: AsyncSession, excecao_id: uuid.UUID
) -> tuple[Excecao, list[ExcecaoEvento]]:
    excecao = await session.get(Excecao, excecao_id)
    if excecao is None:
        raise ErroNegocio("nao_encontrado", "Exceção não encontrada.", status=404)
    eventos = list(
        (
            await session.scalars(
                select(ExcecaoEvento)
                .where(ExcecaoEvento.excecao_id == excecao_id)
                .order_by(ExcecaoEvento.em, ExcecaoEvento.id)
            )
        ).all()
    )
    return excecao, eventos


async def contexto_das_excecoes(
    session: AsyncSession, excecoes: list[Excecao]
) -> tuple[dict[uuid.UUID, str], dict[uuid.UUID, tuple[str, int]]]:
    """(banco -> nome, ciclo -> (referência da kixikila, número)) para as listas."""
    bancos = await onboarding.nomes_dos_bancos(
        session, {e.banco_id for e in excecoes if e.banco_id}
    )
    ciclos = {
        c.id: c
        for c in await session.scalars(
            select(Ciclo).where(Ciclo.id.in_({e.ciclo_id for e in excecoes if e.ciclo_id}))
        )
    }
    kixikilas = await mercado.por_ids(session, {c.kixikila_id for c in ciclos.values()})
    return bancos, {c.id: (kixikilas[c.kixikila_id].referencia, c.numero) for c in ciclos.values()}


# --- O01: painel ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReceitasMes:
    """RF-BKO-05 (a parte do dinheiro): o que a Kixi reconheceu no mês, pelo razão
    (créditos lançados no mês, no fuso de Angola)."""

    mes: str  # AAAA-MM
    comissoes_liquidas: int  # Receita Kixi — comissões (K − IVA)
    iva_comissoes: int
    taxas_liquidas: int  # Receita Kixi — taxa anual (sem o IVA)
    iva_taxas: int


@dataclass(frozen=True, slots=True)
class CabecasMes:
    mes: str  # AAAA-MM
    cabecas_pagas: int
    valor_pago: int  # cêntimos


@dataclass(frozen=True, slots=True)
class PainelLiquidacao:
    lotes_por_aprovar: int
    valor_por_aprovar: int
    excecoes_por_resolver: int
    excecoes_por_tipo: dict[str, int]
    verificacao: VerificacaoRazao  # a última guardada pelo job (L6)
    cabecas_pagas_mes: int
    valor_pago_mes: int
    receitas: list[ReceitasMes] = field(default_factory=list)  # o mês atual e o anterior
    cabecas_por_mes: list[CabecasMes] = field(default_factory=list)  # 6 meses, do mais antigo


def _mes_anterior(dia: date, meses: int = 1) -> date:
    """O dia 1 do mês `meses` antes do de `dia`."""
    indice = dia.year * 12 + dia.month - 1 - meses
    return date(indice // 12, indice % 12 + 1, 1)


async def _receitas_do_mes(session: AsyncSession, dia: date) -> ReceitasMes:
    desde, ate = _mes(dia)
    return ReceitasMes(
        mes=f"{dia:%Y-%m}",
        comissoes_liquidas=await razao.soma_creditos(session, lancamentos.RECEITA, desde, ate),
        iva_comissoes=await razao.soma_creditos(
            session, lancamentos.IVA, desde, ate, "liquidacao_ciclo"
        ),
        taxas_liquidas=await razao.soma_creditos(session, lancamentos.RECEITA_TAXA, desde, ate),
        iva_taxas=await razao.soma_creditos(
            session, lancamentos.IVA, desde, ate, "taxa_anual_cobrada"
        ),
    )


async def _ultima_verificacao(session: AsyncSession) -> VerificacaoRazao:
    """L6: o resultado guardado do último job de verificação. Só se não houver nenhum (BD
    nova) é que se verifica agora, uma vez, e se guarda."""
    ultima = await clkc.ultima_verificacao(session)
    if ultima is None:
        await clkc.verificar_balancete(session)
        await session.commit()
        ultima = await clkc.ultima_verificacao(session)
    if ultima is None:  # pragma: no cover - acabou de ser gravada
        raise RuntimeError("verificação por gravar")
    return ultima


@dataclass(frozen=True, slots=True)
class ExtratoDoLote:
    data: date
    saldo_final: int
    saldo_razao: int
    confere: bool


async def extrato_do_lote(session: AsyncSession, lote: Lote) -> ExtratoDoLote | None:
    """A2: o extrato que conta para aprovar o lote (data ≥ data-valor) e se confere."""
    if lote.tipo not in TIPOS_COM_APROVACAO:
        return None
    conferencia = await clkc.conferir_flg(session, desde=lote.data_valor)
    if conferencia is None or conferencia.extrato.data is None:
        return None
    return ExtratoDoLote(
        data=conferencia.extrato.data,
        saldo_final=int(conferencia.extrato.saldo_final or 0),
        saldo_razao=conferencia.saldo_razao,
        confere=conferencia.confere,
    )


async def painel(session: AsyncSession, hoje: date) -> PainelLiquidacao:
    por_aprovar = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(Lote.total), 0)).where(
                Lote.estado == "gerado"
            )
        )
    ).one()
    por_tipo = {
        tipo: int(n)
        for tipo, n in (
            await session.execute(
                select(Excecao.tipo, func.count())
                .where(Excecao.estado != "resolvida")
                .group_by(Excecao.tipo)
            )
        ).all()
    }
    serie = []
    for atras in range(5, -1, -1):
        inicio = _mes_anterior(hoje, atras)
        desde, ate = _mes(inicio)
        pagas, valor = await razao.resumo_por_tipo(session, "pagamento_confirmado", desde, ate)
        serie.append(CabecasMes(mes=f"{inicio:%Y-%m}", cabecas_pagas=pagas, valor_pago=valor))
    return PainelLiquidacao(
        lotes_por_aprovar=int(por_aprovar[0]),
        valor_por_aprovar=int(por_aprovar[1]),
        excecoes_por_resolver=sum(por_tipo.values()),
        excecoes_por_tipo=por_tipo,
        verificacao=await _ultima_verificacao(session),
        cabecas_pagas_mes=serie[-1].cabecas_pagas,
        valor_pago_mes=serie[-1].valor_pago,
        receitas=[
            await _receitas_do_mes(session, hoje),
            await _receitas_do_mes(session, _mes_anterior(hoje)),
        ],
        cabecas_por_mes=serie,
    )
