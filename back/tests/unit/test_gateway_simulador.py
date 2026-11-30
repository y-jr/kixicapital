"""Ciclo com PGP real e o banco simulado: envio → banco responde → retorno validado na fila."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from gateway_apoio import CHAVE_FILA, chaves, lote_exemplo, mensagem_lote, novo_cofre
from kixi_bank_gateway.adaptadores import AdaptadorMemoria
from kixi_bank_gateway.arquivo import ArquivoMemoria
from kixi_bank_gateway.envelope import abrir, selar
from kixi_bank_gateway.formato import CSV_V1
from kixi_bank_gateway.pgp import CofrePgp
from kixi_bank_gateway.servico import (
    Contexto,
    LigacaoBanco,
    recolher_retornos,
    tratar_enviar_lote,
)
from kixi_bank_gateway.simulador import main, nome_retorno, simular

LOTE = lote_exemplo()


@pytest.fixture(scope="module")
def cofres() -> Iterator[tuple[CofrePgp, CofrePgp, CofrePgp]]:
    c = chaves()
    kixi, banco, intruso = (
        novo_cofre(c.kixi, c.banco),
        novo_cofre(c.banco, c.kixi),
        novo_cofre(c.intruso, c.kixi),
    )
    yield kixi, banco, intruso
    for cofre in (kixi, banco, intruso):
        cofre.fechar()


def _contexto(
    kixi: CofrePgp, adaptador: AdaptadorMemoria, enviadas: list[tuple[str, list[Any], str]]
) -> Contexto:
    return Contexto(
        chave_fila=CHAVE_FILA,
        arquivo=ArquivoMemoria(),
        pgp=kixi,
        bancos={"BAI": LigacaoBanco("BAI", CSV_V1, chaves().banco.fingerprint, lambda: adaptador)},
        enviar_tarefa=lambda n, a, f: enviadas.append((n, a, f)),
        relogio=lambda: datetime(2026, 12, 4, 6, 0, tzinfo=ZoneInfo("Africa/Luanda")),
    )


def test_ciclo_com_o_banco_simulado(cofres: tuple[CofrePgp, CofrePgp, CofrePgp]) -> None:
    kixi, banco, _ = cofres
    gateway = AdaptadorMemoria("BAI")
    enviadas: list[tuple[str, list[Any], str]] = []
    ctx = _contexto(kixi, gateway, enviadas)

    resultado = tratar_enviar_lote(
        ctx, selar(CHAVE_FILA, "enviar_lote", LOTE.lote_id, mensagem_lote(LOTE))
    )
    assert resultado is not None and resultado["ok"]

    # O banco vê a pasta de entrada como "retornos" e escreve na de saída (visão invertida).
    lado_banco = AdaptadorMemoria("BAI")
    lado_banco.retornos = dict(gateway.enviados)
    escritos = simular(
        lado_banco,
        pgp_banco=banco,
        fingerprint_kixi=chaves().kixi.fingerprint,
        recusar=["KXAB12C4"],
        motivo="SALDO",
    )
    assert escritos == [nome_retorno(resultado["nome"])]
    assert resultado["nome"] in lado_banco.processados

    for nome, conteudo in lado_banco.enviados.items():
        gateway.colocar_retorno(nome, conteudo)
    [mensagem] = recolher_retornos(ctx, "BAI")
    assert mensagem["valido"] and mensagem["lote_id"] == LOTE.lote_id
    assert [(r["referencia"], r["estado"], r["motivo"]) for r in mensagem["registos"]] == [
        ("KXAB12C3", "executado", ""),
        ("KXAB12C4", "recusado", "SALDO"),
        ("KXAB12C5", "executado", ""),
    ]
    publicada = abrir(CHAVE_FILA, "importar_retorno", enviadas[-1][1][0])
    assert publicada == mensagem


def test_tc10_retorno_assinado_por_intruso(cofres: tuple[CofrePgp, CofrePgp, CofrePgp]) -> None:
    kixi, banco, intruso = cofres
    gateway = AdaptadorMemoria("BAI")
    enviadas: list[tuple[str, list[Any], str]] = []
    ctx = _contexto(kixi, gateway, enviadas)
    tratar_enviar_lote(ctx, selar(CHAVE_FILA, "enviar_lote", LOTE.lote_id, mensagem_lote(LOTE)))

    lado_banco = AdaptadorMemoria("BAI")
    lado_banco.retornos = dict(gateway.enviados)
    claro = banco.decifrar_e_verificar(
        next(iter(gateway.enviados.values())), chaves().kixi.fingerprint
    )
    lote = CSV_V1.ler_lote(claro, "BAI")
    assert lote == LOTE
    # O intruso conhece o formato e a chave pública da Kixi, mas não tem a chave do banco.
    from kixi_bank_gateway.simulador import responder_lote

    falso = responder_lote(
        next(iter(gateway.enviados.values())),
        pgp_banco=banco,
        fingerprint_kixi=chaves().kixi.fingerprint,
        banco="BAI",
    )
    claro_ret = banco.decifrar_e_verificar(falso, chaves().banco.fingerprint)
    gateway.colocar_retorno(
        "RET_FALSO.csv.pgp", intruso.assinar_e_cifrar(claro_ret, chaves().kixi.fingerprint)
    )

    [mensagem] = recolher_retornos(ctx, "BAI")
    assert (mensagem["valido"], mensagem["erro"], mensagem["registos"]) == (
        False,
        "assinatura_invalida",
        [],
    )
    assert mensagem["lote_id"] is None  # cabeçalho de um ficheiro não assinado não é confiável


def test_simulador_recusa_producao(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GATEWAY_AMBIENTE", "producao")
    with pytest.raises(SystemExit, match="dev ou staging"):
        main(["responder", "--banco", "BAI"])
