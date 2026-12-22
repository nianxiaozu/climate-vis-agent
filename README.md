# Climate Vis Agent

古气候数据分析可视化平台。当前包含 B0 后端骨架与 NetCDF 上传、下载、元数据读取接口。

## 当前范围

- Python 3.12 环境配置与依赖声明
- FastAPI 最小应用
- `GET /api/v1/health` 健康检查
- `POST /api/v1/datasets/upload` 上传并保存 NetCDF 文件
- `GET /api/v1/datasets/download/{dataset_id}` 下载原始 NetCDF 文件
- `GET /api/v1/datasets/{dataset_id}` 返回元数据并按需缓存 DataNode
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
- NetCDF 上传接口：`POST http://127.0.0.1:8000/api/v1/datasets/upload`
- NetCDF 下载接口：`GET http://127.0.0.1:8000/api/v1/datasets/download/{dataset_id}`
- NetCDF 元数据接口：`GET http://127.0.0.1:8000/api/v1/datasets/{dataset_id}`
- Swagger 文档：`http://127.0.0.1:8000/docs`
- OpenAPI 描述：`http://127.0.0.1:8000/openapi.json`

健康检查成功时返回 HTTP 200：

```json
{
  "status": "ok"
}
```

## NetCDF 上传、下载与元数据读取

上传接口使用 `multipart/form-data`，上传字段名为 `file`，支持 `.nc`、`.nc4` 和 `.cdf` 后缀。上传时只检查后缀并保存文件，不解析内容；每次上传生成新的 UUID 作为 `dataset_id`，原始文件保存在 `backend/data/update/{dataset_id}/` 中。

```bash
curl -F "file=@sample_climate.nc" \
  http://127.0.0.1:8000/api/v1/datasets/upload
```

成功时返回 HTTP 201：

```json
{
  "dataset_id": "6fb79df6195c4d58a90c26d20939f0bd",
  "filename": "sample_climate.nc"
}
```

首次调用元数据接口时，后端使用 `xarray.open_dataset(..., engine="netcdf4")` 读取 `data/update` 中的原始文件，把 `xr.Dataset` 放入 `easyclimate.DataNode`，保存到 `backend/data/output/{dataset_id}/`（包含 `metadata.json` 和 `dataset.zarr`），然后返回元数据。再次调用时如果该 DataNode 存在，则直接使用 `open_datanode` 读取缓存，不依赖 `data/update` 中的原始文件。

```bash
curl http://127.0.0.1:8000/api/v1/datasets/<dataset_id>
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

下载接口返回 `data/update` 中保存的原始文件：

```bash
curl -o downloaded.nc \
  http://127.0.0.1:8000/api/v1/datasets/download/<dataset_id>
```

`variables` 只包含数据变量，维度坐标和其他坐标列在 `coordinates` 中。属性值会转换为 JSON 安全的值。错误响应格式为 `{"error": {"code": "...", "message": "...", "details": {...}}}`：数据集不存在返回 HTTP 404，文件不可读返回 HTTP 422，DataNode 缓存损坏返回 HTTP 500。上传后的 NetCDF 数据和 DataNode 缓存都是本地运行产物，不提交到 Git；`data/update/.gitkeep` 与 `data/output/.gitkeep` 用于保留目录。

## 运行测试

```bash
cd backend
uv run pytest -v
```
