"""Interface pública do módulo candidaturas.

Candidaturas, reservas de capacidade, mandato e ordem de recebimento (RF-CAN, RF-ORD).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

import hashlib
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, exists, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.db import em_blocos
from kixi.core.excecoes import ErroNegocio
from kixi.core.money import formatar_kz
from kixi.modules.auditoria.service import com_acao
from kixi.modules.candidaturas.models import ESTADOS_VIVOS, Participacao, ReservaCapacidade
from kixi.modules.candidaturas.ordem import atribuir_posicoes, compromisso_de
from kixi.modules.elegibilidade.service import MotivoRecusa, verificar_candidatura
from kixi.modules.faturacao import service as faturacao
from kixi.modules.identidade import service as identidade
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.mercado import service as mercado
from kixi.modules.notificacoes import service as notificacoes
from kixi.modules.onboarding.service import nome_do_banco, validacao_vigente
from kixi.modules.parametros.service import (
    NivelMercado,
    parametros_financeiros,
    parametros_ordem,
)

__all__ = [
    "ESTADOS_VIVOS",
    "Compromisso",
    "Participacao",
    "aceitar_mandato",
    "adiar_kixikila",
    "ativas_da_kixikila",
    "cancelar_kixikila",
    "candidatar",
    "compromisso_global",
    "compromissos_globais",
    "concluir_participacoes",
    "condicao_com_vaga_ou_minha",
    "contagens_do_banco",
    "decidir",
    "desistir",
    "escolha_satisfeita",
    "estado_efetivo",
    "expirar",
    "libertar_por_cancelamento",
    "listar_para_banco",
    "minha_participacao",
    "minhas_participacoes",
    "ocupacao",
    "ordenadas_da_kixikila",
    "participacoes_do_banco",
    "participacoes_para_taxa_anual",
    "participacoes_por_ids",
    "participacoes_vivas_de",
    "participantes_por_nivel",
    "reproduzir_ordem",
]

# Antes da ordem de recebimento a desistência é livre (secção 4); depois, não (TC-20).
_ESTADOS_DESISTIVEIS = ("em_analise", "aprovada")
_RESERVAS_QUE_CONTAM = ("reservada", "ativa")


def _agora() -> datetime:
    return datetime.now(UTC)


async def _bloquear_capacidade(session: AsyncSession, utilizador_id: uuid.UUID) -> None:
    """Advisory lock por participante, até ao fim da transação: duas candidaturas em
    simultâneo não contam o mesmo compromisso (TC-05). Sempre depois do bloqueio da
    kixikila, para a ordem dos bloqueios ser fixa."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:chave, 0))"),
        {"chave": f"capacidade:{utilizador_id}"},
    )


@dataclass(frozen=True, slots=True)
class Compromisso:
    """G da regra 6.3 e os níveis das participações que o compõem (para o min(L))."""

    total: int = 0
    niveis: frozenset[NivelMercado] = frozenset()


async def compromisso_global(session: AsyncSession, utilizador_id: uuid.UUID) -> Compromisso:
    """G da regra 6.3: participações vivas com reserva por libertar, em todos os bancos
    (TC-04). Conta pelo estado das duas: um caminho que liberte só uma delas não baixa G."""
    return (await compromissos_globais(session, {utilizador_id})).get(utilizador_id, Compromisso())


async def compromissos_globais(
    session: AsyncSession, utilizador_ids: set[uuid.UUID]
) -> dict[uuid.UUID, Compromisso]:
    """G e os níveis de vários participantes (fila B05)."""
    if not utilizador_ids:
        return {}
    linhas = (
        await session.execute(
            select(Participacao.utilizador_id, Participacao.kixikila_id, ReservaCapacidade.valor)
            .join(Participacao, Participacao.id == ReservaCapacidade.participacao_id)
            .where(
                Participacao.utilizador_id.in_(utilizador_ids),
                or_(
                    Participacao.estado.in_(ESTADOS_VIVOS),
                    ReservaCapacidade.estado.in_(_RESERVAS_QUE_CONTAM),
                ),
            )
        )
    ).all()
    kixikilas = await mercado.por_ids(session, {k for _, k, _ in linhas})
    totais: dict[uuid.UUID, int] = {}
    niveis: dict[uuid.UUID, set[NivelMercado]] = {}
    for utilizador, kixikila_id, valor in linhas:
        totais[utilizador] = totais.get(utilizador, 0) + int(valor)
        niveis.setdefault(utilizador, set()).add(NivelMercado(kixikilas[kixikila_id].nivel))
    return {u: Compromisso(totais[u], frozenset(niveis[u])) for u in totais}


