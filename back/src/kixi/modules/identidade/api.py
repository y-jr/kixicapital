"""Conta e autenticação (RF-AUT-01 a 07)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.cifra import hash_pesquisa
from kixi.core.contexto import contexto_atual
from kixi.core.db import get_session
from kixi.core.redis_cliente import get_redis, limitar
from kixi.core.security import Papel, exige_papel
from kixi.modules.identidade import service
from kixi.modules.identidade.schemas import (
    DesafioDoisFatores,
    DoisFatoresPedido,
    EmailVerificar,
    LoginPedido,
    OtpReenviar,
    OtpVerificar,
    Perfil,
    RecuperarPedido,
    ReenvioResposta,
    RegistoPedido,
    RegistoResposta,
    Tokens,
)
from kixi.modules.notificacoes.service import Mensageiro, get_mensageiro
from kixi.modules.parametros.service import parametros_autenticacao

router = APIRouter(tags=["identidade"])

Sessao = Annotated[AsyncSession, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]
MensageiroDep = Annotated[Mensageiro, Depends(get_mensageiro)]


def _ip_anonimo() -> str:
    """O IP entra nas chaves do limitador só como HMAC (RNF-13)."""
    contexto = contexto_atual()
    return hash_pesquisa(contexto.ip if contexto and contexto.ip else "?", "ip")[:32]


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
    segundos = await service.reenviar_otp_telefone(session, redis, mensageiro, pedido.desafio_id)
    return ReenvioResposta(reenviar_em_segundos=segundos)


@router.post("/auth/email/verificar", status_code=status.HTTP_204_NO_CONTENT)
async def verificar_email(pedido: EmailVerificar, session: Sessao, redis: RedisDep) -> Response:
    """RF-AUT-02: o e-mail verifica-se pela ligação enviada (a app lê o token e chama aqui)."""
    await service.verificar_email(session, redis, pedido.token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/auth/login")
async def login(pedido: LoginPedido) -> DesafioDoisFatores:
    """Devolve sempre um desafio 2FA; bloqueia após 5 falhas (RF-AUT-05)."""
    raise NotImplementedError("RF-AUT-03")


@router.post("/auth/2fa")
async def concluir_login(pedido: DoisFatoresPedido) -> Tokens:
    raise NotImplementedError("RF-AUT-03")


@router.post("/auth/refresh")
async def renovar() -> Tokens:
    raise NotImplementedError("RNF-08")


@router.post("/auth/recuperar")
async def recuperar(pedido: RecuperarPedido) -> None:
    raise NotImplementedError("RF-AUT-04")


@router.get("/me")
async def perfil(
    user: Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))],
) -> Perfil:
    raise NotImplementedError("RF-ONB-05")
