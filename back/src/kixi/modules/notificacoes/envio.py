"""Worker do outbox (`kixi.notificacoes.enviar`, RF-NOT-01, 02).

Corre de 30 em 30 segundos. Para cada notificação pendente que já pode sair:

1. bloqueia-a (`FOR UPDATE SKIP LOCKED`: dois workers nunca tratam a mesma);
2. se for um SMS dentro do silêncio noturno, adia-a para as 8h;
3. compõe o texto e entrega-o pelo canal; os contactos vêm da identidade só agora;
4. `enviada`; ou, numa falha, nova tentativa com espera exponencial até 5 tentativas, e
   depois `falhou`. Um canal sem fornecedor ou um destinatário sem contacto falha logo.

Uma transação por notificação. Entrega pelo menos uma vez: se o commit falhar depois do
envio, a mensagem pode repetir-se (o texto é igual). Os logs levam só o id, o canal e o
modelo (RNF-13).
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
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
    session: AsyncSession, n: Notificacao, mensageiro: Entregador, push: EmissorPush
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

    if canal is Canal.PUSH:
        dispositivos = list(
            (
                await session.scalars(
                    select(Dispositivo).where(Dispositivo.utilizador_id == n.utilizador_id)
                )
            ).all()
        )
        if not dispositivos:
            raise SemDestino("sem_dispositivo")
        texto = compor(n.evento, canal, n.parametros)
        ids = {
            k: str(v) for k, v in n.parametros.items() if k in ("kixikila_id", "participacao_id")
        }
        for d in dispositivos:
            await push.enviar(
                MensagemPush(
                    token=decifrar(d.token_cifrado, CAMPO_CIFRA),
                    titulo=texto.titulo,
                    corpo=texto.corpo,
                    dados={"evento": n.evento, **ids},
                )
            )
        return

    contactos = await identidade.contactos_de(session, n.utilizador_id)
    if contactos is None:
        raise SemDestino("destinatario_inativo")
    destino_contacto = contactos.telefone if canal is Canal.SMS else contactos.email
    if not destino_contacto:
        raise SemDestino("sem_telefone" if canal is Canal.SMS else "sem_email")
    texto = compor(n.evento, canal, n.parametros, await _extra(session, n, None))
    await mensageiro.entregar(Mensagem(canal.value, destino_contacto, texto.titulo, texto.corpo))


async def enviar_pendentes(
    session: AsyncSession,
    *,
    mensageiro: Entregador,
    push: EmissorPush,
    agora: datetime | None = None,
) -> ResultadoEnvio:
    p = parametros_notificacoes()
    fuso = get_settings().fuso_horario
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
    enviadas = falhadas = adiadas = 0
    for notificacao_id in candidatas:
        n = await session.scalar(
            select(Notificacao)
            .where(Notificacao.id == notificacao_id, Notificacao.estado == "pendente")
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if n is None:
            await session.commit()
            continue  # outro worker já a tratou
        canal = Canal(n.canal)
        alvo = fora_do_silencio(
            agora,
            canal,
            Categoria(n.categoria),
            fuso=fuso,
            inicio_hora=p.silencio_inicio_hora,
            fim_hora=p.silencio_fim_hora,
        )
        if alvo > agora:
            async with com_acao(session, "adiar_notificacao"):
                n.proxima_tentativa_em = alvo
            await session.commit()
            adiadas += 1
            continue
        erro: str | None = None
        definitivo = False
        try:
            await _entregar(session, n, mensageiro, push)
        except SemDestino as exc:
            erro, definitivo = exc.codigo, True
        except CanalIndisponivel:
            erro, definitivo = "canal_indisponivel", True
        except Exception as exc:  # falha do fornecedor ou da rede: tenta-se outra vez
            erro = type(exc).__name__[:60]
        async with com_acao(session, "enviar_notificacao"):
            n.tentativas += 1
            if erro is None:
                n.estado, n.enviada_em, n.erro = "enviada", agora, None
                enviadas += 1
            elif definitivo or n.tentativas >= p.max_tentativas:
                n.estado, n.erro = "falhou", erro
                falhadas += 1
            else:
                n.erro = erro
                n.proxima_tentativa_em = agora + espera(
                    n.tentativas, p.espera_base_segundos, p.espera_max_segundos
                )
                adiadas += 1
        await session.commit()
        _log.info(
            "notificacao",
            extra={
                "notificacao_id": str(n.id),
                "canal": n.canal,
                "evento": n.evento,
                "estado": n.estado,
                "erro": n.erro,
            },
        )
    return ResultadoEnvio(enviadas, falhadas, adiadas)