async def ocupacao(session: AsyncSession, kixikila_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Vagas ocupadas por kixikila (participações vivas)."""
    if not kixikila_ids:
        return {}
    linhas = await session.execute(
        select(Participacao.kixikila_id, func.count())
        .where(Participacao.kixikila_id.in_(kixikila_ids), Participacao.estado.in_(ESTADOS_VIVOS))
        .group_by(Participacao.kixikila_id)
    )
    return {kixikila: int(n) for kixikila, n in linhas.all()}


def condicao_com_vaga_ou_minha(
    utilizador_id: uuid.UUID,
) -> Callable[[ColumnElement[uuid.UUID], ColumnElement[int]], ColumnElement[bool]]:
    """RF-MKT-03 na consulta do mercado (para paginar, RNF-16): a kixikila tem vagas
    (participações vivas < participantes) ou o utilizador já tem lá uma participação viva.
    Recebe as colunas `id` e `participantes` da kixikila (o mercado não conhece este
    módulo; é a API que junta os dois)."""

    def condicao(
        kixikila_id: ColumnElement[uuid.UUID], participantes: ColumnElement[int]
    ) -> ColumnElement[bool]:
        vivas = (
            select(func.count())
            .where(
                Participacao.kixikila_id == kixikila_id,
                Participacao.estado.in_(ESTADOS_VIVOS),
            )
            .scalar_subquery()
        )
        minha = exists().where(
            Participacao.kixikila_id == kixikila_id,
            Participacao.utilizador_id == utilizador_id,
            Participacao.estado.in_(ESTADOS_VIVOS),
        )
        return or_(vivas < participantes, minha)

    return condicao


async def participacoes_vivas_de(
    session: AsyncSession, utilizador_id: uuid.UUID, kixikila_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Participacao]:
    if not kixikila_ids:
        return {}
    resultado = await session.scalars(
        select(Participacao).where(
            Participacao.utilizador_id == utilizador_id,
            Participacao.kixikila_id.in_(kixikila_ids),
            Participacao.estado.in_(ESTADOS_VIVOS),
        )
    )
    return {p.kixikila_id: p for p in resultado}


def _validar_preferencias(preferencias: list[int], participantes: int) -> list[int]:
    """Regra 6.4.1: pelo menos uma posição, todas de 1 a n e sem repetidas (ecrã 09)."""
    if not preferencias:
        raise ErroNegocio("preferencias_invalidas", "Escolha pelo menos um mês.")
    if len(set(preferencias)) != len(preferencias) or any(
        not 1 <= p <= participantes for p in preferencias
    ):
        raise ErroNegocio(
            "preferencias_invalidas", f"Escolha meses de 1 a {participantes}, sem repetir."
        )
    return preferencias


def _erro_capacidade(
    motivo: MotivoRecusa | None, compromisso: int, contribuicao: int, limite: int
) -> ErroNegocio:
    if motivo == MotivoRecusa.SEM_SALARIO_VALIDADO:
        return ErroNegocio(
            "sem_salario_validado",
            "Só te podes candidatar depois de o teu banco validar a conta e o salário.",
            status=403,
        )
    if motivo == MotivoRecusa.INCUMPRIMENTO_REPORTADO:
        return ErroNegocio(
            "incumprimento_reportado",
            "O teu banco reportou uma contribuição por pagar: não podes fazer novas "
            "candidaturas até a situação ficar resolvida.",
            status=403,
        )
    if motivo == MotivoRecusa.TAXA_ANUAL_EM_ATRASO:
        return ErroNegocio(
            "taxa_anual_em_atraso",
            "A tua taxa anual não foi cobrada: não podes fazer novas candidaturas até ficar "
            "paga. As kixikilas em que já participas continuam.",
            status=403,
        )
    if motivo == MotivoRecusa.SALARIO_ABAIXO_DO_MINIMO:
        return ErroNegocio(
            "salario_abaixo_do_minimo",
            "O teu salário validado está abaixo do mínimo deste nível.",
            status=403,
        )
    # Ecrã 17: os valores vão no problema para a app os mostrar.
    return ErroNegocio(
        "fora_da_capacidade",
        f"Esta kixikila excede a tua capacidade: já tens {formatar_kz(compromisso)} por mês "
        f"e o limite deste nível é {formatar_kz(limite)}.",
        extra={
            "compromisso_atual": compromisso,
            "contribuicao": contribuicao,
            "total": compromisso + contribuicao,
            "limite": limite,
        },
    )


async def _repetida(
    session: AsyncSession, chave: str, kixikila_id: uuid.UUID
) -> Participacao | None:
    """RNF-11: o mesmo pedido outra vez devolve o mesmo resultado."""
    repetida = await session.scalar(
        select(Participacao).where(Participacao.chave_idempotencia == chave)
    )
    if repetida is not None and repetida.kixikila_id != kixikila_id:
        raise ErroNegocio("chave_reutilizada", "Chave de idempotência já usada.", 409)
    return repetida


def _chave_do_pedido(utilizador_id: uuid.UUID, chave_idempotencia: str) -> str:
    return hashlib.sha256(f"{utilizador_id}:{chave_idempotencia}".encode()).hexdigest()


async def candidatura_repetida(
    session: AsyncSession,
    *,
    utilizador_id: uuid.UUID,
    kixikila_id: uuid.UUID,
    chave_idempotencia: str,
) -> Participacao | None:
    """RNF-11: a candidatura que este pedido já criou, se for uma repetição. A API usa-a para
    devolver a resposta original antes de gastar a quota (uma repetição nunca dá 429)."""
    chave = _chave_do_pedido(utilizador_id, chave_idempotencia)
    return await _repetida(session, chave, kixikila_id)


# --- RF-CAN-01 a 03 ---------------------------------------------------------------------------


async def candidatar(
    session: AsyncSession,
    *,
    utilizador_id: uuid.UUID,
    kixikila_id: uuid.UUID,
    preferencias: list[int],
    chave_idempotencia: str,
) -> Participacao:
    """Uma só transação, com bloqueios por ordem fixa (kixikila, depois o participante):
    verifica a vaga (TC-06) e a capacidade global (TC-05, TC-04), reserva as duas e marca
    o prazo de análise do banco (RF-CAN-05). Faz commit."""
    chave = _chave_do_pedido(utilizador_id, chave_idempotencia)
    if (repetida := await _repetida(session, chave, kixikila_id)) is not None:
        return repetida

    # Sem validação, nem chega a bloquear a kixikila (um não validado não a serializa).
    vigente = await validacao_vigente(session, utilizador_id)
    if vigente is None:
        raise _erro_capacidade(MotivoRecusa.SEM_SALARIO_VALIDADO, 0, 0, 0)
    salario, banco = vigente

    kixikila = await mercado.obter_para_candidatura(session, kixikila_id)
    preferencias = _validar_preferencias(preferencias, kixikila.participantes)
    await _bloquear_capacidade(session, utilizador_id)
    # Outra vez, já com os bloqueios: dois pedidos simultâneos com a mesma chave recebem a
    # mesma candidatura (o segundo espera pelo primeiro no advisory lock).
    if (repetida := await _repetida(session, chave, kixikila_id)) is not None:
        return repetida

    if await participacoes_vivas_de(session, utilizador_id, [kixikila_id]):
        raise ErroNegocio("ja_candidato", "Já tens uma candidatura a esta kixikila.", 409)
    ocupadas = (await ocupacao(session, [kixikila_id])).get(kixikila_id, 0)
    if ocupadas >= kixikila.participantes:
        raise ErroNegocio("sem_vagas", "Esta kixikila já não tem vagas.", status=409)

    compromisso = await compromisso_global(session, utilizador_id)
    nivel = NivelMercado(kixikila.nivel)
    resultado = verificar_candidatura(
        salario_validado=salario,
        compromisso_atual=compromisso.total,
        contribuicao=kixikila.contribuicao_mensal,
        nivel=nivel,
        niveis_atuais=compromisso.niveis,
        incumprimento_reportado=bool(
            await liquidacao.utilizadores_com_incumprimento(session, {utilizador_id})
        ),
        # Regra 6.6: uma taxa anual falhada bloqueia novas candidaturas.
        taxa_anual_em_atraso=await faturacao.taxa_anual_em_atraso(session, utilizador_id),
    )
    if not resultado.elegivel:
        raise _erro_capacidade(
            resultado.motivo,
            compromisso.total,
            kixikila.contribuicao_mensal,
            resultado.capacidade_total,
        )

    zona = ZoneInfo(get_settings().fuso_horario)
    prazo = liquidacao.somar_dias_uteis(
        datetime.now(zona).date(), parametros_financeiros().prazo_resposta_banco_dias_uteis
    )
    participacao = Participacao(
        kixikila_id=kixikila_id,
        utilizador_id=utilizador_id,
        banco_id=banco,
        estado="em_analise",
        preferencias=preferencias,
        analise_ate=datetime.combine(prazo, time(23, 59, 59), tzinfo=zona),
        chave_idempotencia=chave,
    )
    async with com_acao(session, "candidatar"):
        session.add(participacao)
        await session.flush()
        session.add(
            ReservaCapacidade(
                participacao_id=participacao.id,
                utilizador_id=utilizador_id,
                valor=kixikila.contribuicao_mensal,
                estado="reservada",
            )
        )
    await session.commit()
    return participacao


# --- RF-CAN-06: desistência -------------------------------------------------------------------


async def _libertar(session: AsyncSession, participacao_ids: list[uuid.UUID]) -> None:
    if participacao_ids:
        await session.execute(
            update(ReservaCapacidade)
            .where(
                ReservaCapacidade.participacao_id.in_(participacao_ids),
                ReservaCapacidade.estado != "libertada",
            )
            .values(estado="libertada")
        )


async def desistir(
    session: AsyncSession, utilizador_id: uuid.UUID, participacao_id: uuid.UUID
) -> None:
    """Liberta a vaga e a capacidade (regra 6.3). Depois da ordem definida, recusada (TC-20).
    Uma participação de outra pessoa dá 404. Faz commit."""
    alvo = await session.scalar(
        select(Participacao.kixikila_id).where(
            Participacao.id == participacao_id, Participacao.utilizador_id == utilizador_id
        )
    )
    if alvo is None:
        raise ErroNegocio("nao_encontrado", "Candidatura não encontrada.", status=404)
    # Ordem dos bloqueios igual à da candidatura e do cancelamento: kixikila, depois a
    # participação (sem ciclos; protege o TC-20 contra a atribuição da ordem no S3).
    await mercado.bloquear(session, alvo)
    participacao = await session.scalar(
        select(Participacao).where(Participacao.id == participacao_id).with_for_update()
    )
    if participacao is None:
        raise ErroNegocio("nao_encontrado", "Candidatura não encontrada.", status=404)
    if participacao.estado in ("desistencia", "cancelada", "rejeitada", "expirada"):
        raise ErroNegocio("ja_terminada", "Esta candidatura já não está ativa.", status=409)
    if participacao.estado not in _ESTADOS_DESISTIVEIS or participacao.posicao is not None:
        raise ErroNegocio(
            "desistencia_recusada",
            "Já não é possível desistir: a ordem de recebimento está definida.",
            status=409,
        )
    async with com_acao(session, "desistir"):
        participacao.estado = "desistencia"
        await _libertar(session, [participacao.id])
    await session.commit()


async def cancelar_kixikila(
    session: AsyncSession, kixikila_id: uuid.UUID, operador_id: uuid.UUID, motivo: str
) -> mercado.Kixikila:
    """RF-MKT-06: cancela a kixikila e liberta as candidaturas e as reservas numa só
    transação (um job futuro não o pode fazer só a meio). Faz commit."""
    kixikila = await mercado.cancelar(session, kixikila_id, operador_id, motivo)
    await libertar_por_cancelamento(session, kixikila_id)
    await session.commit()
    return kixikila


async def adiar_kixikila(
    session: AsyncSession,
    kixikila_id: uuid.UUID,
    *,
    data_inicio: date,
    candidaturas_ate: date,
    motivo: str,
) -> mercado.Kixikila:
    """RF-ORD-04: adia e, se as vagas já estiverem todas aprovadas, sorteia a ordem na mesma
    transação (o sorteio tinha ficado à espera por falta de tempo até ao D−5). Faz commit."""
    kixikila = await mercado.adiar(
        session,
        kixikila_id,
        data_inicio=data_inicio,
        candidaturas_ate=candidaturas_ate,
        motivo=motivo,
    )
    await _sortear_se_completa(session, kixikila)
    await session.commit()
    return kixikila


async def libertar_por_cancelamento(session: AsyncSession, kixikila_id: uuid.UUID) -> int:
    """As candidaturas vivas passam a canceladas e as reservas são libertadas. **Sem
    commit** (na transação do cancelamento). Devolve quantas."""
    vivas = list(
        (
            await session.scalars(
                select(Participacao)
                .where(
                    Participacao.kixikila_id == kixikila_id,
                    Participacao.estado.in_(ESTADOS_VIVOS),
                )
                .with_for_update()
            )
        ).all()
    )
    async with com_acao(session, "cancelar_kixikila"):
        for participacao in vivas:
            participacao.estado = "cancelada"
        await _libertar(session, [p.id for p in vivas])
        # Cancelada com a ordem definida (mandatos em falta): os ciclos ficam cancelados.
        await liquidacao.cancelar_ciclos(session, kixikila_id)
    # RF-MKT-06: cada candidato é avisado (obrigatório), na mesma transação.
    await _avisar(session, "kixikila_cancelada", vivas)
    return len(vivas)


async def _avisar(
    session: AsyncSession,
    evento: str,
    participacoes: list[Participacao],
    dados: dict[uuid.UUID, dict[str, object]] | None = None,
    **comuns: object,
) -> None:
    """RF-NOT-01: uma notificação por participação, na transação do evento (outbox). A
    referência é a participação: repetir o evento não duplica. Só ids e parâmetros não
    pessoais (a referência da kixikila, o nome do banco, a posição, datas)."""
    kixikilas = await mercado.por_ids(session, {p.kixikila_id for p in participacoes})
    for p in participacoes:
        await notificacoes.notificar(
            session,
            evento,
            utilizador_id=p.utilizador_id,
            referencia=str(p.id),
            dados={
                "referencia": kixikilas[p.kixikila_id].referencia,
                "kixikila_id": p.kixikila_id,
                "participacao_id": p.id,
                **comuns,
                **(dados or {}).get(p.id, {}),
            },
        )


async def minhas_participacoes(
    session: AsyncSession, utilizador_id: uuid.UUID
) -> list[Participacao]:
    return list(
        (
            await session.scalars(
                select(Participacao)
                .where(Participacao.utilizador_id == utilizador_id)
                .order_by(Participacao.criado_em.desc())
                .limit(100)
            )
        ).all()
    )


# --- RF-CAN-04, RF-BKO-01: decisão do banco ---------------------------------------------------

_CONTROLO = re.compile("[\x00-\x1f\x7f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
# A mensagem do banco vai para a app e para a auditoria: sem números de documentos, contas
# ou telefones (9 ou mais algarismos), sem e-mails e sem ligações (regra 7; phishing).
_DADOS_NA_MENSAGEM = re.compile(
    r"\d(?:[\s.\-/]?\d){8,}|@|https?:|www\.|\b[\w-]+\.(?:ao|com|net|org|io)\b",
    re.IGNORECASE,
)
_DECIDIDAS = ("aprovada", "rejeitada", "expirada", "mandato_aceite", "ativa", "concluida")
_POR_PAGINA = 100


def estado_efetivo(participacao: Participacao, agora: datetime | None = None) -> str:
    """Em análise com o prazo passado já conta como expirada, mesmo antes de o job correr
    (RF-CAN-05)."""
    if participacao.estado == "em_analise" and participacao.analise_ate < (agora or _agora()):
        return "expirada"
    return participacao.estado


async def listar_para_banco(
    session: AsyncSession,
    banco_id: uuid.UUID,
    filtro: Literal["pendentes", "decididas"],
    pagina: int = 0,
) -> list[Participacao]:
    """B05: só as candidaturas dos clientes do banco (TC-17). Pendentes pelo prazo; as
    decididas, as mais recentes primeiro. 100 por página."""
    consulta = select(Participacao).where(Participacao.banco_id == banco_id)
    if filtro == "pendentes":
        consulta = consulta.where(Participacao.estado == "em_analise").order_by(
            Participacao.analise_ate, Participacao.id
        )
    else:
        consulta = consulta.where(Participacao.estado.in_(_DECIDIDAS)).order_by(
            Participacao.atualizado_em.desc(), Participacao.id
        )
    return list(
        (await session.scalars(consulta.offset(pagina * _POR_PAGINA).limit(_POR_PAGINA))).all()
    )


async def contagens_do_banco(session: AsyncSession, banco_id: uuid.UUID) -> tuple[int, int]:
    """B02: (candidaturas pendentes, clientes com participação ativa ou a caminho)."""
    pendentes = await session.scalar(
        select(func.count()).where(
            Participacao.banco_id == banco_id,
            Participacao.estado == "em_analise",
            Participacao.analise_ate >= _agora(),
        )
    )
    clientes = await session.scalar(
        select(func.count(func.distinct(Participacao.utilizador_id))).where(
            Participacao.banco_id == banco_id,
            Participacao.estado.in_(("aprovada", "mandato_aceite", "ativa")),
        )
    )
    return int(pendentes or 0), int(clientes or 0)


def _mensagem(texto: str | None) -> str | None:
    texto = _CONTROLO.sub("", texto or "").strip()
    if len(texto) > parametros_ordem().mensagem_max:
        raise ErroNegocio(
            "mensagem_longa",
            f"A mensagem tem no máximo {parametros_ordem().mensagem_max} caracteres.",
        )
    if _DADOS_NA_MENSAGEM.search(texto):
        raise ErroNegocio(
            "mensagem_com_dados",
            "A mensagem não pode ter números de documentos, contas ou telefones, e-mails "
            "nem ligações.",
        )
    return texto or None


async def _bloquear_do_banco(
    session: AsyncSession, banco_id: uuid.UUID, participacao_id: uuid.UUID
) -> tuple[mercado.Kixikila, Participacao]:
    """Bloqueios pela ordem de sempre: kixikila, depois a participação. De outro banco, 404
    (TC-17)."""
    alvo = await session.scalar(
        select(Participacao.kixikila_id).where(
            Participacao.id == participacao_id, Participacao.banco_id == banco_id
        )
    )
    if alvo is None:
        raise ErroNegocio("nao_encontrado", "Candidatura não encontrada.", status=404)
    kixikila = await mercado.bloquear(session, alvo)
    participacao = await session.scalar(
        select(Participacao).where(Participacao.id == participacao_id).with_for_update()
    )
    if participacao is None:  # a participação não se apaga; só por segurança
        raise ErroNegocio("nao_encontrado", "Candidatura não encontrada.", status=404)
    return kixikila, participacao


async def decidir(
    session: AsyncSession,
    *,
    banco_id: uuid.UUID,
    operador_id: uuid.UUID,
    participacao_id: uuid.UUID,
    aprovado: bool,
    motivo_codigo: str | None = None,
    mensagem: str | None = None,
) -> Participacao:
    """RF-CAN-04. Aprovar volta a verificar a validação e a capacidade (podem ter mudado
    desde a candidatura); a última vaga aprovada fecha a kixikila e sorteia a ordem na
    mesma transação (RF-ORD-01). Rejeitar exige o motivo e liberta a vaga e a capacidade.
    Repetir a mesma decisão devolve o resultado (RNF-11). Faz commit."""
    kixikila, participacao = await _bloquear_do_banco(session, banco_id, participacao_id)
    agora = _agora()

    if participacao.estado != "em_analise":
        # A mesma decisão outra vez devolve o resultado (RNF-11), só se o estado ainda for
        # o que essa decisão deixou.
        mesmo = (
            participacao.estado in ("aprovada", "mandato_aceite", "ativa", "concluida")
            if aprovado
            else participacao.estado == "rejeitada"
        )
        if mesmo:
            return participacao
        raise ErroNegocio("ja_decidida", "Esta candidatura já não está em análise.", 409)
    if participacao.analise_ate < agora:
        await _expirar_bloqueadas(session, [participacao])
        await session.commit()
        raise ErroNegocio(
            "prazo_esgotado",
            "O prazo de análise terminou e a candidatura expirou (RF-CAN-05).",
            status=409,
        )

    if aprovado:
        await _aprovar(session, kixikila, participacao, operador_id, agora)
    else:
        codigo = (motivo_codigo or "").strip()
        if codigo not in parametros_ordem().motivos_rejeicao:
            raise ErroNegocio("motivo_obrigatorio", "Escolha o motivo da rejeição.")
        texto = _mensagem(mensagem)
        if codigo == "outro" and texto is None:
            raise ErroNegocio("mensagem_obrigatoria", "Explique o motivo ao cliente.")
        async with com_acao(session, "rejeitar_candidatura"):
            participacao.estado = "rejeitada"
            participacao.motivo_codigo = codigo
            participacao.motivo = texto
            participacao.decidido_por = operador_id
            participacao.decidido_em = agora
            await _libertar(session, [participacao.id])
        # RF-NOT-01: sem o motivo nem a mensagem do banco (vê-se na app).
        await _avisar(
            session,
            "candidatura_rejeitada",
            [participacao],
            banco=await nome_do_banco(session, participacao.banco_id),
        )
    await session.commit()  # rejeitada ou aprovada, com as notificações (outbox)
    return participacao


async def _aprovar(
    session: AsyncSession,
    kixikila: mercado.Kixikila,
    participacao: Participacao,
    operador_id: uuid.UUID,
    agora: datetime,
) -> None:
    if kixikila.estado != "publicada":
        raise ErroNegocio("estado_invalido", "A kixikila já não aceita aprovações.", 409)
    await _bloquear_capacidade(session, participacao.utilizador_id)
    vigente = await validacao_vigente(session, participacao.utilizador_id)
    if vigente is None or vigente[1] != participacao.banco_id:
        raise ErroNegocio(
            "validacao_caducada",
            "A validação do cliente já não está em vigor: só é possível rejeitar.",
            status=409,
        )
    # G já inclui a reserva desta candidatura: verifica-se G − c + c ≤ min(L) × S (regra
    # 6.3); os níveis também já incluem o desta kixikila.
    compromisso = await compromisso_global(session, participacao.utilizador_id)
    resultado = verificar_candidatura(
        salario_validado=vigente[0],
        compromisso_atual=compromisso.total - kixikila.contribuicao_mensal,
        contribuicao=kixikila.contribuicao_mensal,
        nivel=NivelMercado(kixikila.nivel),
        niveis_atuais=compromisso.niveis,
        incumprimento_reportado=bool(
            await liquidacao.utilizadores_com_incumprimento(session, {participacao.utilizador_id})
        ),
    )
    if resultado.motivo is MotivoRecusa.INCUMPRIMENTO_REPORTADO:
        raise ErroNegocio(
            "incumprimento_reportado",
            "O banco reportou um incumprimento deste cliente: só é possível rejeitar.",
            status=409,
        )
    if not resultado.elegivel:
        raise ErroNegocio(
            "fora_da_capacidade",
            "O compromisso do cliente já excede o limite deste nível: só é possível rejeitar.",
            status=409,
        )
    async with com_acao(session, "aprovar_candidatura"):
        participacao.estado = "aprovada"
        participacao.decidido_por = operador_id
        participacao.decidido_em = agora
        await session.flush()
    await _avisar(
        session,
        "candidatura_aprovada",
        [participacao],
        banco=await nome_do_banco(session, participacao.banco_id),
    )
    await _sortear_se_completa(session, kixikila)


async def _sortear_se_completa(session: AsyncSession, kixikila: mercado.Kixikila) -> None:
    """RF-ORD-01, regra 6.4: com as n vagas aprovadas, sorteia com a semente da referência
    e da data de fecho (hoje), grava as posições e gera o calendário (RF-ORD-02)."""
    aprovadas = list(
        (
            await session.scalars(
                select(Participacao)
                .where(
                    Participacao.kixikila_id == kixikila.id,
                    Participacao.estado == "aprovada",
                )
                .order_by(Participacao.id)
                .with_for_update()
            )
        ).all()
    )
    if len(aprovadas) < kixikila.participantes:
        return
    fecho = mercado.hoje()
    mandatos_ate = liquidacao.somar_dias_uteis(fecho, parametros_ordem().prazo_mandato_dias_uteis)
    primeiro_d5 = liquidacao.calendario(kixikila.data_inicio, kixikila.dia_salario, 1)[0]
    if mandatos_ate >= primeiro_d5.data_instrucao:
        # Revisão S3: tarde demais para os mandatos antes do primeiro D−5. Fica publicada,
        # com as vagas aprovadas e assinalada no O02; o operador adia (RF-ORD-04) e o
        # sorteio corre aí.
        return
    segredo = mercado.segredo_do_sorteio(kixikila)
    if compromisso_de(segredo) != kixikila.compromisso_sorteio:
        raise ErroNegocio("compromisso_invalido", "O segredo não confere com o compromisso.")
    resultado = atribuir_posicoes(
        kixikila.referencia,
        fecho,
        segredo,
        {str(p.id): list(p.preferencias) for p in aprovadas},
    )
    async with com_acao(session, "sortear_ordem"):
        for p in aprovadas:
            p.posicao = resultado.posicoes[str(p.id)]
        await session.flush()
    await mercado.definir_ordem(
        session,
        kixikila,
        fechada_em=fecho,
        semente=resultado.semente,
        ordem_sorteio=[uuid.UUID(c) for c in resultado.ordem_sorteio],
        mandatos_ate=mandatos_ate,
    )
    por_posicao = sorted(aprovadas, key=lambda p: p.posicao or 0)
    async with com_acao(session, "gerar_calendario"):
        ciclos = await liquidacao.gerar_ciclos(
            session,
            kixikila.id,
            kixikila.data_inicio,
            kixikila.dia_salario,
            [p.id for p in por_posicao],
        )
    # Ecrã 15: "Sorteio feito: posição 3 na K-1045. Recebes a ... Assina o mandato."
    recebe = {c.beneficiario_id: c.data_liquidacao for c in ciclos}
    await _avisar(
        session,
        "sorteio_feito",
        por_posicao,
        {p.id: {"posicao": p.posicao, "data": recebe[p.id]} for p in por_posicao},
        mandatos_ate=mandatos_ate,
    )


# --- RF-CAN-05: expiração ----------------------------------------------------------------------


async def _expirar_bloqueadas(session: AsyncSession, participacoes: list[Participacao]) -> None:
    async with com_acao(session, "expirar_candidatura"):
        for p in participacoes:
            p.estado = "expirada"
        await _libertar(session, [p.id for p in participacoes])
    await _avisar(session, "candidatura_expirada", participacoes)


async def expirar(session: AsyncSession, agora: datetime | None = None) -> int:
    """Job (kixi.candidaturas.expirar): candidaturas sem resposta do banco no prazo
    expiram e libertam a vaga e a capacidade (TC-07). Uma transação por kixikila, com os
    bloqueios pela ordem de sempre; reexecutar não muda nada (RF-LIQ-06). Devolve quantas."""
    agora = agora or _agora()
    vencidas = await session.execute(
        select(Participacao.kixikila_id).where(
            Participacao.estado == "em_analise", Participacao.analise_ate < agora
        )
    )
    total = 0
    for kixikila_id in sorted({k for (k,) in vencidas.all()}):
        await mercado.bloquear(session, kixikila_id)
        participacoes = list(
            (
                await session.scalars(
                    select(Participacao)
                    .where(
                        Participacao.kixikila_id == kixikila_id,
                        Participacao.estado == "em_analise",
                        Participacao.analise_ate < agora,
                    )
                    .with_for_update()
                )
            ).all()
        )
        await _expirar_bloqueadas(session, participacoes)
        await session.commit()
        total += len(participacoes)
    return total


# --- RF-CAN-07: mandato e ativação ------------------------------------------------------------


async def minha_participacao(
    session: AsyncSession, utilizador_id: uuid.UUID, participacao_id: uuid.UUID
) -> Participacao:
    participacao = await session.scalar(
        select(Participacao).where(
            Participacao.id == participacao_id, Participacao.utilizador_id == utilizador_id
        )
    )
    if participacao is None:
        raise ErroNegocio("nao_encontrado", "Candidatura não encontrada.", status=404)
    return participacao


async def aceitar_mandato(
    session: AsyncSession,
    utilizador_id: uuid.UUID,
    participacao_id: uuid.UUID,
    versao_texto: str,
    texto_sha256: str,
) -> Participacao:
    """RF-CAN-07 (ecrã 14): com a ordem sorteada, o participante autoriza os débitos e
    aceita o calendário. Grava a data e a versão do texto (como os Termos, RF-AUT-06). Com
    os n mandatos aceites, a kixikila fica ativa e as reservas também (secção 4).
    Repetir devolve o mesmo resultado (RNF-11). Faz commit."""
    alvo = await minha_participacao(session, utilizador_id, participacao_id)
    kixikila = await mercado.bloquear(session, alvo.kixikila_id)
    participacao = await session.scalar(
        select(Participacao).where(Participacao.id == participacao_id).with_for_update()
    )
    if participacao is None:
        raise ErroNegocio("nao_encontrado", "Candidatura não encontrada.", status=404)
    if participacao.mandato_aceite_em is not None:
        return participacao
    if (
        participacao.estado != "aprovada"
        or participacao.posicao is None
        or kixikila.estado != "ordem_definida"
    ):
        raise ErroNegocio(
            "mandato_indisponivel",
            "O mandato só se assina depois de aprovada a candidatura e sorteada a ordem.",
            status=409,
        )
    if kixikila.mandatos_ate is not None and kixikila.mandatos_ate < mercado.hoje():
        raise ErroNegocio(
            "prazo_mandato_esgotado",
            "O prazo para assinar o mandato terminou.",
            status=409,
        )
    if versao_texto != parametros_ordem().versao_texto_mandato:
        raise ErroNegocio(
            "versao_desatualizada",
            "O texto do mandato mudou. Volta a abrir o mandato e lê-o outra vez.",
            status=409,
        )
    # M2 (revisão S4): fica gravada a conta que o mandato autoriza, a principal neste momento
    # (a do texto mostrado); a cobrança usa esta, mesmo que a principal mude depois.
    conta = await identidade.conta_principal(session, utilizador_id)
    if conta is None:
        raise ErroNegocio("sem_conta", "Não tens uma conta principal para o débito.", 409)
    async with com_acao(session, "aceitar_mandato"):
        participacao.conta_bancaria_id = conta
        participacao.estado = "mandato_aceite"
        participacao.mandato_aceite_em = _agora()
        participacao.mandato_versao = versao_texto
        participacao.mandato_texto_sha256 = texto_sha256
        await session.flush()

    da_kixikila = list(
        (
            await session.scalars(
                select(Participacao)
                .where(Participacao.kixikila_id == kixikila.id, Participacao.posicao.is_not(None))
                .with_for_update()
            )
        ).all()
    )
    if len(da_kixikila) == kixikila.participantes and all(
        p.estado == "mandato_aceite" for p in da_kixikila
    ):
        await mercado.ativar(session, kixikila)
        async with com_acao(session, "ativar_kixikila"):
            for p in da_kixikila:
                p.estado = "ativa"
            await session.execute(
                update(ReservaCapacidade)
                .where(ReservaCapacidade.participacao_id.in_([p.id for p in da_kixikila]))
                .values(estado="ativa")
            )
        # RF-NOT-01: ativação, com a data do primeiro débito (D−5 do ciclo 1).
        primeiro = (await liquidacao.ciclos_da_kixikila(session, kixikila.id))[0]
        await _avisar(session, "kixikila_ativa", da_kixikila, data=primeiro.data_instrucao)
    await session.commit()
    return participacao


# --- O04: a ordem no backoffice -----------------------------------------------------------------


async def ordenadas_da_kixikila(
    session: AsyncSession, kixikila_id: uuid.UUID
) -> list[Participacao]:
    """As participações com posição, pela posição."""
    return list(
        (
            await session.scalars(
                select(Participacao)
                .where(Participacao.kixikila_id == kixikila_id, Participacao.posicao.is_not(None))
                .order_by(Participacao.posicao)
            )
        ).all()
    )


@dataclass(frozen=True, slots=True)
class Reproducao:
    coincide: bool
    semente: str
    segredo: str  # revelado depois do sorteio (regra 6.4)


async def reproduzir_ordem(session: AsyncSession, kixikila: mercado.Kixikila) -> Reproducao:
    """ "Reproduzir sorteio" (O04, regra 6.4.4): volta a correr o sorteio com a semente da
    referência e da data de fecho e compara com o que ficou gravado. Só lê."""
    if kixikila.fechada_em is None or kixikila.semente_sorteio is None:
        raise ErroNegocio("sem_ordem", "Esta kixikila ainda não tem ordem.", status=409)
    participacoes = await ordenadas_da_kixikila(session, kixikila.id)
    segredo = mercado.segredo_do_sorteio(kixikila)
    resultado = atribuir_posicoes(
        kixikila.referencia,
        kixikila.fechada_em,
        segredo,
        {str(p.id): list(p.preferencias) for p in participacoes},
    )
    gravadas = {str(p.id): p.posicao for p in participacoes}
    coincide = (
        compromisso_de(segredo) == kixikila.compromisso_sorteio
        and resultado.semente == kixikila.semente_sorteio
        and resultado.posicoes == gravadas
        and [uuid.UUID(c) for c in resultado.ordem_sorteio] == list(kixikila.ordem_sorteio or [])
    )
    return Reproducao(coincide=coincide, semente=resultado.semente, segredo=segredo)


def escolha_satisfeita(participacao: Participacao) -> int | None:
    """Em que escolha ficou (1 = 1.ª escolha; None = nenhuma das escolhidas estava livre)."""
    lista = list(participacao.preferencias)
    return lista.index(participacao.posicao) + 1 if participacao.posicao in lista else None


# --- CLKC (S4): participações para a cobrança, o pagamento e o portal do banco -----------------


async def ativas_da_kixikila(session: AsyncSession, kixikila_id: uuid.UUID) -> list[Participacao]:
    """As participações que contribuem (estado `ativa`), pela posição."""
    return list(
        (
            await session.scalars(
                select(Participacao)
                .where(Participacao.kixikila_id == kixikila_id, Participacao.estado == "ativa")
                .order_by(Participacao.posicao)
            )
        ).all()
    )


async def participacoes_por_ids(
    session: AsyncSession, ids: set[uuid.UUID]
) -> dict[uuid.UUID, Participacao]:
    resultado: dict[uuid.UUID, Participacao] = {}
    for bloco in em_blocos(set(ids)):
        resultado.update(
            (p.id, p)
            for p in await session.scalars(select(Participacao).where(Participacao.id.in_(bloco)))
        )
    return resultado


async def participacoes_do_banco(
    session: AsyncSession, banco_id: uuid.UUID, kixikila_id: uuid.UUID | None = None
) -> list[Participacao]:
    """Clientes do banco em kixikilas ativas, suspensas ou concluídas (B07, B08, TC-17)."""
    consulta = select(Participacao).where(
        Participacao.banco_id == banco_id, Participacao.estado.in_(("ativa", "concluida"))
    )
    if kixikila_id is not None:
        consulta = consulta.where(Participacao.kixikila_id == kixikila_id)
    return list((await session.scalars(consulta.order_by(Participacao.posicao).limit(5000))).all())


async def concluir_participacoes(session: AsyncSession, kixikila_id: uuid.UUID) -> int:
    """Secção 4: com o último ciclo pago, as participações ficam concluídas e as reservas de
    capacidade são libertadas (regra 6.3). A kixikila tem de vir bloqueada. **Sem commit**.
    Devolve quantas."""
    ativas = list(
        (
            await session.scalars(
                select(Participacao)
                .where(Participacao.kixikila_id == kixikila_id, Participacao.estado == "ativa")
                .with_for_update()
            )
        ).all()
    )
    async with com_acao(session, "concluir_participacao"):
        for p in ativas:
            p.estado = "concluida"
        await _libertar(session, [p.id for p in ativas])
    return len(ativas)


async def participacoes_para_taxa_anual(session: AsyncSession) -> list[Participacao]:
    """RF-FAT-01 (só lê): as participações ativas ou concluídas de quem tem pelo menos uma
    ativa. A faturação tira daqui a primeira ativação (o aniversário) e a conta do mandato."""
    com_ativa = select(Participacao.utilizador_id).where(Participacao.estado == "ativa")
    return list(
        (
            await session.scalars(
                select(Participacao)
                .where(
                    Participacao.estado.in_(("ativa", "concluida")),
                    Participacao.utilizador_id.in_(com_ativa),
                )
                .order_by(Participacao.utilizador_id, Participacao.id)
            )
        ).all()
    )


# --- RF-BKO-05: contagens agregadas para os relatórios (sem dados pessoais) -----------------


async def participantes_por_nivel(
    session: AsyncSession, banco_id: uuid.UUID | None = None
) -> dict[tuple[str, uuid.UUID], int]:
    """(nível da kixikila, banco do participante) -> n.º de participantes distintos com uma
    participação viva (em análise, aprovada, com mandato ou ativa) nesse nível. Quem está em
    dois níveis conta nos dois. Só contagens (RNF-13)."""
    consulta = select(
        Participacao.kixikila_id, Participacao.banco_id, Participacao.utilizador_id
    ).where(Participacao.estado.in_(ESTADOS_VIVOS))
    if banco_id is not None:
        consulta = consulta.where(Participacao.banco_id == banco_id)
    linhas = (await session.execute(consulta.distinct())).all()
    kixikilas = await mercado.por_ids(session, {kixikila for kixikila, _, _ in linhas})
    pessoas: dict[tuple[str, uuid.UUID], set[uuid.UUID]] = {}
    for kixikila_id, banco, utilizador_id in linhas:
        k = kixikilas.get(kixikila_id)
        if k is not None:
            pessoas.setdefault((k.nivel, banco), set()).add(utilizador_id)
    return {chave: len(ids) for chave, ids in sorted(pessoas.items(), key=lambda c: str(c[0]))}
