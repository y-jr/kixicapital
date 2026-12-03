"""Interface pública do módulo notificacoes.

Modelos e envio por SMS, e-mail, push e caixa da app (RF-NOT-01 a 03).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.

**Outbox transacional.** `notificar(...)` grava as notificações na transação de quem chama
(o evento), sem commit; o worker `kixi.notificacoes.enviar` envia-as depois do commit, com
novas tentativas. Se o evento for desfeito, as notificações também são. A chave (evento,
referência, destinatário, canal) é única: repetir o evento ou o job não duplica.

**Minimização (Lei 22/11).** Na BD fica o modelo, ids e parâmetros não pessoais; o texto
compõe-se no envio (`domain.compor`). Os logs levam só ids, canal e modelo.

Os códigos de uso único (OTP) e as ligações de verificação não passam por aqui: a
identidade envia-os logo, com o `Mensageiro`, sem os guardar (RNF-13).

Ciclos de importação: a identidade usa este módulo (o `Mensageiro`), e o envio e o aviso de
débito usam a identidade, as candidaturas, o mercado e a liquidação. Por isso estão em
`envio.py` e `avisos.py`, importados só quando correm.
"""

import base64
import binascii
import calendar
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.cifra import CampoCifrado, cifrar, hash_pesquisa
from kixi.core.excecoes import ErroNegocio
from kixi.core.ids import uuid7
from kixi.modules.auditoria.service import com_acao
from kixi.modules.notificacoes.canais import (
    CanalIndisponivel,
    EmissorPush,
    Mensageiro,
    MensageiroMemoria,
    MensageiroSmtp,
    Mensagem,
    MensagemPush,
    PushMemoria,
    PushNenhum,
    emissor_push,
    get_mensageiro,
)
from kixi.modules.notificacoes.domain import (
    CATEGORIAS_OBRIGATORIAS,
    MODELOS,
    Canal,
    Categoria,
    DadosInvalidos,
    Modelo,
    Preferencias,
    canais_a_usar,
    compor,
    validar_dados,
)
from kixi.modules.notificacoes.models import (
    CAMPO_CIFRA,
    Dispositivo,
    Notificacao,
    PreferenciasNotificacao,
)
from kixi.modules.parametros.service import parametros_notificacoes

if TYPE_CHECKING:
    from kixi.modules.notificacoes.envio import ResultadoEnvio

# A coluna cifrada do módulo, para `python -m kixi.cli recifrar-campos`.
CAMPOS_CIFRADOS = (CampoCifrado("dispositivo", "token_cifrado", CAMPO_CIFRA),)

__all__ = [
    "CAMPOS_CIFRADOS",
    "MODELOS",
    "Canal",
    "CanalIndisponivel",
    "Categoria",
    "DadosInvalidos",
    "DispositivoRegistado",
    "EmissorPush",
    "ItemCaixa",
    "Mensageiro",
    "MensageiroMemoria",
    "MensageiroSmtp",
    "Mensagem",
    "MensagemPush",
    "PaginaCaixa",
    "Preferencias",
    "PushMemoria",
    "PushNenhum",
    "apagar_antigas",
    "avisar_debitos",
    "caixa",
    "emissor_push",
    "enviar_pendentes",
    "get_mensageiro",
    "guardar_preferencias",
    "marcar_lida",
    "marcar_todas_lidas",
    "nao_lidas",
    "notificar",
    "notificar_interessados",
    "preferencias_de",
    "registar_dispositivo",
    "remover_dispositivo",
    "remover_dispositivos_da_sessao",
]


def _agora() -> datetime:
    return datetime.now(UTC)


def _modelo(evento: str) -> Modelo:
    modelo = MODELOS.get(evento)
    if modelo is None:
        raise ValueError(f"modelo de notificação desconhecido: {evento}")
    return modelo


