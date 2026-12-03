"""Interface pública do módulo mercado.

Kixikilas: criação, publicação, mercado e cancelamento (RF-MKT-01 a 06).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

Este módulo não conhece as candidaturas (é o módulo candidaturas que depende dele): as vagas
e a compatibilidade são juntadas na API.
"""

import hashlib
import secrets
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, and_, false, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.cifra import CampoCifrado, cifrar, decifrar
from kixi.core.db import em_blocos
from kixi.core.excecoes import ErroNegocio
from kixi.core.money import formatar_kz
from kixi.modules.auditoria.service import com_acao
from kixi.modules.elegibilidade.service import contribuicao_na_faixa_do_nivel
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.mercado.models import Kixikila
from kixi.modules.notificacoes import service as notificacoes
from kixi.modules.onboarding import service as onboarding
from kixi.modules.parametros.service import (
    NivelMercado,
    parametros_financeiros,
    parametros_ordem,
)

__all__ = [
    "CAMPOS_CIFRADOS",
    "ESTADOS_COM_ORDEM",
    "DadosKixikila",
    "ErroNegocio",
    "FiltroMercado",
    "Kixikila",
    "PaginaMercado",
    "adiar",
    "ativar",
    "bloquear",
    "bloquear_varias",
    "cancelar",
    "concluir",
    "criar",
    "data_fim",
    "definir_ordem",
    "hoje",
    "listar_admin",
    "listar_em_curso",
    "obter",
    "obter_para_candidatura",
    "pagina_do_mercado",
    "por_ids",
    "publicar",
    "reativar",
    "segredo_do_sorteio",
    "suspender",
]

# Antes da ordem de recebimento, a kixikila ainda pode ser cancelada (RF-MKT-06, secção 4).
# Com a ordem definida, só depois de passar o prazo dos mandatos (revisão de segurança S3).
ESTADOS_CANCELAVEIS = ("rascunho", "publicada", "completa")
_CAMPO_SEGREDO = "kixikila.segredo_sorteio"
# Para `python -m kixi.cli recifrar-campos`: o trigger `trg_kixikila_sorteio` (0006/0007)
# recusa mudar o segredo depois da publicação; o comando desliga-o só na sua transação
# (o compromisso, SHA-256 do segredo, continua imutável e é verificado no sorteio).
CAMPOS_CIFRADOS = (
    CampoCifrado(
        "kixikila",
        "segredo_sorteio_cifrado",
        _CAMPO_SEGREDO,
        gatilhos_a_suspender=("trg_kixikila_sorteio",),
    ),
)
# Com a ordem sorteada (RF-ORD-01): posições e calendário fixos.
ESTADOS_COM_ORDEM = ("ordem_definida", "ativa", "suspensa", "concluida")


def _hoje() -> date:
    return datetime.now(ZoneInfo(get_settings().fuso_horario)).date()


def hoje() -> date:
    """Hoje no fuso de Angola (prazos e data de fecho do sorteio)."""
    return _hoje()


def _nao_encontrada() -> ErroNegocio:
    return ErroNegocio("nao_encontrado", "Kixikila não encontrada.", status=404)


def data_fim(kixikila: Kixikila) -> date:
    """Último mês de recebimento: n contribuições mensais desde o início (regra 6.2)."""
    mes = kixikila.data_inicio.month - 1 + kixikila.participantes - 1
    return kixikila.data_inicio.replace(
        year=kixikila.data_inicio.year + mes // 12, month=mes % 12 + 1, day=1
    )


@dataclass(frozen=True, slots=True)
class DadosKixikila:
    banco_criador_id: uuid.UUID
    nivel: NivelMercado
    contribuicao_mensal: int  # cêntimos
    participantes: int
    data_inicio: date
    candidaturas_ate: date


