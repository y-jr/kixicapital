"""Limpeza periódica dos registos pendentes expirados (RNF-13; revisão S0 passo 3).

Sem TC na secção 14: o teste tem o nome do RNF.
"""

import uuid
from typing import Any

import httpx
import pytest
from apoio import codigo_sms, pedido_registo
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from kixi.core.contexto import em_contexto
from kixi.core.db import SessaoKixi
from kixi.modules.identidade.service import limpar_registos_pendentes
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration


async def _registar(api: httpx.AsyncClient, banco_id: uuid.UUID) -> str:
    r = await api.post("/api/v1/auth/registo", json=pedido_registo(banco_id))
    assert r.status_code == 201, r.text
    return str(r.json()["utilizador_id"])


async def _envelhecer(engine: AsyncEngine, utilizador_id: str, horas: int) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE utilizador SET criado_em = now() - make_interval(hours => :h)"
                " WHERE id = :id"
            ),
            {"h": horas, "id": utilizador_id},
        )


async def _existe(engine: AsyncEngine, utilizador_id: str) -> bool:
    async with engine.connect() as conn:
        return bool(
            await conn.scalar(
                text("SELECT count(*) FROM utilizador WHERE id = :id"), {"id": utilizador_id}
            )
        )


async def _limpar(engine: AsyncEngine) -> int:
    sessoes = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=SessaoKixi)
    with em_contexto("job:limpar_registos_pendentes"):
        async with sessoes() as session:
            return await limpar_registos_pendentes(session)


async def test_rnf13_apaga_so_os_pendentes_com_mais_de_24_horas(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    mensageiro: MensageiroMemoria,
    banco_id: uuid.UUID,
) -> None:
    expirado = await _registar(api, banco_id)
    recente = await _registar(api, banco_id)
    # Verificou o telefone há muito: nunca se apaga.
    pedido = pedido_registo(banco_id)
    corpo: dict[str, Any] = (await api.post("/api/v1/auth/registo", json=pedido)).json()
    r = await api.post(
        "/api/v1/auth/otp/verificar",
        json={"desafio_id": corpo["desafio_id"], "codigo": codigo_sms(mensageiro)},
    )
    assert r.status_code == 204
    verificado = str(corpo["utilizador_id"])
    await _envelhecer(engine, expirado, 25)
    await _envelhecer(engine, verificado, 25 * 30)

    assert await _limpar(engine) >= 1
    assert not await _existe(engine, expirado)
    assert await _existe(engine, recente)
    assert await _existe(engine, verificado)
    async with engine.connect() as conn:
        contas = await conn.scalar(
            text("SELECT count(*) FROM conta_bancaria WHERE utilizador_id = :id"),
            {"id": expirado},
        )
    assert contas == 0

    # Idempotente: repetir não apaga mais nada destes.
    await _limpar(engine)
    assert await _existe(engine, recente)
    assert await _existe(engine, verificado)


async def test_rnf13_limpeza_auditada_sem_dados_pessoais(
    api: httpx.AsyncClient, engine: AsyncEngine, banco_id: uuid.UUID
) -> None:
    pedido = pedido_registo(banco_id)
    r = await api.post("/api/v1/auth/registo", json=pedido)
    expirado = str(r.json()["utilizador_id"])
    await _envelhecer(engine, expirado, 48)
    await _limpar(engine)

    async with engine.connect() as conn:
        linhas = (
            await conn.execute(
                text(
                    "SELECT ator, acao, coalesce(antes::text, '') AS antes FROM auditoria"
                    " WHERE entidade = 'utilizador' AND entidade_id = :id AND acao ="
                    " 'expirar_registo_pendente'"
                ),
                {"id": expirado},
            )
        ).all()
    assert len(linhas) == 1
    assert linhas[0].ator == "job:limpar_registos_pendentes"
    for dado in (pedido["email"].lower(), pedido["nome_completo"]):
        assert dado not in linhas[0].antes


def test_rnf13_limpeza_no_calendario_do_beat() -> None:
    from kixi.workers.celery_app import celery_app

    tarefas = {e["task"] for e in celery_app.conf.beat_schedule.values()}
    assert "kixi.identidade.limpar_registos_pendentes" in tarefas
    assert "kixi.workers.identidade" in celery_app.conf.include
