# Agent 接口文档

本文档描述 Climate Vis Agent 的 AI 分析能力：模型配置、聊天与 WebSocket 协议、工具调用、会话管理和绘图确认。Agent 通过 LangChain 的 `ChatOpenAI` 连接支持流式输出与函数调用的 OpenAI 兼容模型，并用 LangGraph 编排工具流程。

## 1. 配置

### 1.1 环境变量

首次在设置页保存前，Agent 使用项目根目录 `.env` 中的环境配置（环境变量可覆盖 `.env`）：

```dotenv
LLM_MODEL_NAME=your-tool-capable-model
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=your-api-key
```

- `LLM_MODEL_NAME`：模型名称，必需。
- `LLM_BASE_URL`：接口前缀（OpenAI 兼容），可选，默认 `https://api.openai.com/v1`。
- `LLM_API_KEY`：API 密钥，必需。只填占位符，不提交真实密钥。
- `LLM_REASONING_SUMMARY=auto`：可选，模型支持 OpenAI Responses API 公开思考摘要时开启；收到摘要后 Agent 页面显示可折叠的「思考摘要」并随该轮保存。

### 1.2 设置页与 LLM 设置接口

前端「用户设置 → LLM 配置」可在线修改模型配置，保存后立即生效，下一条 Agent 消息即使用新配置。设置保存在后端本机的 `backend/data/agent/llm-settings.json`，密钥仅在后端保存。

```
GET  /api/v1/settings/llm       # 读取当前设置（不返回密钥，仅返回 has_api_key）
PUT  /api/v1/settings/llm       # 保存并应用设置
POST /api/v1/settings/llm/test  # 用未保存的表单配置发送一次简短测试请求
```

- `GET` 返回 `{ model_name, base_url, reasoning_summary, has_api_key }`。
- `PUT` 请求体为 `{ model_name, base_url, reasoning_summary, api_key? }`；`api_key` 缺省保留当前密钥，空字符串表示清除。更换接口地址时必须重新输入密钥或显式清除。
- `POST /llm/test` 用表单当前的模型、地址、密钥发送简短请求，结果返回 `{ "message": "..." }`；只有点击「保存配置」才会更新 Agent。
- 相关错误码：`INVALID_MODEL_NAME`、`INVALID_BASE_URL`、`API_KEY_REQUIRED`（422），`SETTINGS_WRITE_FAILED`（500），`MODEL_CONNECTION_ERROR`、`MODEL_REQUEST_REJECTED`、`INVALID_MODEL_RESPONSE`、`EMPTY_MODEL_RESPONSE`（502），`MODEL_TIMEOUT`（504）。

### 1.3 用户头像接口

头像上传与预设选择位于 `/api/v1/settings` 下（与设置页共用）：

```
GET    /api/v1/settings/avatar                 # 读取头像（预设返回重定向，自定义返回 PNG）
GET    /api/v1/settings/avatar/selection       # 读取当前预设编号
PUT    /api/v1/settings/avatar                 # 上传头像（PNG/JPEG/WebP，≤5 MB，宽高 ≤1024px）
PUT    /api/v1/settings/avatar/preset/{n}      # 选择预设头像（1~7）
DELETE /api/v1/settings/avatar                 # 恢复默认头像
```

上传的头像统一裁成 256×256 的 PNG，保存在 `backend/data/agent/user-avatar`。

## 2. 聊天接口

### 2.1 同步 HTTP 聊天

```
POST /api/v1/agent/chat
```

请求体：

```json
{
  "message": "检查当前变量，并识别 20 到 80 年之间的显著周期。",
  "context": {
    "dataset_id": "00000000000000000000000000000000",
    "selection": { "variable": "temperature", "dimensions": { "time": "year" } }
  },
  "conversation_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "create_conversation": true
}
```

- `message`：1~4000 字符的用户消息。
- `context.dataset_id`：标为「当前」的数据集；`context.selection` 为当前变量选择；`context.reference_datasets` 用于跨文件空间分析的参考数据集与变量。
- `conversation_id` / `create_conversation`：新会话首条消息同时提供客户端 UUID `conversation_id` 与 `create_conversation: true`；后续消息仅传同一个 `conversation_id` 即可保存本轮并参考最近最多六轮已回答历史。省略会话 ID 时按独立消息处理，不写历史。

