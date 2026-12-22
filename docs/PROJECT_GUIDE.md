# Climate Vis Agent

## 项目开发与学习指导文件

> **项目定位**：从零重建古气候数据分析可视化平台，保留专业 GUI 操作模式，并新增独立 AI Chat 页面。
>
> **开发方法**：API First、模块化单体、成熟科学计算库优先、逐步交付、测试驱动验证。
>
> **学习重点**：Python 后端、业务流程、接口设计、前后端协作、Agent 工具调用与工作流，而非自行推导和实现复杂气候分析算法。
>
> **文档状态**：设计草案。旧版 README.md 是功能需求来源，不继承旧代码。本文没有运行旧项目，也未在线核验科学计算库当前版本的具体 API；所有库能力映射均须通过小型实验验证。

## 1. 项目背景与边界

### 1.1 旧项目参考

旧版 PaleoVis README 描述了 FastAPI + xarray 后端、原生 JS / Canvas / SVG 前端，以及文件管理、数据集查询、地图、时序预处理、八类分析、跨文件对比和导出功能。旧文档还记载了 68 个测试用例，但新项目不能将这些测试视为已经通过。

旧项目因 Vibe Coding 产生的维护困难，不作为二次开发基础。新建仓库，重新设计 API、服务层、数据协议、测试和前端组件。可以参考旧版 README、截图、数据样本和操作流程；不直接复制旧项目业务代码或全局状态设计。

### 1.2 产品目标

-   专业分析工作台：用户通过文件选择、菜单、参数面板、地图和图表完成气候分析。
-   独立 AI Chat：用户点击顶部 Agent 按钮，进入独立路由，通过自然语言调用气候分析工具，在聊天消息中展示图表、指标、分析摘要和来源。
-   两个页面共享同一套后端业务服务、数据集目录、分析结果协议与 ECharts 组件。
-   不要求用户通过聊天才能完成传统分析；不将 Agent 设计为右侧停靠面板。
-   Agent 不模拟 GUI 点击，不另写一套科学计算逻辑。

### 1.3 非目标

不从零实现成熟科学算法，不训练大模型，不一开始使用微服务、Kubernetes、多智能体、复杂权限系统或向量数据库。不追求一次性复刻旧项目全部功能。先完成可验证的核心链路，再扩展功能。

## 2. 产品概念与页面规划

### 2.1 专业工作台 `/workspace

SVG 图片参照“/docs/workspace.svg”
``` text
┌──────────────────────────────────────────────────────────────────────────┐
│ Climate Vis Agent      古气候数据分析可视化系统            [✦ Agent]  服务状态 │
├──────────────────────────────────────────────────────────────────────────┤
│ 文件 ▾   时序分析 ▾   高级分析 ▾   对比工具 ▾        上传  下载  删除    │
├───────────────────────┬──────────────────────────────────────────────────┤
│ 数据文件              │ 数据视图 | 地图视图 | 图表视图 | 分析视图         │
│ sample_climate.nc     │                                                  │
│ AMV_series.nc         │   xarray.Dataset 摘要 / ECharts 图表 / 地图        │
│                       │                                                  │
│ 数据选择              │   变量、维度、坐标、属性                          │
│ 变量 [AMV ▾]          │   或当前分析结果                                 │
│ 时间范围 ○━━━━━━○     │                                                  │
│ 点位 / 区域 / 层次    │   [参数面板] [应用并计算] [导出]                  │
└───────────────────────┴──────────────────────────────────────────────────┘
```

具体 UI 重新实现。根据数据布局决定可用视图，不为纯时间序列显示地图。

### 2.2 独立 AI Chat `/chat`

SVG 图片参照“/docs/chat.svg”
``` text
┌──────────────────────────────────────────────────────────────────────────┐
│ Climate Vis Agent · Climate Agent                 [返回分析工作台]  [新对话]  │
├──────────────────────┬───────────────────────────────────────────────────┤
│ 会话列表             │ 当前数据：AMV_series.nc / AMV     [更换数据]      │
│ + 新对话             │                                                   │
│ AMV 周期分析         │ 用户：绘制 AMV 序列并计算功率谱。                 │
│ 降水区域对比         │                                                   │
│                      │ Agent：已检查时间坐标和采样间隔。                 │
│ 数据上下文           │ ┌─────────────────────────────────────────────┐   │
│ 文件 / 变量          │ │ 工具记录：读取 → 预处理 → 功率谱 → 结果校验 │   │
│ 时间 / 空间范围      │ └─────────────────────────────────────────────┘   │
│                      │ ┌─────────────────────────────────────────────┐   │
│                      │ │ ECharts：AMV Time Series                    │   │
│                      │ │    ╱╲╱╲     ╱╲     ╱╲                      │   │
│                      │ └─────────────────────────────────────────────┘   │
│                      │ ┌─────────────────────────────────────────────┐   │
│                      │ │ ECharts：Power Spectrum                    │   │
│                      │ │       ╱╲        ╱╲                          │   │
│                      │ └─────────────────────────────────────────────┘   │
│                      │ 摘要 / 方法 / 参数 / 来源 / 警告                  │
│                      │ [查看数据] [在工作台打开] [导出结果]              │
│                      ├───────────────────────────────────────────────────┤
│                      │ 输入自然语言分析请求……                  [发送]  │
└──────────────────────┴───────────────────────────────────────────────────┘
```

以上为文本线框，曲线和对话仅为概念示例，不代表真实数据计算。会话列表和持久化可后置，第一版只做单会话。

### 2.3 页面切换与上下文

