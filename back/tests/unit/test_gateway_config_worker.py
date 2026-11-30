"""Configuração do ambiente, arquivo em memória e a casca Celery do gateway."""

from __future__ import annotations

import base64
import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from gateway_apoio import CHAVE_FILA, lote_exemplo, mensagem_lote
from kixi_bank_gateway.adaptadores import (
    AdaptadorMemoria,
    AdaptadorSftp,
    chave_host_de_texto,
    nome_valido,
)
from kixi_bank_gateway.arquivo import ArquivoMemoria, ObjetoJaExiste, chave_objeto, reter_ate
from kixi_bank_gateway.config import CHAVE_FILA_DEV, ErroConfiguracao, carregar_config
from kixi_bank_gateway.envelope import abrir, selar
from kixi_bank_gateway.formato import CSV_V1

# Chave de host Ed25519 de exemplo (formato OpenSSH), só para testar o parser.
CHAVE_HOST = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
FP = "A" * 40


def _env(**extra: str) -> dict[str, str]:
    env = {
        "GATEWAY_AMBIENTE": "dev",
        "GATEWAY_CHAVE_FILA": CHAVE_FILA_DEV,
        "GATEWAY_BANCOS": "BAI",
        "GATEWAY_PGP_CHAVE_KIXI": "-----BEGIN PGP PRIVATE KEY BLOCK-----",
        "GATEWAY_PGP_FINGERPRINT_KIXI": "b" * 40,
        "GATEWAY_S3_ACESSO": "acesso",
        "GATEWAY_S3_SEGREDO": "segredo-s3",
        "GATEWAY_BANCO_BAI_HOST": "sftp-banco",
        "GATEWAY_BANCO_BAI_UTILIZADOR": "banco",
        "GATEWAY_BANCO_BAI_SENHA": "banco",
        "GATEWAY_BANCO_BAI_CHAVE_HOST": CHAVE_HOST,
        "GATEWAY_BANCO_BAI_PGP_CHAVE_PUBLICA": "-----BEGIN PGP PUBLIC KEY BLOCK-----",
        "GATEWAY_BANCO_BAI_PGP_FINGERPRINT": " ".join([FP[i : i + 4] for i in range(0, 40, 4)]),
    }
    env.update(extra)
    return env


def test_config_de_dev() -> None:
    config = carregar_config(_env())
    banco = config.bancos["BAI"]
    assert (banco.porta, banco.pasta_envio, banco.pasta_retorno) == (22, "/entrada", "/saida")
    assert banco.pgp_fingerprint == FP  # espaços removidos
    assert config.pgp_fingerprint_kixi == "B" * 40
    assert config.retornos_segundos == 300


def test_repr_sem_segredos() -> None:
    texto = repr(carregar_config(_env(GATEWAY_BANCO_BAI_SENHA="senha-secreta")))
    for segredo in ("senha-secreta", "segredo-s3", "PRIVATE KEY", CHAVE_FILA_DEV):
        assert segredo not in texto


def test_chaves_em_ficheiro(tmp_path: Path) -> None:
    ficheiro = tmp_path / "kixi.asc"
    ficheiro.write_text("-----BEGIN PGP PRIVATE KEY BLOCK-----\nxyz\n", encoding="utf-8")
    env = _env(GATEWAY_PGP_CHAVE_KIXI_FICHEIRO=str(ficheiro))
    del env["GATEWAY_PGP_CHAVE_KIXI"]
    assert carregar_config(env).pgp_chave_kixi.endswith("xyz\n")


@pytest.mark.parametrize(
    ("alteracao", "mensagem"),
    [
        ({"GATEWAY_AMBIENTE": ""}, "GATEWAY_AMBIENTE"),
        ({"GATEWAY_BANCOS": ""}, "GATEWAY_BANCOS"),
        ({"GATEWAY_BANCOS": "BAI,b-1"}, "GATEWAY_BANCOS"),
        ({"GATEWAY_BANCO_BAI_CHAVE_HOST": ""}, "CHAVE_HOST"),
        ({"GATEWAY_BANCO_BAI_PGP_FINGERPRINT": "1234"}, "FINGERPRINT"),
        ({"GATEWAY_BANCO_BAI_SENHA": ""}, "CHAVE_SSH"),
        ({"GATEWAY_BANCO_BAI_PORTA": "x"}, "PORTA"),
        ({"GATEWAY_BANCO_BAI_PASTA_ENVIO": "../etc"}, "PASTA_ENVIO"),
        ({"GATEWAY_BANCO_BAI_FORMATO": "posicional"}, "FORMATO"),
        ({"GATEWAY_S3_SEGREDO": ""}, "GATEWAY_S3_SEGREDO"),
    ],
)
def test_config_invalida(alteracao: dict[str, str], mensagem: str) -> None:
    with pytest.raises(ErroConfiguracao, match=mensagem):
        carregar_config(_env(**alteracao))


def test_fora_de_dev_recusa_chave_de_exemplo_e_senha_sftp() -> None:
    with pytest.raises(ErroConfiguracao, match="exemplo"):
        carregar_config(_env(GATEWAY_AMBIENTE="producao"))
    chave = base64.b64encode(os.urandom(32)).decode()
    with pytest.raises(ErroConfiguracao, match="CHAVE_SSH"):
        carregar_config(_env(GATEWAY_AMBIENTE="producao", GATEWAY_CHAVE_FILA=chave))
    config = carregar_config(
        _env(
            GATEWAY_AMBIENTE="staging",
            GATEWAY_CHAVE_FILA=chave,
            GATEWAY_BANCO_BAI_CHAVE_SSH="-----BEGIN OPENSSH-----",
        )
    )
    assert config.ambiente == "staging"


