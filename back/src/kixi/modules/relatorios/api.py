"""Relatórios e exportação CSV (RF-BKO-05). Só Operador e Financeiro da Kixi."""

import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from kixi.core.db import get_session
from kixi.core.redis_cliente import get_redis, limitar
from kixi.core.security import Papel, exige_papel
from kixi.modules.parametros.service import parametros_relatorios
from kixi.modules.relatorios import service
from kixi.modules.relatorios.schemas import (
    ColunaRelatorio,
    FiltrosRelatorio,
    RelatorioResposta,
)
from kixi.modules.relatorios.service import Formato, TipoRelatorio

router = APIRouter(tags=["relatorios"])

_MEDIA_CSV = "text/csv"


def _formato(formato: Formato | None, accept: str | None) -> Formato:
    if formato is not None:
        return formato
    return "csv" if accept and _MEDIA_CSV in accept.lower() else "json"


@router.get(
    "/admin/relatorios/{tipo}",
    response_model=RelatorioResposta,
    responses={
        200: {
            "content": {_MEDIA_CSV: {"schema": {"type": "string"}}},
            "description": "JSON (por omissão) ou CSV (`?formato=csv` ou `Accept: text/csv`).",
        },
    },
)
async def relatorio(
    tipo: TipoRelatorio,
    user: Annotated[
        dict[str, Any], Depends(exige_papel(Papel.KIXI_OPERADOR, Papel.KIXI_FINANCEIRO))
    ],
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
    de: date | None = None,
    ate: date | None = None,
    banco: uuid.UUID | None = None,
    formato: Annotated[Formato | None, Query()] = None,
    accept: Annotated[str | None, Header()] = None,
) -> Any:
    """Volume, comissão por banco, kixikilas ativas, participantes (só contagens) e
    exceções. Período mensal (`de` passa ao dia 1 do mês; por omissão os últimos 6 meses;
    no máximo 24) e banco opcionais. Valores em cêntimos inteiros."""
    p = parametros_relatorios()
    await limitar(redis, f"relatorios:{user['sub']}", p.pedidos_por_minuto, 60)
    escolhido = _formato(formato, accept)
    r = await service.gerar(
        session,
        tipo,
        de=de,
        ate=ate,
        banco_id=banco,
        formato=escolhido,
    )
    if escolhido == "csv":
        nome = f"kixi-{tipo.value}-{r.gerado_em:%Y%m%d-%H%M%S}.csv"
        return Response(
            content=service.para_csv(r.tabela),
            media_type=f"{_MEDIA_CSV}; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{nome}"'},
        )
    return RelatorioResposta(
        tipo=tipo.value,
        gerado_em=r.gerado_em,
        filtros=FiltrosRelatorio(
            de=r.periodo.de if r.periodo else None,
            ate=r.periodo.ate if r.periodo else None,
            banco=r.banco_id,
        ),
        colunas=[
            ColunaRelatorio(chave=c.chave, titulo=c.titulo, tipo=c.tipo) for c in r.tabela.colunas
        ],
        linhas=r.tabela.linhas,
    )