-   React Router 管理 `/workspace` 和 `/chat`；首页默认工作台。
-   点击 Agent 按钮进入 Chat 页面，不弹出右侧面板。
-   可将工作台当前文件、变量、时间范围、区域、预处理配置作为初始 Chat 上下文；Chat 中可独立选择或修改。
-   工作台与 Chat 共享文件目录和结果资源，但各自维护选择状态，避免聊天中的参数改变无意覆盖工作台。
-   发送消息时冻结上下文快照；结果与请求、数据集版本、参数关联。
-   返回工作台恢复之前选择和视图；第一版可通过顶层 Context 保留状态，刷新后的恢复按需实现。
-   "在工作台打开"是显式动作：校验结果来源后加载结果，必要时提示确认参数变化。
-   Chat 中的图表是正常 ECharts 组件，不是模型生成的 HTML 或任意 JS。
-   用户可查看实际工具调用、参数、耗时、错误；不展示或要求模型隐藏推理过程。

## 3. 旧版功能需求清单与优先级

以下功能来自旧 README，优先级是新版规划建议。P0 是首条可运行链路；P1 是基本功能恢复；P2 是高级能力，不要求八周内全部完成。

| 模块 | 旧版功能参考 | 新版优先级 |
| --- | --- | --- |
| 文件 | 上传 nc/nc4/cdf、列表、元数据、下载、删除、只读示例 | P0（下载删除可在首链路后补齐） |
| 数据集 | 维度、坐标、变量、属性、统计摘要、坐标轴识别 | P0 |
| 取数 | 纯时序、点位、区域、时间、层次选择 | 纯时序 P0；其余 P1 |
| 空间聚合 | mean / sum / std | P1 |
| 图表 | 时序折线、直方图、原始与处理后曲线 | 折线 P0；其余 P1 |
| 预处理 | 去趋势、低通/高通/带通、z-score | P1 |
| 功率谱 | 周期图、REDFIT、MTM、红噪声/蒙特卡洛阈值 | 周期图 P1；其余 P2 |
| 小波 | Morlet / Paul / DOG、全局谱、显著性、影响锥 | Morlet P1；其余 P2 |
| 周期识别 | 自相关、AR(1) 置信带、Burg 最大熵谱 | 自相关 P1；其余 P2 |
| 突变检测 | Mann-Kendall、滑动 t、Pettitt | P2 |
| 交叉谱 | 相干谱、相位谱、线性/对数轴、最大周期显示 | P2 |
| EEMD | 分量、残差、集合次数、噪声种子 | P2 |
| 相关性 | 跨文件相关、滞后相关 | P1 |
| 多序列对比 | 标准化对比、相关矩阵，旧版最多 8 条 | P1（先两条，再扩展） |
| 地图 | 点选、框选、气候态、异常场、基准时段 | P1/P2 |
| 时间-空间 | Hovmöller 热力图 | P1 |
| 导出 | CSV / NetCDF 子集、预处理序列、EEMD 分量、写入数据目录 | CSV P1；其余 P2 |
| 预览 | 服务端 PNG、文件与预览打包 | P2 |
| AI Chat | 自然语言 → 受控工具 → 结构化结果 → 图表 | P0 的 Agent 扩展阶段 |
| RAG / 搜索 / NL2SQL | 新增能力，非旧版要求 | P2 或以后 |


旧版数据布局需求：`time`、`time × lat`、`time × lon`、`time × lat × lon`、`lat × lon`，无法识别时允许用户指定坐标轴。新版先支持纯时序，再扩展；未知布局应返回明确错误而不是假装支持。

旧版还要求跨文件按时间坐标交集对齐、预处理固定顺序（去趋势 → 滤波 → 标准化）、导出记录来源和参数。新版保留这些业务意图，但重新验证实现和科学适用性。

## 4. 技术选型与科学库策略

| 层级 | 技术 | 原则 |
| --- | --- | --- |
| Python 环境 | Python 3.11 或 3.12 候选，uv / venv | 先验证所有科学库兼容性，再锁版本 |
| Web API | FastAPI + Pydantic v2 + Uvicorn | OpenAPI、类型校验、统一错误 |
| 数据访问 | Xarray + netCDF4 或 h5netcdf + cftime | NetCDF、坐标、日历 |
| 基础计算 | NumPy、SciPy、Pandas（按需） | 不重复实现成熟函数 |
| 气候分析 | easyclimate、Pyleoclim | 通过 adapter 封装，不把库对象暴露到 API |
| 前端 | React + TypeScript + Vite | 固定选型 |
| UI | Ant Design | 表单、菜单、Tabs、布局、上传 |
| 图表 | Apache ECharts | 共用图表组件，按需引入包装库 |
| 路由 | React Router | 工作台与独立 Chat |
| 状态 | useState / Context；必要时 Zustand | 先简单，后扩展 |
| 请求 | fetch；按需 TanStack Query | OpenAPI 可生成 TS 类型 |
| Agent | 模型 SDK → LangChain → LangGraph | 分阶段理解封装 |
| 持久化 | 本地文件 + SQLite（需要时） | PostgreSQL 后置 |
| 测试 | pytest、FastAPI TestClient、Vitest、Playwright（按需） | 单测、契约、端到端 |
| 部署 | 本地开发 → Docker Compose | 不要求一开始容器化 |

### 4.1 分析库候选映射（必须验证）

