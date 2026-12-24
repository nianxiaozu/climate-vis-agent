# STATE.md — 当前开发状态

> S-006，2026-12-23，Asia/Shanghai。取代 S-005。分支 main，起始 HEAD b0d3b93。

## 当前任务

B2-01 复核重构，后端优先，同步调整前端。用户授权按代码审查意见实施，要求以可读性、可维护性为先。实现及自测完成，待用户验收。无阻塞，未提交或推送。

- 后端计算、缓存、存储、异常映射和测试已重构。调用链见 README 的“后端调用链与缓存”，证据 E-008。
- 前端工作台已接通真实计算服务。上传、选择和刷新共用读取流程。图表按当前请求参数加载，刷新同一数据集时保留有效选择。
- Python 3.12。直接声明已锁定的 cftime、pandas，未变更包版本。YAML 增加 max_result_values。未修改用户数据或主动清理旧缓存。
- Git 仅暂存了停止跟踪 .DS_Store 的变更，本地文件保留。源文件和文档改动未暂存，新增模块与 tests/conftest.py 需一起纳入版本管理。

## 验证

| 工作目录 | 命令 | 结果 |
|---|---|---|
| backend | `MPLCONFIGDIR=/private/tmp/mplconfig .venv/bin/python -m pytest -q --tb=short --maxfail=3` | 退出 0，69 通过，0 失败，0 跳过 |
| backend | `UV_CACHE_DIR=/private/tmp/uv-cache uv lock --check --offline` | 退出 0，125 个包 |
| backend | `ruff check app tests`（本机缓存中的 Ruff） | 退出 0 |
| frontend | `npm test` | 退出 0，11 文件，74 通过，0 失败，0 跳过 |
| frontend | `npm run build` | 退出 0，Vite 提示主 JS 包超过 500 kB |

测试使用临时目录中的真实合成 NetCDF、DataNode 和 Zarr，前端使用 Vitest 与模拟 API。未做浏览器端到端测试、多进程并发验证或大型气候数据压力测试。

## 已知边界和后续

- 缓存锁作用于同一 DatasetStore 进程内的单个数据集。不要让多个写进程共用输出目录。DataNode 记录绝对路径，移动输出目录需要重新构建缓存。
- 结果数量上限约束交互响应，未覆盖上传大小和中间数组占用。区域平均未启用面积加权。版本 1 的派生缓存保留在磁盘，版本 2 会重新计算。
- B0 基本完成，配置注入仍有缺口。B1 文件管理、B2 单变量统计、前端 F1 部分实现。下一阶段可继续 B1-04 轴语义或 B1-05 上传边界。完整任务范围与验收状态见 TODO，Agent 工作流未接入。
