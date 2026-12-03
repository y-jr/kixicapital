"""RNF-14: as métricas de negócio mudam no caso certo e só nele.

- `kixi_ficheiro_rejeitado_total{banco,motivo}`: retorno inválido, retorno com cabeçalho
  divergente, extrato inválido e mensagem que não abre; reprocessar o mesmo ficheiro
  (SHA-256) não conta outra vez (RF-LIQ-06).
- `kixi_flg_diferenca_centimos{banco}`: extrato do FLG que não confere com o razão, na
  importação e no balancete; volta a 0 com um extrato que confere.
- O TC-14 (balancete desequilibrado → gauge ≠ 0) está em `test_balancete.py`.
"""

from collections.abc import AsyncIterator
from datetime import date

import pytest
from apoio import GatewaySimulado, correr, criar_banco, extrato_que_confere
from prometheus_client import REGISTRY
from sqlalchemy.ext.asyncio import AsyncEngine

from kixi.core.envelope import selar
from kixi.modules.liquidacao import service as liquidacao

pytestmark = pytest.mark.integration

REJEITADO = "kixi_ficheiro_rejeitado_total"


@pytest.fixture
async def engine(engine_isolado: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    yield engine_isolado  # o FLG e as exceções são globais


def _valor(nome: str, **etiquetas: str) -> float:
    return REGISTRY.get_sample_value(nome, etiquetas) or 0.0


async def test_ficheiros_rejeitados_contam_uma_vez_por_banco_e_motivo(
    engine: AsyncEngine,
) -> None:
    custodia = await criar_banco(engine, custodia=True)
    outro = await criar_banco(engine)
    codigo = custodia["codigo"]
    antes = {
        motivo: _valor(REJEITADO, banco=codigo, motivo=motivo)
        for motivo in ("assinatura_invalida", "lote_desconhecido", "extrato_assinatura_invalida")
    }
    antes_outro = _valor(REJEITADO, banco=outro["codigo"], motivo="extrato_banco_nao_e_de_custodia")
    antes_msg = _valor(REJEITADO, banco="desconhecido", motivo="mensagem_recusada")

    # Retorno inválido (RF-BAN-03, TC-10): conta uma vez; o mesmo ficheiro outra vez, não.
    invalido = GatewaySimulado.retorno(codigo, [], valido=False)
    assert (await correr(engine, liquidacao.importar_retorno, invalido)).valido is False
    assert (await correr(engine, liquidacao.importar_retorno, invalido)).ja_importado
    # L4: o cabeçalho aponta para um lote que não existe.
    divergente = GatewaySimulado.retorno(
        codigo, [], lote_id="0" * 8 + "-0000-7000-8000-" + "0" * 12
    )
    assert (await correr(engine, liquidacao.importar_retorno, divergente)).valido is False
    # Extrato inválido, e um extrato de um banco que não é o de custódia.
    dia = date(2026, 12, 1)
    extrato = GatewaySimulado.extrato(codigo, dia, 0, valido=False)
    assert (await correr(engine, liquidacao.importar_extrato, extrato)).valido is False
    errado = GatewaySimulado.extrato(outro["codigo"], dia, 0)
    assert (await correr(engine, liquidacao.importar_extrato, errado)).valido is False
    # Um retorno que não decifra (outra chave): sem banco conhecido.
    recusado = selar("importar_retorno", "c" * 64, {"sha256": "c" * 64}, b"y" * 32)
    assert (await correr(engine, liquidacao.importar_retorno, recusado)).valido is False

    assert {m: _valor(REJEITADO, banco=codigo, motivo=m) - v for m, v in antes.items()} == {
        "assinatura_invalida": 1,
        "lote_desconhecido": 1,
        "extrato_assinatura_invalida": 1,
    }
    depois_outro = _valor(
        REJEITADO, banco=outro["codigo"], motivo="extrato_banco_nao_e_de_custodia"
    )
    assert depois_outro - antes_outro == 1
    assert _valor(REJEITADO, banco="desconhecido", motivo="mensagem_recusada") - antes_msg == 1


async def test_flg_que_nao_confere_mexe_no_gauge_ate_conferir(engine: AsyncEngine) -> None:
    custodia = await criar_banco(engine, custodia=True)
    codigo = custodia["codigo"]
    dia = date(2026, 12, 1)
    importado = await extrato_que_confere(engine, codigo, dia, diferenca=-700)
    assert importado.confere is False
    assert _valor("kixi_flg_diferenca_centimos", banco=codigo) == -700
    verificacao = await correr(engine, liquidacao.verificar_balancete)
    assert verificacao.equilibrado  # o razão fecha; é o FLG que não confere com o banco
    assert _valor("kixi_flg_diferenca_centimos", banco=codigo) == -700
    assert _valor("kixi_razao_desequilibrio_centimos") == 0

    # O banco envia o extrato certo (mais recente): o gauge volta a 0.
    assert (await extrato_que_confere(engine, codigo, date(2026, 12, 2))).confere is True
    assert _valor("kixi_flg_diferenca_centimos", banco=codigo) == 0
    await correr(engine, liquidacao.verificar_balancete)
    assert _valor("kixi_flg_diferenca_centimos", banco=codigo) == 0
