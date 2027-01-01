# 架构说明

本文档描述 Climate Vis Agent 的整体架构、模块职责、核心数据流、缓存机制与 Agent 工作流。

## 1. 总体架构

项目为前后端分离的模块化单体：

```text
浏览器
 ├── 数据工作台 /workspace   ─┐
 └── Climate Agent /chat     ─┤  两者共用同一后端业务服务、数据集目录
                              │  与 ECharts 图表组件，各自维护选择状态
                 REST / WebSocket（Vite 代理到 127.0.0.1:8000）
                              ▼
                    FastAPI 路由层（api/）
                              │
            ┌─────────────────┼──────────────────┐
            ▼                 ▼                  ▼
      数据集/分析服务      预处理/空间服务      Agent 编排（LangGraph）
   （dataset_store、      （preprocess_service、（agent/runner、tools）
     spatial_analysis、     spatial_statistics）
     services/analysis）
            │                 │                  │
            └────────┬────────┴──────────────────┘
                     ▼
         处理层（processing/）：选择解析、预处理算子、分析算法
                     │
                     ▼
        科学计算库：xarray / netCDF4 / easyclimate / SciPy / numba
                     │
                     ▼
        存储：backend/data/update（源文件）+ backend/data/output（DataNode 缓存）
```

核心依赖方向：**Router → Service → Processing → 科学库**；**Agent Tool → Service**。业务层与 HTTP、Agent、UI 解耦，GUI 与 Agent 共用同一套 service。同进程的 Agent 直接调用服务函数，不绕回本机 HTTP。

## 2. 后端模块职责

| 目录 | 职责 |
| --- | --- |
| `app/api/` | 路由层：`datasets.py`（数据集/计算/预处理）、`analysis.py`（时序与空间分析）、`agent.py`（聊天/WebSocket/会话）、`settings.py`（LLM 设置）、`avatar.py`（头像）、`health.py`（健康检查）。 |
| `app/schemas/` | Pydantic 请求/响应模型，定义类型化契约（`datasets.py`、`analysis.py`、`preprocess.py`、`spatial_statistics.py`、`agent.py`、`agent_stream.py`）。 |
| `app/services/` | 业务服务：`dataset_store.py`（源文件与 DataNode 生命周期）、`nodes.py`（DataNode 读写边界）、`derived_cache.py`（派生结果缓存）、`spatial_analysis.py`、`preprocess_service.py`、`spatial_statistics.py`、`services/analysis/`（时序分析服务）、`conversation_store.py`（会话与映射）。 |
| `app/processing/` | 纯计算：`selection.py`（选择解析）、`preprocess/`（时序/空间算子）、`analysis/`（谱、小波、周期、相关、统计）。 |
| `app/agent/` | Agent：`runner.py`（LangGraph 工作流）、`tools.py`（工具注册）、`model.py`、`plotting.py`、`spatial.py`、`result_summaries.py`、`prompt/`。 |
| `app/core/` | `config.py`（数据目录路径）、`errors.py`（统一错误）、`prompt.py`。 |
| `config/`（backend 下） | `app_config.py` 用 OmegaConf 读取根目录 `config/app_config.yaml`，生成结构化 `AppConfig`。 |
| `core/`（backend 下） | `log.py` 用 loguru 初始化统一日志（控制台 + 文件）。 |

## 3. 前端模块职责

| 目录 | 职责 |
| --- | --- |
| `src/api/` | 后端接口封装：`client.ts`（REST）、`agentSocket.ts`（WebSocket）、`types.ts`。 |
| `src/components/` | `layout/`（Header、AppShell）、`navigation/`（Toolbar、Sidebar）、`charts/`（ECharts 封装与导出）、`common/`（按钮、状态、头像等）。 |
| `src/features/` | 业务模块：`workspace/`（数据集会话、数据结构、地图、图表、预处理、时序/空间分析视图）、`chat/`（会话、输入、工具记录、结果展示、绘图映射）、`registry.ts`（Feature Registry：功能分组、状态与可用性）。 |
| `src/pages/` + `src/router.tsx` | 页面与路由：`HomePage`（`/` 首页）、`WorkspacePage`（`/workspace`）、`ChatPage`（`/chat`）、`SettingsPage`（`/settings`）。 |
| `src/theme/` | `tokens.ts`、`antd-theme.ts`、`global.css` 统一颜色、字号、间距、圆角与 Ant Design 主题。 |

Feature Registry 统一登记功能分组与状态（`active` / `planned` 等），未接入的功能明确禁用并标注。工作台与聊天共用 `variable-data` 服务与折线/等值图组件。

## 4. 核心数据流

1. **上传**：`DatasetStore.save_upload` 校验后缀（`.nc`/`.nc4`/`.cdf`），生成 `uuid4().hex` 作为 `dataset_id`，在 `data/update` 的临时目录中复制流，完成后整体重命名为 `data/update/{dataset_id}/`（列表/下载只看到完整文件）。
2. **元数据**：`DatasetStore.open_dataset` 在数据集锁内检查 `data/output/{dataset_id}/metadata.json`；缺失时用 `xarray.open_dataset(engine="netcdf4")` 打开源文件，`write_node` 写入 DataNode，再 `open_node` 打开并提取元数据。
3. **计算**：路由 → `processing/selection.py` 解析维度映射、类型、范围与切片 → `services/` 在 `xr.DataArray` 上执行 → `derived_cache.write` 持久化派生结果 → 组装响应返回前端。
4. **可视化**：前端把响应中的 `dims`/`coordinates`/`values` 映射为 ECharts option，工作台与聊天共用图表组件。

