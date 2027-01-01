# API 接口文档

本文档描述 Climate Vis Agent 后端的 REST API。所有路径均以 `/api/v1` 为前缀，完整、最新的契约可在运行时通过 Swagger（`http://127.0.0.1:8000/docs`）或 OpenAPI（`/openapi.json`）查看。

## 1. 通用约定

### 1.1 统一错误格式

错误响应统一为以下结构：

```json
{
  "error": {
    "code": "DATASET_NOT_FOUND",
    "message": "数据集不存在。",
    "details": { "dataset_id": "..." }
  }
}
```

- `code`：稳定的机器可读错误码。
- `message`：面向调用方的中文说明。
- `details`：可选，补充字段或定位信息。

常见状态码：参数校验失败或分析前提不满足返回 `422`，资源不存在返回 `404`，规模超限返回 `413`，资源冲突返回 `409`，未预期错误返回 `500`。

### 1.2 单变量选择协议（Selection）

单变量计算、预处理与分析接口共用 `Selection` 请求体：

```json
{
  "variable": "temperature",
  "dimensions": { "time": "year", "lat": "latitude", "lon": "longitude" },
  "time_range": [2000, 2001],
  "spatial_range": { "lat": [10, 20], "lon": [100, 120] }
}
```

- `variable`：要计算的变量名（数据变量）。
- `dimensions`：把角色映射到该变量实际存在的维度名。角色键只允许 `time` / `lat` / `lon`，映射值必须是变量真实存在的维度且互不相同；值为 `null` 表示未映射。后端**不会根据名字猜测时间/经纬度轴**。
- `time_range`：可选，闭区间。边界支持数值或 ISO 时间字符串（按坐标实际类型解析）。日期请使用完整 ISO 日期，如 `["2000-01-01", "2001-12-31"]`；只写日期表示当天零点。公历时间支持到纳秒，`cftime` 坐标按原始日历校验。
- `spatial_range`：可选，只允许 `lat` / `lon` 两个键，值为数值闭区间或 `null`。

数值边界请传 JSON 数字，布尔值不能作为 0 或 1 使用。后端对每个筛选轴取请求闭区间与坐标范围的交集；倒置区间或没有选中坐标点的区间返回 `INVALID_RANGE`。只有参与范围筛选且尚未升序排列的轴会被排序，输出坐标与数值顺序一致。

## 2. 数据集管理

### 2.1 上传

```
POST /api/v1/datasets/upload
```

`multipart/form-data`，字段名为 `file`，支持 `.nc`、`.nc4`、`.cdf` 后缀。上传时只检查后缀并保存文件，不解析内容；每次生成新的 UUID（`uuid4().hex`）作为 `dataset_id`，原始文件保存在 `backend/data/update/{dataset_id}/`。

```bash
curl -F "file=@sample_climate.nc" http://127.0.0.1:8000/api/v1/datasets/upload
```

成功返回 `201`：

```json
{ "dataset_id": "6fb79df6195c4d58a90c26d20939f0bd", "filename": "sample_climate.nc" }
```

后缀不支持返回 `422 UNSUPPORTED_FILE_TYPE`。

### 2.2 列出已上传数据集

```
GET /api/v1/datasets/datalist
```

返回 `data/update` 中当前有效的数据集（`dataset_id` 合法且目录中恰好有一个文件），按 `dataset_id` 排序。`data/update` 不存在时返回空数组；`.gitkeep`、空目录和异常目录会被忽略。

```json
[ { "dataset_id": "6fb79df6195c4d58a90c26d20939f0bd", "filename": "sample_climate.nc" } ]
```

### 2.3 下载原始文件

```
GET /api/v1/datasets/download/{dataset_id}
```

返回 `data/update/{dataset_id}` 中保存的原始文件（`application/x-netcdf`）。

```bash
curl -o downloaded.nc http://127.0.0.1:8000/api/v1/datasets/download/<dataset_id>
```

### 2.4 删除数据集

```
DELETE /api/v1/datasets/delete/{dataset_id}
```

同时删除 `data/update/{dataset_id}` 的原始文件和 `data/output/{dataset_id}` 的 DataNode 缓存。成功返回 `204`，不存在返回 `404`。

### 2.5 读取元数据

```
GET /api/v1/datasets/{dataset_id}
```

首次调用时，后端使用 `xarray.open_dataset(..., engine="netcdf4")` 读取原始文件，把 `xr.Dataset` 放入 `easyclimate.DataNode`，保存到 `backend/data/output/{dataset_id}/`（含 `metadata.json` 与 `dataset.zarr`）后返回元数据。再次调用时若 DataNode 已存在，则直接用 `open_datanode` 读取缓存，不依赖原始文件。