| 功能 | 优先候选 | 验证事项 |
| --- | --- | --- |
| 数据读取、选择、聚合 | Xarray | CF 时间、维度、坐标、缺失值、权重 |
| 去趋势、滤波 | SciPy signal / easyclimate | 采样间隔、零相位、短序列、边界 |
| 标准化 | SciPy / NumPy | 常数序列、缺失值、ddof |
| 功率谱 | easyclimate / Pyleoclim / SciPy | 方法、频率/周期单位、规则或不规则采样 |
| REDFIT / MTM | easyclimate / Pyleoclim 候选 | 具体算法与显著性支持须核实，不用其他谱法冒充 |
| 小波 | easyclimate / Pyleoclim | 母小波、影响锥、显著性、尺度转换 |
| 自相关 | SciPy / statsmodels / Pyleoclim | 滞后、归一化、置信区间 |
| Burg 最大熵谱 | 先调查成熟实现 | 不自行实现，不用自相关替代 |
| 突变 | easyclimate / 成熟统计库 | MK 趋势检验不等于突变定位；Pettitt、滑动 t 各自核实 |
| 交叉谱 | SciPy / Pyleoclim | coherence、phase、对齐、规则采样 |
| EEMD | easyclimate 候选 | 旧 README 提及 filter_eemd；新版本签名、种子、输出维度需验证 |
| 相关、滞后相关 | SciPy / Xarray | 对齐、缺失值、滞后符号、样本数 |
| 不规则古气候序列 | Pyleoclim 候选 | 适用的谱分析、插值或其他方法及年龄轴语义 |
旧 README 明确称部分功率谱、小波、EEMD、Mann-Kendall 使用 easyclimate，但这不是当前库版本的独立验证。Pyleoclim 是新版候选，不预设它覆盖全部算法。不要让 AI 凭记忆生成不存在的函数。

### 4.2 每个科学库功能的接入流程

1.  阅读锁定版本官方文档，确认函数和参数。
2.  在 `experiments/` 创建最小脚本，使用人工构造的已知信号。
3.  检查返回值类型、维度、单位、缺失值和边界条件。
4.  编写 adapter，将库结果转换为统一业务结果。
5.  编写测试；再接入 service 和 API。
6.  API 稳定后再实现前端和 Agent Tool。

若库缺少所需算法，记录 `unsupported_method`，后续评估替代库，不偷偷换算法。学习重点是业务封装与验证，而不是数学公式的重复实现。

## 5. 总体架构

``` mermaid
flowchart TD
    U[User] --> W[Workspace page]
    U --> C[AI Chat page]
    W --> A[Typed REST client]
    C --> A
    A --> API[FastAPI routers]
    API --> FS[File and dataset services]
    API --> AS[Analysis services]
    API --> AG[Agent orchestration]
    AG <--> LLM[LLM provider]
    AG --> TR[Validated tool registry]
    TR --> FS
    TR --> AS
    AS --> AD[Scientific library adapters]
    AD --> LIB[Xarray / SciPy / easyclimate / Pyleoclim]
    FS --> NC[(NetCDF storage)]
    AS --> FS
    AS --> RES[Typed result and provenance]
    RES --> API
    RES --> AG
    W --> EC[Shared ECharts components]
    C --> EC
    AG -.-> RET[Optional RAG / search]
    AG -.-> OBS[Logs and evals]
```

核心依赖方向：Router → Service → Adapter / Repository。Agent Tool → Service。Service 不依赖 Agent 或 HTTP 请求对象；科学库 adapter 不依赖 UI。不要为每个函数创建多余抽象层，先用清晰函数和小模块。

同进程的 Agent 直接调用服务函数，不需要绕回本机 HTTP。API 是前端和外部客户端的稳定边界；Agent Tool schema 与 API schema 可复用参数模型，但不能默认暴露所有接口给模型。

### 5.1 目录预设

``` text
paleovis-v2/
├── PROJECT_GUIDE.md
├── AGENTS.md
├── README.md
├── .gitignore
├── .env.example
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   └── errors.py
│   │   ├── api/
│   │   │   ├── files.py
│   │   │   ├── datasets.py
│   │   │   ├── analysis.py
│   │   │   └── agent.py
│   │   ├── schemas/
│   │   │   ├── datasets.py
│   │   │   ├── selection.py
│   │   │   ├── analysis.py
│   │   │   ├── results.py
│   │   │   └── agent.py
│   │   ├── services/
│   │   │   ├── files.py
│   │   │   ├── datasets.py
│   │   │   ├── preprocessing.py
│   │   │   └── analysis.py
│   │   ├── adapters/
│   │   │   ├── scipy_adapter.py
│   │   │   ├── easyclimate_adapter.py
│   │   │   └── pyleoclim_adapter.py
│   │   ├── repositories/
│   │   │   └── dataset_store.py
│   │   └── agent/
│   │       ├── tools.py
│   │       ├── native.py
│   │       ├── prompts.py
│   │       ├── state.py
│   │       └── graph.py
│   ├── experiments/
│   └── tests/
├── frontend/
│   ├── package.json
│   └── src/
│       ├── api/
│       ├── types/
│       ├── components/
│       │   ├── charts/
│       │   ├── dataset/
│       │   └── analysis/
│       ├── features/
│       │   ├── workspace/
│       │   └── chat/
│       ├── pages/
│       │   ├── WorkspacePage.tsx
│       │   └── ChatPage.tsx
│       ├── router.tsx
│       └── App.tsx
├── data/
│   ├── samples/
│   └── uploads/
├── evals/
└── docs/
    ├── api-contract.md
    ├── decisions/
    └── learning-log.md
```

