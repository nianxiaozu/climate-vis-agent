# HANDOFF.md — 最近一次上下文交接

> H-011，2026-12-27，对应 S-011。同步 Agent API 已迁移到 LangChain 和 LangGraph。分支 main，工作开始时 HEAD 为 `b5d55ec`。

## 恢复顺序

1. 核对 `git status`，阅读 STATE S-011、D-035、TODO 的 A2/A3 和 README「Agent 聊天 API」。
2. 查看 `backend/app/agent/runner.py` 的图节点和路由，再查看 `tools.py` 的工具与执行记录。依赖以 `backend/uv.lock` 为准。
3. 在 `backend/` 执行 `.venv/bin/python -m pytest -q`。本轮通过 146 项，包含 9 项 Agent 测试，见 E-013。

## 当前边界

- 两个 Agent 工具使用同一套科学服务和缓存。模型节点在分发前审核整批工具调用，错误和结果按调用 ID 回传。
- 聊天 API 仍是单轮同步接口，工作台与聊天页接入见 E-012。
- 真实模型联调使用 README 所列环境变量，测试使用模拟 HTTP 传输。
