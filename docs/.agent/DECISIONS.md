# DECISIONS.md — 技术决策记录

> 初始化自原始提示词与设计草案。以下“原文约束”指来源已有明确要求，不代表本次重新获得用户批准；“规划候选”必须在实际开发时核验或确认。没有虚构日期、会议或已执行结果。

| ID    | 状态         | 选择 / 约束                                        | 理由与影响                                               | 来源               |
|-------|--------------|----------------------------------------------------|----------------------------------------------------------|--------------------|
| D-001 | 原文约束     | 从零重建，不继承旧代码                             | 旧 Vibe Coding 项目难维护；保留需求、样本和流程参考      | 指南 §1            |
| D-002 | 原文约束     | API First、模块化单体、逐步交付                    | 先独立验证后端，避免复杂架构；阶段门槛见 TODO            | 指南 §1、§5–8      |
| D-003 | 原文约束     | Router→Service→Adapter/Repository；Tool→Service    | GUI/Agent 共用计算逻辑；服务与 HTTP/UI 解耦              | 指南 §5            |
| D-004 | 原文约束     | `/workspace` + 独立 `/chat`，不采用右侧停靠 Agent  | 传统 GUI 可独立完成分析；状态隔离、共享资源              | 指南 §1–2          |
| D-005 | 原文约束     | React、TS、Vite、Ant Design、ECharts、React Router | 固定前端方案，统一组件与图表；不擅自换框架               | 指南 §4、§8        |
| D-006 | 原文约束     | 成熟科学库 + 最小实验 + adapter                    | 不重复实现复杂算法，不以其他方法冒充目标算法             | 指南 §4.1–4.2      |
| D-007 | 原文约束     | 统一 Selection、结果协议、provenance、错误         | 双入口一致性、可追溯；具体 schema 仍是草案               | 指南 §6            |
| D-008 | 原文约束     | 预处理去趋势→滤波→标准化；跨文件时间交集           | 保持业务语义一致；验证单位、日历、容差、科学适用性       | 指南 §3、§6、§10   |
| D-009 | 原文约束     | 原生 SDK→LangChain→LangGraph                       | 学习底层 Tool Calling，再评估框架收益；A2 可保留原生实现 | 指南 §9            |
| D-010 | 原文约束     | 第一版 Agent 只读、白名单、校验与有限预算          | 禁止删除、覆盖、任意代码/SQL；真实结果引用               | 指南 §9–10         |
| D-011 | 原文约束     | Mermaid.ai 视觉语言参考，白色/近白、克制品牌紫     | 专业生产力工具，非复制或营销型 SaaS；全局变更需确认      | 原 AGENTS 视觉规范 |
| D-012 | 已由 D-017 确认 | Python 3.11/3.12、uv/venv、netCDF4/h5netcdf        | 初版候选；实际选择见 D-017                               | 指南 §4、实际环境 |
| D-013 | 规划候选     | easyclimate/Pyleoclim/SciPy 等科学库映射           | 具体函数、算法、参数、显著性和输出均需验证               | 指南 §4.1          |
| D-014 | 规划候选     | `/api/v1`、本地文件 + 按需 SQLite；Context 优先    | 简单实现，PostgreSQL/Zustand 等按需；具体契约待验收      | 指南 §4、§6、§8    |
| D-015 | 规划候选     | SSE、RAG、NL2SQL、持久化、多智能体后置             | 仅在需求、权限或状态复杂度确有必要时引入                 | 指南 §9（A4）      |
| D-016 | 本次文档方案 | 七文件记忆分层与主动交接                           | 用户要求提取七文档并将写入时机放 AGENTS；具体阈值为建议  | 本次文档重构       |
| D-017 | 已确认       | Python 3.12 + uv；netCDF 读取走 netCDF4 引擎       | 已落地 `.python-version=3.12`、`pyproject.toml`、`uv.lock`；后端虚拟环境 Python 3.12.16、uv 0.13.14；h5netcdf 未安装。 | 用户确认设置环境；实际环境核验 2026-12-22 |
| D-018 | 已确认       | `.nc` 用 `xarray.open_dataset(engine="netcdf4")`；easyclimate DataNode 只负责持久化组织 | 锁定版 easyclimate 2026.12.0 的 `open_datanode` 经源码与最小实验确认读取 `DataNode.to_zarr()` 保存的目录，不是 NetCDF 读取器；用户同意改用 xarray，缓存用 DataNode。 | 用户确认；`files.py`、`dataset_store.py`、源码实验、后端测试 |
| D-019 | 已确认       | 文件 API：`POST /upload`、`GET /datalist`、`GET /download/{id}`、`DELETE /delete/{id}`、`GET /{id}`，前缀 `/api/v1/datasets`；源文件与缓存分别存 `data/update` 与 `data/output` | 以真实 UUID 作为文件标识，上传只存原文件，首次元数据读取构建 DataNode；删除同时清理两份目录。 | 用户逐次指令；OpenAPI 输出、后端测试 |
| D-020 | 已确认       | 前端采用 Design Tokens、Ant Design theme、Feature Registry、`/workspace`+`/chat` 外壳；当前真实可用的文件入口 active，其余业务入口 planned；ECharts 已安装但暂不绘假图表 | 统一视觉与状态语义，未实现功能不伪装；当前 active 为 upload/download/delete/list/refresh/agent.open。 | 用户确认；`frontend/src/features/registry.ts`、前端测试与截图 |
| D-021 | 已确认       | 前端可提前于原指南前端门槛开发；可见品牌逐字使用 `Climate Vis Agent` | 用户在 B2/B3 未完成时明确要求开发前端；品牌名称由用户指定。原阶段门槛仍记录为未满足。 | 用户 2026-12-22 指令；Git 提交与前端实现 |
| D-022 | 已确认       | 后端日志采用 loguru + OmegaConf + dotenv：`config/app_config.yaml` 控制台/文件开关、级别、rotation、retention；`backend/core/log.py` 统一初始化，相对路径按项目根解析；HTTP middleware 注入 request_id 并回传 `X-Request-ID` | 用户提供日志基础配置并要求检查与接入；修复 `llm` 缺失导致配置导入崩溃、CWD 相关日志目录、request_id 声明未落地三个问题。链路日志便于定位请求；LLM 环境变量注入与 `dotenv`/`python-dotenv` 依赖命名仍待后续确认。 | 用户已有配置与 2026-12-23 指令；STATE S-002 / E-006 |
| D-023 | 已由 D-024 调整实现 | 单变量计算 API 采用显式 `Selection`（角色键 time/lat/lon → 实际维度名）与统一 `variable-data`/`climatology`/`regional-mean`；处理函数按真实坐标类型校验闭区间、不做面积加权；派生结果最初写入根 DataNode 的 `derived` 子节点（独立 zarr + metadata，不重写 dataset.zarr；随后按 D-024 改为独立派生结果 DataNode 目录） | 后端不硬编码实际维度名、不重写原始 DataNode 懒加载数据集；缓存键由变量、规范化维度映射、规范边界哈希（变量切片含 reduce_dims），避免换变量/换范围命中旧结果；用 `DatasetStore._build_lock` 串行化加载、计算与写入。已用真实合成 NetCDF 与并发/完整性测试验证。 | 用户 2026-12-23 任务与实现；STATE S-003 / E-007 |
| D-024 | 已确认       | 按用户复核意见精简实现；派生缓存采用“原始数据 DataNode + 独立派生结果 DataNode”：`output/{dataset_id}/derived/{operation}_{cache_key}/metadata.json + result.zarr`；计算函数用 xarray `.sel`/`.mean`/`.to_zarr`/`open_zarr`，service 用 `ecl.DataNode.to_zarr`/`ecl.open_datanode` | 删除自制 `DerivedCache`（233 行）与 1180 行原始 `spatial.py`，核心三文件 1866→782 行；不修改原始根 metadata.json/dataset.zarr，派生 metadata 保存 provenance（method/time_count/overall_mean 等），支持未来多数组结果（如 EOF）与预处理 provenance。 | 用户 2026-12-23 复核指令；STATE S-004 / E-007 |
| D-025 | 已确认       | `variable-data` 仅当提供非空 `reduce_dims`（产生新的平均结果）时写入/命中派生 DataNode 缓存；纯切片不读写派生缓存且 `cache_hit=false`；范围切片前对参与筛选的坐标维度 `sortby` 升序排序，再 `.sel(slice(start,end))` | 避免把没有新增数据的纯切片结果写入缓存，减少存储与下次等待；同时对降序/无序坐标执行升序排序后稳定选择，输出按升序排列，倒置范围仍返回 `INVALID_RANGE`。 | 用户 2026-12-23 追加指令；STATE S-005 / E-007 |
| D-026 | 已实施，待验收 | 2026-12-23，B2-01 重构。按数据集协调进程内读写，计算复用一次切片。派生缓存版本 2 保留时间精度。v1 默认保留别名，前端关闭别名。 | 避免纳秒范围错误命中、重复计算及全局串行。保留 D-024/D-025 的原始与派生节点分离和纯切片不缓存。结果上限默认 100 万个值，可调。 | 用户要求按审查建议重构，具体实现取舍见 S-006 / E-008。 |
| D-027 | 已确认 | 预处理采用「管线」模型：单 `POST /{id}/preprocess` + 有序 `operations`，而非每算子一个端点；算子统一按 `_operator(ParamsModel, fn, estimate=...)` 注册于 `OPERATORS`，`prepare_operations` 先校验整条管线并补齐默认值，`apply_operations` 顺序执行并做规模护栏。 | 前端负责维度/角色/参数选择，后端只校验+计算+缓存；新增算子只加一个纯函数和一行注册，接口面不随算子数膨胀；参数默认值补齐后进入缓存键与溯源，避免换参数/改顺序串结果。 | 用户 2026-12-23~25 逐次指令与实现；`backend/app/processing/preprocess/`、`test_preprocess.py`、`test_spatial.py` |
| D-028 | 已确认 | `preprocess/save` 把结果 `to_dataset` 后 `to_netcdf` 序列化写入 `data/update/{新id}/`，注册为新数据集（返回 201 + `DatasetItem`）；不另建「派生数据集」概念。 | 复用现有 `datalist`/`download`/`get_metadata`/后续分析全套机制，零额外列表/下载/读取代码；首次元数据读取时照常构建 DataNode。 | 用户确认（turn 14 选「另存为新的可下载/可选择数据集」）；`dataset_store.save_derived_dataset`、`preprocess_service.save_preprocess` |
| D-029 | 已确认 | 预处理溯源写入结果 NetCDF 全局属性 `preprocess_history`（JSON 字符串：操作名 + 次序 + 补齐默认值后的参数）。 | 前端 `GET /{新id}` 的 `attributes.preprocess_history` 解析即可展示「做了什么、次序、参数」；参数取 `prepare_operations` 里已 `model_dump` 的同一份，保证溯源与计算一致。 | 用户 2026-12-25 指令；`preprocess_service.save_preprocess`、`test_save_preprocess_stores_history` |
| D-030 | 已确认 | 区域加权用 `cos(lat)`（纬度余弦，非球面面积积分）；滤波用 easyclimate（butter/lanczos/空间平滑/掩膜/网格插值）；时间序列平滑/插值用 xarray（easyclimate 无时间序列版）。 | 优先复用成熟库；cos(lat) 是标准气候近似，权重由 `_area_weights` 单点实现避免两处不一致。 | 用户 turn 6/7 决策 + turn 12/13 实现；`spatial_field.py`、`time_series.py` |
| D-031 | 已确认 | 空间统计 `compute_climatology`/`compute_regional_mean` 从 `processing/spatial.py` 迁入 `processing/preprocess/spatial_field.py`，删除 `spatial.py`，import 与 README 链接同步更新。 | 空间计算集中一处，为后续时序分析腾出清晰分层；无循环导入（`selection` 不依赖 `preprocess`）。 | 用户 2026-12-26 指令；本次 git diff（未提交） |
| D-032 | 已确认 | `save` 派生文件名 `preprocess_{Path(source_filename).stem}.nc`（保留源文件名语义、去掉重复后缀）。 | 修复 `preprocess_{源}.nc` 当源已含 `.nc` 时产生 `.nc.nc` 的缺陷；文件名不再基于变量名。 | 用户 2026-12-26 选 B 方案；`preprocess_service.py`、`test_preprocess.py` |

