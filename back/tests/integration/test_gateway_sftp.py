"""SFTP real (atmoz/sftp, a mesma imagem do serviço `sftp-banco`), com PGP real e o simulador.

.venv/Scripts/python -m pytest -q -m integration tests/integration/test_gateway_sftp.py
"""

from __future__ import annotations

import socket
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import paramiko
import pytest
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

from gateway_apoio import CHAVE_FILA, chaves, lote_exemplo, mensagem_lote, novo_cofre
from kixi_bank_gateway.adaptadores import (
    AdaptadorSftp,
    ChaveHostInvalida,
    ErroTransporte,
    texto_de_chave_host,
)
from kixi_bank_gateway.arquivo import ArquivoMemoria
from kixi_bank_gateway.config import ConfigBanco
from kixi_bank_gateway.envelope import selar
from kixi_bank_gateway.formato import CSV_V1
from kixi_bank_gateway.servico import Contexto, LigacaoBanco, recolher_retornos, tratar_enviar_lote
from kixi_bank_gateway.simulador import main, simular

pytestmark = pytest.mark.integration

IMAGEM_SFTP = (  # a mesma do docker-compose.yml (só há etiquetas móveis: fixa-se o digest)
    "atmoz/sftp:alpine@sha256:c5fb9e4beb8b7054a4c0b65c5e11df47cc20da95ad6002e88aecff62bab06372"
)
# Chave de host de outro servidor (só para provar que a ligação é recusada).
OUTRA_CHAVE = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"


@pytest.fixture(scope="module")
def servidor() -> Iterator[tuple[str, int, str]]:
    contentor = (
        DockerContainer(IMAGEM_SFTP)
        .with_command("banco:banco:1001::entrada,saida")
        .with_exposed_ports(22)
        .waiting_for(LogMessageWaitStrategy("Server listening"))
    )
    with contentor:
        host = contentor.get_container_host_ip()
        porta = int(contentor.get_exposed_port(22))
        # Só no teste: lê-se a chave de host do contentor acabado de criar. Em produção, a chave
        # vem do banco por outro canal (GATEWAY_BANCO_<B>_CHAVE_HOST).
        with socket.create_connection((host, porta), timeout=15) as sock:
            transporte = paramiko.Transport(sock)
            transporte.get_security_options().key_types = ("ssh-ed25519",)
            transporte.start_client(timeout=15)
            chave = texto_de_chave_host(transporte.get_remote_server_key())
            transporte.close()
        yield host, porta, chave


@pytest.fixture
def config(servidor: tuple[str, int, str]) -> ConfigBanco:
    host, porta, chave = servidor
    c = chaves()
    return ConfigBanco(
        codigo="BAI",
        host=host,
        porta=porta,
        utilizador="banco",
        chave_host=chave,
        pgp_chave_publica=c.banco.publica,
        pgp_fingerprint=c.banco.fingerprint,
        senha="banco",
    )


def test_envio_atomico_listagem_e_processados(config: ConfigBanco) -> None:
    gateway = AdaptadorSftp(config)
    banco = AdaptadorSftp(config, inverter=True)  # o banco lê /entrada e escreve /saida
    try:
        gateway.enviar("LOTE_1.csv.pgp", b"conteudo-1")
        assert banco.listar_retornos() == ["LOTE_1.csv.pgp"]  # nenhum .part deixado para trás
        assert banco.descarregar("LOTE_1.csv.pgp") == b"conteudo-1"

        banco.enviar("RET_1.csv.pgp", b"retorno-1")
        assert gateway.listar_retornos() == ["RET_1.csv.pgp"]
        assert gateway.descarregar("RET_1.csv.pgp") == b"retorno-1"
        gateway.marcar_processado("RET_1.csv.pgp")
        assert gateway.listar_retornos() == []  # não volta a ser trazido

        banco.enviar("RET_1.csv.pgp", b"retorno-repetido")  # o banco repete o nome
        gateway.marcar_processado("RET_1.csv.pgp")  # não substitui o que já lá estava
        sftp = gateway._ligar()
        processados = sftp.listdir("/saida/processados")
        assert len(processados) == 2 and "RET_1.csv.pgp" in processados
    finally:
        gateway.fechar()
        banco.fechar()