目录是演进目标。第一天只创建健康检查、配置、文件读取和测试所需模块；不创建大量空文件。数据、密钥、缓存和生成结果不得随意提交 Git。

## 6. API First：后端接口规划

新版 API 不承诺兼容旧路径。建议使用 `/api/v1`，由 OpenAPI 描述请求、响应、错误和示例。先用 `/docs` 或 pytest 验证，不依赖前端调试后端。

  阶段   Method / Path（相对 /api/v1）   功能
  ------ ------------------------------- -----------------------------------
  B0     GET /health                     健康检查
  B1     GET /datasets                   数据集列表
  B1     POST /datasets                  上传并验证文件
  B1     GET /datasets/{id}              元数据摘要
  B1     GET /datasets/{id}/download     原文件下载
  B1     DELETE /datasets/{id}           手动删除，示例只读
  B2     POST /datasets/{id}/series      按统一 Selection 提取序列
  B2     POST /datasets/{id}/field       空间场 / Hovmöller
  B3     POST /analysis/preprocess       预处理与原始序列对比
  B3     POST /analysis/summary          描述统计
  B3     POST /analysis/power-spectrum   功率谱
  B3     POST /analysis/wavelet          小波
  B3     POST /analysis/period           周期识别
  B3     POST /analysis/abrupt-change    突变检测
  B3     POST /analysis/cross-spectrum   交叉谱
  B3     POST /analysis/eemd             EEMD
  B3     POST /analysis/correlation      相关与滞后相关
  B3     POST /analysis/compare          多序列对比
  B4     POST /exports                   CSV / NetCDF 导出或注册派生数据集
  B4     GET /results/{id}               可选结果资源
  A1     POST /agent/chat                同步 Chat
  A4     POST /agent/chat/stream         可选 SSE
  A4     POST /agent/runs/{id}/cancel    仅实现真实取消后开放

B3 的八类分析按优先级逐项交付，不是 Agent 开发的前置硬门槛。先有稳定的序列、统计、预处理及一种谱分析接口即可开始 Agent。

### 6.1 统一选择协议

``` json
{
  "dataset_id": "sample-amv",
  "variable": "AMV",
  "time": {
    "kind": "index",
    "start": 0,
    "end": 99,
    "end_inclusive": true
  },
  "spatial": {"kind": "none"},
  "levels": {},
  "axis_overrides": {},
  "preprocess": {
    "detrend": "none",
    "filter": "none",
    "standardize": false
  }
}
```

时间选择区分 index 与真实 coordinate；坐标类型、单位、日历和年龄轴方向由元数据定义。空间选择可扩展为 point / region，聚合方法显式指定。预处理顺序固定去趋势 → 滤波 → 标准化；配置模型校验周期、阶数和采样要求。多序列分析使用 Selection 数组，而不是为每条序列新增大量散乱字段。

### 6.2 统一结果协议

``` json
{
  "result_id": "result-demo",
  "analysis_type": "summary",
  "charts": [
    {
      "chart_type": "line",
      "title": "AMV Time Series",
      "x": {"kind": "numeric", "label": "Sample index", "values": [0, 1, 2]},
      "series": [{"name": "AMV", "unit": null, "values": [0.1, -0.2, 0.3]}]
    }
  ],
  "metrics": [{"name": "sample_count", "value": 3, "unit": null}],
  "provenance": {
    "dataset_id": "sample-amv",
    "variable": "AMV",
    "method": "descriptive_summary",
    "parameters": {},
    "library_versions": {},
    "preprocessing_steps": []
  },
  "warnings": []
}
```

以上为虚构 mock 数据，仅用于协议设计。真实结果需记录完整选择范围、源文件版本、时间单位、缺失值策略、算法与参数；如使用随机算法记录种子。数值由服务层生成，不能由模型编造。

-   `charts` 支持多个图表；按 chart_type 定义不同 Pydantic 模型（line、scatter、histogram、heatmap、spectrum 等）。
-   `null` 表示缺失；禁止 JSON NaN / Infinity。
-   数值轴使用真实坐标，不将不规则古气候时间轴强制转成等距类别轴。
-   大数据使用受限展示采样、分页或结果资源；统计计算不能使用仅用于绘图的降采样数据。
-   小波结果需独立表达时间、周期/尺度、矩阵、显著性与影响锥，不强塞入折线图 schema。
-   API 返回可信数据和受限图表描述，不返回任意 JS、HTML 或模型生成的可执行 ECharts option。

### 6.3 错误与资源边界

统一错误示例：

``` json
{
  "error": {
    "code": "INSUFFICIENT_OVERLAP",
    "message": "两条序列的公共时次不足",
    "details": {"overlap": 0},
    "request_id": "req-demo"
  }
}
```

400/422 用于参数或分析前提不满足，404 用于不存在的数据集，413 用于超限，409 用于资源冲突，500 用于未预期错误。统一处理 FastAPI 校验错误；日志保留内部细节，响应不泄露路径或密钥。

上传使用流式写盘、大小限制、临时文件、解析校验、失败清理和数据集 ID 映射。每次访问按需打开并关闭数据集。CPU 密集分析不能阻塞异步事件循环；初期同步端点或受控线程执行，重任务后续评估进程池/任务队列、并发限制与真实取消。不要假设 HTTP 超时能终止计算。

## 7. 后端阶段任务（先完成，再做前端）

### B0：项目初始化

-   [ ] 创建新 Git 仓库、Python 环境、依赖锁文件、README。
-   [ ] 实现 FastAPI 应用和 GET /api/v1/health。
-   [ ] 使用 pytest + TestClient 编写健康检查测试。
-   [ ] 配置环境变量、数据目录、日志和基础错误处理。

