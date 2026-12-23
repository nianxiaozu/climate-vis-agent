# Cliemt Vis Agent

古气候数据分析可视化平台。当前包含 FastAPI 后端与一个最小 React 数据工作台，可完成 NetCDF 上传、下载、数据集结构查看以及单变量数据切片/气候态/区域平均计算。

## 当前范围

- Python 3.12 环境配置与依赖声明
- FastAPI 最小应用
- `GET /api/v1/health` 健康检查
- `POST /api/v1/datasets/upload` 上传并保存 NetCDF 文件
- `GET /api/v1/datasets/download/{dataset_id}` 下载原始 NetCDF 文件
- `GET /api/v1/datasets/{dataset_id}` 返回元数据并按需缓存 DataNode
- `POST /api/v1/datasets/{dataset_id}/variable-data` 返回单个变量的真实数据切片（可选维度平均）
- `POST /api/v1/datasets/{dataset_id}/climatology` 返回时间平均气候态空间场
- `POST /api/v1/datasets/{dataset_id}/regional-mean` 返回空间平均时间序列与全场平均标量
- pytest + FastAPI `TestClient` 接口测试
- `/workspace` 前端工作台：上传 NetCDF、查看维度/变量/坐标/属性、下载原文件
- Vitest + Testing Library 前端测试

`/chat` 已建立独立的页面骨架，但 Agent 工作流尚未接入。ECharts 依赖已加入，目前只预留图表区域，不展示示例图或分析结果；其他分析入口在 Feature Registry 中标记为“计划中”。

## 后端环境准备