def test_chave_de_host_diferente_e_recusada(config: ConfigBanco) -> None:
    adaptador = AdaptadorSftp(replace(config, chave_host=OUTRA_CHAVE))
    with pytest.raises(ChaveHostInvalida):
        adaptador.listar_retornos()


def test_senha_errada(config: ConfigBanco) -> None:
    adaptador = AdaptadorSftp(replace(config, senha="errada"))
    with pytest.raises(ErroTransporte, match="autenticacao_falhou"):
        adaptador.listar_retornos()


def test_ficheiro_grande_nao_e_descarregado(config: ConfigBanco) -> None:
    banco = AdaptadorSftp(config, inverter=True)
    gateway = AdaptadorSftp(config, tamanho_max=4)
    try:
        banco.enviar("RET_GRANDE.csv.pgp", b"12345")
        with pytest.raises(ErroTransporte, match="ficheiro_grande"):
            gateway.descarregar("RET_GRANDE.csv.pgp")
        gateway.marcar_processado("RET_GRANDE.csv.pgp")
    finally:
        banco.fechar()
        gateway.fechar()


def test_ciclo_completo_com_o_simulador(config: ConfigBanco) -> None:
    c = chaves()
    kixi, banco_pgp = novo_cofre(c.kixi, c.banco), novo_cofre(c.banco, c.kixi)
    enviadas: list[tuple[str, list[Any], str]] = []
    ctx = Contexto(
        chave_fila=CHAVE_FILA,
        arquivo=ArquivoMemoria(),
        pgp=kixi,
        bancos={
            "BAI": LigacaoBanco("BAI", CSV_V1, c.banco.fingerprint, lambda: AdaptadorSftp(config))
        },
        enviar_tarefa=lambda n, a, f: enviadas.append((n, a, f)),
        relogio=lambda: datetime.now(ZoneInfo("Africa/Luanda")),
    )
    lote = lote_exemplo("0193a1b2-0000-7e5f-8a9b-0c1d2e3f4a5b")
    try:
        resultado = tratar_enviar_lote(
            ctx, selar(CHAVE_FILA, "enviar_lote", lote.lote_id, mensagem_lote(lote))
        )
        assert resultado is not None and resultado["ok"], resultado

        lado_banco = AdaptadorSftp(config, inverter=True)
        try:
            escritos = simular(
                lado_banco,
                pgp_banco=banco_pgp,
                fingerprint_kixi=c.kixi.fingerprint,
                recusar=["KXAB12C5"],
            )
        finally:
            lado_banco.fechar()
        assert len(escritos) == 1

        [mensagem] = recolher_retornos(ctx, "BAI")
        assert mensagem["valido"], mensagem["erro"]
        assert mensagem["lote_id"] == lote.lote_id
        assert [r["estado"] for r in mensagem["registos"]] == ["executado", "executado", "recusado"]
        assert recolher_retornos(ctx, "BAI") == []  # já foi para /saida/processados
    finally:
        kixi.fechar()
        banco_pgp.fechar()