```json
{
  "filename": "sample_climate.nc",
  "dimensions": { "time": 2, "lat": 2 },
  "variables": [
    { "name": "temperature", "dimensions": ["time", "lat"], "shape": [2, 2],
      "dtype": "float32", "attributes": { "units": "K" } }
  ],
  "coordinates": [],
  "attributes": { "title": "Demo" }
}
```

`variables` 只包含数据变量，维度坐标和其他坐标列在 `coordinates`。属性值会被转换为 JSON 安全的值。

### 2.6 变量边缘样本预览

```
GET /api/v1/datasets/{dataset_id}/variable-preview?variable={name}
```

返回变量的完整形状和有界的边缘样本，供前端在正式切片前预览数据：

```json
{ "shape": [2, 3], "values": [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]] }
```

### 2.7 共享维度映射

```
GET  /api/v1/datasets/{dataset_id}/dimension-mapping?variable={name}
PUT  /api/v1/datasets/{dataset_id}/dimension-mapping?variable={name}
```

读取/保存工作台与 Agent 共用的维度角色映射。首次设置前读取返回 `{"dimensions": null}`；`PUT` 提交 `{"dimensions": {...}}`，角色值为 `null` 表示未映射，保存前会校验变量与映射有效性。

## 3. 单变量计算

三个计算接口（`variable-data`、`climatology`、`regional-mean`）与空间场接口共用 `Selection`，数值均来自真实 xarray 执行，不做面积加权（空间聚合使用等权平均，预处理中的加权算子除外）。

### 3.1 变量数据切片

```
POST /api/v1/datasets/{dataset_id}/variable-data
```

请求体为 `VariableDataRequest`（`Selection` + 可选 `reduce_dims`）：

```json
{
  "variable": "near_surface_series",
  "dimensions": { "time": "year", "lat": "latitude" },
  "time_range": [2000, 2001],
  "spatial_range": { "lat": [10, 20] },
  "reduce_dims": ["latitude"]
}
```

`reduce_dims` 对指定维度求平均；只有非空 `reduce_dims` 产生的平均结果会写入派生缓存。纯切片允许字符串变量，`cache_hit` 始终为 `false`。

默认响应（可传 `?include_aliases=false` 获取精简响应，只保留 `dims` 与 `coordinates`）：

```json
{
  "variable": "near_surface_series",
  "dimensions": { "time": "year", "lat": "latitude" },
  "dims": ["year"],
  "coordinates": { "year": [2000, 2001] },
  "values": [1.5, 4.5],
  "units": "K",
  "long_name": "Zonal mean series",
  "shape": [2],
  "cache_hit": false,
  "year": [2000, 2001],
  "time": [2000, 2001]
}
```

`dimensions` 表示角色映射，`dims` 表示输出轴顺序，`coordinates` 按实际维度名保存坐标。为兼容已有客户端，默认响应还保留顶层实际维度名与角色别名。

### 3.2 气候态

```
POST /api/v1/datasets/{dataset_id}/climatology
```

先按时间和空间范围切片，再按 `time` 角色对应维度做 `.mean(keep_attrs=True)`。响应 `values` 按 `[lat_idx][lon_idx]` 排列：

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

### 3.3 空间场

```
POST /api/v1/datasets/{dataset_id}/spatial-field
```

计算气候态、标准差场或基准时段差值场。请求体为 `SpatialFieldRequest`：

```json
{
  "variable": "temperature",
  "dimensions": { "time": "year", "lat": "latitude", "lon": "longitude" },
  "method": "difference",
  "baseline_time_range": [2000, 2010]
}
```

- `method`：`climatology`（默认，气候态）、`std`（标准差场）、`difference`（基准时段差值场）。
- `baseline_time_range`：仅 `difference` 需要，指定作为基准的时段。

响应结构与气候态一致，`difference` 额外返回 `baseline_time_range`。

### 3.4 区域平均

```
POST /api/v1/datasets/{dataset_id}/regional-mean
```

返回每个时间步对 `lat`、`lon` 两个角色维度做等权平均后的 1D 序列，以及气候态空间场再做空间平均得到的 `overall_mean` 标量：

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

### 3.5 计算边界与错误