def segredo_do_sorteio(kixikila: Kixikila) -> str:
    """O segredo do compromisso (regra 6.4): para o sorteio e, depois dele, para o O04."""
    if kixikila.segredo_sorteio_cifrado is None:
        raise ErroNegocio("sem_compromisso", "A kixikila não tem compromisso de sorteio.", 409)
    return decifrar(kixikila.segredo_sorteio_cifrado, _CAMPO_SEGREDO, id_linha=kixikila.id)


def _validar_datas(candidaturas_ate: date, data_inicio: date, dia_salario: int) -> None:
    """O prazo das candidaturas é a partir de hoje e antes do início, e até ao primeiro D−5
    tem de haver tempo para a análise do banco e para os mandatos (revisão S3)."""
    if not _hoje() <= candidaturas_ate < data_inicio:
        raise ErroNegocio(
            "datas_invalidas",
            "O prazo das candidaturas tem de ser a partir de hoje e antes do início.",
        )
    folga = (
        parametros_financeiros().prazo_resposta_banco_dias_uteis
        + parametros_ordem().prazo_mandato_dias_uteis
    )
    primeiro_d5 = liquidacao.calendario(data_inicio, dia_salario, 1)[0].data_instrucao
    if liquidacao.somar_dias_uteis(candidaturas_ate, folga) >= primeiro_d5:
        raise ErroNegocio(
            "datas_invalidas",
            f"Entre o fim das candidaturas e o primeiro débito ({primeiro_d5:%d/%m/%Y}) "
            f"têm de caber {folga} dias úteis para a análise do banco e para os mandatos.",
        )


# --- RF-MKT-01, 02, 06: backoffice ----------------------------------------------------------


async def criar(session: AsyncSession, operador_id: uuid.UUID, dados: DadosKixikila) -> Kixikila:
    """Rascunho. A versão dos parâmetros fica gravada (secção 6; a confirmar se deve ser a
    da ativação). A contribuição tem de estar na faixa do nível (regra 6.3). O D-salário é
    o do banco criador, copiado agora (regra 6.2): o operador já não escolhe o dia."""
    p = parametros_financeiros()
    if not p.min_participantes <= dados.participantes <= p.max_participantes:
        raise ErroNegocio(
            "participantes_invalidos",
            f"Uma kixikila tem de {p.min_participantes} a {p.max_participantes} participantes.",
        )
    if dados.contribuicao_mensal <= 0:
        raise ErroNegocio("contribuicao_invalida", "A contribuição tem de ser positiva.")
    if not contribuicao_na_faixa_do_nivel(dados.contribuicao_mensal, dados.nivel):
        minimo, maximo = p.faixas_contribuicao[dados.nivel]
        raise ErroNegocio(
            "contribuicao_fora_da_faixa",
            f"No nível {dados.nivel.value}, a contribuição mensal vai de {formatar_kz(minimo)} "
            f"a {formatar_kz(maximo)}.",
            extra={"minimo": minimo, "maximo": maximo},
        )
    banco = (await onboarding.bancos_por_ids(session, {dados.banco_criador_id})).get(
        dados.banco_criador_id
    )
    if banco is None or not banco.ativo:
        raise ErroNegocio("banco_invalido", "Escolha um banco ativo.")
    dia_salario = banco.dia_processamento_salarios
    if not 1 <= dia_salario <= 31:
        raise ErroNegocio("banco_sem_dia_salario", "O banco não tem dia de salários válido.")
    _validar_datas(dados.candidaturas_ate, dados.data_inicio, dia_salario)

    kixikila = Kixikila(
        banco_criador_id=dados.banco_criador_id,
        nivel=dados.nivel.value,
        contribuicao_mensal=dados.contribuicao_mensal,
        participantes=dados.participantes,
        data_inicio=dados.data_inicio,
        candidaturas_ate=dados.candidaturas_ate,
        dia_salario=dia_salario,
        estado="rascunho",
        parametros_versao=p.versao,
        criada_por=operador_id,
    )
    async with com_acao(session, "criar_kixikila"):
        session.add(kixikila)
    await session.commit()
    await session.refresh(kixikila)  # a referência vem da BD
    return kixikila


