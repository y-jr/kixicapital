"""Contexto do pedido para a auditoria (RF-BKO-06) e id de correlação (RNF-14)."""

from fastapi.testclient import TestClient

from kixi.core.contexto import contexto_atual, em_contexto
from kixi.core.security import Papel, emitir_token_acesso, utilizador_atual
from kixi.main import create_app


class RedisFalso:
    async def exists(self, *chaves: str) -> int:
        return 0


client = TestClient(create_app())


def test_id_de_correlacao_recebido_e_devolvido() -> None:
    r = client.get("/health", headers={"X-Request-ID": "pedido-abc-123"})
    assert r.headers["x-request-id"] == "pedido-abc-123"


def test_id_de_correlacao_invalido_e_substituido() -> None:
    r = client.get("/health", headers={"X-Request-ID": "<script>"})
    assert r.headers["x-request-id"] != "<script>"
    assert len(r.headers["x-request-id"]) == 36  # UUIDv7 gerado


def test_sem_id_de_correlacao_gera_um() -> None:
    assert len(client.get("/health").headers["x-request-id"]) == 36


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
