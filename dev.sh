#!/usr/bin/env bash
# dev.sh — 一键启动 Climate Vis Agent 前后端开发环境
#
# 用法：
#   ./dev.sh         （首次请先 chmod +x dev.sh）
#   bash dev.sh      （无需可执行权限）
#
# 启动后按 Ctrl+C 会同时优雅停止前后端；任一进程异常退出，脚本也会停掉另一个。
set -Eeuo pipefail

# ---------------------------------------------------------------------------
# 基本路径与端口
# ---------------------------------------------------------------------------
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
LOG_DIR="$ROOT_DIR/logs"
BACKEND_PORT=8000
FRONTEND_PORT=5173
BACKEND_URL="http://127.0.0.1:${BACKEND_PORT}"
FRONTEND_URL="http://127.0.0.1:${FRONTEND_PORT}"

BACKEND_PID=""
FRONTEND_PID=""

info()  { echo "[信息] $*"; }
error() { echo "[错误] $*" >&2; }

# ---------------------------------------------------------------------------
# 进程管理：递归结束一个进程及其全部子进程（跨平台，依赖 pgrep -P）
# ---------------------------------------------------------------------------
kill_tree() {
  local pid=$1
  local child
  for child in $(pgrep -P "$pid" 2>/dev/null || true); do
    kill_tree "$child"
  done
  kill "$pid" 2>/dev/null || true
}

# 退出/Ctrl+C/SIGTERM 时统一清理：停掉两个进程树
cleanup() {
  info "正在停止前后端…"
  if [[ -n "$BACKEND_PID" ]]; then kill_tree "$BACKEND_PID"; fi
  if [[ -n "$FRONTEND_PID" ]]; then kill_tree "$FRONTEND_PID"; fi
  info "已停止。"
}
trap cleanup EXIT INT TERM

# ---------------------------------------------------------------------------
# 等待某个 URL 可访问（用于确认服务真的起来了，而不是进程刚 fork 完）
# ---------------------------------------------------------------------------
wait_for_url() {
  local url=$1 name=$2 timeout=${3:-60} elapsed=0
  while ! curl -fsS --max-time 2 "$url" >/dev/null 2>&1; do
    if (( elapsed >= timeout )); then
      error "$name 启动超时（${timeout}s），请查看 $LOG_DIR 下的日志。"
      return 1
    fi
    sleep 1
    elapsed=$((elapsed + 1))
  done
  info "$name 已就绪：$url"
}

# ---------------------------------------------------------------------------
# 前置检查：工具链 / 端口 / 依赖
# ---------------------------------------------------------------------------
command -v uv >/dev/null 2>&1  || { error "未找到 uv，请先安装（https://docs.astral.sh/uv/）。"; exit 1; }
command -v npm >/dev/null 2>&1 || { error "未找到 npm，请先安装 Node.js。"; exit 1; }

if lsof -nP -iTCP:"$BACKEND_PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  error "端口 $BACKEND_PORT 已被占用，请先停止占用进程：lsof -nP -iTCP:$BACKEND_PORT -sTCP:LISTEN"
  exit 1
fi
if lsof -nP -iTCP:"$FRONTEND_PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  error "端口 $FRONTEND_PORT 已被占用，请先停止占用进程：lsof -nP -iTCP:$FRONTEND_PORT -sTCP:LISTEN"
  exit 1
fi

if [[ ! -d "$BACKEND_DIR/.venv" ]]; then
  info "未发现 backend/.venv，正在 uv sync …"
  (cd "$BACKEND_DIR" && uv sync)
fi
if [[ ! -d "$FRONTEND_DIR/node_modules" ]]; then
  info "未发现 frontend/node_modules，正在 npm install …"
  (cd "$FRONTEND_DIR" && npm install)
fi

mkdir -p "$LOG_DIR"

# ---------------------------------------------------------------------------
# 启动后端（后台运行，日志重定向到文件）
# ---------------------------------------------------------------------------
info "启动后端（FastAPI，端口 ${BACKEND_PORT}）…"
(
  cd "$BACKEND_DIR"
  exec uv run uvicorn app.main:app --host 127.0.0.1 --port "$BACKEND_PORT" \
    --reload --reload-dir app --reload-dir config
) >"$LOG_DIR/backend.log" 2>&1 &
BACKEND_PID=$!

# 用健康检查确认后端真正就绪，再继续启动前端
wait_for_url "$BACKEND_URL/api/v1/health" "后端" || exit 1

# ---------------------------------------------------------------------------
# 启动前端（后台运行，日志重定向到文件）
# ---------------------------------------------------------------------------
info "启动前端（Vite，端口 ${FRONTEND_PORT}）…"
(
  cd "$FRONTEND_DIR"
  exec npm run dev
) >"$LOG_DIR/frontend.log" 2>&1 &
FRONTEND_PID=$!

wait_for_url "$FRONTEND_URL" "前端" || exit 1

# ---------------------------------------------------------------------------
# 就绪提示
# ---------------------------------------------------------------------------
echo
echo "=============================================="
echo "  前后端均已启动"
echo "  前端页面：      $FRONTEND_URL/workspace"
echo "  后端接口文档：  $BACKEND_URL/docs"
echo "  后端日志：      $LOG_DIR/backend.log"
echo "  前端日志：      $LOG_DIR/frontend.log"
echo "  按 Ctrl+C 停止前后端"
echo "=============================================="
echo

# 阻塞等待，直到收到 Ctrl+C 或任一进程退出
wait "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