async def _tem_dispositivo(session: AsyncSession, utilizador_id: uuid.UUID) -> bool:
    return bool(
        await session.scalar(
            select(func.count()).where(Dispositivo.utilizador_id == utilizador_id).limit(1)
        )
    )


async def _gravar(session: AsyncSession, linhas: list[dict[str, Any]]) -> int:
    """INSERT ... ON CONFLICT DO NOTHING pela chave única (idempotência)."""
    if not linhas:
        return 0
    async with com_acao(session, "notificar"):
        resultado = await session.execute(
            insert(Notificacao)
            .values(linhas)
            .on_conflict_do_nothing(
                index_elements=["evento", "referencia", "destinatario", "canal"]
            )
            .returning(Notificacao.id)
        )
        criadas = len(resultado.all())
    return criadas


def _linha(
    *,
    evento: str,
    referencia: str,
    categoria: Categoria,
    obrigatoria: bool,
    parametros: Mapping[str, Any],
    canal: Canal,
    agora: datetime,
    utilizador_id: uuid.UUID | None = None,
    operador_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    caixa = canal is Canal.INAPP
    return {
        "id": uuid7(),
        "utilizador_id": utilizador_id,
        "operador_id": operador_id,
        "destinatario": f"u:{utilizador_id}" if utilizador_id else f"o:{operador_id}",
        "canal": canal.value,
        "evento": evento,
        "referencia": referencia,
        "categoria": categoria.value,
        "obrigatoria": obrigatoria,
        "parametros": dict(parametros),
        # A caixa não tem envio: fica entregue ao ser gravada.
        "estado": "enviada" if caixa else "pendente",
        "tentativas": 0,
        "proxima_tentativa_em": agora,
        "enviada_em": agora if caixa else None,
    }


async def notificar(
    session: AsyncSession,
    evento: str,
    *,
    referencia: str,
    dados: Mapping[str, object] | None = None,
    utilizador_id: uuid.UUID | None = None,
    destino_operadores: tuple[str, uuid.UUID | None] | None = None,
    obrigatoria: bool = False,
    agora: datetime | None = None,
) -> int:
    """Grava as notificações de um evento, **sem commit** (na transação do evento).

    - `evento`: um modelo de `domain.MODELOS` (ex.: "candidatura_aprovada").
    - `referencia`: o id do evento (ex.: a participação, o ciclo, a exceção). Com o
      destinatário e o canal, é a chave de idempotência.
    - `dados`: só ids e parâmetros não pessoais do modelo (`domain.validar_dados`); um
      campo fora do modelo ou com aspeto de dado pessoal lança `DadosInvalidos`.
    - um destino: `utilizador_id` (participante: canais do modelo filtrados pelas
      preferências; push só se tiver um telemóvel registado) **ou** `destino_operadores`
      = (papel, banco_id | None): e-mail a cada operador ativo com esse papel (e desse
      banco, nos papéis de banco).
    - `obrigatoria`: torna o aviso obrigatório mesmo que a categoria não o seja; não
      desliga a obrigatoriedade da categoria.

    Devolve quantas notificações novas ficaram gravadas (0 se o evento já tinha sido
    notificado). Chamar fora de um `com_acao` (este abre o seu)."""
    modelo = _modelo(evento)
    if (utilizador_id is None) == (destino_operadores is None):
        raise ValueError("indique um utilizador ou um destino de operadores")
    parametros = validar_dados(modelo, dados or {})
    referencia = referencia[:120]
    agora = agora or _agora()
    obrigatorio = obrigatoria or modelo.categoria in CATEGORIAS_OBRIGATORIAS
    comum: dict[str, Any] = {
        "evento": evento,
        "referencia": referencia,
        "categoria": modelo.categoria,
        "obrigatoria": obrigatorio,
        "parametros": parametros,
        "agora": agora,
    }
    linhas: list[dict[str, Any]] = []
    if utilizador_id is not None:
        if modelo.para_operadores:
            raise ValueError(f"{evento} é um aviso para operadores")
        canais = canais_a_usar(modelo, await preferencias_de(session, utilizador_id), obrigatoria)
        if Canal.PUSH in canais and not await _tem_dispositivo(session, utilizador_id):
            canais = tuple(c for c in canais if c is not Canal.PUSH)
        linhas = [_linha(**comum, canal=c, utilizador_id=utilizador_id) for c in canais]
    else:
        if not modelo.para_operadores or destino_operadores is None:
            raise ValueError(f"{evento} não é um aviso para operadores")
        from kixi.modules.identidade import service as identidade

        papel, banco_id = destino_operadores
        for operador_id in await identidade.operadores_a_avisar(session, papel, banco_id):
            linhas.extend(_linha(**comum, canal=c, operador_id=operador_id) for c in modelo.canais)
    return await _gravar(session, linhas)


async def notificar_interessados(
    session: AsyncSession,
    evento: str,
    *,
    referencia: str,
    dados: Mapping[str, object] | None = None,
    agora: datetime | None = None,
) -> int:
    """Um aviso opt-in (ex.: "kixikila_publicada") a todos os participantes que o pediram
    no perfil (ecrã 16), **sem commit**. Quem não o ligou não recebe nada."""
    modelo = _modelo(evento)
    if modelo.categoria is not Categoria.MERCADO:
        raise ValueError(f"{evento} não é um aviso opt-in")
    parametros = validar_dados(modelo, dados or {})
    agora = agora or _agora()
    com_alerta = set(
        (
            await session.scalars(
                select(PreferenciasNotificacao.utilizador_id).where(
                    PreferenciasNotificacao.novas_kixikilas.is_(True)
                )
            )
        ).all()
    )
    if not com_alerta:
        return 0
    from kixi.modules.identidade import service as identidade

    # Só participantes ativos (revisão S5): um suspenso ou por verificar não recebe.
    interessados = sorted(await identidade.ativos_entre(session, com_alerta))
    if not interessados:
        return 0
    com_telemovel = set(
        (
            await session.scalars(
                select(Dispositivo.utilizador_id)
                .where(Dispositivo.utilizador_id.in_(interessados))
                .distinct()
            )
        ).all()
    )
    total = 0
    for inicio in range(0, len(interessados), 500):
        linhas = []
        for utilizador_id in interessados[inicio : inicio + 500]:
            for canal in modelo.canais:
                if canal is Canal.PUSH and utilizador_id not in com_telemovel:
                    continue
                linhas.append(
                    _linha(
                        evento=evento,
                        referencia=referencia[:120],
                        categoria=modelo.categoria,
                        obrigatoria=False,
                        parametros=parametros,
                        canal=canal,
                        agora=agora,
                        utilizador_id=utilizador_id,
                    )
                )
        total += await _gravar(session, linhas)
    return total


# --- RF-NOT-03: preferências (ecrã 16) ---------------------------------------------------------


async def preferencias_de(session: AsyncSession, utilizador_id: uuid.UUID) -> Preferencias:
    linha = await session.scalar(
        select(PreferenciasNotificacao).where(
            PreferenciasNotificacao.utilizador_id == utilizador_id
        )
    )
    if linha is None:
        return Preferencias()
    return Preferencias(
        sms_debitos_recebimentos=linha.sms_debitos_recebimentos,
        novas_kixikilas=linha.novas_kixikilas,
    )


async def guardar_preferencias(
    session: AsyncSession, utilizador_id: uuid.UUID, preferencias: Preferencias
) -> Preferencias:
    """Só as preferências que se podem mudar; os avisos obrigatórios não têm interruptor.
    Faz commit."""
    linha = await session.scalar(
        select(PreferenciasNotificacao)
        .where(PreferenciasNotificacao.utilizador_id == utilizador_id)
        .with_for_update()
    )
    async with com_acao(session, "alterar_preferencias_notificacao"):
        if linha is None:
            session.add(
                PreferenciasNotificacao(
                    utilizador_id=utilizador_id,
                    sms_debitos_recebimentos=preferencias.sms_debitos_recebimentos,
                    novas_kixikilas=preferencias.novas_kixikilas,
                )
            )
        else:
            linha.sms_debitos_recebimentos = preferencias.sms_debitos_recebimentos
            linha.novas_kixikilas = preferencias.novas_kixikilas
    await session.commit()
    return preferencias


# --- Caixa (ecrã 15) ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ItemCaixa:
    id: uuid.UUID
    evento: str
    categoria: str
    titulo: str
    detalhe: str
    criado_em: datetime
    lida: bool
    kixikila_id: str | None
    participacao_id: str | None


@dataclass(frozen=True, slots=True)
class PaginaCaixa:
    itens: list[ItemCaixa]
    proximo_cursor: str | None
    nao_lidas: int


def _cursor(notificacao_id: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(notificacao_id.bytes).decode().rstrip("=")


_CURSOR = re.compile(r"[A-Za-z0-9_-]{22}")


def _ler_cursor(cursor: str) -> uuid.UUID:
    if not _CURSOR.fullmatch(cursor):
        raise ErroNegocio("cursor_invalido", "Cursor inválido.")
    try:
        return uuid.UUID(bytes=base64.urlsafe_b64decode(cursor + "=="))
    except (binascii.Error, ValueError) as exc:
        raise ErroNegocio("cursor_invalido", "Cursor inválido.") from exc


def _da_caixa(utilizador_id: uuid.UUID) -> tuple[Any, ...]:
    return (Notificacao.utilizador_id == utilizador_id, Notificacao.canal == Canal.INAPP.value)


async def nao_lidas(session: AsyncSession, utilizador_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count()).where(*_da_caixa(utilizador_id), Notificacao.lida_em.is_(None))
        )
        or 0
    )