- 计算接口根据切片和降维后的形状限制 JSON 输出，默认最多返回 1,000,000 个数据值（坐标不计入），可在 [config/app_config.yaml](../config/app_config.yaml) 的 `max_result_values` 中调整并重启后端。
- 参数不合法返回 `422`。常见错误码：`VARIABLE_NOT_FOUND`、`INVALID_DIMENSION_MAPPING`、`MISSING_ROLE_DIMENSION`、`INVALID_RANGE`、`INVALID_REDUCE_DIMS`、`MISSING_COORDINATE`、`UNSUPPORTED_VARIABLE_TYPE`、`RESULT_TOO_LARGE`。
- 原文件无法打开返回 `422 INVALID_NETCDF_FILE`；DataNode 缓存读写失败分别返回 `500 DATANODE_READ_ERROR` / `DATANODE_WRITE_ERROR`。
- 空间平均对格点等权。存在缺测值时，先计算每个格点的时间平均再做空间平均，结果可能与对区域时间序列再取均值不同。JSON 中的 `NaN` 与 `Inf` 会转为 `null`。

## 4. 数据预处理

预处理以「管线」为单位：一次请求对一个变量按顺序执行若干操作。请求体为 `PreprocessRequest`，由 `selection` 和有序的 `operations` 组成：

```json
{
  "selection": {
    "variable": "temperature",
    "dimensions": { "time": "year", "lat": "latitude", "lon": "longitude" },
    "time_range": [2000, 2001],
    "spatial_range": { "lat": [10, 20], "lon": [100, 120] }
  },
  "operations": [
    { "op": "detrend", "params": { "dim": "year" } },
    { "op": "standardize", "params": { "dim": "year", "method": "zscore" } },
    { "op": "filter", "params": { "dim": "year", "pass_type": "low", "period": 10 } }
  ]
}
```

操作按 `operations` 的顺序依次执行，前一步输出是后一步输入。算子参数中的 `dim` / `lat_dim` / `lon_dim` 是**实际维度名**（与 `selection.dimensions` 角色映射一致，不硬编码 `time` / `lat` / `lon`）。

### 4.1 计算接口

- `POST /api/v1/datasets/{dataset_id}/preprocess`：按管线预处理并返回结果。响应结构与 `variable-data` 相同，额外返回 `operations`（回显）与 `cache_key`；相同管线命中派生缓存时 `cache_hit` 为 `true`。
- `POST /api/v1/datasets/{dataset_id}/preprocess/save`：按管线预处理并**另存为新数据集**，返回 `201` 与 `DatasetItem`（新 `dataset_id`、`filename`）。新数据集会出现在 `datalist`，可下载、可读取元数据、可作为后续计算输入。

### 4.2 时序算子

沿单个 `dim` 执行：

| 算子 | 说明 | 关键参数 |
| --- | --- | --- |
| `detrend` | 多项式去趋势（默认线性） | `dim`、`order`（默认 1） |
| `standardize` | 标准化（zscore / minmax / robust / mean），结果单位为 `1` | `dim`、`method`（默认 zscore）、`ddof`、`feature_range`、`q_low`、`q_high` |
| `deseasonalize` | 减去季节气候态，去除季节循环 | `dim`、`cycle`（默认 month） |
| `filter` | 滤波（巴特沃斯 / Lanczos × 低通 / 高通 / 带通） | `dim`、`method`（默认 butter）、`pass_type`（默认 low）、`period`、`sampling_frequency`、`order`、`window_length` |
| `smooth` | 滑动平均平滑 | `dim`、`window`、`center`（默认 true） |
| `interp` | 沿 `dim` 插值填补缺测 | `dim`、`method`（默认 linear）、可选 `coordinate_step` |

对多维场（如 `(time, lat, lon)`）把 `dim` 指定为时间轴时，算子会对每个 `(lat, lon)` 格点**独立**执行（即逐点滤波 / 逐点去趋势 / 逐点标准化），无需单独的逐点算子。

### 4.3 空间算子

作用于经纬度场：

| 算子 | 说明 | 关键参数 |
| --- | --- | --- |
| `weighted_mean` / `weighted_std` | 沿 `(lat, lon)` 做 `cos(lat)` 面积加权平均 / 标准差 | `lat_dim`、`lon_dim` |
| `std_field` | 沿 `dim` 求标准差，得到标准差场 | `dim`（默认 time） |
| `anomaly` | 距平（减去沿 `dim` 的平均） | `dim`（默认 time） |
| `regrid` | 网格插值（linear / nearest / cubic / conservative） | `method`、`target_lat`、`target_lon` |
| `spatial_smooth` | 空间平滑（高斯 / 矩形 / 5 点或 9 点） | `method`、`n`、`times` |
| `mask` | 矩形区域掩膜，区域外置为缺测 | `lon1`、`lon2`、`lat1`、`lat2` |