async def obter(session: AsyncSession, kixikila_id: uuid.UUID) -> Kixikila:
    kixikila = await session.get(Kixikila, kixikila_id)
    if kixikila is None:
        raise _nao_encontrada()
    return kixikila


async def publicar(
    session: AsyncSession, kixikila_id: uuid.UUID, operador_id: uuid.UUID
) -> Kixikila:
    """RF-MKT-02: quem cria não publica (quatro olhos; também garantido por CHECK)."""
    kixikila = await session.scalar(
        select(Kixikila).where(Kixikila.id == kixikila_id).with_for_update()
    )
    if kixikila is None:
        raise _nao_encontrada()
    if kixikila.estado != "rascunho":
        raise ErroNegocio("estado_invalido", "Só um rascunho pode ser publicado.", status=409)
    if kixikila.criada_por == operador_id:
        raise ErroNegocio(
            "quatro_olhos",
            "A publicação tem de ser feita por outro operador (quatro olhos).",
            status=403,
        )
    if kixikila.candidaturas_ate < _hoje():
        raise ErroNegocio("prazo_passado", "O prazo das candidaturas já passou.", status=409)
    _validar_datas(kixikila.candidaturas_ate, kixikila.data_inicio, kixikila.dia_salario)
    # Regra 6.4 com compromisso e revelação: o segredo fica cifrado (fora da auditoria, que
    # omite bytea) e só o SHA-256 é público. Verificado no sorteio por
    # candidaturas.ordem.compromisso_de.
    segredo = secrets.token_hex(32)
    async with com_acao(session, "publicar_kixikila"):
        kixikila.estado = "publicada"
        kixikila.publicada_por = operador_id
        kixikila.compromisso_sorteio = hashlib.sha256(bytes.fromhex(segredo)).hexdigest()
        kixikila.segredo_sorteio_cifrado = cifrar(segredo, _CAMPO_SEGREDO, id_linha=kixikila.id)
    # Ecrã 16, "Alertas de novas kixikilas": só a quem o ligou (opt-in), na mesma transação.
    await notificacoes.notificar_interessados(
        session,
        "kixikila_publicada",
        referencia=str(kixikila.id),
        dados={
            "referencia": kixikila.referencia,
            "kixikila_id": kixikila.id,
            "nivel": kixikila.nivel,
            "valor": kixikila.contribuicao_mensal,
        },
    )
    await session.commit()
    return kixikila


async def cancelar(
    session: AsyncSession, kixikila_id: uuid.UUID, operador_id: uuid.UUID, motivo: str
) -> Kixikila:
    """RF-MKT-06: antes de a ordem estar definida, ou com a ordem definida depois de passar
    o prazo dos mandatos sem estarem todos (revisão S3: sem isto, quem não assina prendia a
    capacidade dos outros para sempre). **Não faz commit**: quem chama liberta as
    candidaturas na mesma transação (candidaturas.service) e só depois confirma."""
    motivo = motivo.strip()
    if not motivo:
        raise ErroNegocio("motivo_obrigatorio", "Indique o motivo do cancelamento.")
    kixikila = await session.scalar(
        select(Kixikila).where(Kixikila.id == kixikila_id).with_for_update()
    )
    if kixikila is None:
        raise _nao_encontrada()
    mandatos_por_assinar = (
        kixikila.estado == "ordem_definida"
        and kixikila.mandatos_ate is not None
        and kixikila.mandatos_ate < _hoje()
    )
    if kixikila.estado not in ESTADOS_CANCELAVEIS and not mandatos_por_assinar:
        raise ErroNegocio(
            "estado_invalido",
            "Com a ordem definida, só se cancela depois de passar o prazo dos mandatos.",
            status=409,
        )
    async with com_acao(session, "cancelar_kixikila"):
        kixikila.estado = "cancelada"
        kixikila.cancelada_por = operador_id
        kixikila.motivo_cancelamento = motivo[:500]
    return kixikila