async def caixa(
    session: AsyncSession, utilizador_id: uuid.UUID, cursor: str | None = None
) -> PaginaCaixa:
    """As notificações da caixa do próprio, das mais recentes para as mais antigas (os ids
    são UUIDv7, ordenados no tempo), com cursor. O texto compõe-se agora."""
    limite = parametros_notificacoes().caixa_por_pagina
    consulta = select(Notificacao).where(*_da_caixa(utilizador_id))
    if cursor:
        consulta = consulta.where(Notificacao.id < _ler_cursor(cursor))
    linhas = list(
        (await session.scalars(consulta.order_by(Notificacao.id.desc()).limit(limite + 1))).all()
    )
    mais = len(linhas) > limite
    linhas = linhas[:limite]
    contas = await _contas_mascaradas(session, linhas)
    itens = []
    for n in linhas:
        extra = {"conta": contas[c]} if (c := n.parametros.get("conta_id")) in contas else {}
        texto = compor(n.evento, Canal.INAPP, n.parametros, extra)
        itens.append(
            ItemCaixa(
                id=n.id,
                evento=n.evento,
                categoria=n.categoria,
                titulo=texto.titulo,
                detalhe=texto.corpo,
                criado_em=n.criado_em,
                lida=n.lida_em is not None,
                kixikila_id=n.parametros.get("kixikila_id"),
                participacao_id=n.parametros.get("participacao_id"),
            )
        )
    return PaginaCaixa(
        itens=itens,
        proximo_cursor=_cursor(linhas[-1].id) if mais and linhas else None,
        nao_lidas=await nao_lidas(session, utilizador_id),
    )