# --- adaptadores --------------------------------------------------------------------------------


def test_chave_host_aceita_linha_de_known_hosts() -> None:
    a = chave_host_de_texto(CHAVE_HOST)
    b = chave_host_de_texto(f"[sftp-banco]:2222 {CHAVE_HOST}")
    assert a.asbytes() == b.asbytes() and a.get_name() == "ssh-ed25519"
    with pytest.raises(ValueError):
        chave_host_de_texto("ssh-ed25519 nao-e-base64!!")


def test_adaptador_sftp_exige_chave_de_host_valida() -> None:
    config = carregar_config(_env()).bancos["BAI"]
    AdaptadorSftp(config)  # não liga no construtor
    from dataclasses import replace

    with pytest.raises(ValueError):
        AdaptadorSftp(replace(config, chave_host="lixo"))


@pytest.mark.parametrize(
    ("nome", "valido"),
    [
        ("RET_1.csv.pgp", True),
        ("../x", False),
        (".oculto", False),
        ("a/b", False),
        ("x.part", False),
        ("ç.csv", False),
        ("a" * 129, False),
    ],
)
def test_nomes_de_ficheiro(nome: str, valido: bool) -> None:
    assert nome_valido(nome) is valido


def test_adaptador_memoria_ignora_nomes_perigosos() -> None:
    a = AdaptadorMemoria("BAI")
    a.colocar_retorno("../fora", b"x")
    a.colocar_retorno("RET_1.csv.pgp", b"y")
    assert a.listar_retornos() == ["RET_1.csv.pgp"]


# --- arquivo ------------------------------------------------------------------------------------


def test_chave_do_objeto() -> None:
    assert chave_objeto("envio", "BAI", date(2026, 12, 4), "X.pgp") == "envio/BAI/2026/12/X.pgp"
    for args in (("outro", "BAI"), ("envio", "../B"), ("envio", "BAI", "a/b")):
        with pytest.raises(ValueError):
            chave_objeto(args[0], args[1], date(2026, 1, 1), args[2] if len(args) > 2 else "x")  # type: ignore[arg-type]


def test_retencao_de_10_anos() -> None:
    assert reter_ate(datetime(2026, 12, 4, tzinfo=UTC)) == datetime(2036, 12, 4, tzinfo=UTC)
    assert reter_ate(datetime(2028, 2, 29, tzinfo=UTC)) == datetime(2038, 2, 28, tzinfo=UTC)


def test_arquivo_e_de_escrita_unica() -> None:
    arquivo = ArquivoMemoria()
    arquivo.guardar("a", b"1")
    arquivo.guardar("a", b"1")  # o mesmo conteúdo: nada muda
    with pytest.raises(ObjetoJaExiste):
        arquivo.guardar("a", b"2")
    assert arquivo.ler("a") == b"1" and arquivo.ler("b") is None


# --- worker (casca Celery) ----------------------------------------------------------------------


def test_beat_por_banco_configurado() -> None:
    from kixi_bank_gateway.worker import agenda_retornos

    agenda = agenda_retornos({"GATEWAY_BANCOS": "BAI, BFA"})
    assert set(agenda) == {"recolher-retornos-BAI", "recolher-retornos-BFA"}
    entrada = agenda["recolher-retornos-BFA"]
    assert entrada["task"] == "gateway.recolher_retornos" and entrada["args"] == ("BFA",)
    assert entrada["schedule"] == 300.0 and entrada["options"] == {"queue": "gateway"}


def test_worker_so_aceita_json_e_regista_as_tarefas() -> None:
    from kixi_bank_gateway.worker import celery_app

    assert celery_app.conf.accept_content == ["json"]
    assert {"gateway.enviar_lote", "gateway.recolher_retornos"} <= set(celery_app.tasks)


def test_tarefa_enviar_lote_e_so_uma_casca(monkeypatch: pytest.MonkeyPatch) -> None:
    from kixi_bank_gateway import worker
    from kixi_bank_gateway.servico import Contexto, LigacaoBanco

    adaptador = AdaptadorMemoria("BAI")
    enviadas: list[tuple[str, list[Any], str]] = []

    class PgpEco:
        def assinar_e_cifrar(self, conteudo: bytes, destinatario: str) -> bytes:
            return conteudo

        def decifrar_e_verificar(self, conteudo: bytes, assinante: str) -> bytes:
            return conteudo

    ctx = Contexto(
        CHAVE_FILA,
        ArquivoMemoria(),
        PgpEco(),
        {"BAI": LigacaoBanco("BAI", CSV_V1, FP, lambda: adaptador)},
        lambda n, a, f: enviadas.append((n, a, f)),
        lambda: datetime.now(UTC),
    )
    monkeypatch.setattr(worker, "contexto", lambda: ctx)
    lote = lote_exemplo()
    envelope = selar(CHAVE_FILA, "enviar_lote", lote.lote_id, mensagem_lote(lote))

    worker.enviar_lote.apply(args=[envelope]).get()

    [(nome, args, fila)] = enviadas
    assert (nome, fila) == ("kixi.liquidacao.registar_envio", "kixi")
    assert abrir(CHAVE_FILA, "registar_envio", args[0], lote.lote_id)["ok"] is True
