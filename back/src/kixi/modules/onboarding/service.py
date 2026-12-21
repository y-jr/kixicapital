"""Interface pública do módulo onboarding.

Pedidos de validação bancária e salário validado (RF-ONB).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

Isolamento entre bancos (secção 3, TC-17): tudo o que o portal do banco lê ou decide passa
o `banco_id` do operador, e uma validação de outro banco dá 404, como se não existisse.
"""

import calendar
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.excecoes import ErroNegocio
from kixi.modules.auditoria.service import com_acao
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.notificacoes import service as notificacoes
from kixi.modules.onboarding.models import Banco, ValidacaoBancaria
from kixi.modules.parametros.service import parametros_validacao

__all__ = [
    "Banco",
    "DadosBanco",
    "EstadoValidacao",
    "ResumoValidacao",
    "alterar_banco",
    "apagar_pedidos_de",
    "banco_ativo",
    "banco_custodia",
    "banco_por_codigo",
    "bancos_por_ids",
    "criar_banco",
    "criar_pedido",
    "decidir",
    "estado_do_participante",
    "listar_bancos",
    "listar_bancos_ativos",
    "listar_validacoes",
    "nome_do_banco",
    "nomes_dos_bancos",
    "obter_validacao",
    "pedir_revalidacao",
    "salario_validado_vigente",
    "salarios_vigentes",
    "validacao_vigente",
    "validacoes_pendentes",
    "validar_banco",
]

EstadoValidacao = str  # pendente | aprovada | rejeitada | expirada


def _agora() -> datetime:
    return datetime.now(UTC)


def _hoje() -> date:
    return datetime.now(ZoneInfo(get_settings().fuso_horario)).date()


def _mais_meses(instante: datetime, meses: int) -> datetime:
    mes = instante.month - 1 + meses
    ano, mes = instante.year + mes // 12, mes % 12 + 1
    # 29/02 ou 31 de um mês curto: último dia do mês de destino. (Até ao S5, um dia de 1 a
    # 27 caía sempre no dia 28: o ciclo de tentativas era um range vazio.)
    return instante.replace(
        year=ano, month=mes, day=min(instante.day, calendar.monthrange(ano, mes)[1])
    )


