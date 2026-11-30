"""Interface pública do módulo auditoria.

Registo só de acrescento de todas as ações (RF-BKO-06, RNF-12, RNF-13).

**As escritas auditam-se sozinhas.** Cada tabela tem um trigger (`kixi_auditar`, migração
0002) que, na mesma transação de BD, regista ator, ação, entidade, antes/depois (só os
campos que mudaram), IP e id de correlação. Os dados pessoais e os segredos ficam
`"[omitido]"`. Não é preciso, nem possível, esquecer de auditar uma escrita.

Este módulo só serve para o que o trigger não vê:

- `com_acao(session, "aprovar_parametro")`: dá um nome de negócio às escritas de um caso
  de uso (sem ele, a ação é "criar", "alterar" ou "apagar");
- `registar_evento(...)`: ações que não escrevem em tabelas de negócio, como consultar os
  dados completos de um cliente (mockup B04) ou, no passo 3, entradas e falhas de login.

Outros módulos importam apenas este ficheiro. Casos de uso recebem uma `AsyncSession`,
escrevem auditoria e nunca fazem commit parcial de operações financeiras.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.contexto import ATOR_ANONIMO, contexto_atual

__all__ = ["com_acao", "registar_evento"]

_REPOR_ACAO = text("SELECT set_config('kixi.acao', '', true)")


@asynccontextmanager
async def com_acao(session: AsyncSession, nome: str) -> AsyncIterator[None]:
    """As escritas feitas dentro do bloco ficam auditadas com a ação `nome`."""
    await session.execute(text("SELECT set_config('kixi.acao', :nome, true)"), {"nome": nome})
    try:
        yield
        await session.flush()  # o ORM adia as escritas; têm de chegar à BD com este nome
    except BaseException:
        # Repor mesmo que o chamador apanhe a exceção e continue a transação; se ela já
        # estiver abortada, o rollback leva o set_config, e o erro original é o que conta.
        with suppress(SQLAlchemyError):
            await session.execute(_REPOR_ACAO)
        raise
    await session.execute(_REPOR_ACAO)


async def registar_evento(
    session: AsyncSession,
    acao: str,
    entidade: str,
    entidade_id: str,
    detalhe: dict[str, Any] | None = None,
) -> None:
    """Regista uma ação sem escrita de negócio. Entra na transação da `session`: se ela
    for desfeita, o evento também é. `detalhe` passa pelo mesmo filtro de dados pessoais."""
    contexto = contexto_atual()
    await session.execute(
        text(
            "SELECT kixi_registar_evento(:ator, :acao, :entidade, :entidade_id, "
            "CAST(:detalhe AS jsonb), CAST(:ip AS inet), :correlacao)"
        ),
        {
            "ator": contexto.ator if contexto else ATOR_ANONIMO,
            "acao": acao,
            "entidade": entidade,
            "entidade_id": entidade_id,
            "detalhe": json.dumps(detalhe, default=str) if detalhe is not None else None,
            "ip": contexto.ip if contexto else None,
            "correlacao": contexto.id_correlacao if contexto else None,
        },
    )
