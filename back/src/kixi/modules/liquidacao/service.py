"""Interface pública do módulo liquidacao.

CLKC: calendário, lotes, reconciliação, exceções e pagamentos (RF-LIQ).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

Duas camadas, por causa das dependências entre módulos:

- o calendário, os ciclos e as consultas às tabelas deste módulo estão aqui e não usam
  outros módulos: `mercado`, `onboarding` e `candidaturas` dependem delas;
- os casos de uso da CLKC (`clkc.py`) usam os serviços desses módulos (a kixikila, as
  participações, as contas, os bancos e o razão). As funções no fim deste ficheiro
  delegam neles, com uma importação tardia para não criar um ciclo de importações.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.money import Centimos, imposto_incluido, percentagem
from kixi.modules.liquidacao.calendario import (
    datas_dos_ciclos,
    dias_uteis_depois,
    e_dia_util,
    primeiro_dia_util_do_mes,
)
from kixi.modules.liquidacao.models import Ciclo, Contribuicao, Excecao, Instrucao
from kixi.modules.parametros.service import feriados_entre, parametros_financeiros

if TYPE_CHECKING:
    from kixi.core.fila import Fila
    from kixi.modules.liquidacao.clkc import (
        ConferenciaFlg,
        ResultadoCobranca,
        ResultadoD0,
        ResultadoExtrato,
        ResultadoReparticao,
        ResultadoRetorno,
    )
    from kixi.modules.razao.service import Verificacao

__all__ = [
    "Ciclo",
    "ContribuicaoCreditada",
    "DatasCiclo",
    "PagamentoConfirmado",
    "ResumoBanco",
    "SimulacaoCiclo",
    "calendario",
    "cancelar_ciclos",
    "ciclos_da_kixikila",
    "ciclos_das_kixikilas",
    "ciclos_dos_beneficiarios",
    "ciclos_por_cobrar_entre",
    "conferir_flg",
    "contas_destino_em_falta",
    "contribuicoes_creditadas",
    "dia_util",
    "enviar_lotes_aprovados",
    "excecoes_para_relatorio",
    "gerar_ciclos",
    "gerar_lotes_cobranca",
    "importar_extrato",
    "importar_retorno",
    "liquidar_ciclos_d0",
    "liquido_do_beneficiario",
    "pagamentos_confirmados",
    "pagamentos_confirmados_entre",
    "primeiro_dia_util",
    "registar_envio",
    "registar_mensagem_recusada",
    "reparticao_mensal",
    "resumo_do_banco",
    "simular_ciclo",
    "somar_dias_uteis",
    "utilizadores_com_incumprimento",
    "verificar_balancete",
]


def _feriados_a_volta(dia: date, dias: int = 60) -> frozenset[date]:
    return feriados_entre(dia - timedelta(days=dias), dia + timedelta(days=dias))


def somar_dias_uteis(inicio: date, dias: int) -> date:
    """`dias` dias úteis depois de `inicio`, com os feriados de Angola (regra 6.2)."""
    return dias_uteis_depois(
        inicio, dias, feriados_entre(inicio, inicio + timedelta(days=dias * 3 + 30))
    )


def dia_util(dia: date) -> bool:
    return e_dia_util(dia, _feriados_a_volta(dia, 1))


def primeiro_dia_util(ano: int, mes: int) -> date:
    return primeiro_dia_util_do_mes(ano, mes, _feriados_a_volta(date(ano, mes, 1), 20))


def liquido_do_beneficiario(contribuicao: int, participantes: int) -> Centimos:
    """O que se recebe na sua vez: cabeça − 1% de comissão (regra 6.1; mercado 07 e 08)."""
    cabeca = contribuicao * participantes
    return Centimos(cabeca - percentagem(cabeca, parametros_financeiros().comissao_sobre_cabeca))


@dataclass(frozen=True, slots=True)
class SimulacaoCiclo:
    cabeca: int
    comissao: int
    parte_kixi: int  # K, com o IVA incluído
    parte_bancos: int
    liquido_beneficiario: int
    iva: int  # contido em K (regras 6.1 e 6.6)
    receita_kixi: int  # K − IVA


def simular_ciclo(contribuicao: int, participantes: int) -> SimulacaoCiclo:
    """Pré-visualização do ciclo no backoffice (O03), com as percentagens dos parâmetros."""
    p = parametros_financeiros()
    cabeca = contribuicao * participantes
    comissao = percentagem(cabeca, p.comissao_sobre_cabeca)
    kixi = percentagem(comissao, p.parte_kixi_da_comissao)
    iva = imposto_incluido(kixi, p.iva_taxa)
    return SimulacaoCiclo(
        cabeca, comissao, kixi, comissao - kixi, cabeca - comissao, iva, kixi - iva
    )


# --- RF-ORD-02: calendário ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DatasCiclo:
    numero: int
    data_instrucao: date  # D−5
    data_liquidacao: date  # D0, já em dia útil


def calendario(data_inicio: date, dia_salario: int, ciclos: int) -> list[DatasCiclo]:
    """As datas de cada ciclo (regra 6.2, TC-21): D0 = D-salário do banco criador + 2 dias
    úteis, o primeiro igual ou posterior à data de início; D−5 = 5 dias úteis antes."""
    p = parametros_financeiros()
    feriados = feriados_entre(
        data_inicio - timedelta(days=40), data_inicio + timedelta(days=31 * (ciclos + 2))
    )
    return [
        DatasCiclo(numero, instrucao, liquidacao)
        for numero, (instrucao, liquidacao) in enumerate(
            datas_dos_ciclos(
                data_inicio,
                dia_salario,
                ciclos,
                p.dias_antes_instrucao,
                feriados,
                p.dias_uteis_apos_salario,
            ),
            start=1,
        )
    ]


async def gerar_ciclos(
    session: AsyncSession,
    kixikila_id: uuid.UUID,
    data_inicio: date,
    dia_salario: int,
    beneficiarios: Sequence[uuid.UUID],
) -> list[Ciclo]:
    """Um ciclo por posição: `beneficiarios[k - 1]` recebe no ciclo k. **Sem commit** (na
    transação do sorteio). As datas e o beneficiário ficam imutáveis (migração 0006)."""
    ciclos = [
        Ciclo(
            kixikila_id=kixikila_id,
            numero=datas.numero,
            data_instrucao=datas.data_instrucao,
            data_liquidacao=datas.data_liquidacao,
            beneficiario_id=beneficiario,
            estado="agendado",
        )
        for datas, beneficiario in zip(
            calendario(data_inicio, dia_salario, len(beneficiarios)),
            beneficiarios,
            strict=True,
        )
    ]
    session.add_all(ciclos)
    await session.flush()
    return ciclos


async def ciclos_da_kixikila(session: AsyncSession, kixikila_id: uuid.UUID) -> list[Ciclo]:
    return list(
        (
            await session.scalars(
                select(Ciclo).where(Ciclo.kixikila_id == kixikila_id).order_by(Ciclo.numero)
            )
        ).all()
    )


async def ciclos_dos_beneficiarios(
    session: AsyncSession, participacao_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, Ciclo]:
    """O ciclo em que cada participação recebe."""
    if not participacao_ids:
        return {}
    ciclos = await session.scalars(
        select(Ciclo).where(Ciclo.beneficiario_id.in_(list(participacao_ids)))
    )
    return {c.beneficiario_id: c for c in ciclos}


async def cancelar_ciclos(session: AsyncSession, kixikila_id: uuid.UUID) -> None:
    """A kixikila foi cancelada antes de ativar: os ciclos agendados ficam cancelados (as
    datas e o beneficiário não mudam). **Sem commit**."""
    await session.execute(
        update(Ciclo)
        .where(Ciclo.kixikila_id == kixikila_id, Ciclo.estado == "agendado")
        .values(estado="cancelado")
    )


# --- Carteira (RF-CAR-01 a 03) e aviso de débito (RF-NOT-01): só leitura ----------------------


async def ciclos_das_kixikilas(
    session: AsyncSession, kixikila_ids: set[uuid.UUID]
) -> dict[uuid.UUID, list[Ciclo]]:
    """Os ciclos de cada kixikila, pelo número (próximos débitos e recebimentos)."""
    if not kixikila_ids:
        return {}
    ciclos: dict[uuid.UUID, list[Ciclo]] = {k: [] for k in kixikila_ids}
    for ciclo in await session.scalars(
        select(Ciclo).where(Ciclo.kixikila_id.in_(kixikila_ids)).order_by(Ciclo.numero)
    ):
        ciclos[ciclo.kixikila_id].append(ciclo)
    return ciclos


async def ciclos_por_cobrar_entre(session: AsyncSession, inicio: date, fim: date) -> list[Ciclo]:
    """Ciclos ainda agendados com o D−5 entre `inicio` e `fim` (aviso prévio do débito)."""
    return list(
        (
            await session.scalars(
                select(Ciclo)
                .where(
                    Ciclo.estado == "agendado",
                    Ciclo.data_instrucao >= inicio,
                    Ciclo.data_instrucao <= fim,
                )
                .order_by(Ciclo.data_instrucao, Ciclo.id)
            )
        ).all()
    )


@dataclass(frozen=True, slots=True)
class ContribuicaoCreditada:
    id: uuid.UUID
    kixikila_id: uuid.UUID
    participacao_id: uuid.UUID
    banco_id: uuid.UUID
    valor: int  # cêntimos
    ciclo_numero: int
    data_instrucao: date  # D−5: o débito
    data_liquidacao: date
    creditada_em: datetime | None  # sempre preenchida numa creditada (CHECK)


async def contribuicoes_creditadas(
    session: AsyncSession, utilizador_id: uuid.UUID
) -> list[ContribuicaoCreditada]:
    """As contribuições do próprio que chegaram ao FLG (RF-CAR-02). Filtradas pelo dono
    (FK composta com a participação): nunca as de outra pessoa."""
    linhas = await session.execute(
        select(Contribuicao, Ciclo)
        .join(Ciclo, Ciclo.id == Contribuicao.ciclo_id)
        .where(Contribuicao.utilizador_id == utilizador_id, Contribuicao.estado == "creditada")
        .order_by(Ciclo.data_instrucao.desc(), Contribuicao.id.desc())
    )
    return [
        ContribuicaoCreditada(
            id=c.id,
            kixikila_id=ciclo.kixikila_id,
            participacao_id=c.participacao_id,
            banco_id=c.banco_id,
            valor=c.valor,
            ciclo_numero=ciclo.numero,
            data_instrucao=ciclo.data_instrucao,
            data_liquidacao=ciclo.data_liquidacao,
            creditada_em=c.creditada_em,
        )
        for c, ciclo in linhas.all()
    ]


@dataclass(frozen=True, slots=True)
class PagamentoConfirmado:
    instrucao_id: uuid.UUID
    kixikila_id: uuid.UUID
    participacao_id: uuid.UUID
    valor: int  # cêntimos: a cabeça líquida (já sem a comissão)
    ciclo_numero: int
    data_liquidacao: date  # D0
    confirmado_em: datetime | None


async def pagamentos_confirmados(
    session: AsyncSession, participacao_ids: Sequence[uuid.UUID]
) -> list[PagamentoConfirmado]:
    """Os recebimentos: a instrução de pagamento do ciclo de que a participação é
    beneficiária, confirmada pelo banco (`executada`). Quem chama passa só as participações
    do próprio (isolamento)."""
    if not participacao_ids:
        return []
    linhas = await session.execute(
        select(Instrucao, Ciclo)
        .join(Ciclo, Ciclo.id == Instrucao.ciclo_id)
        .where(
            Instrucao.finalidade == "pagamento",
            Instrucao.estado == "executada",
            Ciclo.beneficiario_id.in_(list(participacao_ids)),
        )
        .order_by(Ciclo.data_liquidacao.desc(), Instrucao.id.desc())
    )
    return [
        PagamentoConfirmado(
            instrucao_id=i.id,
            kixikila_id=ciclo.kixikila_id,
            participacao_id=ciclo.beneficiario_id,
            valor=i.valor,
            ciclo_numero=ciclo.numero,
            data_liquidacao=ciclo.data_liquidacao,
            confirmado_em=i.retorno_em,
        )
        for i, ciclo in linhas.all()
    ]


# --- Relatórios (RF-BKO-05): só leitura, sem dados pessoais -----------------------------------


def _inicio_do_dia(dia: date) -> datetime:
    """O instante em que começa `dia` no fuso de Angola."""
    return datetime.combine(dia, time(0), tzinfo=ZoneInfo(get_settings().fuso_horario))


async def excecoes_para_relatorio(
    session: AsyncSession, desde: date, ate: date, banco_id: uuid.UUID | None
) -> list[tuple[str, str, uuid.UUID | None, date, date | None]]:
    """As exceções em aberto em algum momento entre `desde` e `ate` (inclusive): abertas até
    ao fim de `ate` e não resolvidas antes de `desde` (a confirmar: só as abertas no
    período?). Cada uma é (tipo, estado, banco responsável, aberta_em, resolvida_em), com as
    datas no fuso de Angola. Nada de cliente, chave, detalhe nem notas (RNF-13)."""
    zona = ZoneInfo(get_settings().fuso_horario)
    consulta = (
        select(
            Excecao.tipo, Excecao.estado, Excecao.banco_id, Excecao.criado_em, Excecao.resolvida_em
        )
        .where(
            Excecao.criado_em < _inicio_do_dia(ate + timedelta(days=1)),
            (Excecao.resolvida_em.is_(None)) | (Excecao.resolvida_em >= _inicio_do_dia(desde)),
        )
        .order_by(Excecao.criado_em, Excecao.id)
    )
    if banco_id is not None:
        consulta = consulta.where(Excecao.banco_id == banco_id)
    return [
        (
            tipo,
            estado,
            banco,
            aberta.astimezone(zona).date(),
            resolvida.astimezone(zona).date() if resolvida else None,
        )
        for tipo, estado, banco, aberta, resolvida in (await session.execute(consulta)).all()
    ]


async def pagamentos_confirmados_entre(
    session: AsyncSession, desde: datetime, ate: datetime
) -> list[tuple[uuid.UUID, int]]:
    """As cabeças pagas e confirmadas pelo banco (instrução de pagamento `executada`) com o
    retorno em [desde, ate[: (participação beneficiária, valor). Quem chama agrupa pelo
    banco do beneficiário (relatório de volume)."""
    linhas = await session.execute(
        select(Ciclo.beneficiario_id, Instrucao.valor)
        .join(Ciclo, Ciclo.id == Instrucao.ciclo_id)
        .where(
            Instrucao.finalidade == "pagamento",
            Instrucao.estado == "executada",
            Instrucao.retorno_em >= desde,
            Instrucao.retorno_em < ate,
        )
    )
    return [(beneficiario, int(valor)) for beneficiario, valor in linhas.all()]


# --- Regra 6.5: incumprimento reportado pelo banco --------------------------------------------


async def utilizadores_com_incumprimento(
    session: AsyncSession, utilizador_ids: set[uuid.UUID]
) -> set[uuid.UUID]:
    """Quem tem um incumprimento reportado pelo banco e ainda por resolver: não pode fazer
    novas candidaturas (regra 6.3)."""
    if not utilizador_ids:
        return set()
    linhas = await session.scalars(
        select(Excecao.utilizador_id)
        .where(
            Excecao.tipo == "incumprimento_reportado",
            Excecao.estado != "resolvida",
            Excecao.utilizador_id.in_(utilizador_ids),
        )
        .distinct()
    )
    return {u for u in linhas if u is not None}


# --- B02: o painel do banco (RF-BKO-02) -------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProximoCiclo:
    ciclo_id: uuid.UUID
    kixikila_id: uuid.UUID
    numero: int
    data_instrucao: date
    data_liquidacao: date
    estado: str


@dataclass(frozen=True, slots=True)
class ResumoBanco:
    contribuicoes_mes: int  # dos clientes do banco, em ciclos com D0 neste mês
    creditadas_mes: int
    em_falta_mes: int  # pendentes ou em falha com o D0 já passado
    valor_mes: int  # cêntimos
    proximo: ProximoCiclo | None


async def resumo_do_banco(
    session: AsyncSession, banco_id: uuid.UUID, kixikila_ids: set[uuid.UUID], hoje: date
) -> ResumoBanco:
    """As contribuições do mês dos clientes do banco e o próximo ciclo das kixikilas em que
    o banco tem clientes (`kixikila_ids`, vindos das participações)."""
    inicio = hoje.replace(day=1)
    fim = (inicio + timedelta(days=32)).replace(day=1)
    passou = (Ciclo.data_liquidacao < hoje).label("passou")
    linhas = (
        await session.execute(
            select(
                Contribuicao.estado,
                passou,
                func.count(),
                func.coalesce(func.sum(Contribuicao.valor), 0),
            )
            .join(Ciclo, Ciclo.id == Contribuicao.ciclo_id)
            .where(
                Contribuicao.banco_id == banco_id,
                Ciclo.data_liquidacao >= inicio,
                Ciclo.data_liquidacao < fim,
            )
            .group_by(Contribuicao.estado, passou)
        )
    ).all()
    total = creditadas = em_falta = valor = 0
    for estado, passou, n, soma in linhas:
        total += int(n)
        valor += int(soma)
        if estado == "creditada":
            creditadas += int(n)
        elif passou or estado == "falha":
            em_falta += int(n)
    proximo = None
    if kixikila_ids:
        ciclo = await session.scalar(
            select(Ciclo)
            .where(
                Ciclo.kixikila_id.in_(kixikila_ids),
                Ciclo.data_liquidacao >= hoje,
                Ciclo.estado.not_in(("cancelado", "fechado")),
            )
            .order_by(Ciclo.data_liquidacao, Ciclo.id)
            .limit(1)
        )
        if ciclo is not None:
            proximo = ProximoCiclo(
                ciclo.id,
                ciclo.kixikila_id,
                ciclo.numero,
                ciclo.data_instrucao,
                ciclo.data_liquidacao,
                ciclo.estado,
            )
    return ResumoBanco(total, creditadas, em_falta, valor, proximo)


# --- Casos de uso da CLKC (clkc.py) -----------------------------------------------------------
# Importação tardia: a CLKC usa mercado, candidaturas, identidade e onboarding, que usam
# este ficheiro (calendário e ciclos).


def _clkc() -> Any:
    from kixi.modules.liquidacao import clkc

    return clkc


async def gerar_lotes_cobranca(
    session: AsyncSession, fila: "Fila", hoje: date | None = None
) -> "ResultadoCobranca":
    """RF-LIQ-01 (D−5): ver `clkc.gerar_lotes_cobranca`."""
    resultado: ResultadoCobranca = await _clkc().gerar_lotes_cobranca(session, fila, hoje)
    return resultado


async def liquidar_ciclos_d0(session: AsyncSession, hoje: date | None = None) -> "ResultadoD0":
    """RF-LIQ-03, 05 (D0): ver `clkc.liquidar_ciclos_d0`."""
    resultado: ResultadoD0 = await _clkc().liquidar_ciclos_d0(session, hoje)
    return resultado


async def reparticao_mensal(
    session: AsyncSession, hoje: date | None = None
) -> "ResultadoReparticao":
    """RF-LIQ-07: ver `clkc.reparticao_mensal`."""
    resultado: ResultadoReparticao = await _clkc().reparticao_mensal(session, hoje)
    return resultado


async def registar_envio(session: AsyncSession, envelope: object) -> None:
    """`kixi.liquidacao.registar_envio` (contrato da fila): ver `clkc.registar_envio`."""
    await _clkc().registar_envio(session, envelope)


async def importar_retorno(session: AsyncSession, envelope: object) -> "ResultadoRetorno":
    """`kixi.liquidacao.importar_retorno` (RF-LIQ-02, 06): ver `clkc.importar_retorno`."""
    resultado: ResultadoRetorno = await _clkc().importar_retorno(session, envelope)
    return resultado


async def enviar_lotes_aprovados(
    session: AsyncSession, fila: "Fila", agora: datetime | None = None
) -> int:
    """Volta a pôr na fila os lotes aprovados que o gateway ainda não confirmou."""
    enviados: int = await _clkc().enviar_lotes_aprovados(session, fila, agora)
    return enviados


async def verificar_balancete(session: AsyncSession) -> "Verificacao":
    """RF-RAZ-05: ver `clkc.verificar_balancete`."""
    verificacao: Verificacao = await _clkc().verificar_balancete(session)
    return verificacao


async def importar_extrato(session: AsyncSession, envelope: object) -> "ResultadoExtrato":
    """`kixi.liquidacao.importar_extrato` (contrato v1.1, A2): ver `clkc.importar_extrato`."""
    resultado: ResultadoExtrato = await _clkc().importar_extrato(session, envelope)
    return resultado


async def registar_mensagem_recusada(
    session: AsyncSession, tarefa: str, envelope: object, motivo: str
) -> None:
    """Contrato v1.1: abre `mensagem_recusada` só com os metadados. Faz commit."""
    await _clkc().registar_mensagem_recusada(session, tarefa, envelope, motivo)


async def conferir_flg(session: AsyncSession, ate: date | None = None) -> "ConferenciaFlg | None":
    """A2: o último extrato do FLG (até `ate`) e o saldo do razão nessa data."""
    conferencia: ConferenciaFlg | None = await _clkc().conferir_flg(session, ate=ate)
    return conferencia


async def contas_destino_em_falta(session: AsyncSession) -> list[str]:
    """M3: códigos sem conta de destino configurada (bancos ativos e KIXI)."""
    em_falta: list[str] = await _clkc().contas_destino_em_falta(session)
    return em_falta
