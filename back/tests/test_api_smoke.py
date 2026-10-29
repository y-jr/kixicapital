from fastapi.testclient import TestClient

from kixi.main import create_app

client = TestClient(create_app())


def test_health() -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["estado"] == "ok"


def test_endpoint_protegido_exige_token() -> None:
    assert client.get("/api/v1/me").status_code == 401


def test_endpoint_por_implementar_devolve_problem_json() -> None:
    r = client.post("/api/v1/auth/recuperar", json={"identificador": "923000000"})
    assert r.status_code == 501
    assert r.headers["content-type"].startswith("application/problem+json")


def test_openapi_lista_os_modulos() -> None:
    caminhos = client.get("/openapi.json").json()["paths"]
    for esperado in ("/api/v1/kixikilas", "/api/v1/admin/lotes/{lote_id}/aprovar",
                     "/api/v1/me/capacidade", "/api/v1/admin/razao/balancete"):
        assert esperado in caminhos
