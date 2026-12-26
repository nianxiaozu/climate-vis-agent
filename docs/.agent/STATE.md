# STATE.md — 当前开发状态

> S-009，2026-12-26，Asia/Shanghai。取代 S-008。分支 main，工作开始时 HEAD 为 `f925da9`，与 origin/main 同步。首批时序接口实现及本轮服务拆分均待验收。

## 当前任务

B3 首批时序分析完成服务拆分。三个独立 POST 端点为 `/api/v1/datasets/{dataset_id}/analysis/{tool}` 下的 `power-spectrum`、`wavelet`、`period`。契约及调用示例见 README「时序分析 API」。

| 位置 | 实现 |
|---|---|
| `backend/app/processing/analysis/` | 时间轴、归约和缺测处理，逐点周期图，Morlet 小波，谱峰 / 自相关周期，内部滞后相关计算 |
| `backend/app/services/analysis/` | 三个独立服务导出类型化入口，共用 runner 执行选择、资源校验和派生缓存 |
| `backend/app/services/analysis/redfit_process.py`、`_redfit_worker.py` | 父进程管理隔离目录与超时，子进程调用 EasyClimate REDFIT |
| `backend/app/services/derived_cache.py` | 复用现有 DataNode 缓存并支持多变量 Dataset 结果 |
| `backend/app/{api,schemas}/analysis.py`、`backend/app/main.py` | 独立请求、响应及路由 |
| `backend/tests/test_analysis.py` | 10 项真实合成 NetCDF 回归测试，含两项服务直调测试 |

## 验证

- 在 `backend/` 执行 `.venv/bin/python -m pytest -q`，使用可写的 TMPDIR 和 MPLCONFIGDIR，退出 0，**126 passed**。出现 3 条科学库弃用警告。
- Ruff 检查本轮 Python 文件通过。以重构前的 OpenAPI 和 10 组响应为基线，对照重构后的新计算与已有缓存，响应、缓存键及计算值逐项一致。证据 E-011 / EXP-017。
- 库版本及原始算法实验见 E-010 / EXP-016。

## 边界

小波、REDFIT、周期识别需要一维序列，周期图可逐点运行。Agent 可以从 `app.services.analysis` 直接调用类型化服务入口，HTTP 状态码由路由层映射。本轮未接入 Agent。大数据压力与多写进程共享输出目录尚未验证。
