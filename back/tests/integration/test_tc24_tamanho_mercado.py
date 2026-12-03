"""TC-24 (RNF-16): o que o ecrã principal (mercado, ecrã 07 — a confirmar se é este o "ecrã
principal") pede à API cabe no orçamento de rede de 3G.

RNF-16: < 300 KB por ecrã depois da primeira carga. Numa visita seguinte, os assets da app
web vêm da cache do browser (ver `perf/tc24_peso_web.py`); o que viaja de novo são as
respostas da API do ecrã: `GET /kixikilas` (a 1.ª página, desde o pós-S6), `GET
/me/capacidade` e o sino (`GET /me/notificacoes/nao-lidas`).

Pós-S6: o mercado é paginado (30 por omissão, 100 no máximo), por isso o tamanho deixa de
crescer com o número de kixikilas publicadas. Mede-se a página por omissão (o ecrã 07) e a
página máxima (o pior caso que um cliente pode pedir).

A API não comprime as respostas (nem GZipMiddleware nem `encode` no bloco da API do Caddyfile), por
isso hoje o orçamento aplica-se ao JSON sem compressão (mede-se o que é transferido, que passa
a ser o comprimido se a API ou o proxy comprimirem). O tamanho com gzip é mostrado (`-s`).

Volume realista: o dimensionamento da secção 7 dá cerca de 3.400 kixikilas no 1.º ano
(~280 por mês); com cerca de 20 dias de candidaturas, ficam ~190 publicadas em simultâneo.
Usam-se 200, dos 3 níveis e de 2 bancos (a confirmar quando houver dados do piloto).
"""

import gzip
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from apoio import (
    cab,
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

KZ = 100
KIXIKILAS_PUBLICADAS = 200  # a confirmar com os dados do piloto
ORCAMENTO_ECRA = 300 * 1024  # RNF-16: 300 KB por ecrã depois da primeira carga
# Guarda contra respostas que incham sem se notar (o orçamento global ainda passaria):
ORCAMENTO_POR_KIXIKILA = 1024  # bytes de JSON por cartão do mercado
POR_PAGINA, MAXIMO_POR_PAGINA = 30, 100  # `GET /kixikilas` (mercado/api.py)
ORCAMENTO_PAGINA = POR_PAGINA * ORCAMENTO_POR_KIXIKILA  # ~30 KB por página do ecrã 07
ECRA_07 = ("/api/v1/kixikilas", "/api/v1/me/capacidade", "/api/v1/me/notificacoes/nao-lidas")

# Contribuições dentro das faixas de cada nível (parametros: terciário 10.000–100.000 Kz,
# secundário 100.001–500.000 Kz, primário 500.001–2.000.000 Kz).
_NIVEIS = (
    ("terciario", 100_000 * KZ),
    ("secundario", 250_000 * KZ),
    ("primario", 1_000_000 * KZ),
)


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    """BD só deste teste: o mercado tem exatamente as kixikilas criadas aqui."""
    yield engine_isolado


async def _mercado_cheio(api: httpx.AsyncClient, engine: AsyncEngine) -> list[uuid.UUID]:
    bancos = [(await criar_banco(engine, nome=f"Banco {n}"))["id"] for n in ("A", "B")]
    criador = await operador(engine, Papel.KIXI_OPERADOR)
    publicador = await operador(engine, Papel.KIXI_OPERADOR)
    for i in range(KIXIKILAS_PUBLICADAS):
        nivel, contribuicao = _NIVEIS[i % len(_NIVEIS)]
        await kixikila_publicada(
            api,
            criador,
            publicador,
            bancos[i % 2],
            nivel=nivel,
            contribuicao_mensal=contribuicao,
            participantes=4 + i % 3,
        )
    return bancos


async def test_tc24_respostas_do_ecra_principal_cabem_no_orcamento_de_3g(
    api: httpx.AsyncClient, engine: AsyncEngine, mensageiro: MensageiroMemoria
) -> None:
    """TC-24: com 200 kixikilas publicadas, as respostas do ecrã 07 (com a 1.ª página do
    mercado) somam < 300 KB."""
    bancos = await _mercado_cheio(api, engine)
    analista = await operador(engine, Papel.BANCO_ANALISTA, bancos[0])
    participante: dict[str, Any] = await participante_com_sessao(api, mensageiro, bancos[0])
    await validar(api, analista, participante)

    medidas = {}
    for caminho in ECRA_07:
        r = await api.get(caminho, headers={**cab(participante), "Accept-Encoding": "gzip"})
        assert r.status_code == 200, r.text
        # O que viaja (com gzip, se um dia a API comprimir) e o que seria com gzip.
        medidas[caminho] = (r.num_bytes_downloaded, len(gzip.compress(r.content)))
        comprimida = r.headers.get("content-encoding", "não")
        if caminho.endswith("/kixikilas"):
            assert len(r.json()["itens"]) == POR_PAGINA
            assert r.json()["proximo_cursor"] is not None

    total = sum(sem for sem, _ in medidas.values())
    total_gzip = sum(com for _, com in medidas.values())
    for caminho, (sem, com) in medidas.items():
        print(f"TC-24 {caminho}: {sem / 1024:.1f} KB transferidos (gzip {com / 1024:.1f} KB)")
    print(f"TC-24 a API comprime? {comprimida}")
    print(f"TC-24 total do ecrã 07: {total / 1024:.1f} KB (gzip {total_gzip / 1024:.1f} KB)")

    assert total < ORCAMENTO_ECRA
    assert medidas[ECRA_07[0]][0] < ORCAMENTO_PAGINA
    assert medidas[ECRA_07[0]][0] / POR_PAGINA < ORCAMENTO_POR_KIXIKILA

    # O pior caso que um cliente pode pedir (limite=100) também cabe no orçamento do ecrã.
    r = await api.get(ECRA_07[0], headers=cab(participante), params={"limite": MAXIMO_POR_PAGINA})
    assert r.status_code == 200 and len(r.json()["itens"]) == MAXIMO_POR_PAGINA
    print(f"TC-24 página de {MAXIMO_POR_PAGINA}: {r.num_bytes_downloaded / 1024:.1f} KB")
    assert r.num_bytes_downloaded < ORCAMENTO_ECRA
    assert r.num_bytes_downloaded / MAXIMO_POR_PAGINA < ORCAMENTO_POR_KIXIKILA