async def adiar(
    session: AsyncSession,
    kixikila_id: uuid.UUID,
    *,
    data_inicio: date,
    candidaturas_ate: date,
    motivo: str,
) -> Kixikila:
    """RF-ORD-04: a kixikila não encheu (ou encheu tarde demais para o primeiro D−5) e o
    operador dá-lhe mais tempo. Só enquanto está publicada (antes do sorteio). As
    candidaturas e as reservas mantêm-se; o motivo fica gravado. A confirmar: quatro olhos,
    limite de adiamentos e o aviso aos candidatos (RF-NOT, S5). **Não faz commit**: quem
    chama tenta o sorteio na mesma transação (candidaturas.adiar_kixikila)."""
    motivo = motivo.strip()
    if len(motivo) < 3:
        raise ErroNegocio("motivo_obrigatorio", "Indique o motivo do adiamento.")
    kixikila = await bloquear(session, kixikila_id)
    if kixikila.estado != "publicada":
        raise ErroNegocio(
            "estado_invalido", "Só se adia uma kixikila publicada e por encher.", status=409
        )
    if data_inicio <= kixikila.data_inicio:
        raise ErroNegocio("datas_invalidas", "A nova data de início tem de ser posterior.")
    _validar_datas(candidaturas_ate, data_inicio, kixikila.dia_salario)
    async with com_acao(session, "adiar_kixikila"):
        kixikila.data_inicio = data_inicio
        kixikila.candidaturas_ate = candidaturas_ate
        kixikila.motivo_adiamento = motivo[:500]
        await session.flush()
    return kixikila


async def definir_ordem(
    session: AsyncSession,
    kixikila: Kixikila,
    *,
    fechada_em: date,
    semente: str,
    ordem_sorteio: list[uuid.UUID],
    mandatos_ate: date,
) -> None:
    """RF-ORD-01: publicada → completa → ordem_definida, com a semente e a ordem do
    sorteio. A kixikila tem de vir bloqueada (`bloquear`). **Sem commit** (na transação da
    última aprovação). As duas transições ficam na auditoria."""
    if kixikila.estado != "publicada":
        raise ErroNegocio("estado_invalido", "A kixikila já não está publicada.", status=409)
    async with com_acao(session, "kixikila_completa"):
        kixikila.estado = "completa"
        kixikila.fechada_em = fechada_em
        await session.flush()
    async with com_acao(session, "sortear_ordem"):
        kixikila.estado = "ordem_definida"
        kixikila.semente_sorteio = semente
        kixikila.ordem_sorteio = ordem_sorteio
        kixikila.mandatos_ate = mandatos_ate
        kixikila.ordem_definida_em = datetime.now(ZoneInfo(get_settings().fuso_horario))
        await session.flush()


async def ativar(session: AsyncSession, kixikila: Kixikila) -> None:
    """Secção 4: ordem_definida → ativa com todos os mandatos aceites. A kixikila tem de vir
    bloqueada. **Sem commit**. A confirmar: gravar aqui a versão dos parâmetros (secção 6)."""
    if kixikila.estado != "ordem_definida":
        raise ErroNegocio("estado_invalido", "A kixikila não está à espera de ativação.", 409)
    async with com_acao(session, "ativar_kixikila"):
        kixikila.estado = "ativa"
        kixikila.ativada_em = datetime.now(ZoneInfo(get_settings().fuso_horario))
        await session.flush()


async def suspender(session: AsyncSession, kixikila: Kixikila) -> None:
    """Secção 4: ativa → suspensa, com uma contribuição em falta em D0 (regra 6.5). A
    kixikila tem de vir bloqueada. **Sem commit**. Repetir não muda nada."""
    if kixikila.estado == "suspensa":
        return
    if kixikila.estado != "ativa":
        raise ErroNegocio("estado_invalido", "Só uma kixikila ativa fica suspensa.", 409)
    async with com_acao(session, "suspender_kixikila"):
        kixikila.estado = "suspensa"
        await session.flush()


