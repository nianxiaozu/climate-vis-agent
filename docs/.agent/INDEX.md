# INDEX.md — 项目资料与证据索引

> 路径相对仓库根目录。**2026-12-22 实核：本仓库的上下文文档实际位于 `docs/.agent/`（原文中的 `.agent/` 在本仓库均指此目录）；2026-12-23 已复核，这些文档已纳入 Git 跟踪。** 下列路径按实核结果区分已存在与未建立。

## 1. 常驻与工作记忆

| 路径                | 用途                                   | 阅读时机                    |
|---------------------|----------------------------------------|-----------------------------|
| AGENTS.md           | 全局指令、七文件读写规则、交接恢复协议 | 每个新会话                  |
| .agent/PROJECT.md   | 项目概览、架构、科学与视觉规范         | 启动读 §1–3；相关任务按需读 |
| .agent/STATE.md     | 最新状态、环境、测试、阻塞             | 启动、任务变更              |
| .agent/HANDOFF.md   | 最近交接与恢复顺序                     | 新窗口、恢复                |
| .agent/DECISIONS.md | D-001 等决策与理由                     | 技术取舍或恢复相关任务      |
| .agent/MEMORY.md    | 来源知识、已验证经验、学习记录         | 实验、Debug、复盘           |
| .agent/TODO.md      | 阶段、任务 ID、验收                    | 启动、选择任务、验收        |
| .agent/INDEX.md     | 原始资料、代码与证据定位               | 按需检索                    |

## 2. 原始资料（随包保留）

| 路径                                    | 状态                                            | 内容                                                         |
|-----------------------------------------|-------------------------------------------------|--------------------------------------------------------------|
| PROJECT_GUIDE.md                        | 原文保留                                        | 设计草案、完整架构、API、路线、任务提示词                    |
| docs/legacy-requirements.md             | 原文保留（上传文件原名 legacy-requirements.md） | 旧 PaleoVis README，仅需求对照                               |
| docs/agent-reference/AGENTS.original.md | 原文保留                                        | 原导师指令与完整前端视觉规范；历史参考，不作为第二份常驻指令 |

### PROJECT_GUIDE.md 章节定位

| 章节       | 检索内容                                                           |
|------------|--------------------------------------------------------------------|
| §1–2       | 重建背景、产品边界、双页面线框、状态隔离                           |
| §3         | P0/P1/P2 功能清单、旧数据布局与业务语义                            |
| §4–4.2     | 技术选型、科学库候选、最小实验流程                                 |
| §5–5.1     | 架构图、依赖方向、计划目录树                                       |
| §6–6.3     | 完整 API 路径、Selection、结果 JSON、错误、上传与资源边界          |
| §7         | B0–B4 后端任务、验收与独立练习                                     |
| §8         | F0–F3 前端任务、组件原则                                           |
| §9–9.1     | A0–A4 工具清单、原生循环、LangGraph、Chat API 示例                 |
| §10–11     | 科学正确性、安全、测试、Evals                                      |
| §12        | 12 周建议路线、时间分配                                            |
| §13.1–13.7 | B0、API、科学库、前端、原生 Agent、LangGraph、Debug 原始任务提示词 |
| §14        | 学习闭环、独立能力、作品集验收                                     |

### legacy-requirements.md 章节定位

- §1：旧文件接口、数据集接口、八类分析、预处理、跨文件、前端行为。
- §2：旧启动方式、示例数据、旧依赖；不是新版命令。
- §3：旧目录结构；不作为新版架构。
- §4：旧使用流程、数据布局、坐标识别与导出。
- §5：旧测试数量与覆盖；不是新版成绩。
- §6–7：旧配置与技术说明；需按新版实际设计核实。

### 视觉规范定位

`.agent/PROJECT.md` §7 完整迁入原 AGENTS 的视觉规范；原文备份位于 `docs/agent-reference/AGENTS.original.md`。前端工作读取 PROJECT §7，避免将旧 README 的紫蓝渐变风格当成新版要求。

## 3. 代码与资料路径（2026-12-22 实核）

