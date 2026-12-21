# Climate Vis Agent

古气候数据分析可视化平台。当前阶段为 B0：FastAPI 最小后端骨架。

## 当前范围

- Python 3.12 环境配置与依赖声明
- FastAPI 最小应用
- `GET /api/v1/health` 健康检查
- pytest + FastAPI `TestClient` 接口测试

尚未包含前端、Agent、数据库或科学分析功能。

## 环境准备

需要 Python 3.12 和 [uv](https://docs.astral.sh/uv/)。在 `backend/` 目录执行：

```bash
uv sync
```

该命令读取 `pyproject.toml` 和 `.python-version`，创建 `backend/.venv` 并安装运行时与开发测试依赖，同时生成 `uv.lock`。`.venv` 不提交到 Git，生成的锁文件应提交。

## 启动 API

```bash
cd backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

启动后可访问：

- 健康检查：`http://127.0.0.1:8000/api/v1/health`
- Swagger 文档：`http://127.0.0.1:8000/docs`
- OpenAPI 描述：`http://127.0.0.1:8000/openapi.json`

健康检查成功时返回 HTTP 200：

```json
{
  "status": "ok"
}
```

## 运行测试

```bash
cd backend
uv run pytest -q
```
