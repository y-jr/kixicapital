"""Movimentos e balancete (RF-CAR-02, RF-RAZ-04/05)."""

import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.security import Papel, exige_papel
from kixi.modules.liquidacao import service as liquidacao
from kixi.modules.mercado import service as mercado
from kixi.modules.razao import service
from kixi.modules.razao.domain import TipoConta

router = APIRouter(tags=["razao"])


@router.get("/me/movimentos")
async def meus_movimentos(
    user: Annotated[dict[str, Any], Depends(exige_papel(Papel.PARTICIPANTE))],
) -> list[dict[str, Any]]:
    raise NotImplementedError("RF-CAR-02")


class LinhaBalancete(BaseModel):
    codigo: str  # ex.: comissao_a_pagar_banco:<id do banco>
    tipo: str
    dono: str | None  # id da kixikila, do utilizador ou do banco
    saldo: int  # cêntimos; débito > 0, crédito < 0
    natureza_certa: bool  # ativo devedor, passivo/receita credor


class KixikilaEmLiquidacao(BaseModel):
    kixikila_id: str
    referencia: str | None
    estado: str | None
    saldo: int


class Verificacao(BaseModel):
    codigo: str
    ok: bool | None  # None: por verificar (a confirmar)
    detalhe: str


class Balancete(BaseModel):
    data: date
    contas: list[LinhaBalancete]
    total: int  # tem de ser zero
    kixikilas_em_liquidacao: list[KixikilaEmLiquidacao]
    verificacoes: list[Verificacao]
    equilibrado: bool


@router.get("/admin/razao/balancete")
async def balancete(
    user: Annotated[
        dict[str, Any], Depends(exige_papel(Papel.KIXI_FINANCEIRO, Papel.KIXI_COMPLIANCE))
    ],
    session: Annotated[AsyncSession, Depends(get_session)],
    data: date | None = None,
) -> Balancete:
    """RF-RAZ-04/05: os saldos de todas as contas no fim do dia `data` (por omissão, hoje),
    o total (zero), as kixikilas em liquidação e o estado das verificações."""
    dia = data or mercado.hoje()
    resultado = await service.balancete(session, dia)
    verificacao = await service.verificar_equilibrio(session, dia)
    conferencia = await liquidacao.conferir_flg(session, ate=dia)
    em_liquidacao = [
        c for c in resultado.contas if c.tipo == TipoConta.KIXIKILA_EM_LIQUIDACAO.value
    ]
    ids = set()
    for c in em_liquidacao:
        try:
            ids.add(uuid.UUID(c.dono or ""))
        except ValueError:
            continue
    kixikilas = await mercado.por_ids(session, ids)

    def kixikila(dono: str | None) -> Any:
        try:
            return kixikilas.get(uuid.UUID(dono or ""))
        except ValueError:
            return None

    concluidas_com_saldo = [
        c.codigo
        for c in em_liquidacao
        if c.saldo != 0 and (k := kixikila(c.dono)) is not None and k.estado == "concluida"
    ]
    verificacoes = [
        Verificacao(codigo="soma_zero", ok=verificacao.total == 0, detalhe=f"{verificacao.total}"),
        Verificacao(
            codigo="transacoes_equilibradas",
            ok=not verificacao.transacoes_desequilibradas,
            detalhe=f"{len(verificacao.transacoes_desequilibradas)} desequilibradas",
        ),
        Verificacao(
            codigo="natureza_das_contas",
            ok=not verificacao.contas_com_natureza_errada,
            detalhe=f"{len(verificacao.contas_com_natureza_errada)} com o saldo do lado errado",
        ),
        Verificacao(
            codigo="kixikilas_concluidas_a_zero",
            ok=not concluidas_com_saldo,
            detalhe=f"{len(concluidas_com_saldo)} concluídas com saldo em liquidação",
        ),
        # A2: o último extrato do banco de custódia até esta data contra o FLG do razão.
        Verificacao(
            codigo="flg_confere",
            ok=conferencia.confere if conferencia else None,
            detalhe=(
                f"extrato de {conferencia.extrato.data}: banco {conferencia.extrato.saldo_final},"
                f" razão {conferencia.saldo_razao}"
                if conferencia
                else "sem extrato do banco de custódia"
            ),
        ),
    ]
    return Balancete(
        data=dia,
        contas=[
            LinhaBalancete(
                codigo=c.codigo,
                tipo=c.tipo,
                dono=c.dono,
                saldo=c.saldo,
                natureza_certa=c.natureza_certa,
            )
            for c in resultado.contas
        ],
        total=resultado.total,
        kixikilas_em_liquidacao=[
            KixikilaEmLiquidacao(
                kixikila_id=c.dono or "",
                referencia=k.referencia if (k := kixikila(c.dono)) else None,
                estado=k.estado if k else None,
                saldo=c.saldo,
            )
            for c in em_liquidacao
        ],
        verificacoes=verificacoes,
        equilibrado=verificacao.equilibrado,
    )