已实际存在：`backend/pyproject.toml`、`backend/uv.lock`、`backend/.python-version`、`backend/app/main.py`、`backend/app/core/`（`config.py`、`errors.py`）、`backend/app/api/`（`health.py`、`datasets.py`）、`backend/app/schemas/`（`datasets.py` 含 Selection/三响应、`preprocess.py`）、`backend/app/services/`（`files.py`、`dataset_store.py`、`spatial_analysis.py`、`preprocess_service.py`、`derived_cache.py`、`nodes.py`）、`backend/app/processing/`（`__init__.py`、`selection.py`、`serialization.py`、`preprocess/`：`__init__.py`/`base.py`/`time_series.py`/`spatial_field.py`；`spatial.py` 已于 2026-12-26 删除）、`backend/tests/`（`conftest.py`、`test_health.py`、`test_datasets.py`、`test_spatial.py`、`test_preprocess.py`）；用户新增并已核实：`backend/config/app_config.py`、`backend/core/log.py`、`config/app_config.yaml`、仓库根 `.env`（0 字节，被忽略）、运行时 `logs/app.log`（被 `*.log` 忽略）；`frontend/package.json`、`frontend/package-lock.json`、`frontend/vite.config.ts`、`frontend/src/theme/`、`frontend/src/components/{layout,navigation,common,charts}/`、`frontend/src/features/{registry.ts,workspace,chat}/`（workspace 含 `preprocess/`、`map/`）、`frontend/src/api/`、`frontend/src/pages/`、`frontend/src/router.tsx`、前端测试 `frontend/src/**/*.test.*`；`docs/screenshots/` 有历史浏览器验证截图。上下文文档实际在 `docs/.agent/`（被忽略）。

尚未建立（仅计划）：`backend/app/agent/`、`backend/app/adapters/`、`backend/experiments/`、`evals/`、独立数据样本目录、`docs/agent-reference/AGENTS.original.md`（未核实存在）。下表的原始规划仅作路线参考，不作为已存在证明。

| 路径                                                        | 计划职责                                               |
|-------------------------------------------------------------|--------------------------------------------------------|
| backend/pyproject.toml                                      | Python 依赖与环境                                      |
| backend/app/main.py、core/                                  | FastAPI 入口、配置、错误                               |
| backend/app/api/、schemas/                                  | Router、类型化契约                                     |
| backend/app/services/、adapters/、repositories/             | 业务、科学库、数据仓库                                 |
| backend/app/agent/                                          | tools、native、prompts、state、graph                   |
| backend/experiments/、backend/tests/                        | 科学库实验与后端测试                                   |
| frontend/src/api/、types/、components/                      | API client、类型、共享组件                             |
| frontend/src/features/、pages/、router.tsx                  | 工作台、Chat 与路由                                    |
| data/samples/、data/uploads/                                | 样本与上传数据                                         |
| evals/                                                      | Agent 评估                                             |
| docs/api-contract.md、docs/decisions/、docs/learning-log.md | 原指南规划的详细契约/决策/学习记录；是否实际建立待核实 |
| docs/workspace.svg、docs/chat.svg                           | 原指南引用的线框；本次未提供 SVG，不假定存在           |

若仓库已有详细决策或学习日志，保留原文件并在 DECISIONS/MEMORY 中建立引用，不建立冲突的双重事实源。

## 4. 官方参考入口（原指南提供，未核验具体版本）

