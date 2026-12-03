"""Contexto do pedido para a auditoria (RF-BKO-06) e id de correlação (RNF-14)."""

import json
import logging
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kixi.core.contexto import MiddlewareContexto, contexto_atual, em_contexto
from kixi.core.registos import FiltroContexto, FormatadorJson, configurar_registos
from kixi.core.security import Papel, emitir_token_acesso, utilizador_atual
from kixi.main import create_app


class RedisFalso:
    async def exists(self, *chaves: str) -> int:
        return 0


client = TestClient(create_app())


def _app_eco() -> FastAPI:
    """Uma app mínima que devolve o contexto que o middleware abriu."""
    app = FastAPI()
    app.add_middleware(MiddlewareContexto)

    @app.get("/eco")
    async def eco() -> dict[str, str | None]:
        contexto = contexto_atual()
        assert contexto is not None
        return {
            "id_correlacao": contexto.id_correlacao,
            "id_correlacao_cliente": contexto.id_correlacao_cliente,
        }

    return app


eco = TestClient(_app_eco())


def _uuid7(texto: str) -> bool:
    return uuid.UUID(texto).version == 7 and len(texto) == 36


def test_id_de_correlacao_do_cliente_nao_e_ecoado() -> None:
    # Revisão de segurança S0, passo 2: o id de correlação é sempre do servidor.
    r = client.get("/health", headers={"X-Request-ID": "pedido-abc-123"})
    assert r.headers["x-request-id"] != "pedido-abc-123"
    assert _uuid7(r.headers["x-request-id"])


def test_id_do_cliente_fica_a_parte_no_contexto() -> None:
    r = eco.get("/eco", headers={"X-Request-ID": "pedido-abc-123"})
    corpo = r.json()
    assert corpo["id_correlacao_cliente"] == "pedido-abc-123"
    assert corpo["id_correlacao"] == r.headers["x-request-id"]
    assert _uuid7(corpo["id_correlacao"])


@pytest.mark.parametrize("enviado", ["<script>", "curto", "a" * 65, "id com espacos"])
def test_id_do_cliente_invalido_e_ignorado(enviado: str) -> None:
    r = eco.get("/eco", headers={"X-Request-ID": enviado})
    assert r.json()["id_correlacao_cliente"] is None
    assert _uuid7(r.headers["x-request-id"])


def test_sem_id_de_correlacao_gera_um() -> None:
    r = eco.get("/eco")
    assert r.json()["id_correlacao_cliente"] is None
    assert _uuid7(r.headers["x-request-id"])


def test_dois_pedidos_com_o_mesmo_id_do_cliente_tem_ids_diferentes() -> None:
    cab = {"X-Request-ID": "colisao-0001"}
    assert (
        eco.get("/eco", headers=cab).headers["x-request-id"]
        != eco.get("/eco", headers=cab).headers["x-request-id"]
    )


def test_em_contexto_valida_o_id_do_cliente() -> None:
    with em_contexto("anonimo", id_correlacao_cliente="<script>") as contexto:
        assert contexto.id_correlacao_cliente is None
    with em_contexto("anonimo", id_correlacao_cliente="cliente-123") as contexto:
        assert contexto.id_correlacao_cliente == "cliente-123"
        assert _uuid7(contexto.id_correlacao)


# --- Logs estruturados: os dois ids (core/registos.py) -------------------------------------


def test_logs_levam_os_dois_ids(caplog: pytest.LogCaptureFixture) -> None:
    configurar_registos()
    with caplog.at_level(logging.DEBUG, logger="kixi.pedidos"):
        r = eco.get("/eco", headers={"X-Request-ID": "pedido-log-0001"})
    [registo] = [x for x in caplog.records if x.name == "kixi.pedidos"]
    assert registo.id_correlacao == r.headers["x-request-id"]  # type: ignore[attr-defined]
    assert registo.id_correlacao_cliente == "pedido-log-0001"  # type: ignore[attr-defined]


def test_sem_id_do_cliente_nao_regista_a_ligacao(caplog: pytest.LogCaptureFixture) -> None:
    configurar_registos()
    with caplog.at_level(logging.DEBUG, logger="kixi.pedidos"):
        eco.get("/eco")
    assert not [x for x in caplog.records if x.name == "kixi.pedidos"]


def test_formatador_json() -> None:
    registo = logging.makeLogRecord(
        {"name": "kixi.teste", "levelname": "INFO", "msg": "olá %s", "args": ("mundo",)}
    )
    registo.canal = "sms"
    with em_contexto("job:teste", id_correlacao_cliente="cliente-999") as contexto:
        assert FiltroContexto().filter(registo)
    linha = json.loads(FormatadorJson().format(registo))
    assert linha["mensagem"] == "olá mundo"
    assert linha["nivel"] == "INFO" and linha["logger"] == "kixi.teste"
    assert linha["id_correlacao"] == contexto.id_correlacao
    assert linha["id_correlacao_cliente"] == "cliente-999"
    assert linha["canal"] == "sms"  # os `extra`


def test_formatador_json_fora_de_contexto_e_com_excecao() -> None:
    try:
        raise ValueError("falhou")
    except ValueError:
        import sys

        registo = logging.makeLogRecord({"msg": "erro", "exc_info": sys.exc_info()})
    FiltroContexto().filter(registo)
    linha = json.loads(FormatadorJson().format(registo))
    assert linha["id_correlacao"] is None and linha["id_correlacao_cliente"] is None
    assert "ValueError: falhou" in linha["excecao"]


def test_configurar_registos_e_idempotente(capsys: pytest.CaptureFixture[str]) -> None:
    configurar_registos()
    configurar_registos()
    raiz = logging.getLogger("kixi")
    assert sum(1 for h in raiz.handlers if type(h).__name__ == "_SaidaErro") == 1
    logging.getLogger("kixi.teste").warning("uma só linha")
    linhas = [x for x in capsys.readouterr().err.splitlines() if "uma só linha" in x]
    assert len(linhas) == 1
    assert json.loads(linhas[0])["nivel"] == "WARNING"


def test_ip_invalido_fica_vazio() -> None:
    with em_contexto("anonimo", "testclient") as contexto:
        assert contexto.ip is None


def test_contexto_termina_com_o_bloco() -> None:
    with em_contexto("job:teste"):
        assert contexto_atual() is not None
    assert contexto_atual() is None


async def test_autenticacao_define_o_ator_sem_dados_pessoais() -> None:
    token = emitir_token_acesso("0193-op", Papel.KIXI_COMPLIANCE, sessao_id="s-1")
    with em_contexto("anonimo") as contexto:
        await utilizador_atual(token, RedisFalso())  # type: ignore[arg-type]
        assert contexto.ator == "kixi_compliance:0193-op"


def test_worker_regista_em_json_sem_duplicar_no_root() -> None:
    import logging

    from kixi.core.registos import _SaidaErro
    from kixi.workers.celery_app import _registos_json

    logger = logging.getLogger("kixi")
    handlers, propaga = list(logger.handlers), logger.propagate
    try:
        _registos_json()
        _registos_json()
        assert logger.propagate is False
        assert sum(isinstance(h, _SaidaErro) for h in logger.handlers) == 1
    finally:
        logger.handlers[:] = handlers
        logger.propagate = propaga
