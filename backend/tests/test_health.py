from fastapi.testclient import TestClient


def test_health_check_returns_exact_ok_response(client: TestClient) -> None:
    """
    验证健康检查接口返回精确的 ok 响应。

    请求 GET /api/v1/health，断言状态码为 200、Content-Type 以
    application/json 开头，且 JSON 内容严格等于 {"status": "ok"}，
    用于锁定健康检查接口的最小响应契约。前置条件是 client 夹具已注入
    FastAPI 测试客户端。

    Args:
        client (TestClient): FastAPI 测试客户端夹具。

    Returns:
        None: 无返回值。
    """
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {"status": "ok"}


def test_health_check_is_documented_in_openapi(client: TestClient) -> None:
    """
    验证健康检查接口已正确记录在 OpenAPI 文档中。

    请求 /openapi.json，检查 /api/v1/health 的 GET 操作里 200 响应的
    application/json schema 引用 #/components/schemas/HealthResponse，
    并断言 HealthResponse 的 required 只包含 status，确保接口文档与响应模型一致。

    Args:
        client (TestClient): FastAPI 测试客户端夹具。

    Returns:
        None: 无返回值。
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
    验证 Swagger UI 交互文档页面可访问。

    请求 GET /docs，断言状态码为 200、Content-Type 以 text/html 开头，
    且页面文本包含 "Swagger UI"，确认交互式接口文档已启用并可正常返回页面。

    Args:
        client (TestClient): FastAPI 测试客户端夹具。

    Returns:
        None: 无返回值。
    """
    response = client.get("/docs")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Swagger UI" in response.text


def test_health_check_path_and_method_boundaries(client: TestClient) -> None:
    """
    验证健康检查接口的路径与请求方法边界。

    用 POST /api/v1/health 断言返回 405、用 GET /health 断言返回 404，
    确认健康检查只挂载在 /api/v1/health 且只接受 GET 方法，
    防止路由前缀或允许方法配置发生漂移。

    Args:
        client (TestClient): FastAPI 测试客户端夹具。

    Returns:
        None: 无返回值。
    """
    assert client.post("/api/v1/health").status_code == 405
    assert client.get("/health").status_code == 404


def test_health_check_attaches_request_id_header(client: TestClient) -> None:
    """
    验证每个 HTTP 响应都带有可用于日志关联的请求 ID。

    请求健康检查接口后读取 x-request-id 响应头，断言其存在、长度为 12，
    且全部字符都来自小写十六进制字符集 0123456789abcdef，
    确保请求 ID 中间件为响应附加了格式稳定的短标识。

    Args:
        client (TestClient): FastAPI 测试客户端夹具。

    Returns:
        None: 无返回值。
    """
    response = client.get("/api/v1/health")

    request_id = response.headers.get("x-request-id")
    assert request_id is not None
    assert len(request_id) == 12
    assert all(char in "0123456789abcdef" for char in request_id)