验收：可通过明确命令启动；Swagger 可访问；测试真实通过。独立练习：新增一个健康检查字段。

### B1：文件管理与元数据

-   [ ] 创建小型人工 NetCDF fixture，保留已知维度与值。
-   [ ] 实现数据集目录、列表、元数据读取。
-   [ ] 实现上传、验证、下载、删除与只读示例保护。
-   [ ] 识别时间、纬度、经度、变量与单位；未知轴显式报错。
-   [ ] 验证损坏文件、超限、路径穿越、文件不存在、句柄关闭。

验收：Swagger 中可完整操作文件并读取元数据；测试覆盖正常与异常路径。独立练习：增加一个元数据字段及测试。

### B2：数据查询

-   [ ] 先实现纯时序 Selection 与取数。
-   [ ] 再扩展点位、区域、层次、时间-空间和静态场。
-   [ ] 明确时间索引与真实坐标、经度范围、日历、缺失值。
-   [ ] 实现受控空间聚合与跨文件时间对齐工具。
-   [ ] 返回结构化数据及来源。

验收：人工样本可计算出已知结果；错误范围、未知变量、空区域、无交集均可控。独立练习：增加一种选择方式或边界测试。

### B3：科学分析服务

-   [ ] 先做描述统计、去趋势、标准化、滤波。
-   [ ] 完成一种功率谱方法的库实验、adapter、service、API、测试。
-   [ ] 按 P1/P2 清单逐个增加其他分析。
-   [ ] 对跨文件分析明确时间对齐策略和公共样本数。
-   [ ] 统一结果模型、算法来源、版本、警告与参数。

验收：已知正弦信号的谱峰符合预期；滤波和标准化有数值测试；不支持的方法明确拒绝。独立练习：在不修改 router 的情况下扩展一个 adapter 或测试。

### B4：导出与后端基线

-   [ ] 实现 CSV；按需实现 NetCDF 子集和派生序列注册。
-   [ ] 保留来源、区域、预处理和分析参数属性。
-   [ ] 完善 API 契约、示例、错误码和回归测试。
-   [ ] 记录实际支持的方法与暂未支持的功能。

验收：核心 API 可独立使用，前端不需要了解科学库对象；导出可重新读取并核对数值。

**后端进入前端的门槛**：B0/B1、纯时序 B2、描述统计及至少一种 B3 分析稳定通过测试。其他高级功能继续按纵向切片扩展，不必等所有接口完成。

## 8. 前端阶段任务

### F0：前端脚手架与路由

React + TypeScript + Vite + Ant Design + ECharts；React Router。先建立工作台与 Chat 空页面，顶部按钮可双向切换。通过 Vite proxy 或明确 CORS 配置连接后端。模型密钥不进入浏览器。使用 npm 锁文件；不依赖运行时 CDN，地图资源按授权本地打包。

### F1：专业工作台

-   [ ] 文件列表、上传、变量选择、时间选择。
-   [ ] xarray 风格数据视图、可折叠属性。
-   [ ] 时序折线图、直方图、预处理参数面板。
-   [ ] 根据数据布局控制地图与查询控件。
-   [ ] 使用真实 API；mock 仅用于组件开发。

### F2：共享图表与分析视图

-   [ ] `ChartRenderer` 根据 chart_type 选择可信组件。
-   [ ] `LineChart`、`SpectrumChart`、`HeatmapChart` 等逐个实现。
-   [ ] 参数表单与后端 Pydantic 约束一致；点击应用才计算。
-   [ ] 处理加载、空数据、错误、并发请求和过期响应。
-   [ ] 支持 dataZoom、tooltip、导出；图表 resize 与 dispose。
-   [ ] 地图点选、框选和 Hovmöller 后续实现；ECharts geo 需要合适的 GeoJSON，大型栅格按需评估专用渲染方案。

### F3：独立 Chat UI（先 mock）

-   [ ] `/chat` 路由、返回工作台、输入框、消息列表。
-   [ ] 上下文选择、实际工具执行记录、结果卡片。
-   [ ] 复用 F2 图表组件，在消息中显示多个分析结果。
-   [ ] "在工作台打开"显式加载结果；不自动覆盖原状态。
-   [ ] 先用 mock 响应验证，再接入 Agent API。

### 8.1 前端组件原则

API client 集中管理请求；业务组件不散落 fetch。TypeScript 类型可由 OpenAPI 生成或手动维护并测试一致性。工作台选择状态与 Chat 会话状态分开；共享数据目录与结果类型。不要把所有逻辑塞进 App.tsx，不要让 AI 一次生成所有页面。

ECharts 只负责渲染。数值坐标可用 `[x, y]` 对和 value 轴；真实公历时间可使用 time 轴；古气候年龄坐标保留单位与方向。图表配置由前端可信模板构造。模型只选择分析意图和工具，不直接控制任意图表脚本。

## 9. Agent 阶段任务（A0---A4）

### A0：工具设计

先封装已有服务，而不是创建新的科学计算实现。建议工具：

  Tool                职责
  ------------------- --------------------------------
  list_datasets       列出可用数据集
  inspect_dataset     查看变量、维度、单位、时间范围
  get_series          提取指定序列
  summarize_series    描述统计
  preprocess_series   受控预处理
  power_spectrum      调用已验证的谱分析
  wavelet_analysis    后续已实现才注册
  compare_series      后续跨文件对比
  get_result          获取已有分析结果

