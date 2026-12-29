"""SQLite 中的会话和已结束的聊天轮次。"""

import json
import sqlite3
from _thread import LockType
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from uuid import UUID
from weakref import WeakValueDictionary

from app.core.errors import ErrorDetail
from app.processing.selection import merge_dimension_mapping
from app.schemas.agent import (
    ChatContext,
    ChatRequest,
    ChatResponse,
    Conversation,
    ConversationHistory,
    ConversationTurn,
    PlotResult,
)
from app.schemas.datasets import DimensionMapping


class ConversationNotFound(Exception):
    """当请求的会话不存在时抛出此异常。"""
    pass


class ConversationBusy(Exception):
    """当请求的会话正在被其他操作占用时抛出此异常。"""
    pass


def _decode_response(row: sqlite3.Row) -> ChatResponse | None:
    if row["response"] is None:
        return None
    return ChatResponse.model_validate_json(row["response"]).model_copy(update={"turn_id": row["id"]})


def _decode_turn(row: sqlite3.Row) -> ConversationTurn:
    """把数据库里的一行 sqlite3.Row 转成 Pydantic 的 ConversationTurn。"""
    return ConversationTurn(
        id=row["id"],
        message=row["message"],
        context=ChatContext.model_validate_json(row["context"]),
        filename=row["filename"],
        created_at=datetime.fromisoformat(row["created_at"]),
        response=_decode_response(row),
        error=ErrorDetail.model_validate_json(row["error"]) if row["error"] else None,
    )


