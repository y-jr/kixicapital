"""Interface pública do módulo parametros.

Taxas, limites, prazos e feriados versionados (RF-BKO-03).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

import logging
import math
import time
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from datetime import time as hora
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.db import ao_abrir_sessao
from kixi.core.excecoes import ErroNegocio
from kixi.modules.auditoria.service import com_acao, registar_evento
from kixi.modules.parametros import domain
from kixi.modules.parametros.domain import (
    PARAMETROS_AUTENTICACAO_PADRAO,
    PARAMETROS_NOTIFICACOES_PADRAO,
    PARAMETROS_ORDEM_PADRAO,
    PARAMETROS_PADRAO,
    PARAMETROS_RELATORIOS_PADRAO,
    PARAMETROS_TAXA_ANUAL_PADRAO,
    PARAMETROS_VALIDACAO_PADRAO,
    NivelMercado,
    ParametrosAutenticacao,
    ParametrosFinanceiros,
    ParametrosLiquidacao,
    ParametrosNotificacoes,
    ParametrosOrdem,
    ParametrosRelatorios,
    ParametrosTaxaAnual,
    ParametrosValidacao,
    feriados,
    verificar_taxa_e_mandato,
)
from kixi.modules.parametros.models import Parametro

__all__ = [
    "CAMPOS_EDITAVEIS",
    "EstadoParametros",
    "NivelMercado",
    "ParametrosAutenticacao",
    "ParametrosFinanceiros",
    "ParametrosLiquidacao",
    "ParametrosNotificacoes",
    "ParametrosOrdem",
    "ParametrosRelatorios",
    "ParametrosTaxaAnual",
    "ParametrosValidacao",
    "PropostaParametros",
    "VersaoParametros",
    "aprovar",
    "atualizar_se_preciso",
    "estado",
    "feriados_entre",
    "hoje",
    "limpar_cache",
    "parametros_autenticacao",
    "parametros_financeiros",
    "parametros_financeiros_da_versao",
    "parametros_liquidacao",
    "parametros_notificacoes",
    "parametros_ordem",
    "parametros_relatorios",
    "parametros_taxa_anual",
    "parametros_validacao",
    "propor",
    "recarregar",
    "rejeitar",
    "taxa_e_mandato_incoerentes",
]

CAMPOS_EDITAVEIS = domain.CAMPOS_EDITAVEIS


_log = logging.getLogger(__name__)


def agora() -> datetime:
    """Agora no fuso de Angola."""
    return datetime.now(ZoneInfo(get_settings().fuso_horario))


def hoje() -> date:
    """Hoje no fuso de Angola: uma versão entra em vigor às 00:00 de Luanda."""
    return agora().date()


# --- Versões aprovadas em memória (RF-BKO-03) ------------------------------------------------
#
# Os parâmetros leem-se em dezenas de sítios, de forma síncrona. Cada processo guarda as
# versões aprovadas e escolhe, em cada chamada, a que está em vigor hoje. A lista relê-se da BD
# no início de cada tarefa do worker e, na API, no máximo de `_VALIDADE_CACHE` em
# `_VALIDADE_CACHE` segundos. Como uma versão só entra em vigor a partir do dia seguinte à
# aprovação, todos os processos já a conhecem quando passa a valer.

_VALIDADE_CACHE = 30.0


@dataclass(frozen=True, slots=True)
class VersaoParametros:
    chave: str
    versao: int
    vigente_desde: date | None  # None: a versão 1, o valor por omissão do código
    parametros: domain.GruposEditaveis
    justificacao: str = ""
    id: uuid.UUID | None = None
    proposto_por: uuid.UUID | None = None
    aprovado_por: uuid.UUID | None = None


_aprovadas: dict[str, list[VersaoParametros]] = {}
_carregado_em = -math.inf


def _padrao(chave: str) -> VersaoParametros:
    p = domain.PADRAO_POR_GRUPO[chave]
    return VersaoParametros(chave, p.versao, None, p)


def _versao_da_linha(linha: Parametro) -> VersaoParametros:
    parametros = domain.aplicar_valores(
        linha.chave, domain.PADRAO_POR_GRUPO[linha.chave], linha.valor, linha.versao
    )
    return VersaoParametros(
        linha.chave,
        linha.versao,
        linha.vigente_desde,
        parametros,
        linha.justificacao,
        linha.id,
        linha.proposto_por,
        linha.aprovado_por,
    )


async def recarregar(session: AsyncSession) -> None:
    """Relê as versões aprovadas dos grupos editáveis."""
    global _aprovadas, _carregado_em
    linhas = await session.scalars(
        select(Parametro).where(
            Parametro.chave.in_(tuple(domain.CAMPOS_EDITAVEIS)),
            Parametro.aprovado_por.is_not(None),
        )
    )
    novas: dict[str, list[VersaoParametros]] = {c: [] for c in domain.CAMPOS_EDITAVEIS}
    for linha in linhas:
        try:
            novas[linha.chave].append(_versao_da_linha(linha))
        except domain.ParametrosInvalidos:
            # Uma linha que o código atual já não lê não pode deitar abaixo todos os pedidos
            # (revisão B3): fica de fora e o alerta vem pelo log.
            _log.error("versão de parâmetros ilegível", extra={"chave": linha.chave})
    for lista in novas.values():
        lista.sort(key=lambda v: (v.vigente_desde, v.versao))
    _aprovadas, _carregado_em = novas, time.monotonic()


@ao_abrir_sessao
async def atualizar_se_preciso(session: AsyncSession) -> None:
    """Na sessão de cada pedido da API: relê se a lista tiver mais de 30 s. Termina a
    transação de leitura, para o pedido começar com uma limpa."""
    if time.monotonic() - _carregado_em > _VALIDADE_CACHE:
        await recarregar(session)
        await session.rollback()


def limpar_cache() -> None:
    """Esquece as versões lidas (testes: cada teste tem a sua BD)."""
    global _aprovadas, _carregado_em
    _aprovadas, _carregado_em = {}, -math.inf


def _vigente(chave: str, dia: date) -> VersaoParametros:
    vigentes = [v for v in _aprovadas.get(chave, []) if v.vigente_desde and v.vigente_desde <= dia]
    return vigentes[-1] if vigentes else _padrao(chave)


def parametros_autenticacao() -> ParametrosAutenticacao:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_AUTENTICACAO_PADRAO


def parametros_financeiros(dia: date | None = None) -> ParametrosFinanceiros:
    """A versão em vigor hoje (ou em `dia`), aprovada no backoffice (O10)."""
    p = _vigente("financeiros", dia or hoje()).parametros
    if not isinstance(p, ParametrosFinanceiros):  # pragma: no cover - a cache só os guarda assim
        raise TypeError("versão de parâmetros financeiros inválida")
    return p


def parametros_taxa_anual() -> ParametrosTaxaAnual:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_TAXA_ANUAL_PADRAO


def parametros_validacao() -> ParametrosValidacao:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_VALIDACAO_PADRAO


def parametros_ordem() -> ParametrosOrdem:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_ORDEM_PADRAO


def parametros_financeiros_da_versao(versao: int) -> ParametrosFinanceiros:
    """A versão gravada na kixikila (a que estava em vigor quando foi criada). Uma versão
    aprovada já está na lista de todos os processos antes de entrar em vigor."""
    if versao == PARAMETROS_PADRAO.versao:
        return PARAMETROS_PADRAO
    for v in _aprovadas.get("financeiros", []):
        if v.versao == versao:
            if not isinstance(v.parametros, ParametrosFinanceiros):  # pragma: no cover
                raise TypeError("versão de parâmetros financeiros inválida")
            return v.parametros
    raise LookupError(f"versão {versao} dos parâmetros financeiros desconhecida")


def parametros_liquidacao(dia: date | None = None) -> ParametrosLiquidacao:
    """A versão em vigor hoje (ou em `dia`): só os limites de cobrança são editáveis."""
    p = _vigente("liquidacao", dia or hoje()).parametros
    if not isinstance(p, ParametrosLiquidacao):  # pragma: no cover - a cache só os guarda assim
        raise TypeError("versão de parâmetros de liquidação inválida")
    return p


def parametros_notificacoes() -> ParametrosNotificacoes:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_NOTIFICACOES_PADRAO


def feriados_entre(inicio: date, fim: date) -> frozenset[date]:
    """Feriados de Angola entre duas datas (regra 6.2; lista a confirmar)."""
    return frozenset(d for d in feriados(range(inicio.year, fim.year + 1)) if inicio <= d <= fim)


def taxa_e_mandato_incoerentes() -> list[str]:
    """M2 (revisão S5): os problemas entre a taxa anual em vigor e o texto atual do mandato
    (vazio se estiver certo). A API e o worker não arrancam com problemas."""
    return verificar_taxa_e_mandato(
        parametros_financeiros(), parametros_ordem(), parametros_taxa_anual()
    )


def parametros_relatorios() -> ParametrosRelatorios:
    # TODO(RF-BKO-03): ler a versão em vigor da tabela `parametro` quando houver a API.
    return PARAMETROS_RELATORIOS_PADRAO


# --- Propostas e aprovação (O10, RF-BKO-03) --------------------------------------------------


@dataclass(frozen=True, slots=True)
class PropostaParametros:
    versao: VersaoParametros
    criado_em: datetime
    # (campo, valor na versão em vigor nessa data, valor proposto), em JSON
    alteracoes: list[tuple[str, object, object]]


@dataclass(frozen=True, slots=True)
class EstadoParametros:
    em_vigor: dict[str, VersaoParametros]
    agendadas: list[VersaoParametros]  # aprovadas, a entrar em vigor depois de hoje
    propostas: list[PropostaParametros]  # por aprovar


def _erro_invalidos(problemas: list[str]) -> ErroNegocio:
    return ErroNegocio("parametros_invalidos", "; ".join(problemas))


def _problemas(chave: str, p: domain.GruposEditaveis) -> list[str]:
    problemas = domain.validar(chave, p)
    if isinstance(p, ParametrosFinanceiros):
        # M2 (revisão S5): a taxa anual só muda com uma versão nova do texto do mandato.
        problemas += verificar_taxa_e_mandato(p, parametros_ordem(), parametros_taxa_anual())
    return problemas


async def estado(session: AsyncSession) -> EstadoParametros:
    await recarregar(session)
    dia = hoje()
    pendentes = await session.scalars(
        select(Parametro)
        .where(
            Parametro.chave.in_(tuple(domain.CAMPOS_EDITAVEIS)),
            Parametro.aprovado_por.is_(None),
        )
        .order_by(Parametro.criado_em)
    )
    propostas = []
    for linha in pendentes:
        versao = _versao_da_linha(linha)
        base = _vigente(linha.chave, linha.vigente_desde).parametros
        propostas.append(
            PropostaParametros(
                versao,
                linha.criado_em,
                domain.alteracoes(linha.chave, base, versao.parametros),
            )
        )
    return EstadoParametros(
        em_vigor={c: _vigente(c, dia) for c in domain.CAMPOS_EDITAVEIS},
        agendadas=[
            v
            for lista in _aprovadas.values()
            for v in lista
            if v.vigente_desde is not None and v.vigente_desde > dia
        ],
        propostas=propostas,
    )


async def propor(
    session: AsyncSession,
    operador_id: uuid.UUID,
    *,
    chave: str,
    valores: dict[str, object],
    vigente_desde: date,
    justificacao: str,
) -> uuid.UUID:
    """Uma versão nova de um grupo, por aprovar por outro operador. Só os campos que mudam;
    os outros vêm da versão que estiver em vigor em `vigente_desde`. Uma proposta pendente
    por grupo de cada vez."""
    if chave not in domain.CAMPOS_EDITAVEIS:
        raise ErroNegocio("grupo_invalido", "Este grupo de parâmetros não se edita aqui.")
    justificacao = justificacao.strip()
    if not justificacao:
        raise ErroNegocio("justificacao_obrigatoria", "Indique a justificação.")
    if vigente_desde <= hoje():
        raise ErroNegocio(
            "data_invalida", "Uma versão nova só pode entrar em vigor a partir de amanhã."
        )
    # Numeração das versões sem corridas: uma proposta de cada vez por grupo.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:chave))"), {"chave": f"parametro:{chave}"}
    )
    pendente = await session.scalar(
        select(Parametro.id).where(Parametro.chave == chave, Parametro.aprovado_por.is_(None))
    )
    if pendente is not None:
        raise ErroNegocio(
            "proposta_pendente",
            "Já há uma proposta deste grupo por aprovar.",
            status=409,
        )
    await recarregar(session)
    _sem_agendada_posterior(chave, vigente_desde)
    base = _vigente(chave, vigente_desde).parametros
    ultima = await session.scalar(
        select(func.max(Parametro.versao)).where(Parametro.chave == chave)
    )
    versao = max(ultima or 0, domain.PADRAO_POR_GRUPO[chave].versao) + 1
    try:
        nova = domain.aplicar_valores(chave, base, valores, versao)
    except domain.ParametrosInvalidos as erro:
        raise _erro_invalidos(erro.problemas) from None
    if problemas := _problemas(chave, nova):
        raise _erro_invalidos(problemas)
    if not domain.alteracoes(chave, base, nova):
        raise ErroNegocio("sem_alteracoes", "A proposta não muda nenhum valor.")
    linha = Parametro(
        chave=chave,
        versao=versao,
        valor=domain.valores_editaveis(chave, nova),
        vigente_desde=vigente_desde,
        proposto_por=operador_id,
        justificacao=justificacao,
    )
    async with com_acao(session, "propor_parametros"):
        session.add(linha)
    await session.commit()
    return linha.id


def _sem_agendada_posterior(chave: str, vigente_desde: date) -> None:
    """Cada versão guarda o grupo inteiro: uma versão que entre antes de outra já aprovada
    seria desfeita por ela sem ninguém ver (revisão M4)."""
    posterior = [
        v
        for v in _aprovadas.get(chave, [])
        if v.vigente_desde is not None and v.vigente_desde > vigente_desde
    ]
    if posterior:
        v = posterior[0]
        raise ErroNegocio(
            "versao_agendada_posterior",
            f"A v{v.versao} já está aprovada para {v.vigente_desde:%d/%m/%Y}: proponha essa "
            "data ou uma posterior.",
            status=409,
        )


async def autor_da_proposta(session: AsyncSession, proposta_id: uuid.UUID) -> uuid.UUID | None:
    """Quem propôs uma versão pendente (a API verifica se continua Operador Kixi ativo)."""
    return await session.scalar(
        select(Parametro.proposto_por).where(
            Parametro.id == proposta_id, Parametro.aprovado_por.is_(None)
        )
    )


async def _pendente(session: AsyncSession, proposta_id: uuid.UUID) -> Parametro:
    linha = await session.scalar(
        select(Parametro)
        .where(Parametro.id == proposta_id, Parametro.chave.in_(tuple(domain.CAMPOS_EDITAVEIS)))
        .with_for_update()
    )
    if linha is None or linha.aprovado_por is not None:
        raise ErroNegocio("nao_encontrado", "Proposta não encontrada.", status=404)
    return linha


async def aprovar(session: AsyncSession, operador_id: uuid.UUID, proposta_id: uuid.UUID) -> None:
    """Quatro olhos: quem propôs não aprova (também o CHECK da BD). O step-up TOTP faz-se na
    API antes de chamar. Revalida as regras: o texto do mandato pode ter mudado."""
    linha = await _pendente(session, proposta_id)
    if linha.proposto_por == operador_id:
        raise ErroNegocio("quatro_olhos", "A aprovação tem de ser de outro operador.", status=403)
    instante = agora()
    limite = datetime.combine(linha.vigente_desde, hora(0), tzinfo=instante.tzinfo)
    if instante >= limite - domain.MARGEM_APROVACAO_PARAMETROS:
        raise ErroNegocio(
            "proposta_expirada",
            "A data de entrada em vigor já passou ou está demasiado perto: rejeite e proponha "
            "de novo.",
            status=409,
        )
    await recarregar(session)
    _sem_agendada_posterior(linha.chave, linha.vigente_desde)
    if problemas := _problemas(linha.chave, _versao_da_linha(linha).parametros):
        raise _erro_invalidos(problemas)
    async with com_acao(session, "aprovar_parametros"):
        linha.aprovado_por = operador_id
    await session.commit()
    await recarregar(session)


async def rejeitar(
    session: AsyncSession, operador_id: uuid.UUID, proposta_id: uuid.UUID, nota: str
) -> None:
    """Outro operador rejeita; o próprio retira a sua. A versão por aprovar apaga-se (o
    trigger só o permite antes da aprovação) e a auditoria guarda a linha e a nota."""
    linha = await _pendente(session, proposta_id)
    nota = nota.strip()
    if not nota:
        raise ErroNegocio("nota_obrigatoria", "Indique o motivo.")
    acao = "retirar_parametros" if linha.proposto_por == operador_id else "rejeitar_parametros"
    await registar_evento(
        session, acao, "parametro", str(linha.id), {"versao": linha.versao, "nota": nota}
    )
    async with com_acao(session, acao):
        await session.delete(linha)
    await session.commit()
