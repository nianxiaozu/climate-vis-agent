# STATE.md — 当前开发状态

> 快照版本：S-005
> 更新时间：2026-12-23（Asia/Shanghai）
> 核实方式：按用户复核意见继续调整 variable-data 缓存策略与坐标排序切片，并实际重跑完整后端测试。取代 S-004。
> 上下文文件位于 `docs/.agent/`；`docs/` 中的 `.agent` 文档现已纳入 Git 跟踪（`docs/prompts` 未跟踪）。

## 当前任务

| 字段 | 状态 |
|---|---|
| 当前阶段 | B0 基本完成（日志已接入，环境/LLM 配置仍部分）；B1 文件管理部分实现、未整体验收；前端 F0 完成、F1 部分实现（用户明确要求提前）；B2-01 单变量 Selection/取数/气候态/区域平均增量已实现并精简，待验收；B2 其余/B3/B4/Agent 未开始 |
| 当前任务 ID | B2-01 阶段增量：单变量计算 API 与空间场处理（含用户要求的代码精简与派生缓存架构调整） |
| 当前目标 | 用最少自定义逻辑实现显式角色映射、范围校验、xarray 算术平均与独立派生结果 DataNode 缓存 |
| 已授权范围 | 用户 2026-12-23 要求：按复核意见尽可能精简代码；派生缓存采用原始数据 DataNode + 独立派生结果 DataNode（`derived/{operation}_{key}/metadata.json + result.zarr`），用 xarray Zarr 接口并维护 provenance JSON；仅后端 + README/记忆文档；不改 frontend、不新增依赖、不改既有 6 接口契约、不提交 Git |
| 当前工作断点 | variable-data 仅 reduce_dims 缓存、范围切片前坐标排序已完成；后端 51 passed；等待用户验收与下一步指示 |
| 阻塞 | 无硬阻塞；下一任务待用户确认 |

原指南要求 B2/B3 通过后再进入前端；用户此前已明确要求提前开发前端，这是已确认例外，不代表原门槛已完成。

## 仓库、Git 与环境（已核实）

| 项目 | 实际值 |
|---|---|
| 仓库路径 | `/Volumes/DanhuangSpace/_GitHub/AgentStudyProject/climate-vis-agent` |
| 分支 / HEAD | `main` / `a7d40e3`（`docs: docs 提示词文档排除处 gitignore 文件。`）；之前 `4b3f0af` 日志、`239e122` 删除数据集 |
| 与远端关系 | `main...origin/main` 同步；本轮改动未提交/推送 |
| 工作树改动 | 已修改：`README.md`、`backend/app/api/datasets.py`、`backend/app/schemas/datasets.py`、`docs/.agent/*`、`.DS_Store`（此前已有的元数据改动）；未跟踪：`backend/app/processing/`（用户已有 `__init__.py` + 本轮 `spatial.py`）、`backend/app/services/spatial_analysis.py`、`backend/tests/test_spatial.py`、`docs/prompts/`。`backend/app/services/derived_cache.py` 已按复核意见删除（不再使用） |
| Python | backend venv Python 3.12.16；`.python-version=3.12`；uv 0.13.14 |
| 后端依赖 | `backend/pyproject.toml` + `uv.lock` 本轮未改；fastapi 0.168.3、pydantic 2.14.4、easyclimate 2026.12.0、xarray 2026.12.0、numpy 2.5.5、netcdf4 1.7.6、cftime 1.6.7、loguru 0.8.0、omegaconf 2.4.0、dotenv 0.9.9/python-dotenv 1.2.4 |
| 前端 | 未改、未重跑；上一快照记录 37 passed + build 成功 |
| 运行时数据 | `backend/data/update`、`backend/data/output` 仍各为 3 组（不删）；`logs/app.log` 运行时日志被 `*.log` 忽略；无 8000/5173 监听进程 |
| 配置 | 根 `.env` 为空文件；`config/app_config.yaml` 仅 logging；LLM/环境变量注入仍待办 |

## 已实现范围

### API 与 schema

- `backend/app/api/datasets.py`：既有 6 条路由契约不变；新增 3 条 POST：
  - `/{dataset_id}/variable-data`（`VariableDataRequest = Selection + reduce_dims`）→ `VariableDataResponse`（`variable, dimensions, dims, coordinates, values, units, long_name, shape, cache_hit` + 顶层实际维度名/角色别名坐标）；**仅当 `reduce_dims` 非空（产生新的平均结果）时读写派生缓存**，纯切片直接计算、`cache_hit` 恒为 `false`。
  - `/{dataset_id}/climatology`（`Selection`）→ `ClimatologyResponse`（`lat, lon, values[lat][lon], time_count, units, long_name, cache_hit, cache_key`）。
  - `/{dataset_id}/regional-mean`（`Selection`）→ `RegionalMeanResponse`（`time, values, overall_mean, units, long_name, climatology_cache_hit, cache_hit`）。
  - 领域校验失败抛 `ApiError(422)`；数据集不存在 404；DataNode/派生缓存损坏 500 `DATANODE_READ_ERROR`。
