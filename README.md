# Cliemt Vis Agent

古气候数据分析可视化平台。当前包含 FastAPI 后端与React 数据工作台，可完成 NetCDF 上传、下载、数据集结构查看以及单变量数据切片/气候态/区域平均计算。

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
- `POST /api/v1/datasets/{dataset_id}/preprocess` 按管线预处理单个变量（时序 + 空间算子）
- `POST /api/v1/datasets/{dataset_id}/preprocess/save` 预处理并另存为新数据集
- pytest + FastAPI `TestClient` 接口测试
- `/workspace` 前端工作台：上传 NetCDF、查看维度/变量/坐标/属性、下载原文件
- Vitest + Testing Library 前端测试

`/chat` 使用 Agent 侧栏中标为「当前」的数据集和变量设置，实时展示模型回复、工具进度和分析结果。工作台通过 ECharts 展示真实计算结果，其他分析入口在 Feature Registry 中标记为“计划中”。 [Agent 聊天 API](#agent-聊天-api)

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
- 预处理接口：`POST http://127.0.0.1:8000/api/v1/datasets/{dataset_id}/preprocess`
- 预处理另存接口：`POST http://127.0.0.1:8000/api/v1/datasets/{dataset_id}/preprocess/save`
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

上例使用数值型 `year` 坐标。数值边界请传 JSON 数字，布尔值不能作为 0 或 1 使用。对于日期坐标，请使用完整 ISO 日期，如 `["2000-01-01", "2001-12-31"]`，可附加时间和 UTC 偏移。只写日期表示当天零点。公历时间支持到纳秒，超出可表示范围的时间会被拒绝。`cftime` 坐标按原始日历校验，支持微秒精度。例如 `2000-02-30` 在 `360_day` 日历中有效。

后端对每个筛选轴取请求闭区间与坐标范围的交集，保留交集内的实际坐标点。比如经度最大值为 `357.5` 时，请求 `[280, 360]` 会筛选 `[280, 357.5]`。倒置的区间或没有选中坐标点的区间返回 `INVALID_RANGE`。后端只对参与范围筛选且尚未升序排列的轴排序，输出坐标与数值的顺序保持一致。

`POST /api/v1/datasets/{dataset_id}/variable-data` 可传入 `reduce_dims` 对指定维度求平均。只有非空 `reduce_dims` 产生的平均结果会写入派生缓存。纯切片允许字符串变量，`cache_hit` 始终为 `false`。

`dimensions` 表示角色映射，`dims` 表示输出轴顺序，`coordinates` 按实际维度名保存坐标。工作台使用 `?include_aliases=false` 获取精简响应。为兼容已有客户端，默认响应还保留顶层实际维度名与角色别名。下面是请求及默认响应示例。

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

### 计算边界与错误

- 三个计算接口根据切片和降维之后的形状限制 JSON 输出。默认最多返回 1,000,000 个数据值，坐标不计入。修改 [配置文件](config/app_config.yaml) 的 `max_result_values` 后重启后端即可调整。它不限制文件大小或中间计算量。
- 参数不合法时返回 HTTP 422。类型错误使用 `VALIDATION_ERROR`，业务错误的 `details.field` 指明字段。常见错误包括 `VARIABLE_NOT_FOUND`、`INVALID_DIMENSION_MAPPING`、`MISSING_ROLE_DIMENSION`、`INVALID_RANGE`、`INVALID_REDUCE_DIMS`、`MISSING_COORDINATE`。非实数求平均返回 `UNSUPPORTED_VARIABLE_TYPE`，结果超限返回 `RESULT_TOO_LARGE`。
- 原文件无法打开时返回 HTTP 422 和 `INVALID_NETCDF_FILE`。缓存读写失败分别返回 HTTP 500 和 `DATANODE_READ_ERROR`、`DATANODE_WRITE_ERROR`。
- 空间平均对格点等权。存在缺测值时，先计算每个格点的时间平均再做空间平均，结果可能与对区域时间序列再取均值不同。JSON 中的 `NaN` 与 `Inf` 会转为 `null`。

### 后端调用链与缓存

1. [数据集路由](backend/app/api/datasets.py) 接收 Pydantic 模型，处理 v1 坐标别名及存储异常。
2. [DatasetStore.open_dataset](backend/app/services/dataset_store.py) 在同一进程内按数据集 ID 协调构建、分析和删除。不同数据集可并发处理。共享写入目录时应使用单个后端进程。
3. [选择解析](backend/app/processing/selection.py) 负责维度、类型、范围和切片。[空间统计](backend/app/processing/preprocess/spatial_field.py) 使用已切片的数据，不读写文件。
4. [分析服务](backend/app/services/spatial_analysis.py) 先查询目标结果。区域平均序列命中时直接返回，`climatology_cache_hit` 反映对应气候态缓存文件是否存在，不加载整张空间场。
5. [派生缓存](backend/app/services/derived_cache.py) 将计算结果及其来源保存在 `backend/data/output/{dataset_id}/derived/{operation}_{cache_key}/` 下的 `result.zarr` 和 `metadata.json`。原始 DataNode 独立保留。缓存键纳入版本、变量、维度映射、规范化范围及平均维度。版本 2 保留纳秒精度，旧版派生缓存不会命中，也不会被自动删除。

## 数据预处理 API

预处理以「管线」为单位：一次请求对一个变量按顺序执行若干操作。两个接口共用同一个 `PreprocessRequest`，它由 `selection`（沿用上面的 `Selection`）和有序的 `operations` 组成：

```json
{
  "selection": {
    "variable": "temperature",
    "dimensions": {"time": "year", "lat": "latitude", "lon": "longitude"},
    "time_range": [2000, 2001],
    "spatial_range": {"lat": [10, 20], "lon": [100, 120]}
  },
  "operations": [
    {"op": "detrend", "params": {"dim": "year"}},
    {"op": "standardize", "params": {"dim": "year", "method": "zscore"}},
    {"op": "filter", "params": {"dim": "year", "pass_type": "low", "period": 10}}
  ]
}
```

操作按 `operations` 的顺序依次执行，前一步的输出是后一步的输入。算子参数里引用的 `dim`/`lat_dim`/`lon_dim` 是**实际维度名**（与 `selection.dimensions` 的角色映射一致，不硬编码 `time`/`lat`/`lon`）。

### 计算接口

- `POST /api/v1/datasets/{dataset_id}/preprocess`：按管线预处理并返回结果。响应结构与 `variable-data` 相同（`dims`、`coordinates`、`values`、`units`、`long_name`、`shape`），额外返回 `operations`（回显）与 `cache_key`。相同管线（选择 + 操作 + 参数 + 顺序）会命中派生缓存，`cache_hit` 为 `true`。
- `POST /api/v1/datasets/{dataset_id}/preprocess/save`：按管线预处理，并把结果**另存为新数据集**，返回 HTTP 201 与 `DatasetItem`（新 `dataset_id`、`filename`）。新数据集会出现在 `datalist`，可下载、可读取元数据、可作为后续计算的输入。

### 算子

时序算子沿单个 `dim` 执行：

| 算子 | 说明 | 关键参数 |
|---|---|---|
| `detrend` | 多项式去趋势（默认线性） | `dim`、`order`（默认 1） |
| `standardize` | 标准化（zscore / minmax / robust / mean），结果单位为 `1` | `dim`、`method`（默认 zscore）、`ddof`、`feature_range`、`q_low`、`q_high` |
| `deseasonalize` | 减去季节气候态，去除季节循环 | `dim`、`cycle`（默认 month） |
| `filter` | 滤波（巴特沃斯 / Lanczos × 低通 / 高通 / 带通） | `dim`、`method`（默认 butter）、`pass_type`（默认 low）、`period`、`sampling_frequency`、`order`、`window_length` |
| `smooth` | 滑动平均平滑 | `dim`、`window`、`center`（默认 true） |
| `interp` | 沿 `dim` 插值填补缺测 | `dim`、`method`（默认 linear）、可选 `coordinate_step` |

空间算子作用于经纬度场：

| 算子 | 说明 | 关键参数 |
|---|---|---|
| `weighted_mean` / `weighted_std` | 沿 `(lat, lon)` 做 `cos(lat)` 面积加权平均 / 标准差 | `lat_dim`、`lon_dim` |
| `std_field` | 沿 `dim` 求标准差，得到标准差场 | `dim`（默认 time） |
| `anomaly` | 距平（减去沿 `dim` 的平均） | `dim`（默认 time） |
| `regrid` | 网格插值（linear / nearest / cubic / conservative） | `method`、`target_lat`、`target_lon` |
| `spatial_smooth` | 空间平滑（高斯 / 矩形 / 5 点或 9 点） | `method`、`n`、`times` |
| `mask` | 矩形区域掩膜，区域外置为缺测 | `lon1`、`lon2`、`lat1`、`lat2` |

滤波优先使用 easyclimate 现有函数（`calc_butter_*`、`calc_lanczos_*`、`calc_spatial_smooth_*`、`interp_mesh2mesh`、`mask_custom_rectangular_box`、`timeseries_normalize_*`）。easyclimate 没有时间序列平滑/插值，这两项落到 xarray 原生接口（`rolling` / `interpolate_na`）。区域加权使用 `cos(lat)`（纬度余弦，不做球面面积积分）。

「缺测值插值」对严格递增的一维数值坐标提供可选步长。原有坐标须与步长对齐。填入正数后，后端从首个坐标按该步长补齐到末个坐标，再插值。例如 `time = [0, 1, 4]` 填入步长 `1` 会补齐 `2` 和 `3`。留空时只填补已有坐标上的缺测值。

### 逐点滤波 / 去趋势 / 标准化

时序算子（`detrend`、`standardize`、`filter`、`smooth`、`interp`、`deseasonalize`）沿单个 `dim` 执行。对多维场（如 `(time, lat, lon)`）把 `dim` 指定为时间轴时，算子会对每个 `(lat, lon)` 格点**独立**执行——这就是「逐点滤波 / 逐点去趋势 / 逐点标准化」，**无需单独的逐点算子**。例如对三维温度场逐点去趋势：

```json
{"op": "detrend", "params": {"dim": "year"}}
```

### 另存与溯源

`preprocess/save` 把结果序列化为 NetCDF 并注册为新数据集，同时把「执行了哪些操作、次序、补齐默认值后的参数」写入该数据集的全局属性 `preprocess_history`（JSON 字符串）。前端通过 `GET /api/v1/datasets/{新id}` 的 `attributes.preprocess_history` 读取并 `JSON.parse` 展示：

```json
[
  {"op": "detrend",     "params": {"dim": "year", "order": 1}},
  {"op": "standardize", "params": {"dim": "year", "method": "zscore", "ddof": 1, "feature_range": [0.0, 1.0], "q_low": 0.25, "q_high": 0.75}}
]
```

### 预处理边界与错误

- 输入与中间网格的值数受 `max_preprocess_values` 限制（默认 20,000,000），输出受 `max_result_values` 限制（默认 1,000,000）。先归约再返回较小结果是允许的。
- 未知算子返回 `UNKNOWN_OPERATION`；参数不合法返回 `INVALID_PREPROCESS_PARAMS`；输入规模超限返回 `PREPROCESS_TOO_LARGE`，输出超限返回 `RESULT_TOO_LARGE`。错误 `details` 含 `operation_index` 与 `op`，指明出错的第几步。
- 派生缓存键纳入 `preprocess_version`，算法、参数默认值或结果语义改变时递增，旧缓存不会命中也不会被自动删除。

## 时序分析 API

四个工具均使用 `POST /api/v1/datasets/{dataset_id}/analysis/{tool}`，各自提供独立的请求与响应模型。请求复用单变量选择，`selection.dimensions.time` 指定实际时间维度。下面是一个区域平均序列的周期识别请求。

```json
{
  "selection": {
    "variable": "temperature",
    "dimensions": {"time": "year", "lat": "latitude", "lon": "longitude"},
    "spatial_range": {"lat": [10, 20], "lon": [100, 120]},
    "reduce_dims": ["latitude", "longitude"]
  },
  "method": "both",
  "period_range": [8, 64],
  "significance_level": 0.95
}
```

| `tool` | 方法及主要返回字段 |
|---|---|
| `summary` | 计算一维序列的描述统计，支持单个样本与不规则采样。返回有效与缺测样本数、均值、样本方差与标准差、极值、偏度、超额峰度、分位数和直方图。可用 `quantiles` 指定最多 9 个 0 到 1 之间的分位数，默认为 `[0.05, 0.25, 0.5, 0.75, 0.95]`，空列表省略分位数。可用 `bins` 指定 2 到 200 个分箱，默认 20。重合的分箱边界会合并。 |
| `power-spectrum` | `method: "periodogram"`（默认）计算单边功率谱密度，省略零频率。未归约的维度逐点计算，`power` 的末轴对应 `freq`，其余轴见 `dims` 和 `coordinates`。全缺测或常数格点返回 `null` 功率，全部序列均不可用时返回 422。 |
| `power-spectrum` | `method: "redfit"` 支持不规则的一维序列，返回偏差修正功率。两种功率谱方法均返回 `thresholds["90"]`、`thresholds["95"]`、`thresholds["99"]`，各自与 `power` 形状相同。旧客户端仍可读取 REDFIT 的 `significance`，其水平由 `significance_level` 指定（默认 0.95）。 |
| `wavelet` | 一维 Morlet 小波。返回 `time`、`period`、`power[period][time]`、`significance[period][time]` 和 `coi[time]`。显著性矩阵为功率与局部 AR(1) 阈值的比值。比值大于 1 且周期未超过对应的 COI 时，可标记为影响锥内的显著点。阈值水平可选 0.90、0.95（默认）、0.99。 |
| `period` | `method: "both"` 在同一条一维序列上执行功率谱峰值和正自相关峰值识别。`period_range` 指定目标周期下限和上限，省略时使用两倍采样间隔至半个记录长度。`peaks` 按方法返回显著周期、峰值统计量和经目标范围校正的 AR(1) 蒙特卡洛 `p_value`。同一方法中任意两个保留峰的间隔严格大于目标范围宽度的 1/20。单独指定 `spectral_peak`（默认）或 `autocorrelation` 时，仍返回最强候选 `period` 和 `significance`。 |

- 功率谱默认使用 AR(1) 红噪声卡方检验。`mctest: true` 使用蒙特卡洛逐频率阈值，`nsim` 默认为 1000。REDFIT 在卡方模式下也使用 `nsim` 次模拟估计谱偏差。
- 两种功率谱都支持频率过采样因子 `ofac`（默认 1）、50% 重叠分段数 `n50`（默认 1）和窗函数 `iwin`（`rectangular` 默认，另有 `welch`、`hanning`、`triangular`、`blackmanharris`）。周期图对各窗的单边功率谱密度取平均。
- 可传入 `period_range: [最短周期, 最长周期]`，两个界限均以 `time_unit` 计，可含小数。后端用 `2 × 采样间隔 / 最短周期` 计算 `hifac`，REDFIT 使用有效样本的平均间隔。周期图最高到奈奎斯特频率。省略周期范围时可直接指定 `hifac`（默认 1）。响应包含实际使用的 `hifac` 和 `mctest`。
- 按选择切片后，对 `reduce_dims` 指定的维度做等权平均。描述统计保留完整时段，只用有限数值计算统计量。其余分析自动裁掉首尾连续的缺测值并沿时间去均值。逐点周期图取各非空序列的有效范围交集。内部缺测由 `missing` 处理，默认报错，`"linear"` 为线性插值，`"drop"` 仅用于 REDFIT。需要一维的方法会要求显式归约剩余维度。
- 周期图、小波及周期识别校验等间隔采样。数值时间轴继承坐标单位，无单位时标为 `coordinate`。稳定的日历月或年按 `month` 或 `year` 计算，其他日期按经过的 `day` 计算。频率使用 `1/time_unit`，周期和 COI 使用 `time_unit`。结果回传 `sampling_interval`（不规则时为 `null`）、`sample_count` 和实际分析序列的 `time_range`（首尾时间坐标）。
- 结果写入独立派生 DataNode，缓存键包含选择、方法参数、分析版本和相关库版本。REDFIT 限 1024 个样本，周期模拟限 16384 个样本，所有输出受 `max_result_values` 限制。

算法参考见 [SciPy 周期图](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.periodogram.html)、[Schulz 与 Mudelsee 的 REDFIT](https://doi.org/10.1016/S0098-3004(01)00044-9) 和 [Torrence 与 Compo 的小波分析指南](https://paos.colorado.edu/research/wavelets/)。

## 空间分析 API

工作台的「空间分析」菜单调用 `POST /api/v1/datasets/{dataset_id}/analysis/spatial`。请求包含 `method`、目标 `selection`，以及双变量分析所需的 `reference: { "dataset_id": "...", "selection": { ... } }`。响应的 `layers` 按 `[lat][lon]` 返回图层，缺测和无定义的统计量为 `null`。

| `method` | 计算和输出 |
|---|---|
| `eof` | 对时间中心化的场分解，默认使用纬度面积权重。可指定 `modes` 和 `latitude_weighted`。每个有效模态携带空间载荷、时间系数、解释方差及比例。EOF 使用整个所选时段均有效的格点。 |
| `trend` | 按实际时间坐标计算线性趋势，用原始 MK 趋势检验的逐点 p 值打点。顺序 MK 前后统计量在置信带内的交点给出候选突变时间步。 |
| `linear-regression`、`theil-sen` | 用参考时间序列解释目标场，返回斜率和截距。线性回归另有相关系数和 p 值，Theil–Sen 另有斜率置信区间。 |
| `correlation`、`lag-correlation` | 逐点 Pearson 相关。滞后相关在等间隔的公共时间轴上使用 `lags`，正滞后比较当前场与更早的参考序列值。 |
| `pattern-correlation` | 对两个二维场或选定时段的平均场，在经纬度坐标重合的有效格点上计算非中心化型态相关。 |
| `skewness`、`kurtosis` | 沿时间逐点计算偏度或 Pearson 峰度（正态分布为 3）。偏度结果附带正态性检验 p 值图层。 |

回归和相关先按坐标取共同时间样本，再按格点去除缺测配对。显著性打点使用 `significance_level` 指定的逐点阈值，默认 0.05。MK 检验使用原始趋势检验的独立样本假设。Theil–Sen 的成对斜率计算受规模限制，可通过缩小时间或空间范围运行。

## Agent 聊天 API

Agent 页面通过 `/api/v1/agent/ws` 流式接收模型正文、工具进度和分析结果。后端用 LangChain 的 `ChatOpenAI` 连接支持流式输出和函数调用的 OpenAI 兼容模型，并用 LangGraph 执行工具流程。点击主页右上角的用户头像进入「用户设置 → LLM 配置」。保存后，当前工作台的下一条 Agent 消息即使用新配置。设置保存在后端本机的 `backend/data/agent/llm-settings.json`，密钥仅在后端保存。更换接口地址时，请重新输入密钥，或为免认证服务勾选清除密钥。点击「测试连接」会用表单当前的模型、地址、密钥和 API 模式发送一条简短请求。测试结果显示在表单下方，点击「保存配置」才会更新 Agent。

同一页的「用户头像」提供七个预设。初始头像为 `user-icon1.svg`，点击「恢复默认头像」可切回该预设。也可以上传 PNG、JPEG、WebP 或 SVG 图片，文件最大 5 MB，宽度和高度各不超过 1024 像素。浏览器会先将 SVG 转为 PNG。上传的头像统一裁成 256 × 256 像素的 PNG，保存在后端本机的 `backend/data/agent/user-avatar`，主页与聊天消息会同步显示。

首次在设置页保存之前，Agent 使用以下环境配置。在 `backend/` 运行 `uv sync` 安装锁定依赖，将以下变量写入项目根目录的 `.env`，然后重启后端。`LLM_BASE_URL` 填接口前缀（例如 `https://api.openai.com/v1`）。环境变量可以覆盖 `.env` 中的值。

```dotenv
LLM_MODEL_NAME=your-tool-capable-model
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=your-api-key
```

如果模型支持 OpenAI Responses API 的公开思考摘要，在 `.env` 中加上 `LLM_REASONING_SUMMARY=auto`。收到摘要时，Agent 页面实时显示可折叠的「思考摘要」，并随该轮保存。 [OpenAI 思考摘要文档](https://developers.openai.com/api/docs/guides/reasoning)

### WebSocket 消息

客户端连接 `WS /api/v1/agent/ws` 后，每次发送一条命令并等待本轮结束。连接可以复用来发送后续消息和确认绘图映射。

| 方向 | `type` | 字段与用途 |
| --- | --- | --- |
| 客户端 → 服务端 | `chat` | `request` 使用下方的聊天请求格式 |
| 客户端 → 服务端 | `resume_plot` | `conversation_id`、`turn_id` 和包含 `tool_call_id`、`dimensions` 的 `request` |
| 服务端 → 客户端 | `model_started` | 一次模型调用开始，后续片段属于这次调用 |
| 服务端 → 客户端 | `answer_delta`、`reasoning_delta` | `text` 为新增正文或公开摘要 |
| 服务端 → 客户端 | `tool_started` | `call` 包含调用 ID、工具名和已校验参数 |
| 服务端 → 客户端 | `tool_finished` | `call` 包含耗时与错误信息，`result` 或 `checkpoint` 在可用时返回 |
| 服务端 → 客户端 | `completed`、`error` | `response` 为完整响应。失败时返回 `status` 和 `error` |

命令成功写入历史后才发送 `completed`。浏览器断开时，已开始的操作仍可写入历史。下一条命令建立新连接。部署反向代理时，`/api/v1/agent/ws` 需要转发 WebSocket Upgrade，并保留浏览器使用的 `Host`。开发环境的 Vite 已配置这一代理。

原有同步接口 `POST /api/v1/agent/chat` 和 HTTP 续画接口也可使用。

请求示例中的 `dataset_id`、变量和时间维度应替换为当前数据集的实际值。

```json
{
  "message": "检查当前变量，并识别 20 到 80 年之间的显著周期。",
  "context": {
    "dataset_id": "00000000000000000000000000000000",
    "selection": {"variable": "temperature", "dimensions": {"time": "year"}}
  }
}
```

- `inspect_dataset` 读取当前数据集的元数据。`identify_period` 使用当前选择，复用时序分析 API 的周期识别服务。工具结果使用 `tool_call_id` 与调用记录对应。
- 选中变量后，可以在聊天中要求「计算 8 到 80 年周期内的功率谱」或「对纬度等权平均后做 Morlet 小波分析」。`power_spectrum` 支持周期图和 REDFIT，`wavelet_analysis` 支持 Morlet、Paul 和 DOG。周期轴单位跟随实际时间坐标。REDFIT 和小波需要一维序列，Agent 会把指令中的平均维度传给分析工具。
- `preview_preprocessing` 支持按给定顺序预览去趋势、标准化、滑动平均和去季节循环。例如发送「沿时间去趋势，再做 5 点滑动平均」。省略操作维度时使用已映射的时间轴，逐格点的其他维度会保留在预览结果中。
- `summarize_series` 计算当前一维序列的描述统计，在聊天中显示统计表、分位数和直方图。
- `spatial_analysis` 复用工作台的空间分析接口，支持 EOF、空间趋势与 MK 检验、线性回归、Theil–Sen、空间相关与滞后相关、型态相关、偏度和峰度。可发送「做 EOF 分解，显示前两个模态」。跨文件分析时，把参考文件添加到聊天侧栏并设置参考变量，将目标文件设为「当前」，再在消息中说明参考文件及所需分析。客户端通过 `context.reference_datasets` 传入已添加的参考文件及变量选择。
- 「先做 4 点滑动平均，再对平滑后的结果做小波分析」会先完成预处理，再把结果的 `result_id` 作为 `input_result_id` 交给小波分析。描述统计、功率谱、周期识别和空间分析也能接收这个输入。明确要求「分别对原数据执行」时，各工具独立使用当前选择。已生成的结果也可在同一会话的最近轮次中继续引用，适用于当前数据集。
- 后端按引用读取已计算的预处理数据，保留坐标和单位。链式一维分析优先采用指定的平均维度。若未指定，就对剩余非时间维度做等权平均。传 `reduce_dims: []` 可保留各维度。工具调用记录会显示链式输入编号和实际归约维度。
- 在聊天中发送「绘制这个数据集的时间序列」或「绘制这个数据集的空间场」，Agent 分别调用 `plot_time_series` 或 `plot_spatial_field`。绘图优先使用工作台选中的变量、维度映射和范围。只选了数据集时，工具自动使用唯一可绘制的变量。如果有多个候选，可以在聊天中指定变量名。
- 无法确定绘图所需的维度时，聊天会显示「维度角色映射」并预填已识别的角色。选好实际维度后点击「继续绘图」，结果显示在原来的消息里。待确认的映射表单可从会话历史恢复。
- 工作台和 Agent 共用按数据集 ID 和变量名保存的维度映射。工作台在「维度角色映射」区点击「保存映射」。Agent 在绘图检查点确认映射，或在图表上点击「修改维度映射」后保存并重绘。选择同一变量或切换页面时会读取最新映射。重新载入的映射改变坐标轴时，工作台会清空对应轴的旧筛选范围。
- 时间序列保留时间轴，多维空间场保留经纬度轴。其余维度在所选范围内做等权平均。二维场直接保留原有两轴，例如 `time × lat` 以矩阵场展示。绘图工具复用 `variable-data` 服务。聊天前端复用工作台的折线和等值图组件。
- 响应包含 `answer`、`tool_calls` 和 `results`。每条结果标明 `tool` 和 `dataset_id`，分析、绘图和预处理结果包含实际 `selection` 和对应数据。模型接收计算摘要，完整数据随响应返回给前端并保存到会话历史。工具失败会在对应调用的 `error` 中记录。
- 单次请求最多处理十个工具调用。超出额度时返回 `status: "limit_reached"` 和本轮已完成的结果。模型未配置时返回 `503`，上游模型失败或超时分别返回 `502` 和 `504`。

后端从 [`runner.py`](backend/app/agent/runner.py) 编译工作流。模型节点审核本批调用的 ID 和预算，`ToolNode` 执行 [`tools.py`](backend/app/agent/tools.py) 注册的工具，工具消息回到模型后继续生成答复。无法解析的调用也会按调用 ID 回传错误。工具通过 `ToolRuntime` 读取本轮数据选择，通过 `ToolMessage.artifact` 保留完整分析结果及调用记录，模型收到供总结使用的结果摘要。

会话保存在 `backend/data/agent/history.sqlite3`。侧栏「新对话」打开一个草稿，首条消息提交后会话与首轮记录一起保存。首条消息作为会话标题，历史保留每轮的数据选择、最终答复及工具结果。新回复的 `timeline` 按执行顺序保存公开的中间回复及对应工具调用 ID，页面刷新或服务重启后可以重新展开查看。可通过会话旁的删除按钮清理旧会话和它的历史。

- `GET /api/v1/agent/conversations` 按最近活动列出会话。
- `GET /api/v1/agent/conversations/{id}/turns` 返回一页历史。将 `next_before` 作为下一次的 `before` 可加载更早消息。
- `GET /api/v1/datasets/{dataset_id}/dimension-mapping?variable={name}` 读取共享映射，首次设置前返回 `{"dimensions": null}`。用相同路径的 `PUT` 提交 `dimensions` 保存工作台映射，角色值为 `null` 表示未映射。
- 绘图等待映射时，聊天响应的 `status` 为 `awaiting_mapping`，并返回 `plot_checkpoints` 和已保存的 `turn_id`。向 `POST /api/v1/agent/conversations/{id}/turns/{turn_id}/resume-plot` 提交 `tool_call_id` 和所选 `dimensions`。编辑已完成的图表时附带 `replace: true`。接口使用原数据集、变量和范围计算，返回更新后的同一轮响应，并保存成功确认的映射。
- `DELETE /api/v1/agent/conversations/{id}` 删除会话及历史。成功返回 `204`，会话有消息正在处理时返回 `409`。
- 新会话的第一条 `POST /api/v1/agent/chat` 请求同时提供客户端 UUID `conversation_id` 和 `create_conversation: true`。后续消息仅传同一个 `conversation_id`，即可保存本轮并参考最近最多六轮已回答的历史。省略会话 ID 时按独立消息处理。工具额度和当前数据选择按本轮计算。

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
- `/chat`：独立的 Climate Agent 页面。可从数据集目录添加数据集，在侧栏配置变量、维度和范围。发消息时使用标为「当前」的数据集。侧栏可新建、切换会话，刷新后从后端加载历史。

全局框架包括紧凑的 Header、八个分组的 Toolbar、可折叠 Sidebar 和由 `Feature Registry` 驱动的功能状态。窄屏时 Toolbar 会把放不下的分组收进“更多”菜单；侧边栏在 `1120px` 以下默认折叠，也可以手动展开或收起。Header 的 API 状态来自真实的 `GET /api/v1/health`。

工作台当前支持以下操作。

- 通过工具栏“文件 → 上传数据集”选择 `.nc`、`.nc4`、`.cdf` 文件，上传后自动读取结构；侧边栏和工作台空状态不再重复提供上传/下载按钮。
- 进入应用时自动调用 `/api/v1/datasets/datalist` 读取已上传文件并显示在侧边栏；上传新文件成功后会自动刷新该列表。
- 点击侧边栏中的数据集后，按 `dataset_id` 读取元数据，并在数据视图展示对应结构。
- 点击数据集标题栏的“更换文件”会打开已有数据集选择弹框，可按文件名或数据集 ID 搜索并切换，不会打开系统文件选择框。
- 在选中数据集后，可通过工具栏“文件 → 删除数据集”打开确认弹框；确认后删除原始文件和 DataNode 缓存，清空当前选择并刷新列表。
- 展示后端返回的维度、数据变量、坐标、可展开属性与全局属性；支持刷新结构和重新上传。
- 通过工具栏“文件 → 下载原文件”下载当前选中的原文件。
- 处理上传中、读取中、错误重试、下载失败和无权限文件后缀；不展示 mock 数据。
- 选择变量并确认维度映射后，可在图表视图查看一维序列，在分析视图查看二维场并求平均，或在地图和图表视图查看三维变量的气候态和区域平均。刷新同一数据集结构时保留仍有效的变量选择和范围。

其余业务入口在 [Feature Registry](frontend/src/features/registry.ts) 中统一登记为 `planned`。工具类、按钮、侧边栏和输入区未接入时会明确禁用并标注状态。

前端主要结构：

- `src/theme/`：`tokens.ts`、`antd-theme.ts`、`global.css` 统一颜色、字号、间距、圆角和 Ant Design 主题。
- `src/components/layout|navigation|common/`：Header、Toolbar 溢出、Sidebar、按钮、状态标签与空状态组件。
- `src/features/registry.ts`：Toolbar 分组、功能入口、状态与可用性约定。
- `src/features/workspace/`：上传/下载会话 Context、工作台侧栏、数据结构、地图、图表与分析视图。
- `src/features/chat/`：聊天会话、输入区、工具调用记录和分析结果展示。
- `src/pages/` 与 `src/router.tsx`：`WorkspacePage`、`ChatPage` 和双路由配置。
- `src/api/`：集中封装健康检查、数据集管理和计算接口。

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
