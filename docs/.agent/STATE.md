# STATE.md — 当前开发状态

> S-011，2026-12-27，Asia/Shanghai。取代 S-010。分支 main，工作开始时 HEAD 为 `b5d55ec`，原生 Agent 及聊天页已有未提交实现。

## 当前任务

按 D-035 将同步 `POST /api/v1/agent/chat` 迁移到 LangChain 和 LangGraph。`model.py` 创建 `ChatOpenAI`，沿用 `LLM_*` 变量。`runner.py` 编译 StateGraph，控制调用 ID 校验、四次工具调用预算与终止。`tools.py` 声明两个只读工具，通过 ToolRuntime 获取本轮数据选择，并复用原有数据与分析服务。ToolMessage 的 artifact 用于生成工具记录和 HTTP 结果。

聊天请求及响应契约保持兼容，前端沿用 S-010 的单轮调用和渲染。接口每次请求创建独立图状态。

## 验证

- `backend/` 执行 `.venv/bin/python -m pytest -q`，**146 项通过**，其中 9 项 Agent 测试；另有 5 条科学计算库弃用警告。测试通过模拟 HTTP 传输执行实际 LangChain 客户端、LangGraph 和科学服务。见 E-013。
- `backend/` 执行 `uv --cache-dir /private/tmp/climate-agent-uv lock --offline`，解析成功。锁定 LangChain 1.7.1、langchain-openai 1.8.11、LangGraph 1.3.6。
- 前端聊天页接入与 Chromium 验收证据见 E-012。

## 边界

真实模型联调待验证。Agent 按单条消息处理，运行上下文随本轮调用结束。跨轮 checkpoint 和其他分析工具为后续范围。