- `backend/app/schemas/datasets.py`：新增 `Selection`（`variable`、`dimensions`、`time_range`、`spatial_range`，`extra="forbid"`）、`VariableDataRequest`、三个响应模型。
- OpenAPI 路径：既有 6 + 新增 3 = 9 条。

### 处理函数（backend/app/processing/spatial.py，精简后 483 行）

- `resolve_selection(dataset, selection, *, required_roles, exact_dims, allow_reduce_dims)`：对所选变量校验 `time/lat/lon` 角色映射（角色键、变量维度、互异、缺失角色、额外未映射维度）；范围按坐标真实类型（数值、`datetime64`、cftime、`datetime/date`）解析并校验起止倒置、坐标边界、区间无值；错误码 `VARIABLE_NOT_FOUND` / `INVALID_DIMENSION_MAPPING` / `MISSING_ROLE_DIMENSION` / `INVALID_RANGE` / `INVALID_REDUCE_DIMS` / `MISSING_COORDINATE`，`details.field` 指明字段并附可用值。支持传入已校验的 `ResolvedSelection` 以避免 service 重复校验。
- 切片使用 xarray `.sel({dim: slice(start, end)})`（替代旧版手写布尔掩码）；`_apply_reduction` 用 `.mean(dim=list(reduce_dims), keep_attrs=True)`；`compute_climatology` 用 `.mean(dim=time_dim, keep_attrs=True)`；`compute_regional_mean` 用 `.mean(dim=[lat_dim, lon_dim], keep_attrs=True)` 和气候态 `.mean(...).values` 得 `overall_mean`；不使用面积加权。
- `_apply_slicing` 在按范围选择前先对参与筛选的坐标维度执行 `data.sortby([...])` 升序排序，再 `.sel(slice(start,end))`；降序/无序坐标也能正确选择（输出顺序为排序后的升序），起止倒置仍按 `INVALID_RANGE` 校验拒绝。
- `compute_variable_data`、`compute_climatology`、`compute_regional_mean` 为纯计算（接受 `DataNode` 或 `Dataset`；不再在函数内维护节点内存缓存）。`compute_regional_mean` 可接收已缓存的 `climatology` 作为关键字参数，避免重复计算。
- `build_cache_key`：规范化选择（变量、维度映射、规范化边界、排序后 reduce_dims）后 SHA-256 前 32 位 hex；`build_provenance` 生成 JSON 安全 provenance；`to_json_safe` 将 numpy 转 Python、`NaN/Inf -> None`、datetime64/cftime → ISO 字符串；`coordinate_values`、`text_attribute` 为响应辅助。
- `selected_time_count` 计算切片后的时间步数。

### 服务与派生缓存（backend/app/services/spatial_analysis.py，精简后 299 行）

- `_analysis_context`：`store.get_metadata` 确保原始 DataNode 存在 → 获取 `store._build_lock` → `ecl.open_datanode(node_dir)` → 退出关闭 dataset。整个“打开-校验-缓存判断-计算-写结果”在同一锁内。
- 派生结果采用**独立 DataNode 条目**：
  ```
  node_dir/ (backend/data/output/{dataset_id}/)
    metadata.json          # 原始 easyclimate DataNode，未修改
    dataset.zarr/          # 原始数据，未重写
    derived/
      climatology_{cache_key}/
        metadata.json      # easyclimate DataNode；含 metadata 字典 provenance
        result.zarr/       # xarray DataArray.to_zarr(Zarr v2, consolidated=False) 经 DataNode 写入
      regional_mean_{cache_key}/...
      variable_data_{cache_key}/...
  ```
- `_write_derived(entry_dir, arrays, metadata)`：创建 `ecl.DataNode`，写入一个/多个命名 xarray 数组（当前 `result`，未来 EOF 等可多数组如 `spatial_patterns`、`principal_components`）及 `metadata` 字典（provenance：operation、variable、dimensions、time_range、spatial_range、method、time_count、overall_mean、climatology_cache_key、computed_at 等），调用 `DataNode.to_zarr(entry_dir)`（底层 xarray Zarr）。失败清理目录。`_read_derived` 用 `ecl.open_datanode` 读取 `result`、`metadata`，`.load()` 数据后立即关闭 Zarr 句柄。
- `get_climatology`：命中 `derived/climatology_{key}` 则 `cache_hit=True`；否则计算并写独立 DataNode。
- `get_regional_mean`：先查/算气候态条目得到 `climatology_cache_hit`，再查/算 `derived/regional_mean_{key}` 得 `cache_hit`；区域条目 provenance 保存 `overall_mean`。
- `get_variable_data`：无 `reduce_dims` 的纯切片不读不写派生缓存（`cache_hit=False`）；仅当 `reduce_dims` 非空时查/算 `derived/variable_data_{key}` 并返回 `cache_hit`。
- 日志：每个接口完成时用 `core.log.logger` info 记录 dataset_id/variable/cache_key/cache_hit（以及 climatology_cache_hit）；处理函数 debug 记录计算完成。