async def _contas_mascaradas(session: AsyncSession, linhas: list[Notificacao]) -> dict[str, str]:
    ids = {str(c) for n in linhas if (c := n.parametros.get("conta_id"))}
    if not ids:
        return {}
    from kixi.modules.identidade import service as identidade

    mascaradas = await identidade.contas_mascaradas(session, {uuid.UUID(i) for i in ids})
    return {str(i): m for i, m in mascaradas.items()}


async def marcar_lida(
    session: AsyncSession, utilizador_id: uuid.UUID, notificacao_id: uuid.UUID
) -> None:
    """Só na caixa do próprio: a de outra pessoa dá 404 (IDOR). Repetir não muda nada.
    Faz commit."""
    notificacao = await session.scalar(
        select(Notificacao)
        .where(Notificacao.id == notificacao_id, *_da_caixa(utilizador_id))
        .with_for_update()
    )
    if notificacao is None:
        raise ErroNegocio("nao_encontrado", "Notificação não encontrada.", status=404)
    if notificacao.lida_em is None:
        async with com_acao(session, "ler_notificacao"):
            notificacao.lida_em = _agora()
    await session.commit()


async def marcar_todas_lidas(session: AsyncSession, utilizador_id: uuid.UUID) -> int:
    """ "Marcar lidas" (ecrã 15). Faz commit. Devolve quantas."""
    async with com_acao(session, "ler_notificacoes"):
        resultado = await session.execute(
            update(Notificacao)
            .where(*_da_caixa(utilizador_id), Notificacao.lida_em.is_(None))
            .values(lida_em=_agora())
            .returning(Notificacao.id)
        )
        marcadas = len(resultado.all())
    await session.commit()
    return marcadas