滤波优先使用 easyclimate 现有函数；easyclimate 没有的时间序列平滑/插值落到 xarray 原生接口（`rolling` / `interpolate_na`）。区域加权使用 `cos(lat)`（纬度余弦，不做球面面积积分）。

「缺测值插值」对严格递增的一维数值坐标提供可选步长 `coordinate_step`：填入正数后，后端从首个坐标按该步长补齐到末个坐标再插值；留空时只填补已有坐标上的缺测值。

### 4.4 另存与溯源

`preprocess/save` 把结果序列化为 NetCDF 并注册为新数据集，同时把「执行了哪些操作、次序、补齐默认值后的参数」写入该数据集的全局属性 `preprocess_history`（JSON 字符串）。前端通过 `GET /api/v1/datasets/{新id}` 的 `attributes.preprocess_history` 读取：

```json
[
  { "op": "detrend", "params": { "dim": "year", "order": 1 } },
  { "op": "standardize", "params": { "dim": "year", "method": "zscore", "ddof": 1, "feature_range": [0.0, 1.0], "q_low": 0.25, "q_high": 0.75 } }
]
```

### 4.5 预处理边界与错误

- 输入与中间网格的值数受 `max_preprocess_values` 限制（默认 100,000,000），输出受 `max_result_values` 限制（默认 1,000,000）。先归约再返回较小结果是允许的。
- 未知算子返回 `UNKNOWN_OPERATION`；参数不合法返回 `INVALID_PREPROCESS_PARAMS`；输入规模超限返回 `PREPROCESS_TOO_LARGE`，输出超限返回 `RESULT_TOO_LARGE`。错误 `details` 含 `operation_index` 与 `op`，指明出错的第几步。
- 派生缓存键纳入 `preprocess_version`，算法、参数默认值或结果语义改变时递增，旧缓存不会命中也不会被自动删除。

## 5. 时序分析

时序分析统一使用 `POST /api/v1/datasets/{dataset_id}/analysis/{tool}`，各自有独立的请求与响应模型。请求复用单变量选择，`selection.dimensions.time` 指定实际时间维度。

| `tool` | 说明 |
| --- | --- |
| `summary` | 描述统计与直方图 |
| `power-spectrum` | 周期图 / REDFIT 功率谱 |
| `wavelet` | 连续小波分析 |
| `period` | 周期识别 |
| `emd` | EMD / EEMD 分解 |

### 5.1 描述统计（summary）

计算一维序列的描述统计，支持单个样本与不规则采样。返回有效/缺测样本数、均值、样本方差与标准差、极值、偏度、超额峰度、分位数和直方图。

- `quantiles`：最多 9 个 0 到 1 之间的分位数，默认 `[0.05, 0.25, 0.5, 0.75, 0.95]`，空列表省略分位数。
- `bins`：2 到 200 个直方图分箱，默认 20；重合的分箱边界会合并。

### 5.2 功率谱（power-spectrum）

- `method: "periodogram"`（默认）：单边功率谱密度，省略零频率。未归约的维度逐点计算，`power` 的末轴对应 `freq`，其余轴见 `dims` 与 `coordinates`。
- `method: "redfit"`：支持不规则的一维序列，返回偏差修正功率。
- 两种方法均返回 `thresholds["90"]`、`thresholds["95"]`、`thresholds["99"]`，形状与 `power` 相同。REDFIT 的 `significance` 水平由 `significance_level` 指定（默认 0.95）。

公共参数：

- 默认使用 AR(1) 红噪声卡方检验。`mctest: true` 使用蒙特卡洛逐频率阈值，`nsim` 默认 1000。
- 频率过采样因子 `ofac`（默认 1）、50% 重叠分段数 `n50`（默认 1）、窗函数 `iwin`（`rectangular` 默认，另有 `welch`、`hanning`、`triangular`、`blackmanharris`）。
- `period_range: [最短周期, 最长周期]` 以 `time_unit` 计，可含小数；省略时可指定 `hifac`（默认 1）。
- 全缺测或常数格点返回 `null` 功率，全部序列均不可用时返回 `422`。REDFIT 限 1024 个样本。

### 5.3 小波分析（wavelet）

一维连续小波，返回 `time`、`period`、`power[period][time]`、`significance[period][time]`（功率与局部 AR(1) 阈值的比值）和 `coi[time]`（影响锥）。比值大于 1 且周期未超过对应 COI 时可标记为显著点。

- 母小波 `mother`：`morlet`（默认）、`paul`、`dog`。
- `significance_level`：0.90、0.95（默认）、0.99。
- 全局小波谱及显著性检验方法 `sigtest_global`：`time-average test`（默认）、`regular chi-square test`、`scale-average test`。