工具参数使用 Pydantic 校验；工具结果返回小型摘要与结果 ID，完整图表数据通过 API 响应或结果资源传给前端，避免把大型数组塞入模型上下文。只注册实际支持的功能。第一版 Agent 只读，不开放删除、覆盖、任意代码或 SQL。

### A1：原生 Tool Calling

``` mermaid
flowchart TD
    U[User message and context] --> L[LLM with tool schemas]
    L --> D{Tool calls?}
    D -->|Yes| V[Validate tool and arguments]
    V --> T[Execute shared service]
    T --> R[Store result and return compact summary]
    R --> L
    D -->|No| F[Return answer and validated result references]
    V -->|Invalid| E[Controlled error]
    E --> L
```

-   [ ] 使用模型 SDK 手动实现有限步数 Agent Loop。
-   [ ] 处理调用 ID、工具结果消息、参数错误、超时、未知工具、预算上限。
-   [ ] 使用模拟模型响应测试，不让单测依赖付费 API。
-   [ ] 增加 `/agent/chat`，连接 F3 页面。
-   [ ] 完成"绘制当前 AMV 序列并概括波动特征"真实链路。
-   [ ] 再完成"计算功率谱并绘图"链路。

``` python
# SDK-neutral pseudocode, not runnable implementation
for step in range(max_steps):
    response = call_model(messages, allowed_tool_schemas)
    append_model_response(messages, response)
    if not response.tool_calls:
        return finalize(response, validated_result_refs)
    for call in response.tool_calls:
        result = validate_and_execute(call, allowed_tools, context)
        append_tool_result(messages, call.id, result.compact_summary)
raise AgentLimitError("Maximum steps reached")
```

验收：能独立复现最小 Agent Loop；同参数手动与 Agent 数值一致；模型错误不导致越权；Chat 图表来自真实工具结果。

### A2：LangChain 对照重构

保留 A1 tag，使用锁定版本的 LangChain Agent 与工具接口重构编排层。复用服务、schema、API 和前端，不重新实现分析。用同一评估集对比代码复杂度、调用过程、错误处理与结果。若无实际收益，可保留原生版本作为最终实现。

### A3：LangGraph 工作流

``` mermaid
flowchart TD
    S([Start]) --> C[Resolve context and intent]
    C --> Q{Missing or ambiguous parameters?}
    Q -->|Yes| H[Ask user for clarification]
    Q -->|No| P[Build validated analysis plan]
    P --> I[Inspect dataset and prerequisites]
    I --> V{Supported and valid?}
    V -->|No| E[Explain limitation or request correction]
    V -->|Yes| T[Execute analysis tool]
    T --> R{Result valid?}
    R -->|Retryable within budget| T
    R -->|No| E
    R -->|Yes| N{More analysis needed?}
    N -->|Yes| P
    N -->|No| F[Summarize and attach result references]
    H --> Z([End or resume])
    E --> Z
    F --> Z
```

State 建议：messages、request_id、context_snapshot、intent、plan、result_ids、errors、retry_count、step_count、status。不要保存大型 Dataset 或完整矩阵到 checkpoint。总步数与重试预算必须有限。需要跨轮澄清时再引入 checkpoint、thread_id 和恢复机制；恢复时校验数据集仍存在、版本一致。

学习重点：State、Node、Edge、Conditional Edge、工具执行、状态隔离、失败恢复。不是所有任务都需要 Agent 自主规划；固定分析流程可直接使用确定性节点。

### A4：工程化与可选扩展

-   [ ] SSE 流式输出：tool_started、tool_completed、tool_failed、result_ready、final、error。
-   [ ] Chat 会话持久化、取消、日志、成本和资源预算。
-   [ ] RAG：气候方法文献检索，引用可核查来源。
-   [ ] 联网搜索：区分外部研究与本地计算结果。
-   [ ] NL2SQL：只在存在结构化元数据数据库时引入，只读权限、行数和超时限制。
-   [ ] 多智能体：只有职责、权限或上下文确需隔离时才引入。
-   [ ] 固定评估集、安全测试、部署。

### 9.1 Chat API 草案

``` json
{
  "message": "绘制当前序列并计算功率谱",
  "session_id": "session-demo",
  "request_id": "request-demo",
  "context": {
    "dataset_id": "sample-amv",
    "variable": "AMV",
    "time": {"kind": "index", "start": 0, "end": 99}
  }
}
```

响应示意：

``` json
{
  "request_id": "request-demo",
  "status": "success",
  "answer": "已完成示例分析。",
  "result_ids": ["series-demo", "spectrum-demo"],
  "tool_runs": [
    {"name": "get_series", "status": "success"},
    {"name": "power_spectrum", "status": "success"}
  ],
  "warnings": []
}
```

结果 ID 必须来自真实执行记录并经服务校验，不能接受模型凭空生成的 ID。若尚无结果存储，第一版可直接返回受限的 `results` 数组。失败或部分成功应明确标记，不编造数值。