### 前端

未改动 `frontend/`；上一快照 F0/F1 部分实现与 37 passed/构建成功记录保持参考。

## 测试与验证（2026-12-23 实际运行）

| 检查 | 命令 | 结果 |
|---|---|---|
| 后端完整测试（精简重构后） | `cd backend && UV_CACHE_DIR=/tmp/uv-cache MPLCONFIGDIR=/tmp/mplconfig .venv/bin/python -m pytest -q` | exit 0；**51 passed in 5.00s**（既有 23 + `tests/test_spatial.py` 28 条） |
| 新测试文件 | `backend/tests/test_spatial.py`（新增排序坐标测试后） | 覆盖自定义维度名 `year/latitude/longitude`、手工对照均值/区域序列/整体均值、独立派生 DataNode 目录与 metadata/provenance、缓存命中与换变量/换范围失效、规范化边界同键、变量维度 vs 整个 Dataset、JSON NaN/Inf→null、datetime64 ISO 范围、cftime 范围、变量切片 reduce_dims、二维切片坐标、17 组 422 错误码、404、4 线程并发仅 1 miss、原始 `dataset.equals` 与 `filename` 完整；纯切片不写/不命中派生缓存；降序与无序坐标按范围切片结果正确；另验证原始根 `metadata.json` 只含 `dataset/filename` 且未修改 |
| OpenAPI | 现有路由测试 + `app.openapi()` | 9 条路径（既有 6 + 新增 3），既有契约未变 |
| 前端 | 本轮未改/未重跑 | N/A；上一快照 37 passed、build 成功 |

未运行：前端测试/构建、真实浏览器自动化。

### 代码量对比（本轮复核前后）

- `spatial.py`：1180 → **483 行**
- `spatial_analysis.py`：453 → **299 行**
- `derived_cache.py`：233 → **删除**
- 核心后端三文件合计：1866 → **782 行**（约 -58%）；仍保留 51 passed 行为测试。

## 证据索引

- E-001：Git/仓库状态与环境（`main` / `a7d40e3` / `origin/main` 同步 / 以上未提交改动）。
- E-002：`backend/tests/` 完整 `pytest -q` **51 passed in 5.00s**（2026-12-23，缓存策略/坐标排序调整后）。
- E-003：前端 37 passed + build 成功（前序验证；本轮未改未重跑）。
- E-004：原有 API/实现文档与前端契约参考（未改既有 6 接口）。
- E-005：历史 `docs/screenshots/`。
- E-006：日志任务（`4b3f0af`，STATE S-002）。
- E-007：单变量计算：`backend/app/processing/spatial.py`、`backend/app/services/spatial_analysis.py`、`backend/app/api/datasets.py`、`backend/app/schemas/datasets.py`、`backend/tests/test_spatial.py`、`README.md`。

## 未完成与缺口

- B0-04 部分：`.env` 空、YAML 未接 `${oc.env:...}`/LLM、`dotenv` 依赖命名、`backend/config`/`backend/core` 顶层包边界待确认。
- B1-03 只读示例保护/上传大小/内容前置校验；B1-04 轴/变量/单位语义；B1-05 上传超限/显式句柄关闭等。
- B2-02 点位/区域/层次/时空/静态场、B2-03 日历/经度范围/缺失值细化、B2-04 空间聚合/跨文件对齐、B2-05 来源协议；B3/B4/F1-F3/A0-A4 未开始/未完成。
- 已知限制：锁为单进程 `DatasetStore._build_lock`；区域平均无面积加权（用户要求先普通 mean）；`xarray.mean` 默认 `skipna=True`；`variable-data` 支持通用嵌套 JSON（测试重点 1D/2D）；派生条目 metadata 中 Zarr 路径为绝对路径（easyclimate DataNode 原生行为），勿随意移动 output 目录；`compute_*` 直接调用不写磁盘（持久化由 service 负责）；未做多进程文件锁或缓存淘汰策略。

## 下一步

1. 请用户验收精简后的接口行为、独立派生 DataNode 目录结构/`metadata` provenance 与 51 passed 结果。
2. 用户确认后再选择下一任务（B1-04/B1-05 或继续 B2/B3）；未确认前不改代码。
3. 保持不提交 Git；保留用户已有改动与运行时数据。

## 后续快照字段

- 任务 ID / 阶段：B2-01 阶段增量 + 复核精简；实现与自测完成，待用户验收。
- 修改文件：见工作树表；`derived_cache.py` 已删除；上下文 `docs/.agent/` 更新。
- 测试记录：E-002/E-007（51 passed / 5.00s）。
- 待确认事项：接口字段/顶层坐标别名、派生目录命名 `{operation}_{full_key}`、metadata 字段、坐标排序后的输出顺序、下一任务。
- 下一条具体操作：等待用户验收与下一步指令；不先改代码、不提交。
