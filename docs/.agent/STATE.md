# STATE.md — 当前开发状态

> S-018，2026-12-29，Asia/Shanghai。取代 S-017。分支 main，本轮开始时 HEAD 为 `69b78ad`。

## 当前任务

**A0-09** 已验证。Agent 新增功率谱、小波分析和预处理预览，复用工作台的科学服务及结果组件。

分析沿用当前变量选择与共享维度映射。预处理支持去趋势、标准化、滑动平均和去季节循环。模型仅收到新工具的摘要，聊天界面与 SQLite 历史保存完整结果。

## 验证

- `backend/` 执行 `.venv/bin/python -m pytest -q`，161 项通过。新增用例核对周期图、REDFIT、小波与预处理的 Agent 结果和工作台 API 一致，覆盖参数校验与历史摘要。
- `frontend/` 执行 `npm test`，129 项通过，`npm run build` 成功。
- Chromium 使用合成 NetCDF、真实本地 API 和模拟模型验证图表渲染、历史重载和窄屏布局。见 E-020。
