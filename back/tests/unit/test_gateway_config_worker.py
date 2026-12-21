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


def test_formato_iso20022_com_conta_flg_e_bic() -> None:
    banco = carregar_config(
        _env(
            GATEWAY_BANCO_BAI_FORMATO="iso20022-v1",
            GATEWAY_BANCO_BAI_CONTA_FLG="ao06 0040 0000 1111 1111 1110 1",
            GATEWAY_BANCO_BAI_BIC="baipaolu",
        )
    ).bancos["BAI"]
    assert (banco.formato, banco.conta_flg, banco.bic) == (
        "iso20022-v1",
        "AO06004000001111111111101",
        "BAIPAOLU",
    )
    assert carregar_config(_env()).bancos["BAI"].conta_flg is None  # csv-v1 não precisa
    assert "AO06004000001111111111101" not in repr(banco)  # fora dos repr e dos logs (B2)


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
        ({"GATEWAY_BANCO_BAI_FORMATO": "iso20022-v1"}, "CONTA_FLG é obrigatória"),
        ({"GATEWAY_BANCO_BAI_CONTA_FLG": "0040-1111"}, "CONTA_FLG inválida"),
        ({"GATEWAY_BANCO_BAI_BIC": "BAI"}, "BIC inválido"),
        ({"GATEWAY_S3_SEGREDO": ""}, "GATEWAY_S3_SEGREDO"),
    ],
)
def test_config_invalida(alteracao: dict[str, str], mensagem: str) -> None:
    with pytest.raises(ErroConfiguracao, match=mensagem):
        carregar_config(_env(**alteracao))


def _producao(**extra: str) -> dict[str, str]:
    """Um ambiente de produção válido, para depois estragar um campo de cada vez."""
    valores = {
        "GATEWAY_AMBIENTE": "producao",
        "GATEWAY_CHAVE_FILA": base64.b64encode(os.urandom(32)).decode(),
        "GATEWAY_BANCO_BAI_CHAVE_SSH": "-----BEGIN OPENSSH-----",
        "GATEWAY_REDIS_URL": "redis://gateway:" + "Q" * 24 + "@redis:6379/0",
        "GATEWAY_S3_TLS": "true",
        "GATEWAY_S3_ACESSO": "gw-arquivo-acesso",
        "GATEWAY_S3_SEGREDO": "Zr8w2KqP4nVx7tY1mB6cH3sL",
    }
    return _env(**{**valores, **extra})


def test_producao_valida() -> None:
    config = carregar_config(_producao())
    assert config.ambiente == "producao" and config.s3.tls


def test_fora_de_dev_recusa_chave_de_exemplo_e_senha_sftp() -> None:
    with pytest.raises(ErroConfiguracao, match="exemplo"):
        carregar_config(_producao(GATEWAY_CHAVE_FILA=CHAVE_FILA_DEV))
    env = _producao()
    del env["GATEWAY_BANCO_BAI_CHAVE_SSH"]
    with pytest.raises(ErroConfiguracao, match="CHAVE_SSH"):
        carregar_config(env)


@pytest.mark.parametrize(
    ("alteracao", "mensagem"),
    [
        ({"GATEWAY_S3_TLS": "false"}, "GATEWAY_S3_TLS"),
        ({"GATEWAY_S3_ACESSO": "kixi"}, "GATEWAY_S3_ACESSO"),
        ({"GATEWAY_S3_ACESSO": "minioadmin"}, "GATEWAY_S3_ACESSO"),
        ({"GATEWAY_S3_SEGREDO": "kixi-dev-123"}, "GATEWAY_S3_SEGREDO"),
        ({"GATEWAY_S3_SEGREDO": "minioadmin"}, "GATEWAY_S3_SEGREDO"),
        ({"GATEWAY_S3_SEGREDO": "trocar-por-um-segredo-forte"}, "GATEWAY_S3_SEGREDO"),
        ({"GATEWAY_S3_SEGREDO": "curto-mas-aleatorio"}, "GATEWAY_S3_SEGREDO"),
        ({"GATEWAY_REDIS_URL": "redis://redis:6379/0"}, "GATEWAY_REDIS_URL"),
    ],
)
def test_l1_fora_de_dev_s3_com_tls_e_sem_credenciais_de_exemplo(
    alteracao: dict[str, str], mensagem: str
) -> None:
    with pytest.raises(ErroConfiguracao, match=mensagem):
        carregar_config(_producao(**alteracao))
    carregar_config(_env(**alteracao))  # em dev aceita-se (docker-compose)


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
    resposta = abrir(CHAVE_FILA, "registar_envio", args[0], lote.lote_id)
    assert resposta["ok"] is True and resposta["resultado"] == "enviado"


def test_m1_publicacao_repete_com_recuo(monkeypatch: pytest.MonkeyPatch) -> None:
    from kixi_bank_gateway import worker

    chamadas: list[dict[str, Any]] = []
    monkeypatch.setattr(
        worker.celery_app, "send_task", lambda nome, **kw: chamadas.append({"nome": nome, **kw})
    )
    worker._enviar_tarefa("kixi.liquidacao.importar_retorno", ["envelope"], "kixi")
    [chamada] = chamadas
    assert chamada["queue"] == "kixi" and chamada["retry"] is True
    politica = chamada["retry_policy"]
    assert politica["max_retries"] >= 3 and politica["interval_step"] > 0


def test_m1_recolha_tem_autoretry_com_backoff() -> None:
    from kombu.exceptions import OperationalError

    from kixi_bank_gateway import worker

    tarefa = worker.recolher_retornos
    assert OperationalError in tarefa.autoretry_for
    assert tarefa.retry_backoff and tarefa.max_retries >= 3


def test_m1_cli_reprocessar(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from kixi_bank_gateway import cli, servico, worker

    pedidos: list[dict[str, Any]] = []

    def reprocessar_falso(ctx: object, **kw: Any) -> dict[str, Any]:
        pedidos.append(kw)
        return {
            "tarefa": "kixi.liquidacao.importar_retorno",
            "sha256": "ab",
            "valido": True,
            "caminho_objeto": "retorno/BAI/2026/12/R",
            "erro": None,
            "registos": [{"referencia": "KX1"}],
        }

    monkeypatch.setattr(worker, "contexto", lambda: object())
    monkeypatch.setattr(cli, "reprocessar", reprocessar_falso)
    cli.main(["reprocessar", "--sha256", "ab"])
    assert pedidos == [{"resumo": "ab", "caminho": None}]
    saida = capsys.readouterr().out
    assert '"tarefa": "kixi.liquidacao.importar_retorno"' in saida and "KX1" not in saida
    assert servico.reprocessar is not None

    def inexistente(ctx: object, **kw: Any) -> dict[str, Any]:
        raise ValueError("sha256 desconhecido no arquivo")

    monkeypatch.setattr(cli, "reprocessar", inexistente)
    with pytest.raises(SystemExit, match="desconhecido"):
        cli.main(["reprocessar", "--caminho", "retorno/BAI/2026/12/X"])