# --- RF-NOT-02: dispositivos (push) ------------------------------------------------------------

_TOKEN = re.compile(r"[A-Za-z0-9_:\-.]{20,4096}")


@dataclass(frozen=True, slots=True)
class DispositivoRegistado:
    id: uuid.UUID
    plataforma: str
    criado_em: datetime


async def registar_dispositivo(
    session: AsyncSession,
    utilizador_id: uuid.UUID,
    token: str,
    plataforma: str,
    sessao_familia_id: uuid.UUID | None = None,
) -> DispositivoRegistado:
    """Guarda o token de push cifrado, ligado à sessão (`sid` do token de acesso). O mesmo
    token outra vez devolve o mesmo registo. Um token que já é de outra conta é recusado
    com 409 (B1, revisão S5; a confirmar): não se move em silêncio. Deixa de ser dela
    quando ela termina a sessão nesse telemóvel. Acima do máximo, sai o mais antigo. Faz
    commit."""
    token = token.strip()
    if not _TOKEN.fullmatch(token):
        raise ErroNegocio("token_invalido", "Token de notificações inválido.")
    if plataforma not in ("android", "ios"):
        raise ErroNegocio("plataforma_invalida", "Plataforma inválida.")
    chave = hash_pesquisa(token, CAMPO_CIFRA)
    existente = await session.scalar(
        select(Dispositivo).where(Dispositivo.token_hash == chave).with_for_update()
    )
    if existente is not None:
        if existente.utilizador_id != utilizador_id:
            raise ErroNegocio(
                "dispositivo_de_outra_conta",
                "Este telemóvel está associado a outra conta. Termina a sessão dessa conta "
                "e volta a entrar.",
                status=409,
            )
        if sessao_familia_id is not None and existente.sessao_familia_id != sessao_familia_id:
            async with com_acao(session, "registar_dispositivo"):
                existente.sessao_familia_id = sessao_familia_id
            await session.commit()
        return DispositivoRegistado(existente.id, existente.plataforma, existente.criado_em)
    dispositivo_id = uuid7()  # antes do flush: entra no dado associado da cifra
    async with com_acao(session, "registar_dispositivo"):
        dispositivo = Dispositivo(
            id=dispositivo_id,
            utilizador_id=utilizador_id,
            plataforma=plataforma,
            token_cifrado=cifrar(token, CAMPO_CIFRA, id_linha=dispositivo_id),
            token_hash=chave,
            sessao_familia_id=sessao_familia_id,
        )
        session.add(dispositivo)
        await session.flush()
        maximo = parametros_notificacoes().dispositivos_max
        antigos = list(
            (
                await session.scalars(
                    select(Dispositivo.id)
                    .where(Dispositivo.utilizador_id == utilizador_id)
                    .order_by(Dispositivo.id.desc())
                    .offset(maximo)
                )
            ).all()
        )
        if antigos:
            await session.execute(delete(Dispositivo).where(Dispositivo.id.in_(antigos)))
    await session.commit()
    await session.refresh(dispositivo)
    return DispositivoRegistado(dispositivo.id, dispositivo.plataforma, dispositivo.criado_em)