async def reativar(session: AsyncSession, kixikila: Kixikila) -> None:
    """Secção 4: suspensa → ativa, quando o crédito em falta chega (regra 6.5). Bloqueada,
    **sem commit**."""
    if kixikila.estado != "suspensa":
        return
    async with com_acao(session, "reativar_kixikila"):
        kixikila.estado = "ativa"
        await session.flush()


async def concluir(session: AsyncSession, kixikila: Kixikila) -> None:
    """Secção 4: ativa → concluida, com o último ciclo pago e confirmado. Bloqueada, **sem
    commit**. Quem chama liberta as reservas (candidaturas.concluir_participacoes)."""
    if kixikila.estado == "concluida":
        return
    if kixikila.estado != "ativa":
        raise ErroNegocio("estado_invalido", "Só uma kixikila ativa pode ser concluída.", 409)
    async with com_acao(session, "concluir_kixikila"):
        kixikila.estado = "concluida"
        await session.flush()


async def por_ids(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, Kixikila]:
    resultado: dict[uuid.UUID, Kixikila] = {}
    for bloco in em_blocos(set(ids)):
        resultado.update(
            (k.id, k) for k in await session.scalars(select(Kixikila).where(Kixikila.id.in_(bloco)))
        )
    return resultado


async def listar_admin(session: AsyncSession, estado: str | None = None) -> list[Kixikila]:
    """O02: todas as kixikilas, mais recentes primeiro."""
    consulta = select(Kixikila).order_by(Kixikila.criado_em.desc()).limit(500)
    if estado:
        consulta = consulta.where(Kixikila.estado == estado)
    return list((await session.scalars(consulta)).all())


# --- RF-MKT-03 a 05: mercado do participante ------------------------------------------------


# Condição SQL sobre as colunas (id, participantes) da kixikila, vinda de outro módulo.
type CondicaoKixikila = Callable[
    [ColumnElement[uuid.UUID], ColumnElement[int]], ColumnElement[bool]
]


@dataclass(frozen=True, slots=True)
class FiltroMercado:
    """Filtros do ecrã 07, todos aplicados na consulta, antes de paginar (RNF-16)."""

    nivel: NivelMercado | None = None
    banco_id: uuid.UUID | None = None
    # "Só compatíveis" (RF-MKT-05), já resolvido por quem chama (elegibilidade): a maior
    # contribuição compatível por nível; um nível ausente não tem nenhuma. None = sem filtro.
    tetos: Mapping[NivelMercado, int] | None = None
    # RF-MKT-03, de quem chama (candidaturas): com vagas ou com participação do utilizador.
    visivel: CondicaoKixikila | None = None


@dataclass(frozen=True, slots=True)
class PaginaMercado:
    kixikilas: list[Kixikila]
    # Chave da última kixikila da página, se houver mais: (data de início, id).
    seguinte: tuple[date, uuid.UUID] | None


async def pagina_do_mercado(
    session: AsyncSession,
    filtro: FiltroMercado,
    *,
    limite: int,
    depois_de: tuple[date, uuid.UUID] | None = None,
) -> PaginaMercado:
    """Publicadas e dentro do prazo das candidaturas, por (data de início, id): uma ordem
    total e estável, para o cursor (keyset) não repetir nem saltar kixikilas. Os filtros
    vão todos para o WHERE, por isso as páginas vêm cheias."""
    consulta = select(Kixikila).where(
        Kixikila.estado == "publicada", Kixikila.candidaturas_ate >= _hoje()
    )
    if filtro.nivel is not None:
        consulta = consulta.where(Kixikila.nivel == filtro.nivel.value)
    if filtro.banco_id is not None:
        consulta = consulta.where(Kixikila.banco_criador_id == filtro.banco_id)
    if filtro.tetos is not None:
        consulta = consulta.where(
            or_(
                false(),
                *(
                    and_(Kixikila.nivel == nivel.value, Kixikila.contribuicao_mensal <= teto)
                    for nivel, teto in filtro.tetos.items()
                ),
            )
        )
    if filtro.visivel is not None:
        consulta = consulta.where(filtro.visivel(Kixikila.id, Kixikila.participantes))
    if depois_de is not None:
        consulta = consulta.where(tuple_(Kixikila.data_inicio, Kixikila.id) > tuple_(*depois_de))
    linhas = list(
        (
            await session.scalars(
                consulta.order_by(Kixikila.data_inicio, Kixikila.id).limit(limite + 1)
            )
        ).all()
    )
    pagina = linhas[:limite]
    seguinte = (pagina[-1].data_inicio, pagina[-1].id) if len(linhas) > limite else None
    return PaginaMercado(pagina, seguinte)


