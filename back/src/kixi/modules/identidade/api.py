"""Conta e autenticação (RF-AUT-01 a 07)."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.excecoes import ErroNegocio
from kixi.core.rede import chave_ip_do_pedido
from kixi.core.redis_cliente import get_redis, limitar
from kixi.core.security import Papel, exige_papel
from kixi.modules.identidade import service, sessao_web
from kixi.modules.identidade.schemas import (
    ConviteAbrir,
    ConviteAceitar,
    ConviteInfo,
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
    RefreshPedidoOpcional,
    RegistoPedido,
    RegistoResposta,
    Tokens,
    ValidacaoDoPerfil,
)
from kixi.modules.notificacoes.service import Mensageiro, Mensagem, get_mensageiro
from kixi.modules.onboarding import service as onboarding
from kixi.modules.parametros.service import parametros_autenticacao


def _ip_anonimo() -> str:
    """O IP entra nas chaves do limitador só como HMAC, e um IPv6 pelo prefixo (RNF-13, M1)."""
    return chave_ip_do_pedido(parametros_autenticacao().ip_prefixo_v6)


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


async def _cliente_web(
    request: Request,
    x_kixi_cliente: Annotated[
        str | None,
        Header(
            max_length=16,
            description="`web` nas apps web: o refresh token vai e vem no cookie HttpOnly "
            "`__Host-kixi_refresh` em vez do JSON, e o `Origin` é obrigatório (tem de ser a "
            "própria origem da app). Ausente na app móvel.",
        ),
    ] = None,
) -> frozenset[Papel] | None:
    """Os papéis que a app web do pedido pode usar, com a origem verificada (CSRF e
    separação das apps, A1 da revisão pós-S6); None na app móvel."""
    if not sessao_web.e_cliente_web(x_kixi_cliente):
        return None
    return sessao_web.papeis_da_origem(request)


# None = app móvel; senão, os papéis da app web de onde vem o pedido.
ClienteWeb = Annotated[frozenset[Papel] | None, Depends(_cliente_web)]


def _entregar(tokens: Tokens, response: Response, web: frozenset[Papel] | None) -> Tokens:
    """Na web, o refresh token sai do JSON para o cookie HttpOnly. As respostas com tokens
    nunca ficam em cache."""
    response.headers["Cache-Control"] = "no-store"
    if web is None:
        return tokens
    if tokens.refresh_token is None or tokens.sessao_expira_em is None:
        raise RuntimeError("tokens sem refresh token ou sem prazo da sessão")
    sessao_web.definir_cookie(response, tokens.refresh_token, tokens.sessao_expira_em)
    # Sem o refresh token no JSON (fica a null por omissão no esquema).
    return Tokens(
        access_token=tokens.access_token,
        token_type=tokens.token_type,
        expira_em_segundos=tokens.expira_em_segundos,
    )


def _refresh_do_pedido(
    request: Request, web: frozenset[Papel] | None, pedido: RefreshPedidoOpcional | None
) -> str | None:
    """Na web, só o cookie conta (o corpo é ignorado); na app móvel, só o corpo."""
    if web is not None:
        return sessao_web.ler_cookie(request)
    if pedido is None or pedido.refresh_token is None:
        raise ErroNegocio("dados_invalidos", "Falta o refresh_token.", status=422)
    return pedido.refresh_token


@router.post("/auth/2fa")
async def concluir_login(
    pedido: DoisFatoresPedido, session: Sessao, redis: RedisDep, response: Response, web: ClienteWeb
) -> Tokens:
    """RF-AUT-03: 2.º passo, código SMS. Devolve os tokens (na web, o refresh em cookie).
    Na web, só pela app do participante (A1)."""
    if web is not None and Papel.PARTICIPANTE not in web:
        raise ErroNegocio(
            "origem_invalida", "Esta sessão não pertence a esta aplicação.", status=403
        )
    tokens = await service.concluir_login(session, redis, pedido.desafio_id, pedido.codigo)
    return _entregar(tokens, response, web)


@router.post("/auth/operador/login")
async def login_operador(
    pedido: LoginOperadorPedido,
    session: Sessao,
    redis: RedisDep,
    response: Response,
    web: ClienteWeb,
) -> Tokens:
    """RF-BKO-07, TC-19, mockup B01: e-mail, palavra-passe e TOTP. Caminho novo (não está
    na secção 11). O backoffice e o portal do banco são web: refresh em cookie, e cada um
    só aceita os seus papéis (A1)."""
    p = parametros_autenticacao()
    await limitar(redis, f"login:{_ip_anonimo()}", p.login_max_pedidos_por_minuto_ip, 60)
    tokens = await service.login_operador(
        session,
        redis,
        str(pedido.email),
        pedido.palavra_passe.get_secret_value(),
        pedido.codigo_totp,
        papeis_permitidos=web,
    )
    return _entregar(tokens, response, web)


@router.post("/auth/refresh")
async def renovar(
    request: Request,
    session: Sessao,
    redis: RedisDep,
    response: Response,
    web: ClienteWeb,
    pedido: RefreshPedidoOpcional | None = None,
) -> Tokens:
    """RNF-08: rotação do refresh token. Não exige o token de acesso (pode já ter expirado).
    Na web (`X-Kixi-Cliente: web`), o token vem do cookie `__Host-kixi_refresh` e o novo
    volta no cookie; uma sessão inválida (ou cookies repetidos) apaga-o; uma sessão de outra
    app é recusada (403)."""
    refresh = _refresh_do_pedido(request, web, pedido)
    if refresh is None:
        raise sessao_web.sessao_invalida()
    try:
        tokens = await service.renovar_sessao(session, redis, refresh, papeis_permitidos=web)
    except ErroNegocio as exc:
        if web is not None and exc.status == 401:
            exc.cabecalhos["set-cookie"] = sessao_web.cabecalho_apagar()
        raise
    return _entregar(tokens, response, web)


@router.post("/auth/sair", status_code=status.HTTP_204_NO_CONTENT)
async def sair(
    request: Request,
    session: Sessao,
    redis: RedisDep,
    web: ClienteWeb,
    pedido: RefreshPedidoOpcional | None = None,
) -> Response:
    """Mockup 16, "Terminar sessão". Caminho novo (não está na secção 11). Os tokens de
    acesso desta sessão deixam de valer logo. Na web, lê e apaga o cookie (Max-Age=0)."""
    refresh = _refresh_do_pedido(request, web, pedido)
    if refresh is not None:
        await service.terminar_sessao(session, redis, refresh, papeis_permitidos=web)
    resposta = Response(status_code=status.HTTP_204_NO_CONTENT)
    if web is not None:
        sessao_web.apagar_cookie(resposta)
    return resposta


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


@router.post("/auth/convite/abrir")
async def abrir_convite(pedido: ConviteAbrir, session: Sessao) -> ConviteInfo:
    """RF-BKO-07: o operador convidado abre a ligação do e-mail e vê o QR da aplicação
    autenticadora. Não gasta o convite."""
    info = await service.abrir_convite(session, pedido.token)
    return ConviteInfo(
        nome=info.nome, email=info.email, otpauth_uri=info.otpauth_uri, expira_em=info.expira_em
    )


@router.post("/auth/convite/aceitar", status_code=status.HTTP_204_NO_CONTENT)
async def aceitar_convite(pedido: ConviteAceitar, session: Sessao, redis: RedisDep) -> Response:
    """RF-BKO-07: define a palavra-passe e confirma a aplicação autenticadora com um código.
    Depois, entra pelo login normal (B01)."""
    await service.aceitar_convite(
        session,
        redis,
        pedido.token,
        pedido.palavra_passe.get_secret_value(),
        pedido.codigo_totp,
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