[FastAPI](https://fastapi.tiangolo.com/) · [Pydantic](https://docs.pydantic.dev/) · [Xarray](https://docs.xarray.dev/) · [easyclimate](https://easyclimate.readthedocs.io/) · [Pyleoclim](https://pyleoclim-util.readthedocs.io/) · [SciPy](https://docs.scipy.org/) · [CF Conventions](https://cfconventions.org/) · [React](https://react.dev/) · [Vite](https://vite.dev/) · [Ant Design](https://ant.design/) · [ECharts](https://echarts.apache.org/) · [LangChain / LangGraph](https://docs.langchain.com/)

实际接入时记录锁定版本、具体官方页面、实验脚本和验证结果。

## 5. 证据与历史记录

| ID       | 资料                                    | 状态                           |
|----------|-----------------------------------------|--------------------------------|
| SRC-001  | PROJECT_GUIDE.md                        | 原始设计草案                   |
| SRC-002  | docs/legacy-requirements.md             | 旧需求原文                     |
| SRC-003  | docs/agent-reference/AGENTS.original.md | 原提示词原文；2026-12-22 未核实该路径是否存在 |
| E-001 | 仓库与 Git 状态、环境核实（2026-12-22/23） | 已核实：`main`、HEAD `a7d40e3`（与 `origin/main` 同步，之前 4b3f0af/239e122 已提交）；2026-12-23 有本轮未提交改动；Python 3.12.16、uv 0.13.14、Node 22.24.0、npm 10.9.9 |
| E-002 | `backend/tests/` 与 OpenAPI 路由 | 已运行：2026-12-23 精简重构后完整 `.venv/bin/python -m pytest -q` → **51 passed in 5.00s**（既有 23 + `test_spatial.py` 28）；OpenAPI 有 9 条 API 路径（既有 6 + 新增 3） |
| E-003 | `frontend/src/**/*.test.*` 与 `npm run build` | 已运行（2026-12-22/23 恢复核实）：`npm test` → 37 passed（6 文件）；构建成功，chunk 大小警告 |
| E-004 | 前后端实现与契约：`backend/app/{api,schemas,services,processing}/`、`frontend/src/{api,features,theme,components}/`、`README.md` | 已阅读核实；当前功能/限制见 STATE S-005、`README.md` 单变量计算 API |
| E-005 | `docs/screenshots/` 历史真实 Chromium 截图 | 存在：工作台数据视图、Chat 壳、数据集选择弹框、删除确认、Toolbar 溢出等；非本次重跑 |
| E-006 | 日志配置与接入：`backend/config/app_config.py`、`backend/core/log.py`、`config/app_config.yaml`、`backend/app/main.py`、`backend/app/services/{files,dataset_store}.py`、`backend/tests/test_health.py` | 2026-12-23 已阅读、修复并实际验证（已提交 4b3f0af）：配置导入成功；uvicorn 18000 端口冒烟；`logs/app.log` 样本；详见 STATE S-002 |
| E-007 | 单变量计算功能：`backend/app/processing/spatial.py`、`backend/app/services/spatial_analysis.py`、`backend/app/api/datasets.py`、`backend/app/schemas/datasets.py`、`backend/tests/test_spatial.py`、`README.md` | 2026-12-23 精简重构及追加调整后已实际运行完整 pytest → 51 passed（5.00s）；覆盖自定义维度映射、手工数值对照、独立派生结果 DataNode（`derived/{operation}_{key}/metadata.json + result.zarr`）与 metadata provenance、缓存命中/失效、纯切片不缓存、降序/无序坐标排序选择、规范化键、JSON 安全、datetime64/cftime 范围、17 组 422 错误码、4 线程并发、原始 dataset/filename 完整性；详见 STATE S-005 |
| E-008 | B2-01 复核重构。README、backend/app/processing/、backend/app/services/、backend/tests/、frontend/src/features/workspace/、frontend/src/test/app-shell.test.tsx | 2026-12-23，69 个后端测试和 74 个前端测试通过。覆盖时间精度、360_day、负年份、非数值平均、并发、缓存错误、结果上限、刷新保留输入与过期响应。验证命令见 S-006。 |
| E-009 | 预处理 + 收尾（2026-12-24~26）。`backend/app/processing/preprocess/`、`backend/app/services/preprocess_service.py`、`backend/app/schemas/preprocess.py`、`backend/app/api/datasets.py`（preprocess/save 路由）、`frontend/src/features/workspace/preprocess/`、`frontend/src/components/navigation/Sidebar.tsx`、`frontend/src/features/registry.ts` | 已运行：后端 `.venv/bin/python -m pytest -q` → **116 passed**（2026-12-26，需设可写 TMPDIR/MPLCONFIGDIR）；前端 `npm test` → **104 passed**、`npm run build` 成功。未提交改动：空间函数迁移（spatial.py 删除 → spatial_field.py）+ save 文件名修复（stem）。详见 STATE S-007、DECISIONS D-027~D-032、MEMORY EXP-010~EXP-015。 |
| E-010 | B3 首批时序接口（2026-12-26）。`backend/tests/test_analysis.py`、`backend/app/{api,schemas}/analysis.py`、`backend/app/processing/analysis/`、`backend/app/services/time_series_analysis.py`、README「时序分析 API」 | 124 项后端测试通过，含 8 项新增用例。OpenAPI 确认三个 POST 分别引用独立的请求与响应模型。见 STATE S-008 和 EXP-016。 |
| E-011 | B3 时序服务重构（2026-12-26）。`backend/app/services/analysis/`、`backend/app/api/analysis.py`、`backend/tests/test_analysis.py` | 126 项后端测试通过。对照重构前后完整 OpenAPI 和 10 组响应，验证新计算一致并命中基线生成的派生缓存。见 STATE S-009 和 EXP-017。 |
| E-012 | F3 聊天页接入 A1（2026-12-27）。`frontend/src/test/app-shell.test.tsx`、`frontend/src/api/client.test.ts`、`backend/tests/test_agent.py` | 前端 122 项测试通过，生产构建成功；后端 5 项 Agent 测试通过。Chromium 在 1440px 和 760px 用模拟 HTTP 响应核对当前选择、答复、工具记录和周期表。见 STATE S-010。 |
| E-013 | A2/A3 Agent 框架迁移（2026-12-27）。`backend/app/agent/`、`backend/tests/test_agent.py`、`backend/uv.lock` | 后端 146 项测试通过，包含 9 项 Agent 测试。模拟模型 HTTP 传输经过 ChatOpenAI、LangGraph 与真实周期服务，并验证与工作台分析结果及缓存一致。见 STATE S-011。 |
| E-014 | F3/A4 SQLite 会话历史。`backend/app/services/conversation_store.py`、`backend/tests/test_agent.py`、`frontend/src/test/app-shell.test.tsx` | 后端 148 项、前端 123 项通过，生产构建成功。测试覆盖历史分页、数据库重开、多轮上下文与每轮预算。Chromium 用模拟接口验收新建、切换与刷新。见 STATE S-012。 |
| E-015 | 会话删除与首轮持久化。`backend/app/api/agent.py`、`backend/tests/test_agent.py`、`frontend/src/test/app-shell.test.tsx` | 后端 150 项、前端 125 项通过，生产构建成功。Chromium 用模拟接口验证空草稿、首轮保存、取消删除及确认删除。见 STATE S-013。 |
| E-016 | A0-05 Agent 绘图。`backend/app/agent/plotting.py`、`backend/tests/test_agent.py`、`frontend/src/features/chat/ChatTurn.tsx`、`frontend/src/test/app-shell.test.tsx` | 后端 153 项、前端 126 项通过，生产构建成功。用模拟模型、真实数据服务和 Chromium 验证仅选数据集绘图、工作台数值对照和历史重载。见 STATE S-014。 |
| E-017 | A0-06 Agent 绘图维度确认。`backend/app/api/agent.py`、`backend/tests/test_agent.py`、`frontend/src/features/chat/PlotMappingForm.tsx`、`frontend/src/test/app-shell.test.tsx` | 后端 155 项、前端 127 项通过，生产构建成功。用真实本地 API、模拟模型和 Chromium 验证时间序列与空间场续画和历史恢复。见 STATE S-015。 |
| E-018 | A0-07 二维场和已确认映射复用。`backend/app/agent/plotting.py`、`backend/app/services/conversation_store.py`、`backend/tests/test_agent.py`、`frontend/src/test/app-shell.test.tsx` | 后端 158 项、前端 127 项通过，生产构建成功。Chromium 验证二维矩阵、跨会话沿用和手动改轴后再次沿用。见 STATE S-016。 |
| E-019 | A0-08 工作台与 Agent 共用维度映射。`backend/app/api/datasets.py`、`backend/tests/test_agent.py`、`frontend/src/features/workspace/WorkspaceAnalysisContext.tsx`、`frontend/src/test/app-shell.test.tsx` | 后端 159 项、前端 128 项通过，生产构建成功。Chromium 验证工作台保存后在 Agent 绘图、Agent 修改后返回工作台和刷新后的映射加载。见 STATE S-017。 |
| E-020 | A0-09 Agent 功率谱、小波和预处理预览。`backend/app/agent/tools.py`、`backend/tests/test_agent.py`、`frontend/src/features/chat/ChatTurn.tsx`、`frontend/src/test/app-shell.test.tsx` | 后端 161 项、前端 129 项通过，生产构建成功。工作台 API 数值对照、Chromium 图表渲染和历史重载通过。见 STATE S-018。 |
| E-021 | A0-10 Agent 链式分析。`backend/app/agent/tools.py`、`backend/app/services/analysis/runner.py`、`backend/tests/test_agent.py`、`frontend/src/features/chat/ChatTurn.tsx` | 后端 162 项、前端 129 项通过，生产构建成功。合成数据验证链式与独立小波的数值差异，Chromium 验证来源、归约记录和历史恢复。见 STATE S-019。 |
| E-022 | A0-11 聊天以自然语言指定平均维度。`frontend/src/pages/ChatPage.tsx`、`frontend/src/features/chat/ChatTurn.tsx`、`backend/app/agent/runner.py` | 前端 129 项、后端定向 3 项通过，生产构建成功。Chromium 验证直接发送纬度平均和小波指令，见 STATE S-020。 |

新增证据格式：ID / 关联任务 / 日期 / 类型 / 实际相对路径或 commit / 行号、章节、测试名或日志定位 / 简述 / 可访问性 / 验证状态。

原始会话、工具日志如能合法保存，使用实际可访问路径登记；当前没有已提供的原始开发会话日志，不建立虚假 archive 文件。大型数据和密钥不得写入索引。