## 5. NetCDF 与 DataNode 处理流程

- 原始文件保存在 `backend/data/update/{dataset_id}/`，是本地运行产物，不提交 Git（`data/update/.gitkeep` 保留目录）。
- 首次读取时，`xr.Dataset` 被放入 `easyclimate.DataNode`，保存到 `backend/data/output/{dataset_id}/`（`metadata.json` + `dataset.zarr`）。之后直接用 `easyclimate.open_datanode` 读取缓存，不依赖原始文件。
- `services/nodes.py` 是 DataNode 的读写边界：`open_node`（打开并校验数据集）、`write_node`（新建节点，已存在不完整目录则先删除）。easyclimate 在 `metadata.json` 中记录 Zarr 的绝对路径，因此节点目录不宜移动。

## 6. 缓存机制

### 6.1 原始 DataNode 缓存

按数据集 ID 保存于 `data/output/{dataset_id}/`，由 `DatasetStore.open_dataset` 惰性构建，后续读取命中缓存。

### 6.2 派生结果缓存

`services/derived_cache.py` 为「每个选择 + 每种计算」独立保存一个派生 DataNode：

- 目录：`data/output/{dataset_id}/derived/{operation}_{cache_key}/`（`result.zarr` + `metadata.json`）。
- 缓存键：对 `{variable、dimensions、time_range、spatial_range、reduce_dims}` 及附加参数（工具版本、请求选项、依赖库版本、`preprocess_version` / 分析版本）按键排序 JSON 编码后取 SHA-256 前 32 位。
- 命中条件：`metadata.json` 与 `result.zarr` 同时存在；读失败统一转为 `DATANODE_READ_ERROR`。
- 版本升级（如 `preprocess_version` 或分析版本递增）后旧缓存不会命中，也不会被自动删除。原始 DataNode 独立保留。

### 6.3 并发与删除

`DatasetStore` 按数据集 ID 维护进程内弱引用锁，`open_dataset`、构建与 `delete_dataset` 共用同一把锁。不同数据集可并发处理；共享写入目录时应使用单个后端进程。

## 7. Agent 工作流

Agent 使用 LangChain 模型与工具、LangGraph `StateGraph` 编排单轮对话：

```text
START ──(spectrum_update?)──> model ──> tools ──> report_invalid_calls
                                   │            │
                                   └─ 无工具调用 ┴─> after_tools ──> model / spectrum_answer / END
```

- 状态 `ChatState`：`MessagesState` + `limit_reached` + `spectrum_update`；上下文模型 `ToolContext` 携带 `DatasetStore`、当前选择、已保存映射、参考数据集等。
- `call_model` 节点：绑定工具，校验调用 ID/名称是否缺失或重复，统计用量（`MAX_TOOL_CALLS = 10`），按有效调用/无效调用/可见正文分别路由到 `tools`、`report_invalid_calls` 或 `END`。
- `tools` 节点：`ToolNode` 执行 `tools.py` 注册的 10 个工具，`record_tool_call` 记录参数、耗时并发布进度事件；工具结果通过 `ToolMessage.artifact` 保留完整数据与调用记录，模型只收到供总结用的摘要。
- `report_invalid_calls`：为模型返回的无效调用补写错误消息。
- 明确的功率谱范围修改走 `spectrum_answer` 分支直接以本轮结果作答。
- 存在绘图检查点（维度映射待确认）时结束本轮，等待用户确认；否则回到 `model` 继续推理。
- 执行参数：`max_concurrency = 1`（保留工具执行顺序），`recursion_limit = 3 × MAX_TOOL_CALLS + 2`。
- 历史上下文：最近 `HISTORY_TURN_LIMIT = 6` 轮已回答历史，按类型压缩为证据（周期/绘图/其他分析分别摘要），受 `HISTORY_TOKEN_LIMIT = 4000` 预算约束。

流式模式下，`chat` 同时订阅 `custom` 与 `values` 两种 stream 模式：`custom` 事件（`model_started`、`answer_delta`、`reasoning_delta`、`tool_started`、`tool_finished`）由 `publish` 回调转发，`values` 更新最终状态。

## 8. 配置与数据路径

| 路径 | 用途 |
| --- | --- |
| `config/app_config.yaml` | 日志输出与 `max_result_values`（默认 1,000,000）。 |
| `backend/config/app_config.py` | 配置加载，含 `max_preprocess_values`（默认 100,000,000）等默认值。 |
| `.env`（项目根目录） | LLM 环境变量（`LLM_MODEL_NAME`、`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_REASONING_SUMMARY`）。 |
| `backend/data/update/` | 上传源文件与派生数据集（Git 忽略）。 |
| `backend/data/output/` | 原始 DataNode 与派生结果缓存（Git 忽略）。 |
| `backend/data/agent/` | 会话历史（`history.sqlite3`）、LLM 设置（`llm-settings.json`）、用户头像（`user-avatar`）。 |
| `logs/` | 运行日志（`dev.sh` 重定向，`app.log` 由 loguru 写入）。 |
