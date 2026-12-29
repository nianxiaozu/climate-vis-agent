# STATE.md — 当前开发状态

> S-013，2026-12-29，Asia/Shanghai。取代 S-012。分支 main，本轮开始时 HEAD 为 `2cb29df`。

## 当前任务

聊天侧栏「新对话」只打开前端草稿。首条消息携带客户端生成的会话 UUID 与 `create_conversation: true` 提交，SQLite 在同一事务中保存会话与首轮记录。之后沿用现有会话和多轮上下文。之前生成的空会话可通过侧栏删除。

侧栏需确认删除。`DELETE /api/v1/agent/conversations/{id}` 在同一事务中移除目标会话及全部轮次，同会话消息正在执行时返回 409。取消确认不发送删除请求。

## 验证

- `backend/` 执行 `.venv/bin/python -m pytest -q`，150 项通过。
- `frontend/` 执行 `npm test`，125 项通过，`npm run build` 成功。
- Chromium 用隔离的模拟接口验证空草稿、首轮保存、取消删除、确认删除及窄屏布局。证据 E-015。

## 边界

已有空会话由用户选择是否删除。首轮模型调用失败时仍保存已提交的消息和错误。同一会话的操作在本地后端进程内串行。
