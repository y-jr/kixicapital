"""Ciclo com PGP real e o banco simulado: envio → banco responde → retorno validado na fila."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from gateway_apoio import CHAVE_FILA, chaves, lote_exemplo, mensagem_lote, novo_cofre
from kixi_bank_gateway.adaptadores import AdaptadorMemoria
from kixi_bank_gateway.arquivo import ArquivoMemoria
from kixi_bank_gateway.envelope import abrir, selar
from kixi_bank_gateway.formato import CSV_V1, Formato, Movimento
from kixi_bank_gateway.formato_iso20022 import FormatoIso20022
from kixi_bank_gateway.pgp import CofrePgp
from kixi_bank_gateway.servico import (
    TAREFA_IMPORTAR_EXTRATO,
    Contexto,
    LigacaoBanco,
    recolher_retornos,
    tratar_enviar_lote,
)
from kixi_bank_gateway.simulador import (
    gerar_extrato,
    main,
    movimentos_de_lotes,
    nome_retorno,
    simular,
)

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


ISO = FormatoIso20022(conta_flg="AO06004000001111111111101")


def _contexto(
    kixi: CofrePgp,
    adaptador: AdaptadorMemoria,
    enviadas: list[tuple[str, list[Any], str]],
    formato: Formato = CSV_V1,
) -> Contexto:
    return Contexto(
        chave_fila=CHAVE_FILA,
        arquivo=ArquivoMemoria(),
        pgp=kixi,
        bancos={"BAI": LigacaoBanco("BAI", formato, chaves().banco.fingerprint, lambda: adaptador)},
        enviar_tarefa=lambda n, a, f: enviadas.append((n, a, f)),
        relogio=lambda: datetime.now(ZoneInfo("Africa/Luanda")),
    )


@pytest.mark.parametrize(("formato", "motivo"), [(CSV_V1, "SALDO"), (ISO, "AM04")])
def test_ciclo_com_o_banco_simulado(
    cofres: tuple[CofrePgp, CofrePgp, CofrePgp], formato: Any, motivo: str
) -> None:
    kixi, banco, _ = cofres
    gateway = AdaptadorMemoria("BAI")
    enviadas: list[tuple[str, list[Any], str]] = []
    ctx = _contexto(kixi, gateway, enviadas, formato)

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
        motivo=motivo,
        formato=formato,
    )
    assert escritos == [nome_retorno(resultado["nome"])]
    assert resultado["nome"].endswith(f"{formato.extensao}.pgp")
    assert resultado["nome"] in lado_banco.processados

    for nome, conteudo in lado_banco.enviados.items():
        gateway.colocar_retorno(nome, conteudo)
    [mensagem] = recolher_retornos(ctx, "BAI")
    assert mensagem["valido"] and mensagem["lote_id"] == LOTE.lote_id
    assert [(r["referencia"], r["estado"], r["motivo"]) for r in mensagem["registos"]] == [
        ("KXAB12C3", "executado", ""),
        ("KXAB12C4", "recusado", motivo),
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


@pytest.mark.parametrize("ambiente", [None, "", "staging", "producao", "DEV"])
def test_l7_simulador_exige_dev_explicito(
    monkeypatch: pytest.MonkeyPatch, ambiente: str | None
) -> None:
    if ambiente is None:
        monkeypatch.delenv("GATEWAY_AMBIENTE", raising=False)
    else:
        monkeypatch.setenv("GATEWAY_AMBIENTE", ambiente)
    with pytest.raises(SystemExit, match="GATEWAY_AMBIENTE=dev"):
        main(["responder", "--banco", "BAI"])


def test_l7_simulador_nao_se_importa_na_imagem_de_producao() -> None:
    """Na imagem `gateway` do Dockerfile (GATEWAY_IMAGEM=producao) o módulo recusa carregar."""
    env = {**os.environ, "GATEWAY_IMAGEM": "producao", "GATEWAY_AMBIENTE": "dev"}
    resultado = subprocess.run(
        [sys.executable, "-c", "import kixi_bank_gateway.simulador"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        cwd=Path(__file__).resolve().parents[2] / "src",
    )
    assert resultado.returncode != 0
    assert "imagem de produção" in resultado.stderr


def test_a2_extrato_do_simulador_com_movimentos_dos_lotes(
    cofres: tuple[CofrePgp, CofrePgp, CofrePgp],
) -> None:
    kixi, banco, _ = cofres
    gateway = AdaptadorMemoria("BAI")
    enviadas: list[tuple[str, list[Any], str]] = []
    ctx = _contexto(kixi, gateway, enviadas)
    tratar_enviar_lote(ctx, selar(CHAVE_FILA, "enviar_lote", LOTE.lote_id, mensagem_lote(LOTE)))

    lado_banco = AdaptadorMemoria("BAI")
    lado_banco.retornos = dict(gateway.enviados)
    simular(
        lado_banco,
        pgp_banco=banco,
        fingerprint_kixi=chaves().kixi.fingerprint,
        recusar=["KXAB12C4"],
    )
    movimentos = movimentos_de_lotes(
        [lado_banco.ler_processado(n) for n in lado_banco.listar_processados()],
        pgp_banco=banco,
        fingerprint_kixi=chaves().kixi.fingerprint,
        banco="BAI",
        data=LOTE.data,
        excluir=["KXAB12C4"],
    )
    assert movimentos == [Movimento("KXAB12C3", 25_000_000), Movimento("KXAB12C5", 10_000_000)]
    assert (
        movimentos_de_lotes(
            [lado_banco.ler_processado(n) for n in lado_banco.listar_processados()],
            pgp_banco=banco,
            fingerprint_kixi=chaves().kixi.fingerprint,
            banco="BAI",
            data=date(2026, 12, 5),
        )
        == []
    )

    nome, conteudo = gerar_extrato(
        pgp_banco=banco,
        fingerprint_kixi=chaves().kixi.fingerprint,
        banco="BAI",
        data=LOTE.data,
        saldo_inicial=1_000,
        movimentos=movimentos,
    )
    assert nome.startswith("EXT_BAI_20261204_")
    gateway.colocar_retorno(nome, conteudo)
    [mensagem] = recolher_retornos(ctx, "BAI")
    assert enviadas[-1][0] == TAREFA_IMPORTAR_EXTRATO
    assert (mensagem["valido"], mensagem["saldo_inicial"], mensagem["saldo_final"]) == (
        True,
        1_000,
        35_001_000,
    )
    assert len(mensagem["movimentos"]) == 2
