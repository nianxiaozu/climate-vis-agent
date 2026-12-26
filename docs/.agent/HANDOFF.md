# HANDOFF.md — 最近一次上下文交接

> H-009，2026-12-26，对应 S-009。B3 首批时序服务拆分完成，待用户验收。当前分支 main，工作开始时 HEAD 为 `f925da9`。

## 恢复顺序

1. 核对 `git status`，读取 STATE S-009、TODO B3-02/B3-03 和 README「时序分析 API」。
2. 在 `backend/` 执行 `.venv/bin/python -m pytest -q` 复验。写入受限时，将 TMPDIR 和 MPLCONFIGDIR 指向可写临时目录。
3. 后端 126 项测试通过，Ruff 通过。OpenAPI 和 10 组响应的新计算及旧缓存复用结果已对照，证据见 E-011 / EXP-017。

## 实现与边界

- `power-spectrum` 提供 SciPy 周期图以及独立子进程中的 EasyClimate REDFIT。周期图沿保留维度逐点运行。
- `wavelet` 提供 Morlet 功率、局部显著性比值和影响锥。`period` 提供谱峰或自相关峰及 AR(1) 模拟检验。二者与 REDFIT 均需要明确的一维输入。
- `app.services.analysis` 导出三个类型化服务入口和 `AnalysisError`。工具通过 `AnalysisSpec` 向 runner 声明执行约束。HTTP 层负责状态码映射，缓存键含参数和算法版本。
- REDFIT 的父进程管理代码和 worker 位于服务包内。Agent 接入尚未开始。
