# Climate Vis Agent

古气候数据分析可视化平台。当前包含 B0 后端骨架与 NetCDF 元数据读取接口。

## 当前范围

- Python 3.12 环境配置与依赖声明
- FastAPI 最小应用
- `GET /api/v1/health` 健康检查
- `POST /api/v1/datasets/inspect` 上传 NetCDF 文件并返回元数据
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
- NetCDF 元数据接口：`POST http://127.0.0.1:8000/api/v1/datasets/inspect`
- Swagger 文档：`http://127.0.0.1:8000/docs`
- OpenAPI 描述：`http://127.0.0.1:8000/openapi.json`

健康检查成功时返回 HTTP 200：

```json
{
  "status": "ok"
}
```

## 读取 NetCDF 元数据

接口使用 `multipart/form-data`，上传字段名为 `file`，支持 `.nc`、`.nc4` 和 `.cdf` 后缀。后端使用 `xarray.open_dataset(..., engine="netcdf4")` 只读打开上传的临时文件，抽取元数据后关闭文件并清理临时目录，不保存上传文件。

```bash
curl -F "file=@sample_climate.nc" \
  http://127.0.0.1:8000/api/v1/datasets/inspect
```

成功时返回 HTTP 200：

```json
{
  "filename": "sample_climate.nc",
  "dimensions": {"time": 2, "lat": 2},
  "variables": [
    {
      "name": "temperature",
      "dimensions": ["time", "lat"],
      "shape": [2, 2],
      "dtype": "float32",
      "attributes": {"units": "K"}
    }
  ],
  "coordinates": [],
  "attributes": {"title": "Demo"}
}
```

`variables` 只包含数据变量，维度坐标和其他坐标列在 `coordinates` 中。属性值会转换为 JSON 安全的值。参数校验失败、类型不支持或文件不可读时返回 HTTP 422，错误响应格式为 `{"error": {"code": "...", "message": "...", "details": {...}}}`。

## 运行测试

```bash
cd backend
uv run pytest -q
```
