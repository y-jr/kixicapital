"""Worker do outbox (`kixi.notificacoes.enviar`, RF-NOT-01, 02).

Corre de 30 em 30 segundos. Para cada notificação pendente que já pode sair:

1. bloqueia-a (`FOR UPDATE SKIP LOCKED`: dois workers nunca tratam a mesma);
2. se for um SMS dentro do silêncio noturno, adia-a para as 8h;
3. compõe o texto e entrega-o pelo canal; os contactos vêm da identidade só agora;
4. `enviada`; ou, numa falha, nova tentativa com espera exponencial até 5 tentativas, e
   depois `falhou`. Um canal sem fornecedor ou um destinatário sem contacto falha logo.

Uma transação por notificação, com a entrega num SAVEPOINT: uma notificação que rebenta
(erro de BD ou outro) conta como tentativa falhada e não impede as seguintes (B4, revisão
S5). Entrega pelo menos uma vez: se o commit falhar depois do envio, a mensagem pode
repetir-se (o texto é igual). Um aviso obrigatório que acaba `falhou` dá um log de erro
(`aviso_obrigatorio_falhou`). Os logs levam só o id, o canal e o modelo (RNF-13).
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.config import get_settings
from kixi.core.cifra import decifrar
from kixi.modules.auditoria.service import com_acao
from kixi.modules.identidade import service as identidade
from kixi.modules.notificacoes.canais import (
    CanalIndisponivel,
    EmissorPush,
    Mensagem,
    MensagemPush,
    TokenPushInvalido,
)
from kixi.modules.notificacoes.domain import Canal, Categoria, compor, espera, fora_do_silencio
from kixi.modules.notificacoes.models import CAMPO_CIFRA, Dispositivo, Notificacao
from kixi.modules.parametros.service import parametros_notificacoes

_log = logging.getLogger("kixi.notificacoes")


class Entregador(Protocol):
    async def entregar(self, mensagem: Mensagem) -> None: ...


class SemDestino(Exception):
    """O destinatário não tem o contacto do canal (ou já não está ativo): não se repete."""

    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


@dataclass(frozen=True, slots=True)
class ResultadoEnvio:
    enviadas: int = 0
    falhadas: int = 0  # passaram a `falhou`
    adiadas: int = 0  # nova tentativa ou silêncio noturno


async def _extra(session: AsyncSession, n: Notificacao, banco: uuid.UUID | None) -> dict[str, str]:
    """O que se compõe só no envio e nunca se guarda."""
    extra: dict[str, str] = {}
    if conta := n.parametros.get("conta_id"):
        mascaradas = await identidade.contas_mascaradas(session, {uuid.UUID(conta)})
        if mascaradas:
            extra["conta"] = next(iter(mascaradas.values()))
    if n.operador_id is not None:
        settings = get_settings()
        base = settings.url_portal_banco if banco else settings.url_backoffice
        if excecao := n.parametros.get("excecao_id"):
            extra["url"] = f"{base}/excecoes/{excecao}"
        else:
            extra["url"] = base
    return extra


async def _entregar(
    session: AsyncSession,
    n: Notificacao,
    mensageiro: Entregador,
    push: EmissorPush,
    invalidos: list[uuid.UUID],
) -> None:
    canal = Canal(n.canal)
    if n.operador_id is not None:
        destino = await identidade.email_de_operador(session, n.operador_id)
        if destino is None:
            raise SemDestino("operador_inativo")
        email, banco = destino
        texto = compor(n.evento, canal, n.parametros, await _extra(session, n, banco))
        await mensageiro.entregar(Mensagem("email", email, texto.titulo, texto.corpo))
        return
    if n.utilizador_id is None:
        raise SemDestino("sem_destinatario")

    contactos = await identidade.contactos_de(session, n.utilizador_id)
    if contactos is None:  # B2: suspenso ou por verificar, em todos os canais (push incluído)
        raise SemDestino("destinatario_inativo")

    if canal is Canal.PUSH:
        await _entregar_push(session, n, push, invalidos)
        return

    destino_contacto = contactos.telefone if canal is Canal.SMS else contactos.email
    if not destino_contacto:
        raise SemDestino("sem_telefone" if canal is Canal.SMS else "sem_email")
    texto = compor(n.evento, canal, n.parametros, await _extra(session, n, None))
    await mensageiro.entregar(Mensagem(canal.value, destino_contacto, texto.titulo, texto.corpo))


async def _entregar_push(
    session: AsyncSession, n: Notificacao, push: EmissorPush, invalidos: list[uuid.UUID]
) -> None:
    """B3 (revisão S5): basta chegar a um telemóvel para contar como entregue, e uma falha
    parcial não volta a enviar aos que já a receberam. Só se nenhum a recebeu se propaga o
    erro (e há nova tentativa, ou `falhou` se não houver fornecedor).

    RF-NOT-02 (S6): um token que o FCM diz já não existir vai para `invalidos` (quem chama
    apaga esses dispositivos fora do SAVEPOINT da entrega, para não se perder num erro). Se
    todos os tokens forem inválidos, a notificação falha sem novas tentativas."""
    dispositivos = list(
        (
            await session.scalars(
                select(Dispositivo).where(Dispositivo.utilizador_id == n.utilizador_id)
            )
        ).all()
    )
    if not dispositivos:
        raise SemDestino("sem_dispositivo")
    texto = compor(n.evento, Canal.PUSH, n.parametros)
    ids = {k: str(v) for k, v in n.parametros.items() if k in ("kixikila_id", "participacao_id")}
    entregues, ultimo_erro = 0, None
    for d in dispositivos:
        try:
            await push.enviar(
                MensagemPush(
                    token=decifrar(d.token_cifrado, CAMPO_CIFRA, id_linha=d.id),
                    titulo=texto.titulo,
                    corpo=texto.corpo,
                    dados={"evento": n.evento, **ids},
                )
            )
            entregues += 1
        except TokenPushInvalido:
            invalidos.append(d.id)
        except Exception as exc:  # um token caducado não impede os outros telemóveis
            ultimo_erro = exc
    if entregues == 0 and ultimo_erro is not None:
        raise ultimo_erro
    if entregues == 0:
        raise SemDestino("sem_dispositivo")
    if ultimo_erro is not None:
        _log.warning(
            "push_parcial",
            extra={
                "notificacao_id": str(n.id),
                "entregues": entregues,
                "falhados": len(dispositivos) - entregues,
            },
        )


def _registar_resultado(n: Notificacao, erro: str | None, definitivo: bool, agora: datetime) -> str:
    """Aplica o resultado de uma tentativa à notificação (bloqueada) e devolve o estado."""
    p = parametros_notificacoes()
    n.tentativas += 1
    if erro is None:
        n.estado, n.enviada_em, n.erro = "enviada", agora, None
        return "enviada"
    if definitivo or n.tentativas >= p.max_tentativas:
        n.estado, n.erro = "falhou", erro
        return "falhou"
    n.erro = erro
    n.proxima_tentativa_em = agora + espera(
        n.tentativas, p.espera_base_segundos, p.espera_max_segundos
    )
    return "adiada"


def _registar_log(n: Notificacao) -> None:
    dados = {
        "notificacao_id": str(n.id),
        "canal": n.canal,
        "evento": n.evento,
        "estado": n.estado,
        "erro": n.erro,
    }
    _log.info("notificacao", extra=dados)
    if n.estado == "falhou" and n.obrigatoria:
        # Ponto 9 da revisão S5: um aviso obrigatório que não saiu (ex.: sem fornecedor de
        # SMS) é um alerta para a operação, não só um log de informação.
        _log.error("aviso_obrigatorio_falhou", extra={**dados, "categoria": n.categoria})


async def _tratar(
    session: AsyncSession,
    notificacao_id: uuid.UUID,
    mensageiro: Entregador,
    push: EmissorPush,
    agora: datetime,
) -> str:
    """Uma notificação numa transação: bloqueia, adia (silêncio noturno) ou entrega e
    regista. A entrega corre num SAVEPOINT (B4): um erro de BD dentro dela desfaz só o
    savepoint e conta como tentativa falhada. Faz commit."""
    p = parametros_notificacoes()
    n = await session.scalar(
        select(Notificacao)
        .where(Notificacao.id == notificacao_id, Notificacao.estado == "pendente")
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if n is None:
        await session.commit()
        return "ignorada"  # outro worker já a tratou
    alvo = fora_do_silencio(
        agora,
        Canal(n.canal),
        Categoria(n.categoria),
        fuso=get_settings().fuso_horario,
        inicio_hora=p.silencio_inicio_hora,
        fim_hora=p.silencio_fim_hora,
    )
    if alvo > agora:
        async with com_acao(session, "adiar_notificacao"):
            n.proxima_tentativa_em = alvo
        await session.commit()
        return "adiada"
    erro: str | None = None
    definitivo = False
    invalidos: list[uuid.UUID] = []
    try:
        async with session.begin_nested():
            await _entregar(session, n, mensageiro, push, invalidos)
    except SemDestino as exc:
        erro, definitivo = exc.codigo, True
    except CanalIndisponivel:
        erro, definitivo = "canal_indisponivel", True
    except SQLAlchemyError:
        erro = "erro_bd"
    except Exception as exc:  # falha do fornecedor ou da rede: tenta-se outra vez
        erro = type(exc).__name__[:60]
    if invalidos:
        # O FCM já não conhece estes tokens: o dispositivo deixa de existir (RF-NOT-02).
        async with com_acao(session, "remover_dispositivo_invalido"):
            await session.execute(delete(Dispositivo).where(Dispositivo.id.in_(invalidos)))
    async with com_acao(session, "enviar_notificacao"):
        resultado = _registar_resultado(n, erro, definitivo, agora)
    await session.commit()
    _registar_log(n)
    return resultado


async def _falha_fora_da_entrega(
    session: AsyncSession, notificacao_id: uuid.UUID, agora: datetime, erro: str
) -> str:
    """B4: a transação da notificação rebentou fora do savepoint. Numa transação nova,
    conta a tentativa (com espera, ou `falhou` ao fim de 5): a notificação não volta a ser
    a primeira da fila em todas as execuções."""
    n = await session.scalar(
        select(Notificacao)
        .where(Notificacao.id == notificacao_id, Notificacao.estado == "pendente")
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if n is None:
        await session.commit()
        return "ignorada"
    async with com_acao(session, "enviar_notificacao"):
        resultado = _registar_resultado(n, erro, False, agora)
    await session.commit()
    _registar_log(n)
    return resultado


async def enviar_pendentes(
    session: AsyncSession,
    *,
    mensageiro: Entregador,
    push: EmissorPush,
    agora: datetime | None = None,
) -> ResultadoEnvio:
    p = parametros_notificacoes()
    agora = agora or datetime.now(UTC)
    candidatas = list(
        (
            await session.scalars(
                select(Notificacao.id)
                .where(Notificacao.estado == "pendente", Notificacao.proxima_tentativa_em <= agora)
                .order_by(Notificacao.proxima_tentativa_em, Notificacao.id)
                .limit(p.envios_por_execucao)
            )
        ).all()
    )
    await session.commit()
    contagem = {"enviada": 0, "falhou": 0, "adiada": 0, "ignorada": 0}
    for notificacao_id in candidatas:
        try:
            resultado = await _tratar(session, notificacao_id, mensageiro, push, agora)
        except Exception as exc:  # B4: uma notificação "envenenada" não pára o outbox
            await session.rollback()
            _log.warning(
                "notificacao_com_erro",
                extra={"notificacao_id": str(notificacao_id), "erro": type(exc).__name__},
            )
            try:
                resultado = await _falha_fora_da_entrega(
                    session, notificacao_id, agora, type(exc).__name__[:60]
                )
            except Exception:
                await session.rollback()
                _log.exception("notificacao_sem_registo", extra={"id": str(notificacao_id)})
                continue
        contagem[resultado] += 1
    return ResultadoEnvio(contagem["enviada"], contagem["falhou"], contagem["adiada"])