响应（`ChatResponse`）：

```json
{
  "status": "completed",
  "answer": "……",
  "reasoning_summary": null,
  "timeline": [],
  "tool_calls": [ { "id": "...", "name": "identify_period", "arguments": {}, "duration_ms": 123.4 } ],
  "results": [],
  "plot_checkpoints": [],
  "turn_id": 1
}
```

- `status`：`completed`（完成）、`awaiting_mapping`（等待绘图维度映射）、`limit_reached`（达到工具额度，含本轮已完成结果）。
- `answer`：模型正文；`tool_calls`：工具调用记录；`results`：结构化工具结果（含实际 `selection` 与数据）；`plot_checkpoints`：待确认的绘图检查点。
- 模型收到计算摘要用于总结，完整数据随响应返回前端并保存到会话历史；工具失败在对应调用的 `error` 中记录。

错误码：模型未配置返回 `503 AGENT_NOT_CONFIGURED`，上游失败返回 `502 MODEL_ERROR`，超时返回 `504 MODEL_TIMEOUT`。

### 2.2 WebSocket 通信

```
WS /api/v1/agent/ws
```

用于流式接收模型正文、工具进度与分析结果。客户端连接后每次发送一条命令并等待本轮结束；连接可复用，发送后续消息或确认绘图映射。

连接校验：仅接受同源连接（Origin 缺失视为同源；跨站请求以关闭码 `1008` 拒绝）。部署反向代理时需转发 WebSocket Upgrade 并保留浏览器使用的 `Host`；开发环境 Vite 已配置该代理。

#### 消息类型

| 方向 | `type` | 字段与用途 |
| --- | --- | --- |
| 客户端 → 服务端 | `chat` | `request` 使用 2.1 的聊天请求格式 |
| 客户端 → 服务端 | `resume_plot` | `conversation_id`、`turn_id`、`request`（含 `tool_call_id`、`dimensions`） |
| 服务端 → 客户端 | `model_started` | 一次模型调用开始，后续片段属于这次调用 |
| 服务端 → 客户端 | `answer_delta`、`reasoning_delta` | `text` 为新增正文或公开摘要 |
| 服务端 → 客户端 | `tool_started` | `call` 含调用 ID、工具名与已校验参数 |
| 服务端 → 客户端 | `tool_finished` | `call` 含耗时与错误，`result`/`checkpoint` 可用时返回 |
| 服务端 → 客户端 | `completed`、`error` | `response` 为完整响应；失败返回 `status` 与 `error` |

命令成功写入历史后才发送 `completed`。浏览器断开时，已开始的操作仍可写入历史；下一条命令建立新连接。

## 3. Agent 工具

Agent 通过受控工具调用后端业务服务，不执行模型生成的任意代码或图表脚本。工具参数由 Pydantic 校验，拒绝多余字段与非有限数值。

| 工具 | 说明 |
| --- | --- |
| `inspect_dataset` | 检视当前数据集的变量、坐标、维度、形状与单位。 |
| `identify_period` | 复用周期识别服务，识别显著周期。 |
| `power_spectrum` | 功率谱，支持周期图（periodogram）与 REDFIT。 |
| `wavelet_analysis` | 小波分析，支持 Morlet、Paul、DOG；REDFIT 与小波需一维序列。 |
| `summarize_series` | 描述统计：统计表、分位数、直方图。 |
| `emd_decomposition` | EMD / EEMD 分解。 |
| `preview_preprocessing` | 按给定顺序预览去趋势、标准化、滑动平均、去季节循环。 |
| `spatial_analysis` | 空间分析：EOF、趋势与 MK 检验、线性回归、Theil–Sen、相关/滞后相关、型态相关、偏度/峰度。 |
| `plot_time_series` | 绘制当前数据集时间序列。 |
| `plot_spatial_field` | 绘制当前数据集二维空间场。 |

### 3.1 链式调用与预处理结果引用

- `preview_preprocessing` 返回的 `result_id` 可作为后续分析工具的 `input_result_id`，实现「先做 4 点滑动平均，再对小波分析」这类链式调用；描述统计、功率谱、周期识别、空间分析也能接收该输入。
- 明确要求「分别对原数据执行」时，各工具独立使用当前选择。链式一维分析优先采用指定的平均维度；未指定时对剩余非时间维度做等权平均，传 `reduce_dims: []` 可保留各维度。
- 工具调用记录显示链式输入编号和实际归约维度。

