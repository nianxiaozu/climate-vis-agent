# HANDOFF.md — 最近一次上下文交接

> 交接 H-005；对应 STATE **S-005**；任务 **B2-01 阶段增量（精简 + 独立派生 DataNode + 缓存/坐标排序调整）**；时间 2026-12-23（Asia/Shanghai）。
> 上下文文件实际目录为 `docs/.agent/`（`docs/` 已被纳入 Git 跟踪；`docs/prompts/` 保持未跟踪）。

## 1. 交接摘要

- 当前阶段：B0 基本完成；B1 部分；前端 F0/F1 部分（用户明确提前）；B2-01 增量实现已精简待验收；其余 B2/B3/B4/Agent 未开始。
- 用户复核意见：上一版 1180 行 `spatial.py` + 453 行 `spatial_analysis.py` + 233 行 `derived_cache.py` 过度防御；要求尽可能精简，并改用“原始数据 DataNode + 独立派生结果 DataNode（Zarr + provenance JSON）”架构。
- 本轮已完成：
  - 删除 `backend/app/services/derived_cache.py`（手写 DataNode 元数据/增量存储层）。
  - `backend/app/processing/spatial.py` 重写：**483 行**（原 1180）。切片改用 xarray `.sel(slice(...))`；均值用 `.mean(keep_attrs=True)`；计算函数改为纯计算；范围解析合并为 `_parse_range`；错误 details 精简但保留 `field` 与可用值；不再维护节点内缓存。
  - `backend/app/services/spatial_analysis.py` 重写：**299 行**（原 453）。缓存改为独立派生结果 DataNode：`output_dir/{dataset_id}/derived/{operation}_{cache_key}/metadata.json + result.zarr`；`_write_derived` 创建 `ecl.DataNode` 写一/多个命名数组 + `metadata` 字典后 `to_zarr(entry_dir)`；`_read_derived` 用 `ecl.open_datanode` 读取、`.load()` 后关闭；`_analysis_context` 在 `DatasetStore._build_lock` 内完成打开-校验-计算-写回；气候态/区域平均/变量切片各自缓存条目；区域平均条目 metadata 保存 `overall_mean`；`compute_regional_mean` 可接收已缓存气候态避免重复计算。
  - `backend/tests/test_spatial.py` 更新为新目录结构与 metadata 断言；保留 27 条测试（841 行）。
  - `README.md` 更新派生缓存结构/接口说明。
  - 按用户 2026-12-23 追加要求：`get_variable_data` 仅在 `reduce_dims` 非空（产生新平均数据）时读写派生缓存；纯切片直接计算且 `cache_hit=False`、不产生 `derived/variable_data_*`。
  - `_apply_slicing` 在范围选择前对参与筛选的坐标维度执行 `sortby` 升序排序，降序/无序坐标也能正确 `.sel(slice)`；新增降序/无序坐标 API 测试。
  - `docs/.agent` 更新至 S-005/H-005。
- 实测：`cd backend && UV_CACHE_DIR=/tmp/uv-cache MPLCONFIGDIR=/tmp/mplconfig .venv/bin/python -m pytest -q` → **51 passed in 5.00s**（exit 0；既有 23 + 新增 28）。
- 原始 `dataset`/`filename` 与根 `metadata.json` 未改（根 metadata 仅 `dataset`、`filename`）；派生条目是独立 DataNode，删除数据集时随整体 `output/{dataset_id}` rmtree 清理。
- Git：HEAD `a7d40e3`，`main...origin/main` 同步；本轮未提交/推送。改动：`README.md`、`backend/app/api/datasets.py`、`backend/app/schemas/datasets.py`、`docs/.agent/*`（之前已存在 `.DS_Store` 改动保留）；未跟踪：`backend/app/processing/`、`backend/app/services/spatial_analysis.py`、`backend/tests/test_spatial.py`、`docs/prompts/`。未改 `frontend/`、`pyproject.toml`、`uv.lock`、运行时数据。
- 关键限制：单进程 `DatasetStore._build_lock`；无面积加权（`xarray.mean` 默认 `skipna=True`）；`variable-data` 通用嵌套 JSON（测试重点 1D/2D）；派生 DataNode metadata 绝对路径，勿随意移动 output 目录；`compute_*` 纯计算，不直接写磁盘。
- 未解决待办（非本轮范围）：`.env` 空/LLM 配置接入；`dotenv` 依赖命名；`backend/config`、`backend/core` 顶层包边界；B1-04/B1-05；B2-02~05、B3、B4、F2/F3、A0-A4。