_CONTROLO = re.compile("[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


def _nao_encontrada() -> ErroNegocio:
    return ErroNegocio("nao_encontrado", "Validação não encontrada.", status=404)


@dataclass(frozen=True, slots=True)
class ResumoValidacao:
    """O que o participante vê (mockups 06 e 16, RF-ONB-05)."""

    id: uuid.UUID
    estado: EstadoValidacao
    banco_id: uuid.UUID
    banco_nome: str
    pedido_em: datetime
    prazo_decisao: date
    decidido_em: datetime | None
    salario_validado: int | None
    expira_em: datetime | None
    motivo: str | None


def estado_efetivo(validacao: ValidacaoBancaria, agora: datetime) -> EstadoValidacao:
    """Uma aprovada cujo prazo passou conta como expirada (RF-ONB-04)."""
    if (
        validacao.estado == "aprovada"
        and validacao.expira_em is not None
        and validacao.expira_em <= agora
    ):
        return "expirada"
    return validacao.estado


# --- Bancos ----------------------------------------------------------------------------------


async def banco_ativo(session: AsyncSession, banco_id: uuid.UUID) -> bool:
    """O banco existe e aceita participantes (registo, RF-AUT-01)."""
    ativo = await session.scalar(select(Banco.ativo).where(Banco.id == banco_id))
    return bool(ativo)


async def listar_bancos_ativos(session: AsyncSession) -> list[Banco]:
    """Bancos que aceitam participantes, por nome (registo, ecrã 05)."""
    return list(
        (
            await session.scalars(select(Banco).where(Banco.ativo.is_(True)).order_by(Banco.nome))
        ).all()
    )


async def nomes_dos_bancos(
    session: AsyncSession, banco_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not banco_ids:
        return {}
    linhas = await session.execute(select(Banco.id, Banco.nome).where(Banco.id.in_(banco_ids)))
    return {banco: nome for banco, nome in linhas.all()}


async def nome_do_banco(session: AsyncSession, banco_id: uuid.UUID) -> str:
    return (await session.scalar(select(Banco.nome).where(Banco.id == banco_id))) or ""


async def bancos_por_ids(
    session: AsyncSession, banco_ids: set[uuid.UUID]
) -> dict[uuid.UUID, Banco]:
    """Código, nome, D-salário e custódia (CLKC). Só leitura."""
    if not banco_ids:
        return {}
    return {b.id: b for b in await session.scalars(select(Banco).where(Banco.id.in_(banco_ids)))}


async def banco_por_codigo(session: AsyncSession, codigo: str) -> Banco | None:
    """O banco de um ficheiro de retorno (contrato da fila: o gateway manda o código)."""
    return await session.scalar(select(Banco).where(Banco.codigo == codigo))


async def banco_custodia(session: AsyncSession) -> Banco | None:
    """O banco de custódia do FLG (questão 3 da secção 16: o banco piloto). Se houver mais
    do que um marcado, é um erro de configuração e não se escolhe nenhum."""
    custodia = list(
        (await session.scalars(select(Banco).where(Banco.custodia_flg.is_(True)).limit(2))).all()
    )
    return custodia[0] if len(custodia) == 1 else None


# --- RF-ONB-01: pedido de validação ----------------------------------------------------------


async def criar_pedido(
    session: AsyncSession,
    *,
    utilizador_id: uuid.UUID,
    banco_id: uuid.UUID,
    conta_bancaria_id: uuid.UUID,
) -> ValidacaoBancaria:
    """Cria o pedido na transação do chamador (registo ou revalidação). O prazo conta em
    dias úteis, com os feriados de Angola (mockups 06 e B03)."""
    p = parametros_validacao()
    validacao = ValidacaoBancaria(
        utilizador_id=utilizador_id,
        banco_id=banco_id,
        conta_bancaria_id=conta_bancaria_id,
        estado="pendente",
        prazo_decisao=liquidacao.somar_dias_uteis(_hoje(), p.prazo_decisao_dias_uteis),
    )
    session.add(validacao)
    await session.flush()
    return validacao


async def apagar_pedidos_de(session: AsyncSession, utilizador_id: uuid.UUID) -> None:
    """Só para registos pendentes que expiram (identidade): o pedido nunca foi decidido."""
    await session.execute(
        delete(ValidacaoBancaria).where(
            ValidacaoBancaria.utilizador_id == utilizador_id,
            ValidacaoBancaria.estado == "pendente",
        )
    )


# --- RF-BKO-01, RF-ONB-02: fila e decisão do banco ------------------------------------------


TAMANHO_PAGINA = 100


async def listar_validacoes(
    session: AsyncSession,
    banco_id: uuid.UUID,
    estado: EstadoValidacao | None = None,
    pagina: int = 0,
) -> list[ValidacaoBancaria]:
    """Fila do banco (B03). Pendentes primeiro, por prazo; as outras, mais recentes primeiro.
    Paginada: as decididas nunca escondem as pendentes."""
    consulta = select(ValidacaoBancaria).where(ValidacaoBancaria.banco_id == banco_id)
    agora = _agora()
    if estado == "expirada":
        consulta = consulta.where(
            ValidacaoBancaria.estado == "aprovada", ValidacaoBancaria.expira_em <= agora
        )
    elif estado == "aprovada":
        consulta = consulta.where(
            ValidacaoBancaria.estado == "aprovada", ValidacaoBancaria.expira_em > agora
        )
    elif estado is not None:
        consulta = consulta.where(ValidacaoBancaria.estado == estado)
    pendente_primeiro = case((ValidacaoBancaria.estado == "pendente", 0), else_=1)
    consulta = (
        consulta.order_by(
            pendente_primeiro,
            case((ValidacaoBancaria.estado == "pendente", ValidacaoBancaria.prazo_decisao)),
            ValidacaoBancaria.criado_em.desc(),
            ValidacaoBancaria.id,
        )
        .offset(max(pagina, 0) * TAMANHO_PAGINA)
        .limit(TAMANHO_PAGINA)
    )
    return list((await session.scalars(consulta)).all())


async def obter_validacao(
    session: AsyncSession, banco_id: uuid.UUID, validacao_id: uuid.UUID, *, bloquear: bool = False
) -> ValidacaoBancaria:
    consulta = select(ValidacaoBancaria).where(
        ValidacaoBancaria.id == validacao_id, ValidacaoBancaria.banco_id == banco_id
    )
    if bloquear:
        consulta = consulta.with_for_update()
    validacao = await session.scalar(consulta)
    if validacao is None:
        raise _nao_encontrada()  # também para validações de outro banco (TC-17)
    return validacao


async def decidir(
    session: AsyncSession,
    *,
    banco_id: uuid.UUID,
    validacao_id: uuid.UUID,
    operador_id: uuid.UUID,
    aprovado: bool,
    salario_mensal_liquido: int | None,
    titularidade_confirmada: bool,
    credito_regular: bool,
    motivo: str | None,
) -> ValidacaoBancaria:
    """RF-ONB-02/03: aprovar exige o salário (cêntimos) e as verificações; rejeitar exige o
    motivo, que o participante vê (RF-ONB-05). Uma só decisão por pedido. Faz commit."""
    validacao = await obter_validacao(session, banco_id, validacao_id, bloquear=True)
    if validacao.estado != "pendente":
        raise ErroNegocio("ja_decidida", "Esta validação já foi decidida.", status=409)
    # Sem caracteres de controlo nem de direção (bidi): o motivo é mostrado ao cliente.
    motivo = _CONTROLO.sub("", motivo or "").strip() or None
    agora = _agora()
    if aprovado:
        if not salario_mensal_liquido or salario_mensal_liquido <= 0:
            raise ErroNegocio("salario_obrigatorio", "Indique o salário mensal líquido.")
        if salario_mensal_liquido > parametros_validacao().salario_maximo_centimos:
            raise ErroNegocio(
                "salario_fora_do_limite",
                "O salário indicado está acima do limite. Confirme o valor (em Kz).",
            )
        if not (titularidade_confirmada and credito_regular):
            raise ErroNegocio(
                "verificacoes_incompletas",
                "Para aprovar, confirme a titularidade da conta e a situação de crédito.",
            )
    elif motivo is None:
        raise ErroNegocio("motivo_obrigatorio", "Indique o motivo da rejeição.")

    async with com_acao(session, "aprovar_validacao" if aprovado else "rejeitar_validacao"):
        validacao.estado = "aprovada" if aprovado else "rejeitada"
        validacao.titularidade_confirmada = titularidade_confirmada
        validacao.credito_regular = credito_regular
        validacao.salario_validado = salario_mensal_liquido if aprovado else None
        validacao.motivo = motivo
        validacao.validado_por = operador_id
        validacao.validado_em = agora
        validacao.expira_em = (
            _mais_meses(agora, parametros_validacao().validade_meses) if aprovado else None
        )
    # RF-ONB-05 (mockup 06: "avisamos-te por SMS"), na mesma transação (outbox). Sem o
    # motivo: pode ter dados do cliente; vê-se na app.
    await notificacoes.notificar(
        session,
        "validacao_aprovada" if aprovado else "validacao_rejeitada",
        utilizador_id=validacao.utilizador_id,
        referencia=str(validacao.id),
        dados={"banco": await nome_do_banco(session, banco_id), "validacao_id": validacao.id},
    )
    await session.commit()
    return validacao


async def pedir_revalidacao(
    session: AsyncSession, *, banco_id: uuid.UUID, validacao_id: uuid.UUID
) -> ValidacaoBancaria:
    """RF-ONB-04: o banco pede uma nova validação (também depois de uma rejeição). A
    anterior mantém-se até a nova ser decidida. Faz commit."""
    anterior = await obter_validacao(session, banco_id, validacao_id)
    if anterior.estado == "pendente":
        raise ErroNegocio("ja_pendente", "Este cliente já tem uma validação em curso.", 409)
    # Só sobre o pedido mais recente do cliente: um banco antigo não pode abrir pedidos
    # que bloqueiem a validação pelo banco atual (índice de uma só pendente).
    mais_recente = await _mais_recente(session, anterior.utilizador_id)
    if mais_recente is None or mais_recente.id != anterior.id:
        raise ErroNegocio(
            "nao_e_a_mais_recente", "Há uma validação mais recente para este cliente.", 409
        )
    async with com_acao(session, "pedir_revalidacao"):
        nova = await criar_pedido(
            session,
            utilizador_id=anterior.utilizador_id,
            banco_id=banco_id,
            conta_bancaria_id=anterior.conta_bancaria_id,
        )
    await notificacoes.notificar(
        session,
        "revalidacao_pedida",
        utilizador_id=anterior.utilizador_id,
        referencia=str(nova.id),
        dados={"banco": await nome_do_banco(session, banco_id), "validacao_id": nova.id},
    )
    await session.commit()
    return nova


# --- RF-ONB-03, 05: o que conta para o participante ------------------------------------------


async def _mais_recente(
    session: AsyncSession, utilizador_id: uuid.UUID
) -> ValidacaoBancaria | None:
    return await session.scalar(
        select(ValidacaoBancaria)
        .where(ValidacaoBancaria.utilizador_id == utilizador_id)
        .order_by(ValidacaoBancaria.criado_em.desc(), ValidacaoBancaria.id.desc())
        .limit(1)
    )


async def estado_do_participante(
    session: AsyncSession, utilizador_id: uuid.UUID
) -> ResumoValidacao | None:
    """O pedido mais recente, com o estado efetivo. Numa revalidação em curso, o que se
    mostra é a pendente; o salário que conta continua a ser o da aprovada em vigor."""
    validacao = await _mais_recente(session, utilizador_id)
    if validacao is None:
        return None
    return ResumoValidacao(
        id=validacao.id,
        estado=estado_efetivo(validacao, _agora()),
        banco_id=validacao.banco_id,
        banco_nome=await nome_do_banco(session, validacao.banco_id),
        pedido_em=validacao.criado_em,
        prazo_decisao=validacao.prazo_decisao,
        decidido_em=validacao.validado_em,
        salario_validado=validacao.salario_validado,
        expira_em=validacao.expira_em,
        motivo=validacao.motivo,
    )


async def _decisao_vigente(
    session: AsyncSession, utilizador_id: uuid.UUID
) -> ValidacaoBancaria | None:
    """Manda a decisão mais recente: uma revalidação rejeitada anula a aprovação anterior,
    mesmo que esta ainda não tenha expirado (revisão de segurança S1). Uma revalidação
    pendente não muda nada."""
    decisao = await session.scalar(
        select(ValidacaoBancaria)
        .where(
            ValidacaoBancaria.utilizador_id == utilizador_id,
            ValidacaoBancaria.estado.in_(("aprovada", "rejeitada")),
        )
        .order_by(ValidacaoBancaria.validado_em.desc(), ValidacaoBancaria.id.desc())
        .limit(1)
    )
    if decisao is None or estado_efetivo(decisao, _agora()) != "aprovada":
        return None
    return decisao


async def salarios_vigentes(
    session: AsyncSession, utilizador_ids: set[uuid.UUID], banco_id: uuid.UUID
) -> dict[uuid.UUID, int]:
    """`salario_validado_vigente` de vários participantes numa só consulta (fila B05), só
    quando a decisão em vigor é do próprio banco: um banco não vê o salário validado por
    outro (revisão S3, TC-17, Lei 22/11)."""
    if not utilizador_ids:
        return {}
    decisoes = await session.scalars(
        select(ValidacaoBancaria)
        .where(
            ValidacaoBancaria.utilizador_id.in_(utilizador_ids),
            ValidacaoBancaria.estado.in_(("aprovada", "rejeitada")),
        )
        .order_by(
            ValidacaoBancaria.utilizador_id,
            ValidacaoBancaria.validado_em.desc(),
            ValidacaoBancaria.id.desc(),
        )
        .ext(distinct_on(ValidacaoBancaria.utilizador_id))
    )
    agora = _agora()
    return {
        d.utilizador_id: d.salario_validado
        for d in decisoes
        if d.salario_validado is not None
        and d.banco_id == banco_id
        and estado_efetivo(d, agora) == "aprovada"
    }


async def validacoes_pendentes(
    session: AsyncSession, banco_id: uuid.UUID, mais_urgentes: int = 5
) -> tuple[int, list[ValidacaoBancaria]]:
    """B02: quantas validações pendentes e as de prazo mais curto."""
    filtro = (ValidacaoBancaria.banco_id == banco_id, ValidacaoBancaria.estado == "pendente")
    total = await session.scalar(select(func.count()).where(*filtro))
    urgentes = await session.scalars(
        select(ValidacaoBancaria)
        .where(*filtro)
        .order_by(ValidacaoBancaria.prazo_decisao, ValidacaoBancaria.criado_em)
        .limit(mais_urgentes)
    )
    return int(total or 0), list(urgentes.all())


async def salario_validado_vigente(session: AsyncSession, utilizador_id: uuid.UUID) -> int | None:
    """RF-ONB-03: a única fonte da capacidade."""
    decisao = await _decisao_vigente(session, utilizador_id)
    return decisao.salario_validado if decisao else None


async def validacao_vigente(
    session: AsyncSession, utilizador_id: uuid.UUID
) -> tuple[int, uuid.UUID] | None:
    """(salário validado, banco que validou) da mesma decisão, numa só leitura. O banco é
    o que analisa as candidaturas (RF-CAN-04)."""
    decisao = await _decisao_vigente(session, utilizador_id)
    if decisao is None or decisao.salario_validado is None:
        return None
    return decisao.salario_validado, decisao.banco_id


async def listar_bancos(session: AsyncSession) -> list[Banco]:
    """Todos os bancos, ativos ou não, por nome (relatórios, RF-BKO-05: um banco desativado
    continua a ter histórico)."""
    return list((await session.scalars(select(Banco).order_by(Banco.nome))).all())


# --- RF-BKO-03: gestão dos bancos no backoffice ---------------------------------------------
#
# As alterações chegam aqui já aprovadas por um segundo operador Kixi (módulo
# `administracao`); estas funções não fazem commit.

_RE_CODIGO_BANCO = re.compile(r"^[A-Z0-9]{2,10}$")


@dataclass(frozen=True, slots=True)
class DadosBanco:
    codigo: str
    nome: str
    dia_processamento_salarios: int
    custodia_flg: bool
    ativo: bool


async def validar_banco(
    session: AsyncSession, dados: DadosBanco, banco_id: uuid.UUID | None = None
) -> DadosBanco:
    """Normaliza e valida os dados de um banco novo (`banco_id` vazio) ou de um existente.
    Só pode haver um banco de custódia do FLG: para mudar, retira-se primeiro do atual."""
    codigo = dados.codigo.strip().upper()
    nome = " ".join(dados.nome.split())
    if not _RE_CODIGO_BANCO.fullmatch(codigo):
        raise ErroNegocio("codigo_invalido", "O código tem 2 a 10 letras maiúsculas ou algarismos.")
    if not 2 <= len(nome) <= 120:
        raise ErroNegocio("nome_invalido", "Indique o nome do banco (2 a 120 caracteres).")
    if not 1 <= dados.dia_processamento_salarios <= 31:
        raise ErroNegocio("dia_invalido", "O dia de processamento de salários vai de 1 a 31.")
    if dados.custodia_flg and not dados.ativo:
        raise ErroNegocio("custodia_inativa", "O banco de custódia do FLG tem de estar ativo.")
    repetido = await session.scalar(
        select(Banco.id).where(Banco.codigo == codigo, Banco.id != banco_id)
        if banco_id
        else select(Banco.id).where(Banco.codigo == codigo)
    )
    if repetido is not None:
        raise ErroNegocio("codigo_em_uso", "Já existe um banco com este código.", status=409)
    if dados.custodia_flg:
        outro = await session.scalar(
            select(Banco.codigo).where(
                Banco.custodia_flg.is_(True), *(() if banco_id is None else (Banco.id != banco_id,))
            )
        )
        if outro is not None:
            raise ErroNegocio(
                "custodia_ocupada",
                f"O banco {outro} já é o de custódia do FLG: retire-o primeiro.",
                status=409,
            )
    return DadosBanco(
        codigo, nome, dados.dia_processamento_salarios, dados.custodia_flg, dados.ativo
    )


async def criar_banco(session: AsyncSession, dados: DadosBanco) -> uuid.UUID:
    dados = await validar_banco(session, dados)
    banco = Banco(
        codigo=dados.codigo,
        nome=dados.nome,
        dia_processamento_salarios=dados.dia_processamento_salarios,
        custodia_flg=dados.custodia_flg,
        ativo=dados.ativo,
    )
    session.add(banco)
    await _gravar_banco(session)
    return banco.id


async def alterar_banco(session: AsyncSession, banco_id: uuid.UUID, dados: DadosBanco) -> None:
    """O dia de salários novo vale para as kixikilas criadas depois (cada kixikila guarda o
    seu, regra 6.2). O código não muda: identifica o banco no gateway e nos ficheiros."""
    banco = await session.scalar(select(Banco).where(Banco.id == banco_id).with_for_update())
    if banco is None:
        raise ErroNegocio("nao_encontrado", "Banco não encontrado.", status=404)
    dados = await validar_banco(session, dados, banco_id)
    if dados.codigo != banco.codigo:
        raise ErroNegocio("codigo_imutavel", "O código de um banco não muda.")
    banco.nome = dados.nome
    banco.dia_processamento_salarios = dados.dia_processamento_salarios
    banco.custodia_flg = dados.custodia_flg
    banco.ativo = dados.ativo
    await _gravar_banco(session)


async def _gravar_banco(session: AsyncSession) -> None:
    """Duas aprovações em simultâneo passam ambas a validação; o índice único (código, uma só
    custódia do FLG) recusa a segunda, aqui como 409 e não como 500."""
    try:
        await session.flush()
    except IntegrityError:
        raise ErroNegocio(
            "conflito", "Outra alteração ao banco foi aprovada ao mesmo tempo.", status=409
        ) from None