async def bloquear(session: AsyncSession, kixikila_id: uuid.UUID) -> Kixikila:
    """SELECT ... FOR UPDATE da kixikila: o primeiro bloqueio de qualquer escrita sobre as
    suas candidaturas (ordem fixa: kixikila, depois participante ou participação)."""
    kixikila = await session.scalar(
        select(Kixikila)
        .where(Kixikila.id == kixikila_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if kixikila is None:
        raise _nao_encontrada()
    return kixikila


async def bloquear_varias(
    session: AsyncSession, kixikila_ids: set[uuid.UUID]
) -> dict[uuid.UUID, Kixikila]:
    """`bloquear` de várias de uma vez (ex.: um ficheiro de retorno, RNF-02), pela mesma
    ordem (id crescente: o ORDER BY bloqueia as linhas à medida que saem ordenadas). Recusa
    se alguma não existir."""
    ordenadas = sorted(kixikila_ids)
    kixikilas: dict[uuid.UUID, Kixikila] = {}
    for inicio in range(0, len(ordenadas), 5_000):  # parâmetros por consulta (asyncpg)
        kixikilas.update(
            (k.id, k)
            for k in await session.scalars(
                select(Kixikila)
                .where(Kixikila.id.in_(ordenadas[inicio : inicio + 5_000]))
                .order_by(Kixikila.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
    if len(kixikilas) != len(ordenadas):
        raise _nao_encontrada()
    return kixikilas


async def obter_para_candidatura(session: AsyncSession, kixikila_id: uuid.UUID) -> Kixikila:
    """Bloqueia a kixikila (FOR UPDATE) para contar as vagas sem corridas (TC-06). Recusa se
    já não aceitar candidaturas."""
    kixikila = await session.scalar(
        select(Kixikila).where(Kixikila.id == kixikila_id).with_for_update()
    )
    if kixikila is None:
        raise _nao_encontrada()
    if kixikila.estado != "publicada" or kixikila.candidaturas_ate < _hoje():
        raise ErroNegocio(
            "candidaturas_fechadas", "Esta kixikila já não aceita candidaturas.", status=409
        )
    return kixikila


# --- RF-BKO-05: relatórios ---------------------------------------------------------------------

ESTADOS_EM_CURSO = ("ativa", "suspensa")


async def listar_em_curso(
    session: AsyncSession,
    banco_criador_id: uuid.UUID | None = None,
    de: date | None = None,
    ate: date | None = None,
) -> list[Kixikila]:
    """Kixikilas ativas ou suspensas (em curso), pela data de início. Com `de`/`ate`, só as
    que têm meses de contribuição nesse intervalo (início ≤ `ate` e último mês ≥ `de`)."""
    consulta = select(Kixikila).where(Kixikila.estado.in_(ESTADOS_EM_CURSO))
    if banco_criador_id is not None:
        consulta = consulta.where(Kixikila.banco_criador_id == banco_criador_id)
    if ate is not None:
        consulta = consulta.where(Kixikila.data_inicio <= ate)
    kixikilas = (
        await session.scalars(consulta.order_by(Kixikila.data_inicio, Kixikila.referencia))
    ).all()
    if de is not None:
        primeiro_mes = de.replace(day=1)
        kixikilas = [k for k in kixikilas if data_fim(k) >= primeiro_mes]
    return list(kixikilas)
