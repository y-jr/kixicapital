"""Contrato OpenAPI com o Schemathesis (secção 11, RNF-18; S6).

Gera pedidos a partir do OpenAPI da própria app e verifica, em cada operação:

- `not_a_server_error`: nenhum 5xx inesperado (o 501 dos endpoints por implementar é
  intencional e não conta);
- `response_schema_conformance`: o corpo das respostas documentadas segue o esquema.

Corre sobre a app real (PostgreSQL e Redis dos Testcontainers, BD própria) com um
participante validado e operadores de cada papel; cada operação recebe o token do papel que
a pode usar (`_papel_da_rota`). A fila do gateway e o mensageiro são os de memória: nada sai
para fora. Ficam de fora as operações que põem lotes na fila do gateway.

Sem TC na secção 14 (contrato, secção 14.1 "Schemathesis").
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
import schemathesis
from apoio import operador, participante_com_sessao, validar
from hypothesis import HealthCheck, settings
from redis.asyncio import Redis
from schemathesis.checks import not_a_server_error
from schemathesis.specs.openapi.checks import response_schema_conformance
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from kixi.core.db import SessaoKixi, get_session, uuid7
from kixi.core.fila import FilaMemoria, get_fila
from kixi.core.redis_cliente import get_redis
from kixi.core.security import Papel
from kixi.main import create_app
from kixi.modules.notificacoes.service import MensageiroMemoria, get_mensageiro

pytestmark = pytest.mark.integration

app = create_app()
schema = schemathesis.openapi.from_asgi("/openapi.json", app).exclude(
    # Põem lotes na fila do gateway (e pedem TOTP): cobertos pelos testes da CLKC.
    path_regex=r"/admin/lotes/\{lote_id\}/aprovar$",
)


def _papel_da_rota(caminho: str) -> str:
    if caminho.startswith("/api/v1/banco/"):
        return Papel.BANCO_ANALISTA
    if caminho.startswith("/api/v1/admin/auditoria"):
        return Papel.KIXI_COMPLIANCE
    if caminho.startswith(
        ("/api/v1/admin/lotes", "/api/v1/admin/excecoes", "/api/v1/admin/painel")
    ) or caminho.startswith("/api/v1/admin/razao"):
        return Papel.KIXI_FINANCEIRO
    if caminho.startswith("/api/v1/admin/"):
        return Papel.KIXI_OPERADOR
    return Papel.PARTICIPANTE


async def _preparar(
    cliente: httpx.AsyncClient, url: str, mensageiro: MensageiroMemoria
) -> dict[str, str]:
    """Um banco, um operador de cada papel e um participante validado, pela API."""
    engine = create_async_engine(url, poolclass=NullPool)
    banco = uuid7()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO banco (id, codigo, nome, dia_processamento_salarios, custodia_flg,"
                " ativo) VALUES (:id, 'CONTRATO', 'Banco Contrato', 25, true, true)"
            ),
            {"id": banco},
        )
    tokens: dict[str, str] = {}
    for papel in (Papel.KIXI_OPERADOR, Papel.KIXI_FINANCEIRO, Papel.KIXI_COMPLIANCE):
        tokens[papel] = (await operador(engine, papel))["Authorization"]
    analista = await operador(engine, Papel.BANCO_ANALISTA, banco)
    tokens[Papel.BANCO_ANALISTA] = analista["Authorization"]
    participante = await participante_com_sessao(cliente, mensageiro, banco)
    await validar(cliente, analista, participante)
    tokens[Papel.PARTICIPANTE] = participante["Authorization"]
    await engine.dispose()
    return tokens


@pytest.fixture(scope="module")
def tokens(url_bd: str, url_modelo: str, url_redis: str) -> Iterator[dict[str, str]]:
    """A app com uma BD só para este módulo (do modelo migrado), o Redis dos testes, e o
    mensageiro e a fila de memória. Cada pedido do Schemathesis corre no seu event loop: a
    sessão (NullPool) e o cliente Redis criam-se por pedido."""
    nome = f"kixi_contrato_{uuid7().hex[-8:]}"

    async def criar_bd() -> None:
        admin = create_async_engine(url_bd, poolclass=NullPool, isolation_level="AUTOCOMMIT")
        async with admin.connect() as conn:
            await conn.execute(text(f'CREATE DATABASE "{nome}" TEMPLATE kixi_modelo'))
        await admin.dispose()

    asyncio.run(criar_bd())
    url = make_url(url_bd).set(database=nome).render_as_string(hide_password=False)
    engine = create_async_engine(url, poolclass=NullPool)
    sessoes = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
    mensageiro, fila = MensageiroMemoria(), FilaMemoria()

    async def _sessao() -> AsyncIterator[AsyncSession]:
        async with sessoes() as session:
            yield session

    async def _redis() -> AsyncIterator[Redis]:
        cliente = Redis.from_url(url_redis, decode_responses=True)
        try:
            yield cliente
        finally:
            await cliente.aclose()

    async def _mensageiro() -> MensageiroMemoria:
        return mensageiro

    app.dependency_overrides.update(
        {
            get_session: _sessao,
            get_redis: _redis,
            get_mensageiro: _mensageiro,
            get_fila: lambda: fila,
        }
    )

    async def preparar() -> dict[str, str]:
        transporte = httpx.ASGITransport(app=app, client=("10.7.7.7", 50000))
        async with httpx.AsyncClient(transport=transporte, base_url="http://kixi.test") as c:
            return await _preparar(c, url, mensageiro)

    try:
        yield {**asyncio.run(preparar()), "_redis": url_redis}
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


def _repor_limites(url_redis: str) -> None:
    import redis

    with redis.Redis.from_url(url_redis) as cliente:
        chaves = list(cliente.scan_iter("limite:*"))
        if chaves:
            cliente.delete(*chaves)


@schema.parametrize()
@settings(
    max_examples=10,
    deadline=None,
    derandomize=True,
    suppress_health_check=list(HealthCheck),
)
def test_contrato_openapi(case: Any, tokens: dict[str, str]) -> None:
    papel = _papel_da_rota(case.path)
    cabecalhos = {"Authorization": tokens[papel], "Idempotency-Key": uuid.uuid4().hex}
    if case.path.startswith("/api/v1/auth/"):
        # Os limites por IP (RNF-09) dariam 429 a quase tudo: aqui testa-se o contrato.
        _repor_limites(tokens["_redis"])
    resposta = case.call(headers=cabecalhos)
    if resposta.status_code == 501:  # por implementar (ex.: auditoria, parâmetros)
        return
    case.validate_response(resposta, checks=[not_a_server_error, response_schema_conformance])
