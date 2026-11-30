"""Interface pública do módulo onboarding.

Pedidos de validação bancária e salário validado (RF-ONB).

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.modules.onboarding.models import Banco

__all__ = ["banco_ativo", "listar_bancos_ativos"]


async def banco_ativo(session: AsyncSession, banco_id: uuid.UUID) -> bool:
    """O banco existe e aceita participantes (registo, RF-AUT-01)."""
    ativo = await session.scalar(select(Banco.ativo).where(Banco.id == banco_id))
    return bool(ativo)


async def listar_bancos_ativos(session: AsyncSession) -> list[Banco]:
    """Bancos que aceitam participantes, por nome (registo, ecrã 05)."""
    return list(
        (
            await session.scalars(select(Banco).where(Banco.ativo.is_(True)).order_by(Banco.nome))
        ).all()
    )


# TODO(RF-ONB-01, S1): criar o pedido de validação bancária quando o participante se regista.