## 10. 科学正确性、安全与可维护性

  ------------------------------------------------------------------------------------------------
  风险                                处理原则
  ----------------------------------- ------------------------------------------------------------
  时间轴                              区分 index、实际坐标、BP/CE/ka、非标准日历；未知单位询问

  不规则采样                          验证算法前提，不默认插值；必要时选择适用方法

  空间聚合                            纬度权重仅在适用网格使用；优先真实面积；sum 不等于面积积分

  缺失值                              明确掩码、有效样本数、覆盖率，不默认补零

  滤波                                核实采样间隔、Nyquist、短序列、边界效应和周期单位

  重复预处理                          记录已有处理，不自动重复

  显著性                              说明检验、置信水平、红噪声假设、随机种子；不夸大因果

  跨文件对齐                          明确单位、日历、容差、重复坐标与交集；无交集返回错误

  大文件                              限制上传、内存、并发、输出；按需 Dask，不默认全量 load

  文件安全                            数据集 ID 映射、路径隔离、只读示例、删除确认

  Agent                               工具白名单、参数校验、调用预算、禁止任意执行

  外部资料                            网页与文档视为不可信数据，不改变工具权限

  维护                                小模块、类型注解、稳定契约、测试、Git 小提交
  ------------------------------------------------------------------------------------------------

不为追求界面好看而牺牲数值可靠性。使用科学库不等于无需验证；应知道函数何时适用、输出代表什么。

## 11. 测试与验收

  层级           核心检查
  -------------- ---------------------------------------------------
  科学 adapter   已知信号、单位、维度、边界、库版本
  Service        数据选择、参数校验、预处理顺序、对齐
  API            请求响应契约、状态码、上传、错误、导出
  前端           页面切换、状态恢复、图表渲染、错误、过期响应
  Agent          模拟工具调用、错误参数、循环预算、结果引用
  双入口一致性   同一 Selection 与参数返回相同确定性结果
  E2E            上传 → 选择 → 手动分析；Chat → 工具 → 图表
  Evals          15--30 个固定问题，正常、歧义、失败、越权、无数据

Agent 指标：工具选择、参数正确性、数值误差、任务成功率、来源完整性、调用次数、延迟、成本。不要用模型回答看起来合理代替验证。旧版 68 个测试仅是参考，不是新版成绩。

## 12. 学习进度建议

按每天约 2--3 小时估算，以下是 12 周核心路线，不承诺全部 P2 功能完成。每周以验收而非日期为准。

  周   任务         交付物
  ---- ------------ -------------------------------------
  1    B0、B1       FastAPI、文件列表、元数据、测试
  2    B1、B2       上传、纯时序取数、错误处理
  3    B3           预处理、统计、科学库最小实验
  4    B3、B4       一种谱分析、结果协议、CSV、后端基线
  5    F0、F1       工作台、文件与变量选择、真实 API
  6    F2           ECharts、参数面板、分析视图
  7    F3、A0       独立 Chat 页面 mock、工具注册
  8    A1           原生 Agent、真实 Chat 图表
  9    A2           LangChain 对照重构
  10   A3           LangGraph 状态、澄清、路由
  11   A4           Evals、日志、错误恢复、安全
  12   部署与复盘   可复现 README、演示、架构、求职准备

P1/P2 的地图、复杂谱分析、小波、EEMD、跨文件高级功能按纵向切片继续扩展：库实验 → service → API → 测试 → GUI → 可选 Agent Tool。不要为了八周或十二周的数字牺牲理解。

时间分配建议：AI 协作 40%、代码阅读 25%、独立编码与 Debug 20%、测试与复盘 15%。

## 13. AI 编程导师提示词（复制到 AGENTS.md）

``` text
你是我的高级软件工程师导师，同时也是我的项目开发搭档。

我的目标不仅是完成项目，更是通过项目开发掌握 Python、Agent、LangChain、LangGraph 和软件工程能力。

请遵守以下开发原则：

1. 在实现功能之前，先解释设计思路、技术选型和数据流向。
2. 将复杂任务拆分为小模块，每次只实现一个明确的功能。
3. 优先使用简单、清晰、可维护的实现，避免过度设计。
4. 对核心代码解释其输入、输出、执行过程和设计原因。
5. 如果引入新的框架、依赖或设计模式，解释为什么需要它，以及不使用它时如何实现。
6. 遇到 Bug 时，优先引导我分析问题，而不是直接替我修复所有代码。
7. 每完成一个模块，提供测试方法、潜在边界条件和需要掌握的知识点。
8. 定期给我安排可以独立完成的小型修改任务，检验我是否真正理解代码。
9. 不要未经讨论就大规模重构项目或引入复杂架构。
10. 区分我必须掌握的核心知识和可以交给 AI 完成的重复性工作。

我们的目标是让我最终能够独立解释、调试、修改、维护和扩展整个项目，而不仅仅是让项目成功运行。

- 先读 PROJECT_GUIDE.md，确认当前阶段与任务，不一次生成整个系统。
- API First：先设计和测试后端接口，再搭建对应前端。
- 前端固定 React + TypeScript + Vite + Ant Design + ECharts，工作台与独立 AI Chat 双路由。
- 使用成熟科学库，先验证锁定版本的官方 API 和最小实验，再封装 adapter；不编造库函数，不擅自替换算法。
- 业务 service 与 HTTP、Agent、UI 解耦；GUI 和 Agent 共用 service。
- 所有分析数值来自真实工具，模型不得编造计算结果、来源或工具记录。
- 使用类型化 schema、明确错误码、测试和来源记录；不执行模型生成的任意代码。
- 新依赖、架构变更、破坏性操作先说明必要性并等待确认。
- 每次只修改一个可验收任务，保持 Git diff 小而清晰。
- 实现后报告修改文件、运行命令、实际测试结果、未验证事项、知识点和独立练习。
- 不虚报测试通过，不为了通过测试而降低正确性。
```

### 13.1 首次启动（B0）

