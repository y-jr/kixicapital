"""Id de correlação gerado no servidor (RNF-14; revisão de segurança S0, passo 2).

O `X-Request-ID` do cliente não chega à auditoria: um cliente não consegue forjar nem fazer
colidir ids de correlação. A auditoria leva o id do servidor, o mesmo da resposta.
"""

import uuid

import httpx
import pytest
from apoio import pedido_registo
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration


async def test_auditoria_leva_o_id_do_servidor_e_nunca_o_do_cliente(
    api: httpx.AsyncClient, engine: AsyncEngine, banco_id: uuid.UUID
) -> None:
    forjado = f"cliente-forjado-{uuid.uuid4().hex[:12]}"
    respostas = [
        await api.post(
            "/api/v1/auth/registo",
            json=pedido_registo(banco_id),
            headers={"X-Request-ID": forjado},
        )
        for _ in range(2)
    ]
    for r in respostas:
        assert r.status_code == 201, r.text
        assert r.headers["x-request-id"] != forjado
        assert uuid.UUID(r.headers["x-request-id"]).version == 7
    # O mesmo id do cliente nos dois pedidos não os junta.
    assert respostas[0].headers["x-request-id"] != respostas[1].headers["x-request-id"]

    async with engine.connect() as conn:
        for r in respostas:
            ids = (
                await conn.scalars(
                    text(
                        "SELECT DISTINCT id_correlacao FROM auditoria"
                        " WHERE entidade = 'utilizador' AND entidade_id = :id"
                    ),
                    {"id": r.json()["utilizador_id"]},
                )
            ).all()
            assert ids == [r.headers["x-request-id"]]
        assert not await conn.scalar(
            text("SELECT count(*) FROM auditoria WHERE id_correlacao = :c"), {"c": forjado}
        )