async def remover_dispositivos_da_sessao(session: AsyncSession, familia_id: uuid.UUID) -> int:
    """B1: a sessão foi revogada (logout, reutilização do refresh, recuperação da
    palavra-passe): os telemóveis registados nela deixam de receber push. **Sem commit** nem
    `com_acao` (corre na transação e com a ação de quem revoga)."""
    resultado = await session.execute(
        delete(Dispositivo)
        .where(Dispositivo.sessao_familia_id == familia_id)
        .returning(Dispositivo.id)
    )
    return len(resultado.all())


async def remover_dispositivo(
    session: AsyncSession, utilizador_id: uuid.UUID, dispositivo_id: uuid.UUID
) -> None:
    """Ao terminar sessão no telemóvel. O de outra pessoa dá 404. Faz commit."""
    async with com_acao(session, "remover_dispositivo"):
        resultado = await session.execute(
            delete(Dispositivo)
            .where(Dispositivo.id == dispositivo_id, Dispositivo.utilizador_id == utilizador_id)
            .returning(Dispositivo.id)
        )
        removidos = len(resultado.all())
    if not removidos:
        await session.rollback()
        raise ErroNegocio("nao_encontrado", "Dispositivo não encontrado.", status=404)
    await session.commit()


# --- Jobs --------------------------------------------------------------------------------------


async def enviar_pendentes(
    session: AsyncSession,
    *,
    mensageiro: Any | None = None,
    push: EmissorPush | None = None,
    agora: datetime | None = None,
) -> "ResultadoEnvio":
    """Worker `kixi.notificacoes.enviar`: ver `envio.enviar_pendentes`. Faz commit por
    notificação."""
    from kixi.modules.notificacoes import envio

    return await envio.enviar_pendentes(
        session,
        # O SMTP (e o de testes) têm `entregar`, que propaga a falha para nova tentativa.
        mensageiro=cast(Any, mensageiro if mensageiro is not None else await get_mensageiro()),
        push=push if push is not None else emissor_push(),
        agora=agora,
    )


async def avisar_debitos(session: AsyncSession, hoje: date | None = None) -> int:
    """Job diário `kixi.notificacoes.aviso_debito`: ver `avisos.avisar_debitos`."""
    from kixi.modules.notificacoes import avisos

    return await avisos.avisar_debitos(session, hoje)


def _meses_atras(instante: datetime, meses: int) -> datetime:
    mes = instante.month - 1 - meses
    ano, mes = instante.year + mes // 12, mes % 12 + 1
    return instante.replace(
        year=ano, month=mes, day=min(instante.day, calendar.monthrange(ano, mes)[1])
    )


async def apagar_antigas(session: AsyncSession, agora: datetime | None = None) -> int:
    """Retenção (Lei 22/11): apaga as notificações com mais de 12 meses (a confirmar com o
    DPO se basta apagar ou se é preciso anonimizar). Apaga de facto: desde a 0011 a
    auditoria da `notificacao` guarda só os ids, o modelo, o canal e o estado (os
    `parametros` ficam `[omitido]`). Faz commit. Devolve quantas."""
    corte = _meses_atras(agora or _agora(), parametros_notificacoes().retencao_meses)
    async with com_acao(session, "apagar_notificacoes_antigas"):
        resultado = await session.execute(
            delete(Notificacao).where(Notificacao.criado_em < corte).returning(Notificacao.id)
        )
        apagadas = len(resultado.all())
    await session.commit()
    return apagadas