需要 Python 3.12 和 [uv](https://docs.astral.sh/uv/)。在 `backend/` 目录执行：

```bash
uv sync
```

该命令读取 `pyproject.toml` 和 `.python-version`，创建 `backend/.venv` 并安装运行时与开发测试依赖，同时生成 `uv.lock`。`.venv` 不提交到 Git，生成的锁文件应提交。

## 启动后端 API

```bash
cd backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

启动后可访问：

- 健康检查：`http://127.0.0.1:8000/api/v1/health`
- NetCDF 文件列表接口：`GET http://127.0.0.1:8000/api/v1/datasets/datalist`
- NetCDF 上传接口：`POST http://127.0.0.1:8000/api/v1/datasets/upload`
- NetCDF 下载接口：`GET http://127.0.0.1:8000/api/v1/datasets/download/{dataset_id}`
- 删除数据集接口：`DELETE http://127.0.0.1:8000/api/v1/datasets/delete/{dataset_id}`
- NetCDF 元数据接口：`GET http://127.0.0.1:8000/api/v1/datasets/{dataset_id}`
- 变量切片接口：`POST http://127.0.0.1:8000/api/v1/datasets/{dataset_id}/variable-data`
- 气候态接口：`POST http://127.0.0.1:8000/api/v1/datasets/{dataset_id}/climatology`
- 区域平均接口：`POST http://127.0.0.1:8000/api/v1/datasets/{dataset_id}/regional-mean`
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

列出 `data/update` 中当前有效的已上传文件：

```bash
curl http://127.0.0.1:8000/api/v1/datasets/datalist
```

成功时返回 HTTP 200：

```json
[
  {
    "dataset_id": "6fb79df6195c4d58a90c26d20939f0bd",
    "filename": "sample_climate.nc"
  }
]
```

列表只包含 `dataset_id` 合法且目录中恰好有一个文件的条目，并按 `dataset_id` 排序；`data/update` 不存在时返回空数组，`.gitkeep`、空目录和异常目录会被忽略。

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

删除数据集会同时删除 `data/update/{dataset_id}` 的原始文件和 `data/output/{dataset_id}` 的 DataNode 缓存，成功返回 HTTP 204，不存在时返回 HTTP 404：

```bash
curl -X DELETE http://127.0.0.1:8000/api/v1/datasets/delete/<dataset_id>
```

`variables` 只包含数据变量，维度坐标和其他坐标列在 `coordinates` 中。属性值会转换为 JSON 安全的值。错误响应格式为 `{"error": {"code": "...", "message": "...", "details": {...}}}`：数据集不存在返回 HTTP 404，文件不可读返回 HTTP 422，DataNode 缓存损坏返回 HTTP 500。上传后的 NetCDF 数据和 DataNode 缓存都是本地运行产物，不提交到 Git；`data/update/.gitkeep` 与 `data/output/.gitkeep` 用于保留目录。

## 单变量计算 API

三个计算接口共用 `Selection` 请求体。后端**不根据名字猜测时间/经纬度轴**，必须由调用方通过 `dimensions` 把角色映射到所选数据变量的实际维度名；角色键只允许 `time`、`lat`、`lon`，映射值必须是该变量真实存在的维度且互不相同。`time_range` 是闭区间，边界支持数值或 ISO 时间字符串（按坐标实际类型解析）；`spatial_range` 只允许 `lat`/`lon` 两个键，值为数值闭区间或 `null`。所有计算都在用户选中的单个 `xr.DataArray` 上进行，数值来自真实 xarray 执行，不做面积加权。

```json
{
  "variable": "temperature",
  "dimensions": {"time": "year", "lat": "latitude", "lon": "longitude"},
  "time_range": [2000, 2001],
  "spatial_range": {"lat": [10, 20], "lon": [100, 120]}
}
```

以上为数值型 `year` 坐标示例；若时间坐标是 `datetime64`/`cftime`，则 `time_range` 边界使用 ISO 时间字符串（如 `["2000-01-01", "2001-12-31"]`）。范围选择前后端会先把参与筛选的坐标维度按升序排序，因此降序或无序列坐标也可以正确按闭区间切片（升序排序后的坐标/数值顺序会体现在响应中）。`POST /api/v1/datasets/{dataset_id}/variable-data` 支持额外字段 `reduce_dims: ["latitude"]`，对指定维度求平均后返回；**只有带 `reduce_dims` 的平均结果会写入派生 DataNode 缓存**，纯切片直接从原始数据实时计算，不写派生缓存且 `cache_hit` 为 `false`。响应中的 `dimensions` 是角色映射，`dims` 是输出轴顺序，`coordinates` 按实际维度名保存坐标，顶层同时给出实际维度名与角色别名（如 `year`/`time`、`latitude`/`lat`）的坐标数组：

```json
{
  "variable": "near_surface_series",
  "dimensions": {"time": "year", "lat": "latitude"},
  "time_range": [2000, 2001],
  "spatial_range": {"lat": [10, 20]},
  "reduce_dims": ["latitude"]
}
```

```json
{
  "variable": "near_surface_series",
  "dimensions": {"time": "year", "lat": "latitude"},
  "dims": ["year"],
  "coordinates": {"year": [2000, 2001]},
  "values": [1.5, 4.5],
  "units": "K",
  "long_name": "Zonal mean series",
  "shape": [2],
  "cache_hit": false,
  "year": [2000, 2001],
  "time": [2000, 2001]
}
```

`POST /api/v1/datasets/{dataset_id}/climatology` 先按时间和空间范围切片，再按 `time` 角色对应维度做 `.mean(keep_attrs=True)`；响应 `values` 按 `[lat_idx][lon_idx]` 排列：

```json
{
  "lat": [10.0, 20.0],
  "lon": [100.0, 110.0, 120.0],
  "values": [[256.0, 257.0, 258.0], [260.0, 261.0, 262.0]],
  "time_count": 2,
  "units": "K",
  "long_name": "Near-surface temperature",
  "cache_hit": false,
  "cache_key": "bfbf70468a464081c798d31ee3945fd0"
}
```

`POST /api/v1/datasets/{dataset_id}/regional-mean` 返回每个时间步对 `lat`、`lon` 两个角色维度做无权重平均后的 1D 序列，以及气候态空间场再做空间平均得到的 `overall_mean` 标量：

```json
{
  "time": [2000, 2001],
  "values": [253.0, 265.0],
  "overall_mean": 259.0,
  "units": "K",
  "long_name": "Near-surface temperature",
  "climatology_cache_hit": true,
  "cache_hit": false
}
```

计算参数校验失败返回 HTTP 422 和统一错误体，常见错误码包括 `VARIABLE_NOT_FOUND`、`INVALID_DIMENSION_MAPPING`、`MISSING_ROLE_DIMENSION`、`INVALID_RANGE`（另有 `INVALID_REDUCE_DIMS`、`MISSING_COORDINATE`），`details.field` 指明出错字段并给出可用维度/变量/范围。派生结果采用“原始 DataNode + 独立派生结果 DataNode”结构：不修改原始 DataNode 的根 `metadata.json`/`dataset.zarr`，而是在 `backend/data/output/{dataset_id}/derived/{operation}_{cache_key}/` 下写入由 easyclimate `DataNode` 保存的 `metadata.json`（含 `metadata` 说明：变量、维度映射、规范化范围、方法、时间步数、`overall_mean`、`computed_at` 等 provenance）与 `result.zarr`（底层由 xarray 的 `DataArray.to_zarr` 写入 Zarr v2、未启用 consolidated metadata）。气候态、区域平均序列与带 `reduce_dims` 的变量平均结果使用确定性的 SHA-256 缓存键（由变量、角色映射、规范化范围生成，变量切片还包含 `reduce_dims`），相同选择第二次请求会命中缓存；纯切片不写缓存；`NaN`/`Inf` 在响应中转换为 `null`。当前区域平均不做面积加权（未引入 `cos(lat)` 权重）。

## 前端环境准备

需要 Node.js `^20.19.0` 或 `>=22.12.0`，使用 npm 与 `package-lock.json` 锁定依赖。在 `frontend/` 目录执行：

```bash
npm ci
```

## 启动前端工作台

先保持后端在 `127.0.0.1:8000` 运行，再打开另一个终端：

```bash
cd frontend
npm run dev
```

访问 `http://127.0.0.1:5173/workspace`（访问根路径会自动跳转到 `/workspace`）。Vite 在开发环境中把 `/api` 请求代理到 `http://127.0.0.1:8000`。

应用包含两个独立路由：

- `/workspace`：专业分析工作台，保留数据集、变量选择、时间范围、空间范围侧栏，以及数据/地图/图表/分析四个视图区域。
- `/chat`：独立的 Climate Agent 页面，保留会话导航、当前数据上下文、消息区、工具记录/结果预留区和输入区。

全局框架包括紧凑的 Header、八个分组的 Toolbar、可折叠 Sidebar 和由 `Feature Registry` 驱动的功能状态。窄屏时 Toolbar 会把放不下的分组收进“更多”菜单；侧边栏在 `1120px` 以下默认折叠，也可以手动展开或收起。Header 的 API 状态来自真实的 `GET /api/v1/health`。

当前真实接通的业务功能只有：

- 通过工具栏“文件 → 上传数据集”选择 `.nc`、`.nc4`、`.cdf` 文件，上传后自动读取结构；侧边栏和工作台空状态不再重复提供上传/下载按钮。
- 进入应用时自动调用 `/api/v1/datasets/datalist` 读取已上传文件并显示在侧边栏；上传新文件成功后会自动刷新该列表。
- 点击侧边栏中的数据集后，按 `dataset_id` 读取元数据，并在数据视图展示对应结构。
- 点击数据集标题栏的“更换文件”会打开已有数据集选择弹框，可按文件名或数据集 ID 搜索并切换，不会打开系统文件选择框。
- 在选中数据集后，可通过工具栏“文件 → 删除数据集”打开确认弹框；确认后删除原始文件和 DataNode 缓存，清空当前选择并刷新列表。
- 展示后端返回的维度、数据变量、坐标、可展开属性与全局属性；支持刷新结构和重新上传。
- 通过工具栏“文件 → 下载原文件”下载当前选中的原文件。
- 处理上传中、读取中、错误重试、下载失败和无权限文件后缀；不展示 mock 数据。

其余业务入口在 [Feature Registry](frontend/src/features/registry.ts) 中统一登记为 `planned`。工具类、按钮、侧边栏和输入区未接入时会明确禁用并标注状态。

前端主要结构：

- `src/theme/`：`tokens.ts`、`antd-theme.ts`、`global.css` 统一颜色、字号、间距、圆角和 Ant Design 主题。
- `src/components/layout|navigation|common/`：Header、Toolbar 溢出、Sidebar、按钮、状态标签与空状态组件。
- `src/features/registry.ts`：Toolbar 分组、功能入口、状态与可用性约定。
- `src/features/workspace/`：上传/下载会话 Context、工作台侧栏、真实数据集结构视图与预留视图。
- `src/features/chat/`：Chat 侧栏、空状态与禁用输入区。
- `src/pages/` 与 `src/router.tsx`：`WorkspacePage`、`ChatPage` 和双路由配置。
- `src/api/`：集中封装 health、文件列表、上传、元数据与下载接口。

## 运行测试与构建

后端测试：

```bash
cd backend
uv run pytest -v
```

前端测试与生产构建：

```bash
cd frontend
npm test
npm run build
```