### D-033 — 首批时序分析使用独立 HTTP 契约

用户确认分别提供 `power-spectrum`、`wavelet`、`period`，采用独立请求与响应模型和现有派生 DataNode 缓存。首批实现默认逐点周期图，其余方法要求一维序列。时间间隔由坐标推导，缺测策略显式指定。算法和参数属于本批实现取舍，待用户验收。验证见 E-010。

### D-034 — 分离时序工具服务与公共执行流程

用户确认三个工具采用独立服务、公共 runner 和单独的 REDFIT 子进程封装，并以现有 API、派生缓存键和计算结果作为兼容契约。服务入口供 HTTP 和未来的进程内 Agent 调用，HTTP 层负责错误状态码映射。验证见 E-011。

### D-035 — Agent 迁移到 LangChain 和 LangGraph

用户要求以代码可读性和可扩展性为主迁移聊天接口。使用 `ChatOpenAI` 和 `@tool` 替换模型请求与工具声明，通过显式 `StateGraph` 和内置 `ToolNode` 编排。模型节点在工具执行前审核调用预算和 ID，工具的完整结果通过 `ToolMessage.artifact` 交给 HTTP 响应。保持单轮接口和科学服务契约。验证见 E-013。

## 尚待确认的具体取舍

- 本轮追加的 `variable-data` 纯切片不缓存/`reduce_dims` 缓存与降序无序坐标排序行为验收；原精简后的单变量计算接口/独立派生结果 DataNode 结构验收；`variable-data` 顶层动态坐标字段与 `coordinates/dims` 辅助字段是否符合前端预期；是否将 B2-01 的阶段增量正式验收。
- 日志改动验收；`dotenv` 是否改为直接依赖 `python-dotenv`；`.env` 是否通过 `${oc.env:...}` 接入配置（LLM 环境变量命名）；`backend/config`、`backend/core` 顶层包与 `app/core` 的边界是否保持。
- 下一业务任务选择（建议 B1-04 或 B1-05）与验收范围。
- 科学分析算法、参数、显著性和输出语义；现有锁定库版本与算法映射尚未逐一实验。
- B2 数据查询与后续 API schema、结果协议、持久化和部署方案。
- 旧版详细 UI 行为、算法参数和导出约束是否逐项纳入新版；依据优先级与用户确认。
- 被否决方案的具体实验在历史记录中缺失；不虚构历史。

## 新决策记录模板

### D-XXX — 标题

- 状态：规划候选 / 已确认 / 已否决 / 已废止
- 日期 / 关联任务：
- 背景、问题与约束：
- 候选方案及利弊：
- 选择与理由：
- 未选择方案及原因（若实际讨论过）：
- 影响范围、迁移/回滚方式：
- 用户确认依据、实验/测试证据：
- 替代或被替代的决策 ID：

若变更长期项目规范，同步 PROJECT；若改变任务范围或阶段，同步 STATE/TODO；证据更新 INDEX。
