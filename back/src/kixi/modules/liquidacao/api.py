"""CLKC: ciclos do banco, lotes, exceções e painel (RF-LIQ, RF-BKO-02, RF-BKO-04).

Papéis (secção 3, `core/security.py`): o banco só vê os seus clientes (o banco vem do
token, TC-17); o Financeiro Kixi aprova lotes e trata exceções; o painel O01 é de leitura
para o Financeiro, o Operador e o Compliance. Escritas com `Idempotency-Key` (RNF-11) e
auditadas pelo trigger da BD (RF-BKO-06), com o nome da ação.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.excecoes import ErroNegocio
from kixi.core.fila import Fila, get_fila
from kixi.core.redis_cliente import get_redis, limitar
from kixi.core.security import Papel, chave_idempotencia, exige_papel
from kixi.modules.identidade import service as identidade
from kixi.modules.liquidacao import clkc, portal
from kixi.modules.liquidacao.models import Excecao, ExcecaoEvento, Lote
from kixi.modules.mercado import service as mercado
from kixi.modules.onboarding import service as onboarding
from kixi.modules.parametros.service import parametros_liquidacao

router = APIRouter(tags=["liquidacao"])
Sessao = Annotated[AsyncSession, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]
FilaDep = Annotated[Fila, Depends(get_fila)]
Chave = Annotated[str, Depends(chave_idempotencia)]
Banco = Annotated[
    dict[str, Any], Depends(exige_papel(Papel.BANCO_ANALISTA, Papel.BANCO_SUPERVISOR))
]
Supervisor = Annotated[dict[str, Any], Depends(exige_papel(Papel.BANCO_SUPERVISOR))]
Financeiro = Annotated[dict[str, Any], Depends(exige_papel(Papel.KIXI_FINANCEIRO))]
Leitura = Annotated[
    dict[str, Any],
    Depends(exige_papel(Papel.KIXI_FINANCEIRO, Papel.KIXI_OPERADOR, Papel.KIXI_COMPLIANCE)),
]

TipoLote = Literal["contribuicoes", "pagamentos", "comissoes", "receita", "taxas"]
EstadoLote = Literal[
    "gerado", "aprovado", "enviado", "envio_incerto", "concluido", "recusado", "rejeitado"
]
TipoExcecao = Literal[
    "contribuicao_em_falta",
    "incumprimento_reportado",
    "envio_falhado",
    "ficheiro_rejeitado",
    "referencia_desconhecida",
    "valor_divergente",
    "pagamento_falhado",
    "balancete_desequilibrado",
    "envio_incerto",
    "envio_inesperado",
    "mensagem_recusada",
    "cobranca_fora_do_padrao",
    "conta_destino_em_falta",
    "retorno_divergente",
]


def _banco_do(user: dict[str, Any]) -> uuid.UUID:
    """O banco vem sempre do token, nunca do pedido (TC-17)."""
    banco = user.get("banco")
    if not banco:
        raise ErroNegocio("sem_banco", "Operador sem banco associado.", status=403)
    return uuid.UUID(banco)


# --- Exceções (comuns ao banco e ao backoffice) --------------------------------------------------


class ExcecaoResumo(BaseModel):
    id: UUID
    tipo: TipoExcecao
    estado: Literal["aberta", "escalada", "resolvida"]
    banco_id: UUID | None  # o responsável (regra 6.5)
    banco: str | None
    ciclo_id: UUID | None
    referencia_kixikila: str | None
    ciclo_numero: int | None
    contribuicao_id: UUID | None
    lote_id: UUID | None
    ficheiro_id: UUID | None
    detalhe: str | None  # código curto, sem dados pessoais
    aberta_em: datetime
    escalada_em: datetime | None
    resolvida_em: datetime | None
    resolucao_automatica: bool


class EventoExcecao(BaseModel):
    evento: Literal["aberta", "escalada", "resolvida", "resolvida_auto", "reaberta"]
    ator: str  # <papel>:<id> ou job:<nome>
    nota: str | None
    em: datetime


class ExcecaoDetalhe(BaseModel):
    excecao: ExcecaoResumo
    nota_resolucao: str | None
    resolvida_por: UUID | None
    cronologia: list[EventoExcecao]


async def _resumos_excecoes(session: AsyncSession, excecoes: list[Excecao]) -> list[ExcecaoResumo]:
    bancos, ciclos = await portal.contexto_das_excecoes(session, excecoes)
    return [
        ExcecaoResumo(
            id=e.id,
            tipo=e.tipo,  # type: ignore[arg-type]
            estado=e.estado,  # type: ignore[arg-type]
            banco_id=e.banco_id,
            banco=bancos.get(e.banco_id) if e.banco_id else None,
            ciclo_id=e.ciclo_id,
            referencia_kixikila=ciclos[e.ciclo_id][0] if e.ciclo_id in ciclos else None,
            ciclo_numero=ciclos[e.ciclo_id][1] if e.ciclo_id in ciclos else None,
            contribuicao_id=e.contribuicao_id,
            lote_id=e.lote_id,
            ficheiro_id=e.ficheiro_id,
            detalhe=e.detalhe,
            aberta_em=e.criado_em,
            escalada_em=e.escalada_em,
            resolvida_em=e.resolvida_em,
            resolucao_automatica=e.resolucao_automatica,
        )
        for e in excecoes
    ]


async def _detalhe_excecao(
    session: AsyncSession, excecao: Excecao, eventos: list[ExcecaoEvento]
) -> ExcecaoDetalhe:
    [resumo] = await _resumos_excecoes(session, [excecao])
    return ExcecaoDetalhe(
        excecao=resumo,
        nota_resolucao=excecao.nota_resolucao,
        resolvida_por=excecao.resolvida_por,
        cronologia=[
            EventoExcecao(evento=ev.evento, ator=ev.ator, nota=ev.nota, em=ev.em)  # type: ignore[arg-type]
            for ev in eventos
        ],
    )


# --- B07, B08: ciclos do banco (RF-BKO-02) -------------------------------------------------------


class KpisCiclos(BaseModel):
    proximo_d5: date | None
    proximo_d0: date | None
    comissao_mes: int  # cêntimos: a parte do banco nas liquidações deste mês
    falhas_ultimos_ciclos: int  # contribuições em falta nos últimos 6 ciclos com D0 passado
    ciclos_considerados: int


class LinhaCicloBanco(BaseModel):
    ciclo_id: UUID
    kixikila_id: UUID
    referencia: str
    numero: int
    data_instrucao: date  # D−5
    data_liquidacao: date  # D0
    estado: str
    clientes: int  # clientes deste banco no ciclo
    valor: int  # cêntimos, a cobrar aos clientes deste banco
    creditadas: int
    em_falta: int
    excecoes_abertas: int


class CiclosDoBanco(BaseModel):
    kpis: KpisCiclos
    ciclos: list[LinhaCicloBanco]


def _linha_ciclo(linha: portal.LinhaCiclo) -> LinhaCicloBanco:
    c = linha.ciclo
    return LinhaCicloBanco(
        ciclo_id=c.id,
        kixikila_id=c.kixikila_id,
        referencia=linha.referencia,
        numero=c.numero,
        data_instrucao=c.data_instrucao,
        data_liquidacao=c.data_liquidacao,
        estado=c.estado,
        clientes=linha.clientes,
        valor=linha.valor,
        creditadas=linha.creditadas,
        em_falta=linha.em_falta,
        excecoes_abertas=linha.excecoes_abertas,
    )


@router.get("/banco/ciclos")
async def obrigacoes_do_banco(user: Banco, session: Sessao) -> CiclosDoBanco:
    """RF-BKO-02, B07: KPIs e os ciclos das kixikilas com clientes do banco (TC-17)."""
    kpis, linhas = await portal.ciclos_do_banco(session, _banco_do(user), mercado.hoje())
    return CiclosDoBanco(
        kpis=KpisCiclos(
            proximo_d5=kpis.proximo_d5,
            proximo_d0=kpis.proximo_d0,
            comissao_mes=kpis.comissao_mes,
            falhas_ultimos_ciclos=kpis.falhas_ultimos_ciclos,
            ciclos_considerados=kpis.ciclos_considerados,
        ),
        ciclos=[_linha_ciclo(linha) for linha in linhas],
    )


class RetornoInstrucao(BaseModel):
    estado: Literal["pendente", "enviada", "executada", "recusada", "revogada"]
    motivo: str | None  # código do banco
    em: datetime | None


class ExcecaoCurta(BaseModel):
    id: UUID
    tipo: str
    estado: str


class ContribuicaoCliente(BaseModel):
    participacao_id: UUID
    contribuicao_id: UUID | None  # None antes do D−5
    cliente: str  # só o nome (como no B05)
    referencia: str | None  # a referência da instrução de débito
    valor: int  # cêntimos
    estado: Literal["por_gerar", "pendente", "creditada", "falha"]
    retorno: RetornoInstrucao | None
    excecoes: list[ExcecaoCurta]


class CicloDoBanco(BaseModel):
    ciclo: LinhaCicloBanco
    contribuicoes: list[ContribuicaoCliente]


@router.get("/banco/ciclos/{ciclo_id}")
async def ciclo_do_banco(ciclo_id: UUID, user: Banco, session: Sessao) -> CicloDoBanco:
    """B08: as contribuições dos clientes do banco no ciclo. Um ciclo sem clientes do banco
    dá 404 (TC-17)."""
    linha, contribuicoes = await portal.ciclo_do_banco(
        session, _banco_do(user), ciclo_id, mercado.hoje()
    )
    valor = linha.valor // linha.clientes if linha.clientes else 0
    return CicloDoBanco(
        ciclo=_linha_ciclo(linha),
        contribuicoes=[
            ContribuicaoCliente(
                participacao_id=c.participacao_id,
                contribuicao_id=c.contribuicao.id if c.contribuicao else None,
                cliente=c.cliente,
                referencia=c.instrucao.referencia if c.instrucao else None,
                valor=c.contribuicao.valor if c.contribuicao else valor,
                estado=c.contribuicao.estado if c.contribuicao else "por_gerar",  # type: ignore[arg-type]
                retorno=(
                    RetornoInstrucao(
                        estado=c.instrucao.estado,  # type: ignore[arg-type]
                        motivo=c.instrucao.motivo_retorno,
                        em=c.instrucao.retorno_em,
                    )
                    if c.instrucao
                    else None
                ),
                excecoes=[ExcecaoCurta(id=e.id, tipo=e.tipo, estado=e.estado) for e in c.excecoes],
            )
            for c in contribuicoes
        ],
    )


@router.post("/banco/contribuicoes/{contribuicao_id}/incumprimento")
async def reportar_incumprimento(
    contribuicao_id: UUID, user: Supervisor, session: Sessao, redis: RedisDep, chave: Chave
) -> ExcecaoDetalhe:
    """Regra 6.5: o supervisor do banco reporta que o cliente não pagou esta contribuição.
    Bloqueia novas candidaturas do participante até a exceção ser resolvida. Só para os
    clientes do próprio banco (TC-17: de outro banco, 404). Repetir devolve a mesma exceção.
    A confirmar com o banco piloto. Caminho novo."""
    await limitar(
        redis,
        f"incumprimentos:{user['sub']}",
        parametros_liquidacao().incumprimentos_por_minuto,
        60,
    )
    excecao = await clkc.reportar_incumprimento(
        session, _banco_do(user), contribuicao_id, uuid.UUID(user["sub"])
    )
    return await _detalhe_excecao(session, *await portal.obter_excecao(session, excecao.id))


# --- O05: lotes (RF-LIQ-04, RF-BKO-04) ------------------------------------------------------------


class LoteResumo(BaseModel):
    id: UUID
    banco_id: UUID  # o banco para onde vai o ficheiro
    banco: str
    tipo: TipoLote
    estado: EstadoLote
    data_valor: date
    total: int  # cêntimos
    registos: int
    gerado_por: str  # job:<nome> ou operador
    gerado_por_operador_id: UUID | None
    gerado_em: datetime
    por_aprovar: bool
    pode_aprovar: bool  # por aprovar e não gerado por quem pede (quatro olhos)
    aprovado_por: UUID | None
    aprovado_em: datetime | None
    recusado_por: UUID | None
    recusado_em: datetime | None
    motivo_recusa: str | None
    enviado_em: datetime | None
    erro_envio: str | None


async def _resumos_lotes(
    session: AsyncSession, lotes: list[Lote], operador_id: uuid.UUID
) -> list[LoteResumo]:
    bancos = await onboarding.nomes_dos_bancos(session, {lote.banco_id for lote in lotes})
    resumos = []
    for lote in lotes:
        # Desde a revisão S4, também um lote de cobrança fora do padrão fica por aprovar.
        por_aprovar = lote.estado == "gerado"
        resumos.append(
            LoteResumo(
                id=lote.id,
                banco_id=lote.banco_id,
                banco=bancos.get(lote.banco_id, ""),
                tipo=lote.tipo,  # type: ignore[arg-type]
                estado=lote.estado,  # type: ignore[arg-type]
                data_valor=lote.data_valor,
                total=lote.total,
                registos=lote.registos,
                gerado_por=f"job:{lote.gerado_por_job}" if lote.gerado_por_job else "operador",
                gerado_por_operador_id=lote.gerado_por_operador_id,
                gerado_em=lote.criado_em,
                por_aprovar=por_aprovar,
                pode_aprovar=por_aprovar and lote.gerado_por_operador_id != operador_id,
                aprovado_por=lote.aprovado_por,
                aprovado_em=lote.aprovado_em,
                recusado_por=lote.recusado_por,
                recusado_em=lote.recusado_em,
                motivo_recusa=lote.motivo_recusa,
                enviado_em=lote.enviado_em,
                erro_envio=lote.erro_envio,
            )
        )
    return resumos


@router.get("/admin/lotes")
async def lotes(
    user: Financeiro,
    session: Sessao,
    estado: EstadoLote | None = None,
    tipo: TipoLote | None = None,
    pagina: Annotated[int, Query(ge=0, le=1000)] = 0,
) -> list[LoteResumo]:
    """RF-BKO-04, O05: os lotes, mais recentes primeiro, 100 por página."""
    return await _resumos_lotes(
        session, await portal.listar_lotes(session, estado, tipo, pagina), uuid.UUID(user["sub"])
    )


class InstrucaoLinha(BaseModel):
    id: UUID
    referencia: str
    tipo: Literal["debito", "credito"]
    finalidade: str
    valor: int
    destino: Literal["participante", "banco", "kixi"]
    conta_mascarada: str | None  # 0040 •••• 8901 (participante)
    banco_destino: str | None  # comissões
    referencia_kixikila: str | None
    ciclo_numero: int | None
    estado: str
    motivo_retorno: str | None
    retorno_em: datetime | None
    saldo_razao: int | None  # o que o razão deve a este destino (ou a contribuição)
    confere: bool | None


class ComparacaoRazao(BaseModel):
    total_lote: int
    instrucoes_que_conferem: int
    instrucoes_que_nao_conferem: int
    confere: bool


class ExtratoLote(BaseModel):
    """A2: o extrato do FLG que conta para aprovar o lote (data ≥ data-valor)."""

    data: date
    saldo_final: int  # cêntimos, do banco de custódia
    saldo_razao: int  # o saldo do FLG no razão nessa data
    confere: bool


class LoteDetalhe(BaseModel):
    lote: LoteResumo
    instrucoes: list[InstrucaoLinha]
    razao: ComparacaoRazao
    # Aditivo (revisão S4): só nos lotes de pagamentos, comissões e receita; None sem extrato.
    extrato: ExtratoLote | None = None


async def _detalhe_lote(session: AsyncSession, lote: Lote, operador_id: uuid.UUID) -> LoteDetalhe:
    [resumo] = await _resumos_lotes(session, [lote], operador_id)
    linhas = await portal.instrucoes_do_lote(session, lote)
    extrato = await portal.extrato_do_lote(session, lote)
    nao = sum(1 for linha in linhas if linha.confere is False)
    return LoteDetalhe(
        lote=resumo,
        instrucoes=[
            InstrucaoLinha(
                id=linha.instrucao.id,
                referencia=linha.instrucao.referencia,
                tipo=linha.instrucao.tipo,  # type: ignore[arg-type]
                finalidade=linha.instrucao.finalidade,
                valor=linha.instrucao.valor,
                destino=linha.instrucao.destino,  # type: ignore[arg-type]
                conta_mascarada=linha.conta_mascarada,
                banco_destino=linha.banco_destino,
                referencia_kixikila=linha.referencia_kixikila,
                ciclo_numero=linha.ciclo_numero,
                estado=linha.instrucao.estado,
                motivo_retorno=linha.instrucao.motivo_retorno,
                retorno_em=linha.instrucao.retorno_em,
                saldo_razao=linha.saldo_razao,
                confere=linha.confere,
            )
            for linha in linhas
        ],
        extrato=(
            ExtratoLote(
                data=extrato.data,
                saldo_final=extrato.saldo_final,
                saldo_razao=extrato.saldo_razao,
                confere=extrato.confere,
            )
            if extrato
            else None
        ),
        razao=ComparacaoRazao(
            total_lote=lote.total,
            instrucoes_que_conferem=sum(1 for linha in linhas if linha.confere),
            instrucoes_que_nao_conferem=nao,
            confere=nao == 0,
        ),
    )


@router.get("/admin/lotes/{lote_id}")
async def lote(lote_id: UUID, user: Financeiro, session: Sessao) -> LoteDetalhe:
    """O05: as instruções (contas mascaradas) e a comparação com o razão. Caminho novo."""
    return await _detalhe_lote(
        session, await portal.obter_lote(session, lote_id), uuid.UUID(user["sub"])
    )


class Aprovacao(BaseModel):
    # Step-up (ASVS V4.3): um código TOTP novo, que não pode ser o do login.
    codigo_totp: str = Field(min_length=6, max_length=8, pattern=r"^\d+$")


@router.post("/admin/lotes/{lote_id}/aprovar")
async def aprovar_lote(
    lote_id: UUID,
    pedido: Aprovacao,
    user: Financeiro,
    chave: Chave,
    session: Sessao,
    redis: RedisDep,
    fila: FilaDep,
) -> LoteDetalhe:
    """RF-LIQ-04, TC-12: um Financeiro aprova com um TOTP novo. Quem gerou o lote não o
    aprova (quatro olhos); um lote gerado por um job basta um Financeiro. Só depois de
    aprovado vai para a fila do gateway. Repetir com a mesma Idempotency-Key devolve o lote."""
    operador = uuid.UUID(user["sub"])
    await limitar(
        redis, f"aprovacoes:{operador}", parametros_liquidacao().aprovacoes_por_minuto, 60
    )
    repetido = await clkc.aprovacao_repetida(session, lote_id, operador, chave)
    if repetido is None:
        await identidade.confirmar_totp_operador(session, redis, operador, pedido.codigo_totp)
        repetido = await clkc.aprovar_lote(session, fila, lote_id, operador, chave)
    return await _detalhe_lote(session, repetido, operador)


class Recusa(BaseModel):
    motivo: str = Field(min_length=3, max_length=500)


@router.post("/admin/lotes/{lote_id}/recusar")
async def recusar_lote(
    lote_id: UUID,
    pedido: Recusa,
    user: Financeiro,
    chave: Chave,
    session: Sessao,
    redis: RedisDep,
) -> LoteDetalhe:
    """O lote não sai: as instruções são revogadas e o job seguinte gera outro, com
    referências novas. Exige motivo. A mesma Idempotency-Key devolve o lote; outra chave num
    lote já recusado dá 409 `ja_recusado`. Caminho novo."""
    operador = uuid.UUID(user["sub"])
    await limitar(redis, f"recusas:{operador}", parametros_liquidacao().aprovacoes_por_minuto, 60)
    lote = await clkc.recusar_lote(session, lote_id, operador, pedido.motivo, chave)
    return await _detalhe_lote(session, lote, operador)


# --- O07: exceções (RF-LIQ-05) ---------------------------------------------------------


@router.get("/admin/excecoes")
async def excecoes(
    user: Financeiro,
    session: Sessao,
    estado: Literal["aberta", "escalada", "resolvida", "por_resolver"] | None = "por_resolver",
    tipo: TipoExcecao | None = None,
    banco_id: UUID | None = None,
    pagina: Annotated[int, Query(ge=0, le=1000)] = 0,
) -> list[ExcecaoResumo]:
    """O07: por omissão, as que estão por resolver (abertas ou escaladas)."""
    return await _resumos_excecoes(
        session, await portal.listar_excecoes(session, estado, tipo, banco_id, pagina)
    )


@router.get("/admin/excecoes/{excecao_id}")
async def excecao(excecao_id: UUID, user: Financeiro, session: Sessao) -> ExcecaoDetalhe:
    """O07: a exceção e a cronologia (tabela `excecao_evento`). Caminho novo."""
    return await _detalhe_excecao(session, *await portal.obter_excecao(session, excecao_id))


class Nota(BaseModel):
    nota: str = Field(min_length=3, max_length=500)


class Resolucao(Nota):
    # A1 (aditivo): obrigatório para resolver um `envio_incerto`.
    decisao: Literal["nao_chegou", "chegou"] | None = None


ChaveOpcional = Annotated[str | None, Header(alias="Idempotency-Key", min_length=8, max_length=128)]


async def _limitar_excecoes(redis: Redis, operador: str) -> None:
    await limitar(redis, f"excecoes:{operador}", parametros_liquidacao().excecoes_por_minuto, 60)


@router.post("/admin/excecoes/{excecao_id}/escalar")
async def escalar_excecao(
    excecao_id: UUID,
    pedido: Nota,
    user: Financeiro,
    session: Sessao,
    redis: RedisDep,
    chave: ChaveOpcional = None,
) -> ExcecaoDetalhe:
    """O07: escala, com nota. Com `Idempotency-Key` (opcional, para não partir clientes
    antigos), a mesma chave devolve a exceção e outra chave numa já escalada dá 409.
    Caminho novo."""
    await _limitar_excecoes(redis, user["sub"])
    await clkc.escalar_excecao(session, excecao_id, uuid.UUID(user["sub"]), pedido.nota, chave)
    return await _detalhe_excecao(session, *await portal.obter_excecao(session, excecao_id))


@router.post("/admin/excecoes/{excecao_id}/resolver")
async def resolver_excecao(
    excecao_id: UUID,
    pedido: Resolucao,
    user: Financeiro,
    chave: Chave,
    session: Sessao,
    redis: RedisDep,
) -> ExcecaoDetalhe:
    """O07, "Registar crédito": resolve com nota obrigatória. **Não lança dinheiro**: só um
    retorno do banco credita uma contribuição. Num pagamento recusado pelo banco, gera um
    lote de pagamento novo, por aprovar por outra pessoa. Um `envio_incerto` exige
    `decisao` (422 `decisao_obrigatoria`); um `incumprimento_reportado` exige outra pessoa
    que não quem o abriu ou escalou (403 `quatro_olhos`). A mesma Idempotency-Key devolve a
    exceção; outra chave numa já resolvida dá 409 `ja_resolvida`."""
    await _limitar_excecoes(redis, user["sub"])
    await clkc.resolver_excecao(
        session, excecao_id, uuid.UUID(user["sub"]), pedido.nota, chave, pedido.decisao
    )
    return await _detalhe_excecao(session, *await portal.obter_excecao(session, excecao_id))


# --- O01: painel (parcial) -------------------------------------------------------------


class EstadoBalancete(BaseModel):
    equilibrado: bool
    total: int
    transacoes_desequilibradas: int
    contas_com_natureza_errada: int
    verificado_em: datetime  # a hora do último job de verificação (L6)
    flg_confere: bool | None = None  # aditivo (A2): None sem extrato


class ReceitasDoMes(BaseModel):
    """RF-BKO-05 (parcial): o que a Kixi reconheceu no mês, pelo razão. Cêntimos."""

    mes: str  # AAAA-MM
    comissoes_liquidas: int  # Receita Kixi — comissões, sem o IVA
    iva_comissoes: int
    taxas_liquidas: int  # Receita Kixi — taxa anual, sem o IVA
    iva_taxas: int


class Receitas(BaseModel):
    mes_atual: ReceitasDoMes
    mes_anterior: ReceitasDoMes


class CabecasDoMes(BaseModel):
    mes: str  # AAAA-MM
    cabecas_pagas: int
    valor_pago: int  # cêntimos


class PainelAdmin(BaseModel):
    lotes_por_aprovar: int
    valor_por_aprovar: int
    excecoes_por_resolver: int
    excecoes_por_tipo: dict[str, int]
    balancete: EstadoBalancete
    cabecas_pagas_mes: int
    valor_pago_mes: int
    # Aditivos (S5, RF-BKO-05): as receitas do mês atual e do anterior, e as cabeças pagas
    # nos últimos 6 meses (do mais antigo ao atual) para o gráfico.
    receitas: Receitas | None = None
    cabecas_por_mes: list[CabecasDoMes] = Field(default_factory=list)


def _receitas_do_mes(r: portal.ReceitasMes) -> ReceitasDoMes:
    return ReceitasDoMes(
        mes=r.mes,
        comissoes_liquidas=r.comissoes_liquidas,
        iva_comissoes=r.iva_comissoes,
        taxas_liquidas=r.taxas_liquidas,
        iva_taxas=r.iva_taxas,
    )


@router.get("/admin/painel")
async def painel(user: Leitura, session: Sessao) -> PainelAdmin:
    """O01 (parcial, RF-BKO-04, RF-BKO-05): lotes por aprovar, exceções, balancete, cabeças
    pagas no mês e nos últimos 6 meses, e receitas (comissões e taxas anuais, com o IVA à
    parte) do mês atual e do anterior. Caminho novo."""
    p = await portal.painel(session, mercado.hoje())
    v = p.verificacao
    atual, anterior = p.receitas
    return PainelAdmin(
        lotes_por_aprovar=p.lotes_por_aprovar,
        valor_por_aprovar=p.valor_por_aprovar,
        excecoes_por_resolver=p.excecoes_por_resolver,
        excecoes_por_tipo=p.excecoes_por_tipo,
        balancete=EstadoBalancete(
            equilibrado=v.equilibrado,
            total=v.total,
            transacoes_desequilibradas=v.transacoes_desequilibradas,
            contas_com_natureza_errada=v.contas_com_natureza_errada,
            verificado_em=v.em,
            flg_confere=v.flg_confere,
        ),
        cabecas_pagas_mes=p.cabecas_pagas_mes,
        valor_pago_mes=p.valor_pago_mes,
        receitas=Receitas(
            mes_atual=_receitas_do_mes(atual), mes_anterior=_receitas_do_mes(anterior)
        ),
        cabecas_por_mes=[
            CabecasDoMes(mes=c.mes, cabecas_pagas=c.cabecas_pagas, valor_pago=c.valor_pago)
            for c in p.cabecas_por_mes
        ],
    )