def test_linha_de_comandos_do_simulador(
    config: ConfigBanco, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`simulador --env gateway.env responder --banco BAI --recusar …`, como na UAT interna."""
    c = chaves()
    (tmp_path / "banco_privada.asc").write_text(c.banco.privada, encoding="utf-8")
    (tmp_path / "kixi_publica.asc").write_text(c.kixi.publica, encoding="utf-8")
    (tmp_path / "gateway.env").write_text(
        "\n".join(
            [
                "GATEWAY_AMBIENTE=dev",
                f"GATEWAY_BANCO_BAI_HOST={config.host}",
                f"GATEWAY_BANCO_BAI_PORTA={config.porta}",
                "GATEWAY_BANCO_BAI_UTILIZADOR=banco",
                "GATEWAY_BANCO_BAI_SENHA=banco",
                f"GATEWAY_BANCO_BAI_CHAVE_HOST={config.chave_host}",
                f"GATEWAY_BANCO_BAI_PGP_CHAVE_PUBLICA={c.banco.fingerprint}",  # não é lida aqui
                f"GATEWAY_BANCO_BAI_PGP_FINGERPRINT={c.banco.fingerprint}",
                f"GATEWAY_PGP_FINGERPRINT_KIXI={c.kixi.fingerprint}",
                f"SIMULADOR_PGP_CHAVE_BANCO_FICHEIRO={tmp_path / 'banco_privada.asc'}",
                f"SIMULADOR_PGP_SENHA_BANCO={c.banco.senha}",
                f"SIMULADOR_PGP_CHAVE_KIXI_PUBLICA_FICHEIRO={tmp_path / 'kixi_publica.asc'}",
            ]
        ),
        encoding="utf-8",
    )
    kixi = novo_cofre(c.kixi, c.banco)
    gateway = AdaptadorSftp(config)
    try:
        lote = lote_exemplo("0193a1b2-1111-7e5f-8a9b-0c1d2e3f4a5b")
        nome = f"KIXI_BAI_contribuicoes_20261204_{lote.lote_id}.csv.pgp"
        gateway.enviar(nome, kixi.assinar_e_cifrar(CSV_V1.gerar_lote(lote), c.banco.fingerprint))

        main(
            [
                "--env",
                str(tmp_path / "gateway.env"),
                "responder",
                "--banco",
                "BAI",
                "--recusar",
                "KXAB12C3",
            ]
        )
        assert "1 retorno(s) escrito(s)" in capsys.readouterr().out

        [ret] = [n for n in gateway.listar_retornos() if lote.lote_id in n]
        retorno = CSV_V1.ler_retorno(
            kixi.decifrar_e_verificar(gateway.descarregar(ret), c.banco.fingerprint), "BAI"
        )
        assert [r.estado for r in retorno.registos] == ["recusado", "executado", "executado"]
        gateway.marcar_processado(ret)
    finally:
        gateway.fechar()
        kixi.fechar()


def test_extrato_pela_linha_de_comandos(
    config: ConfigBanco, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`simulador extrato --movimentos-de-lotes` lê os lotes tratados e o gateway publica-o
    como `importar_extrato` (A2)."""
    c = chaves()
    # O contentor é partilhado: os lotes de outros testes repetem as referências.
    limpeza = AdaptadorSftp(config)
    try:
        sftp = limpeza._ligar()
        for pasta in ("/entrada/processados", "/saida"):
            for entrada in sftp.listdir_attr(pasta):
                if entrada.filename != "processados":
                    sftp.remove(f"{pasta}/{entrada.filename}")
    finally:
        limpeza.fechar()
    test_linha_de_comandos_do_simulador(config, tmp_path, capsys)  # deixa um lote tratado
    env = str(tmp_path / "gateway.env")
    main(
        [
            "--env",
            env,
            "extrato",
            "--banco",
            "BAI",
            "--data",
            "2026-12-04",
            "--saldo-inicial",
            "100",
            "--movimentos-de-lotes",
            "--excluir",
            "KXAB12C3",
            "--movimento",
            "KXTAXA01=-50",
        ]
    )
    assert "extrato EXT_BAI_20261204_" in capsys.readouterr().out

    kixi = novo_cofre(c.kixi, c.banco)
    enviadas: list[tuple[str, list[Any], str]] = []
    ctx = Contexto(
        chave_fila=CHAVE_FILA,
        arquivo=ArquivoMemoria(),
        pgp=kixi,
        bancos={
            "BAI": LigacaoBanco("BAI", CSV_V1, c.banco.fingerprint, lambda: AdaptadorSftp(config))
        },
        enviar_tarefa=lambda n, a, f: enviadas.append((n, a, f)),
        relogio=lambda: datetime.now(ZoneInfo("Africa/Luanda")),
    )
    try:
        mensagens = recolher_retornos(ctx, "BAI")
    finally:
        kixi.fechar()
    [extrato] = [m for m in mensagens if m["nome"].startswith("EXT_")]
    assert extrato["valido"], extrato["erro"]
    referencias = {m["referencia"] for m in extrato["movimentos"]}
    assert "KXAB12C3" not in referencias and "KXTAXA01" in referencias
    assert extrato["saldo_final"] == 100 + sum(m["valor"] for m in extrato["movimentos"])
    assert "kixi.liquidacao.importar_extrato" in {t for t, _, _ in enviadas}