## 2. 恢复阅读顺序

1. `docs/AGENTS.md`
2. `docs/.agent/STATE.md`（S-005）
3. `docs/.agent/HANDOFF.md`（H-005）
4. `docs/.agent/TODO.md`
5. `docs/.agent/PROJECT.md`
6. `docs/.agent/{INDEX.md,DECISIONS.md,MEMORY.md}`（D-023/D-024、EXP-007/EXP-008）
7. 代码/文档：`backend/app/processing/spatial.py`、`backend/app/services/spatial_analysis.py`、`backend/tests/test_spatial.py`、`README.md` 单变量计算章节。

## 3. 精确断点与下一条安全操作

- 断点：精简重构与测试完成；**等待用户验收并确认下一步**。
- 已存在且不要重复：不要恢复 `derived_cache.py` 或旧的根 `node["derived"]` 内嵌方案；不要再次把 `node.to_zarr(node_dir)` 写回原始 DataNode；不要再改回 1180 行版本。
- 下一条安全操作：向用户展示精简后的行数/结构/测试结果，等待验收；未确认前不改代码。
- 后续候选：B1-04（轴/变量/单位语义）、B1-05（上传大小/安全/句柄）或继续 B2-02~05；由用户选择。

## 4. 关键约束与待确认问题

- API First、Router→Service→Adapter/Repository、真实 xarray 计算、JSON 安全；不改既有 6 接口契约；不动 frontend；不新增依赖；不提交 Git。
- 追加规则：`variable-data` 纯切片不入缓存，仅 `reduce_dims` 平均值缓存；范围切片前对坐标升序排序再选择（输出为排序后的升序顺序，倒置范围仍报错）。
- 角色映射只允许 `time/lat/lon` 键，值必须属于**所选变量的维度**；`climatology`/`regional-mean` 要求变量维度恰好被三角色覆盖；`variable-data` 按需校验范围引用的角色。
- 派生缓存键 SHA-256 前 32 hex，由 `(variable, 规范化 dimensions, 规范化 time_range/spatial_range[, reduce_dims])` 生成；目录名为 `{operation}_{cache_key}`；同一请求第二次命中 `cache_hit=True`；区域平均返回 `climatology_cache_hit`。
- 错误码：422 `VARIABLE_NOT_FOUND` / `INVALID_DIMENSION_MAPPING` / `MISSING_ROLE_DIMENSION` / `INVALID_RANGE` / `INVALID_REDUCE_DIMS` / `MISSING_COORDINATE`；404 `DATASET_NOT_FOUND`；500 `DATANODE_READ_ERROR`。
- 未确认：响应顶层动态坐标别名是否符合前端预期；`derived` 目录名是否用完整 32 位 key；metadata 需要哪些 provenance 字段；下一个任务。
- 运行时 `backend/data` 与 `.env` 不要删除/覆盖。

## 5. 证据与验证定位

- E-001：Git/仓库状态。
- E-002：`backend/tests/` → **51 passed in 5.00s**（2026-12-23）。
- E-003：前端 37 passed + build 成功（前序；本轮未重跑）。
- E-006：日志任务（4b3f0af，S-002）。
- E-007：本轮单变量计算/精简重构/调整：`spatial.py`、`spatial_analysis.py`、`test_spatial.py`（28 条新增测试）、`README.md`（共 51 passed）。

## 6. 写入与回读状态

- 已写入：业务代码/README/测试；`docs/.agent/{STATE,HANDOFF,TODO,DECISIONS,MEMORY,INDEX,PROJECT}`。
- 未提交、未推送；未改 frontend/依赖/运行时数据。
- 回读与交叉引用：STATE S-005 / HANDOFF H-005 / TODO / INDEX 一致；pytest 51 passed 为最新真实结果。
