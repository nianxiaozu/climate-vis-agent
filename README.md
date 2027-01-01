# Climate Vis Agent

面向古气候研究的 NetCDF 数据分析与可视化平台。它将专业的**数据工作台**与** AI Agent** 结合：既可以在图形界面中完成数据集管理、预处理、时空分析和可视化，也可以用自然语言发起分析，并在对话中直接查看图表与结果来源。

## 简介

古气候数据通常以 NetCDF 格式存储，包含多个维度、坐标与非标准日历，脚本分析门槛较高。Climate Vis Agent 通过一个可视化工作台和一个独立的 AI Chat 页面降低使用门槛，让研究者专注于数据本身，而不是格式细节。

- **解决的问题**：把 NetCDF 文件的导入、结构查看、预处理、时间序列与空间分析、可视化整合到统一流程中，并用自然语言 Agent 进一步简化操作。
- **主要场景**：导入 NetCDF 气候数据 → 查看变量/维度/坐标 → 预处理 → 时间序列与空间分析 → 图表展示 → 使用 AI Agent 进行自然语言分析。
- **核心能力**：NetCDF 文件管理、基于 xarray 的数据读取与缓存、可复用的预处理管线、功率谱/小波/周期/EMD 等时序分析、EOF/趋势/相关等空间分析、ECharts 可视化，以及基于 LangChain/LangGraph 的 Agent 工具调用。

## 核心功能

- **数据集管理**：上传 `.nc` / `.nc4` / `.cdf` 文件，浏览已上传数据集，查看维度、变量、坐标与属性，下载原始文件或删除数据集。
- **数据预处理**：以“管线”方式对单个变量按顺序执行去趋势、标准化、滤波、平滑、插值、去季节循环，以及空间加权平均、距平、网格插值、掩膜等算子，并可将结果另存为新数据集。
- **时间序列分析**：描述统计与直方图、功率谱（周期图 / REDFIT）、小波分析（Morlet / Paul / DOG）、周期识别、EMD / EEMD 分解。
- **空间分析**：EOF 分解、空间趋势与 Mann-Kendall 检验、线性回归、Theil–Sen、相关与滞后相关、型态相关、偏度与峰度，支持跨文件参考变量。
- **数据可视化**：工作台与聊天共用 ECharts 图表组件，展示时序折线、二维/等值空间场、功率谱、小波谱与分析结果。
- **AI Agent 智能分析**：独立的 Climate Agent 页面，通过自然语言调用受控工具（读取数据、分析、绘图），流式展示模型回复、工具进度与结构化结果，并保留会话历史。

对比分析分组的「多序列对比」与「跨文件相关」入口目前标记为“计划中”；空间分析中的相关、滞后相关与型态相关已可用。

## 技术栈

| 类别 | 技术 |
| --- | --- |
| 前端 | React 19、TypeScript、Vite、Ant Design 6、React Router |
| 后端 | Python 3.12、FastAPI、Pydantic v2、Uvicorn |
| 数据处理与科学计算 | xarray、netCDF4、cftime、NumPy、pandas、SciPy、easyclimate、xarray-regrid、numba |
| AI Agent | LangChain、langchain-openai、LangGraph（OpenAI 兼容模型接口） |
| 数据可视化 | Apache ECharts（前端渲染，后端返回结构化数据） |
| 包管理与开发工具 | uv、npm、pytest、Vitest、Testing Library |

## 项目目录结构

```text
climate-vis-agent/
├── backend/                    # FastAPI 后端
│   ├── app/
│   │   ├── api/                # 路由层：数据集、分析、Agent、设置、头像、健康检查
│   │   ├── agent/              # AI Agent：模型、工具、绘图、工作流、提示词
│   │   ├── core/               # 路径配置、统一错误、提示词
│   │   ├── processing/         # 选择解析、预处理算子、分析算法
│   │   ├── schemas/            # Pydantic 请求/响应模型
│   │   └── services/           # 业务服务：数据集存储、缓存、分析、会话
│   ├── config/                 # 配置加载（读取 config/app_config.yaml）
│   ├── core/                   # 日志初始化（loguru）
│   ├── tests/                  # pytest 后端测试
│   ├── pyproject.toml          # 后端依赖与 uv 配置
│   ├── uv.lock                 # 锁定依赖
│   └── .python-version         # Python 版本（3.12）
├── frontend/                   # React 前端
│   ├── src/
│   │   ├── api/                # 后端 API 封装（REST + WebSocket）
│   │   ├── components/         # 布局、导航、图表与公共组件
│   │   ├── features/           # 工作台、聊天业务模块与 Feature Registry
│   │   ├── pages/              # 首页、工作台、聊天、用户设置页面
│   │   ├── theme/              # 设计令牌与 Ant Design 主题
│   │   ├── router.tsx          # 前端路由
│   │   └── App.tsx             # 应用入口
│   ├── public/                 # 静态资源（图标、首页图片）
│   ├── package.json            # 前端依赖与脚本
│   ├── vite.config.ts          # Vite 构建与开发代理配置
│   └── tsconfig.json
├── config/                     # 应用配置（app_config.yaml）
├── docs/                       # 项目文档
├── logs/                       # 运行日志（由 dev.sh 生成，不提交）
├── dev.sh                      # 一键启动前后端开发环境
├── .env                        # 环境变量（不提交，需自行创建）
└── README.md
```

