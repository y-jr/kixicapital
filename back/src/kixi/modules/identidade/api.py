"""Conta e autenticação (RF-AUT-01 a 07)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status

from kixi.core.security import Papel, exige_papel
from kixi.modules.identidade.schemas import (
    DesafioDoisFatores,
    LoginPedido,
    OtpVerificar,
    Perfil,
    RecuperarPedido,
    RegistoPedido,
    Tokens,
)

router = APIRouter(tags=["identidade"])


@router.post("/auth/registo", status_code=status.HTTP_201_CREATED)
async def registar(pedido: RegistoPedido) -> Perfil:
    """RF-AUT-01, RF-AUT-06 (consentimento), RF-ONB-01 (cria pedido de validação)."""
    raise NotImplementedError("RF-AUT-01")


@router.post("/auth/otp/verificar")
async def verificar_otp(pedido: OtpVerificar) -> None:
    raise NotImplementedError("RF-AUT-02")


@router.post("/auth/login")
async def login(pedido: LoginPedido) -> DesafioDoisFatores:
    """Devolve sempre um desafio 2FA; bloqueia após 5 falhas (RF-AUT-05)."""
    raise NotImplementedError("RF-AUT-03")


@router.post("/auth/2fa")
async def concluir_login(desafio: DesafioDoisFatores, codigo: str) -> Tokens:
    raise NotImplementedError("RF-AUT-03")


@router.post("/auth/refresh")
async def renovar(refresh_token: str) -> Tokens:
    raise NotImplementedError("RNF-08")


@router.post("/auth/recuperar")
async def recuperar(pedido: RecuperarPedido) -> None:
    raise NotImplementedError("RF-AUT-04")


@router.get("/me")
async def perfil(
    user: Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))],
) -> Perfil:
    raise NotImplementedError("RF-ONB-05")
