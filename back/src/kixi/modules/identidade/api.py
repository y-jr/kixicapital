"""Conta e autenticação (RF-AUT-01 a 07)."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.cifra import hash_pesquisa
from kixi.core.contexto import contexto_atual
from kixi.core.db import get_session
from kixi.core.excecoes import ErroNegocio
from kixi.core.redis_cliente import get_redis, limitar
from kixi.core.security import Papel, exige_papel
from kixi.modules.identidade import service
from kixi.modules.identidade.schemas import (
    DesafioDoisFatores,
    DoisFatoresPedido,
    EmailVerificar,
    LoginOperadorPedido,
    LoginPedido,
    OtpReenviar,
    OtpVerificar,
    Perfil,
    RecuperarConcluir,
    RecuperarPedido,
    RecuperarResposta,
    ReenvioResposta,
    RefreshPedido,
    RegistoPedido,
    RegistoResposta,
    Tokens,
    ValidacaoDoPerfil,
)
from kixi.modules.notificacoes.service import Mensageiro, Mensagem, get_mensageiro
from kixi.modules.onboarding import service as onboarding
from kixi.modules.parametros.service import parametros_autenticacao


def _ip_anonimo() -> str:
    """O IP entra nas chaves do limitador só como HMAC (RNF-13)."""
    contexto = contexto_atual()
    return hash_pesquisa(contexto.ip if contexto and contexto.ip else "?", "ip")[:32]


async def _limite_geral_por_ip(
    request: Request, redis: Annotated[Redis, Depends(get_redis)]
) -> None:
    """RNF-09: todos os POST de /auth têm um limite por IP (códigos, refresh, recuperação),
    além dos limites próprios do registo, do login e da recuperação."""
    if request.method == "POST":
        p = parametros_autenticacao()
        await limitar(redis, f"auth:{_ip_anonimo()}", p.login_max_pedidos_por_minuto_ip * 3, 60)


router = APIRouter(tags=["identidade"], dependencies=[Depends(_limite_geral_por_ip)])

Sessao = Annotated[AsyncSession, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]


class _EnvioEmSegundoPlano:
    """Os SMS e e-mails são enviados depois de a resposta sair: o tempo de resposta não
    depende de haver envio, e por isso não revela se a conta existe (revisão S0 passo 3)."""

    def __init__(self, tarefas: BackgroundTasks, mensageiro: Mensageiro) -> None:
        self._tarefas = tarefas
        self._mensageiro = mensageiro

    async def enviar(self, mensagem: Mensagem) -> None:
        self._tarefas.add_task(self._mensageiro.enviar, mensagem)


async def _mensageiro(
    tarefas: BackgroundTasks, mensageiro: Annotated[Mensageiro, Depends(get_mensageiro)]
) -> Mensageiro:
    return _EnvioEmSegundoPlano(tarefas, mensageiro)


MensageiroDep = Annotated[Mensageiro, Depends(_mensageiro)]


@router.post("/auth/registo", status_code=status.HTTP_201_CREATED)
async def registar(
    pedido: RegistoPedido, session: Sessao, redis: RedisDep, mensageiro: MensageiroDep
) -> RegistoResposta:
    """RF-AUT-01, RF-AUT-06 (consentimento). Envia o OTP por SMS e a ligação por e-mail."""
    p = parametros_autenticacao()
    await limitar(redis, f"registo:{_ip_anonimo()}", p.registo_max_pedidos_por_hora_ip, 3600)
    return await service.registar(session, redis, mensageiro, pedido)


@router.post("/auth/otp/verificar", status_code=status.HTTP_204_NO_CONTENT)
async def verificar_otp(pedido: OtpVerificar, session: Sessao, redis: RedisDep) -> Response:
    """RF-AUT-02: verifica o telefone com o código enviado por SMS."""
    await service.verificar_telefone(session, redis, pedido.desafio_id, pedido.codigo)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/auth/otp/reenviar", status_code=status.HTTP_202_ACCEPTED)
async def reenviar_otp(
    pedido: OtpReenviar, session: Sessao, redis: RedisDep, mensageiro: MensageiroDep
) -> ReenvioResposta:
    """Mockup 03, "Reenviar código". Limitado por desafio e por hora (TC-18)."""
    segundos = await service.reenviar_codigo(session, redis, mensageiro, pedido.desafio_id)
    return ReenvioResposta(reenviar_em_segundos=segundos)


@router.post("/auth/email/verificar", status_code=status.HTTP_204_NO_CONTENT)
async def verificar_email(pedido: EmailVerificar, session: Sessao, redis: RedisDep) -> Response:
    """RF-AUT-02: o e-mail verifica-se pela ligação enviada (a app lê o token e chama aqui)."""
    await service.verificar_email(session, redis, pedido.token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/auth/login")
async def login(
    pedido: LoginPedido, session: Sessao, redis: RedisDep, mensageiro: MensageiroDep
) -> DesafioDoisFatores:
    """RF-AUT-03: 1.º passo. Devolve sempre um desafio 2FA (SMS); bloqueia após 5 falhas
    (RF-AUT-05, TC-18). Limitado por IP (RNF-09)."""
    p = parametros_autenticacao()
    await limitar(redis, f"login:{_ip_anonimo()}", p.login_max_pedidos_por_minuto_ip, 60)
    return await service.iniciar_login(
        session, redis, mensageiro, pedido.identificador, pedido.palavra_passe.get_secret_value()
    )


@router.post("/auth/2fa")
async def concluir_login(pedido: DoisFatoresPedido, session: Sessao, redis: RedisDep) -> Tokens:
    """RF-AUT-03: 2.º passo, código SMS. Devolve os tokens."""
    return await service.concluir_login(session, redis, pedido.desafio_id, pedido.codigo)


@router.post("/auth/operador/login")
async def login_operador(pedido: LoginOperadorPedido, session: Sessao, redis: RedisDep) -> Tokens:
    """RF-BKO-07, TC-19, mockup B01: e-mail, palavra-passe e TOTP. Caminho novo (não está
    na secção 11)."""
    p = parametros_autenticacao()
    await limitar(redis, f"login:{_ip_anonimo()}", p.login_max_pedidos_por_minuto_ip, 60)
    return await service.login_operador(
        session,
        redis,
        str(pedido.email),
        pedido.palavra_passe.get_secret_value(),
        pedido.codigo_totp,
    )


@router.post("/auth/refresh")
async def renovar(pedido: RefreshPedido, session: Sessao, redis: RedisDep) -> Tokens:
    """RNF-08: rotação do refresh token. Não exige o token de acesso (pode já ter expirado)."""
    return await service.renovar_sessao(session, redis, pedido.refresh_token)


@router.post("/auth/sair", status_code=status.HTTP_204_NO_CONTENT)
async def sair(pedido: RefreshPedido, session: Sessao, redis: RedisDep) -> Response:
    """Mockup 16, "Terminar sessão". Caminho novo (não está na secção 11). Os tokens de
    acesso desta sessão deixam de valer logo."""
    await service.terminar_sessao(session, redis, pedido.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/auth/recuperar", status_code=status.HTTP_202_ACCEPTED)
async def recuperar(
    pedido: RecuperarPedido, session: Sessao, redis: RedisDep, mensageiro: MensageiroDep
) -> RecuperarResposta:
    """RF-AUT-04: envia um código por SMS. A resposta não revela se a conta existe."""
    p = parametros_autenticacao()
    await limitar(redis, f"recuperar:{_ip_anonimo()}", p.login_max_pedidos_por_minuto_ip, 60)
    desafio = await service.pedir_recuperacao(session, redis, mensageiro, pedido.identificador)
    return RecuperarResposta(desafio_id=desafio, reenviar_em_segundos=p.otp_reenvio_segundos)


@router.post("/auth/recuperar/concluir", status_code=status.HTTP_204_NO_CONTENT)
async def concluir_recuperacao(
    pedido: RecuperarConcluir, session: Sessao, redis: RedisDep, mensageiro: MensageiroDep
) -> Response:
    """RF-AUT-04: código + nova palavra-passe. Termina todas as sessões. Caminho novo."""
    await service.concluir_recuperacao(
        session,
        redis,
        mensageiro,
        pedido.desafio_id,
        pedido.codigo,
        pedido.nova_palavra_passe.get_secret_value(),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me")
async def perfil(
    user: Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))],
    session: Sessao,
) -> Perfil:
    """RF-ONB-05: o participante vê o estado da validação, e o motivo se for rejeitada."""
    utilizador_id = uuid.UUID(user["sub"])
    u = await service.utilizador(session, utilizador_id)
    if u is None:
        raise ErroNegocio("sessao_invalida", "Sessão inválida.", status=401)
    validacao = await onboarding.estado_do_participante(session, utilizador_id)
    return Perfil(
        id=u.id,
        nome_completo=u.nome_completo,
        email=u.email,
        email_verificado=u.email_verificado_em is not None,
        telefone=u.telefone,
        conta_mascarada=await service.conta_principal_mascarada(session, utilizador_id),
        validacao=None
        if validacao is None
        else ValidacaoDoPerfil(
            estado=validacao.estado,
            banco_nome=validacao.banco_nome,
            pedido_em=validacao.pedido_em,
            prazo_decisao=validacao.prazo_decisao,
            decidido_em=validacao.decidido_em,
            salario_validado=validacao.salario_validado,
            expira_em=validacao.expira_em,
            motivo=validacao.motivo,
        ),
    )