## 快速开始

### 环境要求

| 工具 | 版本要求 |
| --- | --- |
| Python | 3.12（见 `backend/.python-version`） |
| uv | 最新版（[安装说明](https://docs.astral.sh/uv/)） |
| Node.js | `^20.19.0` 或 `>=22.12.0`（Vite 8 要求） |
| npm | 随 Node.js 提供，使用 `package-lock.json` 锁定依赖 |

### 安装后端依赖

在 `backend/` 目录执行：

```bash
cd backend
uv sync
```

该命令读取 `pyproject.toml` 与 `.python-version`，创建 `backend/.venv` 并安装运行时与开发依赖，生成/更新 `uv.lock`。

### 启动后端

```bash
cd backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 安装前端依赖

在 `frontend/` 目录执行：

```bash
cd frontend
npm ci
```

### 启动前端

保持后端运行，另开一个终端：

```bash
cd frontend
npm run dev
```

### 一键启动（推荐）

项目根目录提供 `dev.sh`，会自动完成依赖安装、端口检查、前后端启动与优雅停止：

```bash
./dev.sh        # 或 bash dev.sh
```

### 环境变量配置

Agent 功能需要配置 LLM 接口。首次在设置页保存前，后端从项目根目录的 `.env` 读取配置（可用环境变量覆盖）。

复制示例文件 [.env.example](.env.example) 为 `.env`（即去掉 `.example` 后缀），再填入真实的模型名、接口地址与 API 密钥：

```bash
cp .env.example .env
```

`.env` 中的变量：

- `LLM_MODEL_NAME`：模型名称，必需。
- `LLM_BASE_URL`：OpenAI 兼容接口地址，可选，默认 `https://api.openai.com/v1`。
- `LLM_API_KEY`：API 密钥，必需；请替换为真实密钥，绝不提交。
- `LLM_REASONING_SUMMARY=auto`：可选，开启公开思考摘要显示。

> 也可以直接在前端「用户设置 → LLM 配置」中配置，保存后立即生效；该配置保存在后端本地，不写入 `.env`。更多说明见 [Agent 接口文档](docs/agent-api.md)。

### 访问地址

| 地址 | 说明 |
| --- | --- |
| `http://127.0.0.1:5173/` | 首页（数据工作台与 Climate Agent 入口） |
| `http://127.0.0.1:5173/workspace` | 数据工作台 |
| `http://127.0.0.1:5173/chat` | Climate Agent 聊天页面 |
| `http://127.0.0.1:5173/settings` | 用户设置（LLM 配置、头像） |
| `http://127.0.0.1:8000/docs` | 后端 Swagger 接口文档 |
| `http://127.0.0.1:8000/openapi.json` | OpenAPI 描述 |
| `http://127.0.0.1:8000/api/v1/health` | 健康检查 |

## 使用说明

1. 启动前后端服务（推荐使用 `dev.sh` 一键启动）。
2. 打开数据工作台 `http://127.0.0.1:5173/workspace`。
3. 通过工具栏“文件 → 上传数据集”上传 NetCDF 数据集。
4. 选择变量并确认维度角色映射，设置时间与空间范围。
5. 在图表、地图、预处理或分析视图中执行分析并查看可视化结果。
6. 打开 Climate Agent `http://127.0.0.1:5173/chat`，用自然语言发起分析（如“绘制时间序列”“计算 8 到 80 年周期内的功率谱”）。

## 测试与构建

后端测试：

```bash
cd backend
uv run pytest -v
```

前端测试与生产构建：

```bash
cd frontend
npm test        # Vitest 单测
npm run build   # 类型检查 + 生产构建
```

## 详细文档

- [API 接口文档](docs/api.md) — REST API 的请求/响应、参数约束与错误码。
- [Agent 接口文档](docs/agent-api.md) — Agent 配置、WebSocket 协议与工具调用。
- [架构说明](docs/architecture.md) — 模块职责、数据流与缓存机制。

## 许可证

见 [LICENSE](LICENSE)。