### 5.4 周期识别（period）

- `method: "both"`：在同一条一维序列上执行功率谱峰值和正自相关峰值识别；单独指定 `spectral_peak`（默认）或 `autocorrelation` 时仍返回最强候选 `period` 和 `significance`。
- `period_range`：目标周期下限与上限，省略时使用两倍采样间隔至半个记录长度。
- `peaks` 按方法返回显著周期、峰值统计量和经目标范围校正的 AR(1) 蒙特卡洛 `p_value`；同一方法中任意两个保留峰的间隔严格大于目标范围宽度的 1/20。

### 5.5 EMD / EEMD（emd）

分解一维序列为 EMD 或 EEMD 分量：

- `method`：`emd`（默认）或 `eemd`。
- `max_imf`：最大 IMF 数量，`-1` 表示全部（默认）。
- `trials`：EEMD 集合分解次数（默认 200）；`noise_width` 与 `noise_seed` 控制噪声宽度与种子（种子缺省为随机）。
- `spline_kind`：样条类型（`cubic` 默认，另有 `akima`、`pchip` 等）。
- 返回原始序列、各分量、趋势，以及每个分量的原始方差占比与归一化方差占比。

### 5.6 分析与错误

- 按选择切片后，对 `reduce_dims` 指定的维度做等权平均。描述统计保留完整时段，只用有限数值计算统计量；其余分析自动裁掉首尾连续的缺测值并沿时间去均值。
- 内部缺测由 `missing` 处理：默认报错，`"linear"` 为线性插值，`"drop"` 仅用于 REDFIT。
- 周期图、小波及周期识别校验等间隔采样；数值时间轴继承坐标单位，无单位时标为 `coordinate`。频率使用 `1/time_unit`，周期和 COI 使用 `time_unit`。
- 结果写入独立派生 DataNode，缓存键包含选择、方法参数、分析版本和相关库版本。周期模拟限 16384 个样本，所有输出受 `max_result_values` 限制。
- 规模超限返回 `413`（`ANALYSIS_TOO_LARGE` / `ANALYSIS_RESULT_TOO_LARGE`），计算超时返回 `503`（`ANALYSIS_TIMEOUT`）。

算法参考：[SciPy 周期图](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.periodogram.html)、[Schulz 与 Mudelsee 的 REDFIT](https://doi.org/10.1016/S0098-3004(01)00044-9)、[Torrence 与 Compo 的小波分析指南](https://paos.colorado.edu/research/wavelets/)。

## 6. 空间分析

```
POST /api/v1/datasets/{dataset_id}/analysis/spatial
```

请求包含 `method`、目标 `selection`，以及双变量分析所需的 `reference: { "dataset_id": "...", "selection": { ... } }`。响应的 `layers` 按 `[lat][lon]` 返回图层，缺测和无定义的统计量为 `null`。

| `method` | 计算和输出 |
| --- | --- |
| `eof` | 对时间中心化的场分解，默认使用纬度面积权重，可指定 `modes` 与 `latitude_weighted`；每个模态携带空间载荷、时间系数、解释方差及比例。 |
| `trend` | 按实际时间坐标计算线性趋势，用原始 MK 趋势检验的逐点 p 值打点；顺序 MK 前后统计量在置信带内的交点给出候选突变时间步。 |
| `linear-regression`、`theil-sen` | 用参考时间序列解释目标场，返回斜率和截距；线性回归另有相关系数与 p 值，Theil–Sen 另有斜率置信区间。 |
| `correlation`、`lag-correlation` | 逐点 Pearson 相关；滞后相关在等间隔公共时间轴上使用 `lags`（默认 `[-1, 0, 1]`），正滞后比较当前场与更早的参考序列值。 |
| `pattern-correlation` | 对两个二维场或选定时段的平均场，在经纬度坐标重合的有效格点上计算非中心化型态相关。 |
| `skewness`、`kurtosis` | 沿时间逐点计算偏度或 Pearson 峰度（正态分布为 3）；偏度结果附带正态性检验 p 值图层。 |

公共约束：

- 双变量方法（`linear-regression`、`theil-sen`、`correlation`、`lag-correlation`、`pattern-correlation`）必须提供 `reference`，其余方法不得提供。
- `significance_level` 可选 `0.01` / `0.05`（默认）/ `0.1`，用于显著性打点。
- 回归和相关先按坐标取共同时间样本，再按格点去除缺测配对。Theil–Sen 的成对斜率计算受规模限制，可通过缩小时间或空间范围运行。
