"""Substituição antes do sorteio (questão 13 da secção 16, RF-CAN-06).

"Antes do sorteio, a vaga reabre e a kixikila volta a Publicada." A kixikila só sai de
"publicada" no sorteio (na transação da última aprovação), por isso uma desistência antes
dele mantém-na publicada e a vaga volta a contar como livre. A parte depois do sorteio
(o substituto herda a posição) fica fora: contradiz o TC-20 e está por confirmar.
"""

from typing import Any

import httpx
import pytest
from apoio import (
    cab,
    candidatar,
    criar_banco,
    kixikila_publicada,
    operador,
    participante_com_sessao,
    validar,
)
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.security import Papel
from kixi.modules.notificacoes.service import MensageiroMemoria

pytestmark = pytest.mark.integration


async def _detalhe(api: httpx.AsyncClient, quem: dict[str, Any], k: str) -> dict[str, Any]:
    r = await api.get(f"/api/v1/kixikilas/{k}", headers=cab(quem))
    assert r.status_code == 200, r.text
    detalhe: dict[str, Any] = r.json()
    return detalhe


async def test_desistencia_antes_do_sorteio_reabre_a_vaga(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    banco = await criar_banco(engine)
    analista = await operador(engine, Papel.BANCO_ANALISTA, banco["id"])
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    k = await kixikila_publicada(api, criador, publicador, banco["id"], participantes=2)
    pessoas = []
    for _ in range(3):
        p = await participante_com_sessao(api, mensageiro, banco["id"])
        await validar(api, analista, p)
        pessoas.append(p)
    primeiro, segundo, substituto = pessoas

    c1 = (await candidatar(api, primeiro, k["id"])).json()["id"]
    r = await api.post(
        f"/api/v1/banco/candidaturas/{c1}/decisao", headers=cab(analista), json={"aprovado": True}
    )
    assert r.status_code == 200, r.text
    assert (await candidatar(api, segundo, k["id"])).status_code == 201
    # Cheia: não há vaga para o terceiro.
    r = await candidatar(api, substituto, k["id"])
    assert (r.status_code, r.json()["code"]) == (409, "sem_vagas")

    # O primeiro (já aprovado, ainda sem sorteio) desiste: a vaga reabre e continua publicada.
    r = await api.delete(f"/api/v1/candidaturas/{c1}", headers=cab(primeiro))
    assert r.status_code == 204, r.text
    # O detalhe do mercado só mostra kixikilas publicadas (as outras dão 404).
    detalhe = await _detalhe(api, substituto, k["id"])
    assert detalhe["vagas"] == 1
    admin = (await api.get("/api/v1/admin/kixikilas", headers=cab(criador))).json()
    assert [x["estado"] for x in admin if x["id"] == k["id"]] == ["publicada"]
    r = await candidatar(api, substituto, k["id"])
    assert r.status_code == 201, r.text

    # Com as duas aprovadas, o sorteio corre normalmente (com o substituto).
    for p in (segundo, substituto):
        [minha] = [
            c
            for c in (await api.get("/api/v1/me/participacoes", headers=cab(p))).json()
            if c["kixikila_id"] == k["id"] and c["estado"] == "em_analise"
        ]
        r = await api.post(
            f"/api/v1/banco/candidaturas/{minha['id']}/decisao",
            headers=cab(analista),
            json={"aprovado": True},
        )
        assert r.status_code == 200, r.text
    minhas = (await api.get("/api/v1/me/participacoes", headers=cab(substituto))).json()
    [ordem] = [c for c in minhas if c["kixikila_id"] == k["id"]]
    assert ordem["kixikila_estado"] == "ordem_definida" and ordem["posicao"] in (1, 2)