class ConversationStore:
    def __init__(self, path: Path) -> None:
        # SQLite文件路径，由 main.py 生命周期开始时传入。
        self.path = path
        # 会话 ID → 锁 的映射，当某个会话的锁不再被任何地方强引用时，锁和整条映射会被自动回收。
        self._turn_locks: WeakValueDictionary[UUID, LockType] = WeakValueDictionary()
        # 普通锁，用于保护对 _turn_locks 的访问。
        self._registry_lock = Lock()

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection]:
        """连接 sqlite"""
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversation_turns (
                    id INTEGER PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id),
                    message TEXT NOT NULL,
                    context TEXT NOT NULL,
                    filename TEXT,
                    created_at TEXT NOT NULL,
                    response TEXT,
                    error TEXT,
                    CHECK ((response IS NULL) <> (error IS NULL))
                );
                CREATE INDEX IF NOT EXISTS turns_by_conversation
                    ON conversation_turns(conversation_id, id);
                CREATE TABLE IF NOT EXISTS plot_dimension_mappings (
                    dataset_id TEXT NOT NULL,
                    variable TEXT NOT NULL,
                    dimensions TEXT NOT NULL,
                    PRIMARY KEY (dataset_id, variable)
                );
            """)

    def list_conversations(self) -> list[Conversation]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, title, updated_at FROM conversations ORDER BY updated_at DESC, rowid DESC"
            )
            return [Conversation.model_validate(dict(row)) for row in rows]

    @staticmethod
    def _require_conversation(connection: sqlite3.Connection, conversation_id: UUID) -> None:
        """会话存在性检查，不存在则抛出 ConversationNotFound 异常。"""
        row = connection.execute(
            "SELECT 1 FROM conversations WHERE id = ?", (str(conversation_id),)
        ).fetchone()
        if row is None:
            raise ConversationNotFound

    @contextmanager
    def lock_conversation(
        self, conversation_id: UUID, *, allow_missing: bool = False
    ) -> Generator[None, None, None]:
        """协调同一会话的轮次与删除。

        如果会话正在被其他操作占用，会抛出 ConversationBusy 异常。
        """
        # 不在模型调用期间持有 SQLite 写事务。同一服务进程内，同一个会话的轮次串行执行。
        with self._registry_lock:
            # 在 _registry_lock 保护下获取会话专属锁。get-or-create
            lock = self._turn_locks.setdefault(conversation_id, Lock())
        # 获取会话专属锁（进入临界区），如果锁被占用立即抛出 ConversationBusy 异常。
        # 使用非阻塞获取锁，确保不会在等待锁时阻塞整个服务进程。
        if not lock.acquire(blocking=False):
            raise ConversationBusy
        try:
            if not allow_missing:
                with self._connect() as connection:
                    self._require_conversation(connection, conversation_id)
            yield
        finally:
            # 无论是否发生异常，都释放会话专属锁（退出临界区）。
            lock.release()

    def delete(self, conversation_id: UUID) -> None:
        with self.lock_conversation(conversation_id), self._connect() as connection:
            # 兼容已有 SQLite 文件中的外键定义，在同一事务中清理明细和会话。
            connection.execute(
                "DELETE FROM conversation_turns WHERE conversation_id = ?", (str(conversation_id),)
            )
            connection.execute("DELETE FROM conversations WHERE id = ?", (str(conversation_id),))

    def history(self, conversation_id: UUID, limit: int, before: int | None) -> ConversationHistory:
        """分页读会话历史。"""
        # 如果 before 为 None，则从最新的轮次开始读取。
        with self._connect() as connection:
            self._require_conversation(connection, conversation_id)
            rows = connection.execute(
                """SELECT * FROM conversation_turns
                   WHERE conversation_id = ? AND id < coalesce(?, 9223372036854775807)
                   ORDER BY id DESC LIMIT ?""",
                (str(conversation_id), before, limit + 1),
            ).fetchall()
        page = rows[:limit]
        return ConversationHistory(
            turns=[_decode_turn(row) for row in reversed(page)],
            next_before=page[-1]["id"] if len(rows) > limit else None,
        )

    def recent_answered(self, conversation_id: UUID, limit: int) -> list[ConversationTurn]:
        """获取最近已回答的会话轮次。"""
        # 只获取 response 不为 NULL 的轮次。
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT * FROM conversation_turns
                   WHERE conversation_id = ? AND response IS NOT NULL
                   ORDER BY id DESC LIMIT ?""",
                (str(conversation_id), limit),
            ).fetchall()
        return [_decode_turn(row) for row in reversed(rows)]

    def turn_response(self, conversation_id: UUID, turn_id: int) -> ChatResponse | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, response FROM conversation_turns WHERE conversation_id = ? AND id = ?",
                (str(conversation_id), turn_id),
            ).fetchone()
        return _decode_response(row) if row is not None else None

    def plot_mappings(self, dataset_id: str | None) -> dict[str, DimensionMapping]:
        if dataset_id is None:
            return {}
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT variable, dimensions FROM plot_dimension_mappings WHERE dataset_id = ?",
                (dataset_id,),
            )
            return {row["variable"]: json.loads(row["dimensions"]) for row in rows}

    def variable_mapping(self, dataset_id: str, variable: str) -> DimensionMapping | None:
        with self._connect() as connection:
            return self._read_mapping(connection, dataset_id, variable)

    def save_variable_mapping(self, dataset_id: str, variable: str, dimensions: DimensionMapping) -> None:
        with self._connect() as connection:
            self._write_mapping(connection, dataset_id, variable, dimensions)

    @staticmethod
    def _read_mapping(
        connection: sqlite3.Connection, dataset_id: str, variable: str
    ) -> DimensionMapping | None:
        row = connection.execute(
            "SELECT dimensions FROM plot_dimension_mappings WHERE dataset_id = ? AND variable = ?",
            (dataset_id, variable),
        ).fetchone()
        return json.loads(row["dimensions"]) if row is not None else None

    @staticmethod
    def _write_mapping(
        connection: sqlite3.Connection, dataset_id: str, variable: str, dimensions: DimensionMapping
    ) -> None:
        connection.execute(
            """INSERT INTO plot_dimension_mappings (dataset_id, variable, dimensions)
               VALUES (?, ?, ?)
               ON CONFLICT(dataset_id, variable) DO UPDATE SET dimensions = excluded.dimensions""",
            (dataset_id, variable, json.dumps(dimensions, ensure_ascii=False)),
        )

    def save_plot_confirmation(
        self, conversation_id: UUID, turn_id: int, response: ChatResponse,
        result: PlotResult, dimensions: DimensionMapping,
    ) -> None:
        """在同一事务中保存图表和该数据变量的已确认映射。"""
        with self._connect() as connection:
            connection.execute(
                "UPDATE conversation_turns SET response = ? WHERE conversation_id = ? AND id = ?",
                (response.model_dump_json(), str(conversation_id), turn_id),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), str(conversation_id)),
            )
            key = (result.dataset_id, result.selection.variable)
            previous = self._read_mapping(connection, *key)
            mapping = merge_dimension_mapping(previous or {}, dimensions)
            self._write_mapping(connection, *key, mapping)

    def save_turn(
        self,
        conversation_id: UUID,
        request: ChatRequest,
        filename: str | None,
        *,
        response: ChatResponse | None = None,
        error: ErrorDetail | None = None,
    ) -> int:
        """保存一个会话轮次。"""
        now = datetime.now(UTC).isoformat()
        title = " ".join(request.message.split())[:48]
        with self._connect() as connection:
            if request.create_conversation:
                connection.execute(
                    """INSERT INTO conversations (id, title, updated_at) VALUES (?, ?, ?)
                       ON CONFLICT(id) DO NOTHING""",
                    (str(conversation_id), title, now),
                )
            # 已有的空会话也可以继续使用，并在首轮生成标题。
            connection.execute(
                """UPDATE conversations
                   SET title = CASE WHEN NOT EXISTS (
                       SELECT 1 FROM conversation_turns WHERE conversation_id = conversations.id
                   ) THEN ? ELSE title END, updated_at = ?
                   WHERE id = ?""",
                (title, now, str(conversation_id)),
            )
            inserted = connection.execute(
                """INSERT INTO conversation_turns
                   (conversation_id, message, context, filename, created_at, response, error)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(conversation_id), request.message, request.context.model_dump_json(),
                    filename, now, response.model_dump_json() if response else None,
                    error.model_dump_json() if error else None,
                ),
            )
            assert inserted.lastrowid is not None
            return inserted.lastrowid