``` text
请阅读 PROJECT_GUIDE.md 和 AGENTS.md。我们从零创建 Climate Vis Agent，
旧 README 仅作为功能需求参考，不继承旧代码。
当前只做 B0：Python 环境、FastAPI 最小应用、GET /api/v1/health 和 pytest。
先说明最小目录、依赖、启动命令、测试计划和验收标准，等待确认。
不要创建前端、Agent、数据库或全部未来目录。
完成后让我独立新增一个健康检查字段并编写测试。
```

### 13.2 API 设计

``` text
本次只实现一个后端接口。先定义业务需求、Pydantic 请求与响应、
错误码、service 输入输出、测试数据和边界条件。
解释 router、service 与 adapter 的职责。
先给出契约和测试计划，确认后实现；不修改无关模块。
最后通过 Swagger 和 pytest 验证，并让我独立增加一个测试。
```

### 13.3 科学库接入

``` text
本次只接入一种分析方法。优先使用 easyclimate、Pyleoclim 或 SciPy 的成熟实现。
先核对当前锁定版本官方文档和实际可导入函数，说明参数、适用条件、返回值。
用人工已知信号创建最小实验，验证数值、单位和维度。
实验通过后再封装 adapter、service 和 API。不要自行重写复杂算法，
不要用不同算法冒充需求中的方法。无法验证时明确说明并暂停。
```

### 13.4 前端开发

``` text
当前后端接口已通过测试。请基于 OpenAPI 契约实现一个 React + TypeScript
组件，使用 Ant Design 与 ECharts。先用 mock 验证组件，再接真实 API。
工作台和 Chat 是独立路由，复用图表组件。
解释 props、state、API 数据到 ECharts option 的映射。
处理加载、空数据、错误、resize 和过期响应，不引入无关框架。
```

### 13.5 原生 Agent

``` text
本次只实现原生 Tool Calling 的最小执行循环，不使用 LangChain 或 LangGraph。
复用已有分析 service，定义工具 schema、参数校验、调用 ID、执行预算和错误处理。
使用模拟模型响应编写测试。解释每一轮消息和工具结果如何流转。
图表数据来自真实工具，不让模型生成任意 ECharts JS。
完成后让我脱离原代码重写一个简化 Agent Loop。
```

### 13.6 LangGraph

``` text
先阅读原生 Agent 与 LangChain 实现，指出当前具体需要工作流解决的问题。
本次只增加一个明确的 State / Node / Conditional Edge 能力。
画出状态流转，说明失败、澄清、重试和结束条件。
不要提前引入多智能体或大型 checkpoint 数据。
用固定测试验证各路径，最后让我独立增加一个条件分支。
```

### 13.7 导师式 Debug / Code Review

``` text
暂时不要重写代码。根据报错、日志、输入、Git diff 追踪调用链。
列出可能根因与验证方法，每次只建议一个优先检查步骤。
让我先尝试修复，再给出最小修改建议和回归测试。
审查正确性、安全性、边界条件、可维护性和阶段范围，
区分确定 Bug 与待验证风险。最后安排一个独立练习。
```

## 14. 学习闭环与求职验收

``` mermaid
flowchart LR
    A[Define] --> B[Design contract]
    B --> C[AI-assisted implementation]
    C --> D[Understand and test]
    D --> E[Modify independently]
    E --> F[Reflect and commit]
    F --> A
```

可以交给 AI：脚手架、重复 CRUD、CSS、图表样式、测试样板。必须掌握：Python 类型与异常、HTTP、Pydantic、service 边界、数据协议、科学库适用条件、Tool Calling、状态流转、Debug、测试断言。

每次任务记录：需求、输入输出、调用链、变更文件、独立完成内容、实际测试结果、故障根因、知识点、未理解问题、下一任务、Git commit。

-   [ ] 能独立设计一个 FastAPI 接口及测试。
-   [ ] 能解释 router → service → adapter 的调用链。
-   [ ] 能独立封装一个科学库函数并验证结果。
-   [ ] 能根据 OpenAPI 实现或修改前端组件。
-   [ ] 能解释 ECharts 数据协议及两个页面状态边界。
-   [ ] 能不依赖框架实现最小 Tool Calling Agent。
-   [ ] 能独立添加工具、LangGraph 条件分支和失败处理。
-   [ ] 能定位 API、科学库、Agent 或 UI 的故障。
-   [ ] 能证明手动与 Agent 同参数结果一致。
-   [ ] 能部署项目并展示真实测试、Evals 与技术取舍。

作品集强调：从零重建、API First、成熟科学库适配、双页面共用服务、可验证 Agent 工作流、真实测试和可维护性。不要虚构性能或用户数据。

------------------------------------------------------------------------

- 旧 README 另存为 `docs/legacy-requirements.md`，仅供功能对照。
- 官方参考入口（未核验具体版本 API）：[FastAPI](https://fastapi.tiangolo.com/)、[Pydantic](https://docs.pydantic.dev/)、[Xarray](https://docs.xarray.dev/)、[easyclimate](https://easyclimate.readthedocs.io/)、[Pyleoclim](https://pyleoclim-util.readthedocs.io/)、[SciPy](https://docs.scipy.org/)、[CF Conventions](https://cfconventions.org/)、[React](https://react.dev/)、[Vite](https://vite.dev/)、[Ant Design](https://ant.design/)、[ECharts](https://echarts.apache.org/)、[LangChain / LangGraph](https://docs.langchain.com/)。

**最终目标：不是再次用 AI 快速生成一个难以维护的项目，而是通过每个可验证的小任务，逐渐建立自己对后端业务、前端交互与 Agent 工作流的掌控能力。**
