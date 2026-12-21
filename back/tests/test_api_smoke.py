from fastapi import FastAPI
from fastapi.testclient import TestClient

from kixi.core.errors import registar_handlers
from kixi.core.redis_cliente import get_redis
from kixi.core.security import Papel, chave_sessao_revogada, emitir_token_acesso
from kixi.main import create_app


class RedisFalso:
    """Só o que a autenticação usa: saber se a sessão do token foi revogada."""

    def __init__(self) -> None:
        self.chaves: set[str] = set()

    async def exists(self, *chaves: str) -> int:
        return sum(chave in self.chaves for chave in chaves)


redis_falso = RedisFalso()
app = create_app()
app.dependency_overrides[get_redis] = lambda: redis_falso
client = TestClient(app)


def _capacidade(token: str) -> int:
    """Um endpoint protegido (a pesquisa na auditoria ainda é 501): 401 se o token não
    serve."""
    return client.get(
        "/api/v1/admin/auditoria", headers={"Authorization": f"Bearer {token}"}
    ).status_code


def test_health() -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["estado"] == "ok"


def test_endpoint_protegido_exige_token() -> None:
    assert client.get("/api/v1/me").status_code == 401


def test_endpoint_por_implementar_devolve_problem_json() -> None:
    # Já não há rotas por implementar no MVP; o tratador continua para as que vierem.
    pequena = FastAPI()
    registar_handlers(pequena)

    @pequena.get("/por-fazer")
    async def por_fazer() -> None:
        raise NotImplementedError

    r = TestClient(pequena).get("/por-fazer")
    assert r.status_code == 501
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "por_implementar"


def test_openapi_lista_os_modulos() -> None:
    caminhos = client.get("/openapi.json").json()["paths"]
    for esperado in (
        "/api/v1/kixikilas",
        "/api/v1/admin/lotes/{lote_id}/aprovar",
        "/api/v1/me/capacidade",
        "/api/v1/admin/razao/balancete",
        "/api/v1/me/carteira",
        "/api/v1/me/movimentos",
        "/api/v1/me/notificacoes",
        "/api/v1/me/notificacoes/preferencias",
        "/api/v1/me/dispositivos",
    ):
        assert esperado in caminhos


def test_openapi_sem_rendimento_nem_desempenho() -> None:
    """Regra 9 (posicionamento): poupança coletiva rotativa, não investimento. Nenhum
    caminho, esquema ou descrição do contrato fala de "rendimento" ou "desempenho"."""
    contrato = client.get("/openapi.json").text.lower()
    for termo in ("rendimento", "desempenho", "rentabilidade", "juro"):
        assert termo not in contrato, termo


def test_token_de_outro_tipo_nao_serve_de_acesso() -> None:
    import jwt

    from kixi.config import get_settings

    falso = jwt.encode(
        {"sub": "x", "typ": "refresh", "papel": "participante", "iat": 1, "exp": 4102444800},
        get_settings().jwt_segredo.get_secret_value(),
        algorithm="HS256",
    )
    assert _capacidade(falso) == 401


def test_token_sem_sessao_ou_de_sessao_revogada_e_recusado() -> None:
    sem_sessao = emitir_token_acesso("0193-u", Papel.KIXI_COMPLIANCE)
    assert _capacidade(sem_sessao) == 401
    revogado = emitir_token_acesso("0193-u", Papel.KIXI_COMPLIANCE, sessao_id="s-revogada")
    redis_falso.chaves.add(chave_sessao_revogada("s-revogada"))
    assert _capacidade(revogado) == 401


def test_token_de_outro_emissor_e_recusado() -> None:
    import jwt

    from kixi.config import get_settings

    agora = 1_900_000_000
    falso = jwt.encode(
        {
            "sub": "x",
            "typ": "acesso",
            "papel": "kixi_financeiro",
            "sid": "s",
            "iss": "outro",
            "aud": "kixi",
            "iat": agora,
            "exp": 4102444800,
        },
        get_settings().jwt_segredo.get_secret_value(),
        algorithm="HS256",
    )
    assert _capacidade(falso) == 401
