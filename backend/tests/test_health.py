from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def test_health_check_returns_exact_ok_response(client: TestClient) -> None:
    """
    健康检查接口/api/v1/health是否返回正确结果
    """
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {"status": "ok"}


def test_health_check_is_documented_in_openapi(client: TestClient) -> None:
    """
    健康检查接口是否正确记录在 OpenAPI 文档中
    """
    response = client.get("/openapi.json")

    assert response.status_code == 200
    operation = response.json()["paths"]["/api/v1/health"]["get"]
    response_schema = operation["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert response_schema == {"$ref": "#/components/schemas/HealthResponse"}

    schemas = response.json()["components"]["schemas"]
    assert schemas["HealthResponse"]["required"] == ["status"]


def test_swagger_ui_is_available(client: TestClient) -> None:
    """
    Swagger UI 是否可用
    """
    response = client.get("/docs")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Swagger UI" in response.text


def test_health_check_path_and_method_boundaries(client: TestClient) -> None:
    """
    路由和请求方法边界测试，确保健康检查接口只允许 GET 请求，并且路径正确
    """
    assert client.post("/api/v1/health").status_code == 405
    assert client.get("/health").status_code == 404


def test_health_check_attaches_request_id_header(client: TestClient) -> None:
    """每个 HTTP 响应都应带有用于日志关联的 X-Request-ID。"""
    response = client.get("/api/v1/health")

    request_id = response.headers.get("x-request-id")
    assert request_id is not None
    assert len(request_id) == 12
    assert all(char in "0123456789abcdef" for char in request_id)