### 3.2 绘图与维度映射

- 发送「绘制这个数据集的时间序列」或「绘制这个数据集的空间场」，Agent 分别调用 `plot_time_series` 或 `plot_spatial_field`。绘图优先使用工作台选中的变量、维度映射和范围；只选数据集时自动使用唯一可绘制变量。
- 无法确定绘图维度时，聊天显示「维度角色映射」表单并预填已识别角色，用户选择后点击「继续绘图」；此时响应 `status` 为 `awaiting_mapping`，并返回 `plot_checkpoints` 与 `turn_id`。
- 工作台与 Agent 共用按数据集 ID 和变量名保存的维度映射：工作台在「维度角色映射」区保存，Agent 在绘图检查点确认或图表上「修改维度映射」后保存并重绘。
- 时间序列保留时间轴，多维空间场保留经纬度轴；其余维度在所选范围内等权平均。绘图工具复用 `variable-data` 服务，聊天前端复用工作台的折线与等值图组件。

## 4. 会话历史与管理

会话保存在后端本机的 `backend/data/agent/history.sqlite3`。侧栏「新对话」先打开草稿，首条消息提交后会话与首轮记录一起保存；首条消息作为会话标题，历史保留每轮的数据选择、最终答复及工具结果。新回复的 `timeline` 按执行顺序保存公开的中间回复与对应工具调用 ID，刷新或服务重启后可重新展开。

```
GET    /api/v1/agent/conversations                         # 按最近活动列出会话
GET    /api/v1/agent/conversations/{id}/turns              # 分页读取历史（limit、before）
POST   /api/v1/agent/conversations/{id}/turns/{turn_id}/resume-plot  # 确认映射并续画
DELETE /api/v1/agent/conversations/{id}                    # 删除会话及历史
```

- `GET .../turns` 支持 `limit`（1~100，默认 30）与 `before`（轮次 id 游标），返回时间正序轮次与下一页游标 `next_before`。
- `resume-plot` 提交 `{ "tool_call_id", "dimensions", "replace" }`；编辑已完成的图表附带 `replace: true`。接口使用原数据集、变量和范围计算，返回更新后的整轮响应，并保存确认的映射。
- 删除会话成功返回 `204`；会话有消息正在处理时返回 `409 CONVERSATION_BUSY`；会话不存在返回 `404 CONVERSATION_NOT_FOUND`。

## 5. 共享维度映射

```
GET /api/v1/datasets/{dataset_id}/dimension-mapping?variable={name}
PUT /api/v1/datasets/{dataset_id}/dimension-mapping?variable={name}
```

工作台和 Agent 共用按数据集 ID 与变量名保存的维度映射。首次设置前读取返回 `{"dimensions": null}`；`PUT` 提交 `dimensions` 保存映射，角色值为 `null` 表示未映射。重新载入的映射改变坐标轴时，工作台会清空对应轴的旧筛选范围。

## 6. 边界与错误

- 单次请求最多处理十个工具调用；超出额度返回 `status: "limit_reached"` 和本轮已完成结果。
- 工具参数不合法返回 `INVALID_TOOL_ARGUMENTS`；未注册工具返回 `UNKNOWN_TOOL`；找不到引用的预处理结果返回 `INPUT_RESULT_NOT_FOUND`；未选数据集/变量分别返回 `MISSING_DATASET` / `MISSING_SELECTION`。
- WebSocket 收到无法校验的命令时回送 `422 VALIDATION_ERROR` 并继续等待；其余异常回送 `500 INTERNAL_ERROR`。

后端从 [`runner.py`](../backend/app/agent/runner.py) 编译工作流：模型节点审核本批调用的 ID 和预算，`ToolNode` 执行 [`tools.py`](../backend/app/agent/tools.py) 注册的工具，工具消息回到模型后继续生成答复。工具通过 `ToolRuntime` 读取本轮数据选择，通过 `ToolMessage.artifact` 保留完整分析结果及调用记录，模型收到供总结用的结果摘要。
