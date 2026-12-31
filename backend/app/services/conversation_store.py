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
    """
    把会话轮次行中的响应 JSON 还原为 ChatResponse。

    response 列为 NULL 时表示该轮尚未回答或记录的是错误，直接返回 None；否则用
    Pydantic 解析，并把行主键 id 覆盖到 turn_id，使响应中的轮次编号与数据库一致。

    Args:
        row (sqlite3.Row): 至少含 id 与 response 两列的会话轮次记录。

    Returns:
        ChatResponse | None: 带正确轮次编号的聊天响应，无响应记录时为 None。
    """
    if row["response"] is None:
        return None
    return ChatResponse.model_validate_json(row["response"]).model_copy(update={"turn_id": row["id"]})


def _decode_turn(row: sqlite3.Row) -> ConversationTurn:
    """
    把数据库里的一行 sqlite3.Row 转成 Pydantic 的 ConversationTurn。

    逐字段还原轮次信息：上下文与错误详情分别由 JSON 文本解析，created_at 从 ISO
    格式字符串还原为 datetime，聊天响应交给 _decode_response 处理，从而统一补齐
    turn_id 并在无响应时得到 None。结果可直接用于历史接口和 Agent 上下文。

    Args:
        row (sqlite3.Row): 一条 conversation_turns 表记录。

    Returns:
        ConversationTurn: 还原后的会话轮次对象。
    """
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
        """
        用 SQLite 文件路径初始化会话存储及进程内的会话锁登记簿。

        path 由应用生命周期启动时传入，此处只保存而不创建文件；_turn_locks 是以
        UUID 为键的弱引用字典，会话锁不再被强引用时可自动回收，_registry_lock
        用于保护该字典的 get-or-create 访问。

        Args:
            path (Path): SQLite 数据库文件路径。

        Returns:
            None: 无返回值。
        """
        # SQLite文件路径，由 main.py 生命周期开始时传入。
        self.path = path
        # 会话 ID → 锁 的映射，当某个会话的锁不再被任何地方强引用时，锁和整条映射会被自动回收。
        self._turn_locks: WeakValueDictionary[UUID, LockType] = WeakValueDictionary()
        # 普通锁，用于保护对 _turn_locks 的访问。
        self._registry_lock = Lock()

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection]:
        """
        建立带行工厂、外键约束和事务管理的 SQLite 连接上下文。

        连接使用 sqlite3.Row 以便按列名取值，并在打开后启用外键约束；通过
        with connection 让上下文内的写操作在同一事务中提交或回滚，退出时无论
        是否发生异常都关闭连接。被 @contextmanager 包装，供各读写方法用 with
        语句获取连接。

        Args:
            无。

        Returns:
            Generator[sqlite3.Connection]: 产出已配置好的数据库连接，供 with 语句使用。
        """
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        """
        创建会话数据库及其表结构，供应用启动时调用。

        先确保数据库文件的父目录存在，再在单个连接中执行建表脚本：conversations
        保存标题与更新时间，conversation_turns 保存消息、上下文、文件名、时间与
        response/error 二选一的约束，并建立按会话与轮次编号的索引，最后建立
        plot_dimension_mappings 保存已确认的维度映射。全部使用 IF NOT EXISTS，
        因此重复启动不会破坏已有数据。

        Args:
            无。

        Returns:
            None: 无返回值。
        """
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
        """
        按最近更新时间列出全部会话。

        查询 id、title、updated_at 三列，以 updated_at 降序、rowid 降序排列，
        保证同一更新时间的会话顺序稳定，再逐行校验为 Conversation 模型。

        Args:
            无。

        Returns:
            list[Conversation]: 按更新时间由新到旧排列的会话列表。
        """
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, title, updated_at FROM conversations ORDER BY updated_at DESC, rowid DESC"
            )
            return [Conversation.model_validate(dict(row)) for row in rows]

    @staticmethod
    def _require_conversation(connection: sqlite3.Connection, conversation_id: UUID) -> None:
        """
        校验指定会话存在，不存在时抛出 ConversationNotFound。

        在调用方已打开的连接上执行 SELECT 1 查询，把 UUID 转成字符串与表主键
        比较；仅做存在性检查而不改变数据，供需要区分会话不存在的接口共用。

        Args:
            connection (sqlite3.Connection): 已打开的数据库连接。
            conversation_id (UUID): 待检查的会话 ID。

        Returns:
            None: 无返回值。
        """
        row = connection.execute(
            "SELECT 1 FROM conversations WHERE id = ?", (str(conversation_id),)
        ).fetchone()
        if row is None:
            raise ConversationNotFound

    @contextmanager
    def lock_conversation(
        self, conversation_id: UUID, *, allow_missing: bool = False
    ) -> Generator[None, None, None]:
        """
        以会话专属的非阻塞锁串行化同一会话的轮次与删除操作。

        在 _registry_lock 保护下从弱引用字典 get-or-create 会话锁，随后以非阻塞
        方式获取：已被占用时立即抛出 ConversationBusy，避免等待锁阻塞服务进程。
        默认在进入临界区前检查会话存在性，allow_missing 为真时跳过该检查以支持
        新建会话。锁不覆盖模型调用期间的 SQLite 写事务，且无论临界区是否抛出
        异常都会释放。

        Args:
            conversation_id (UUID): 需要串行化的会话 ID。
            allow_missing (bool): 是否允许会话尚不存在，用于创建会话的首轮请求。

        Returns:
            Generator[None, None, None]: 不产出值，由 contextmanager 包装为 with 语句可用的上下文管理器。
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
        """
        在会话锁保护下删除会话及其全部轮次记录。

        与轮次写入共用 lock_conversation，防止并发删除与写入交错；在同一事务中先
        删除 conversation_turns 明细再删除 conversations 记录，以兼容已有 SQLite
        文件中可能缺少级联删除的外键定义。会话不存在时由锁的存在性检查抛出
        ConversationNotFound。

        Args:
            conversation_id (UUID): 待删除的会话 ID。

        Returns:
            None: 无返回值。
        """
        with self.lock_conversation(conversation_id), self._connect() as connection:
            # 兼容已有 SQLite 文件中的外键定义，在同一事务中清理明细和会话。
            connection.execute(
                "DELETE FROM conversation_turns WHERE conversation_id = ?", (str(conversation_id),)
            )
            connection.execute("DELETE FROM conversations WHERE id = ?", (str(conversation_id),))

    def history(self, conversation_id: UUID, limit: int, before: int | None) -> ConversationHistory:
        """
        分页读取指定会话的历史轮次。

        先校验会话存在，再按 id 倒序取 limit + 1 条小于 before 的记录；before 为
        None 时用 coalesce 退化为最大整数，从最新轮次开始。多取的一条仅用于判断
        是否还有更早数据，返回时把实际页面反转成时间正序，并以页内最早轮次 id
        作为 next_before 游标。

        Args:
            conversation_id (UUID): 待读取的会话 ID。
            limit (int): 本页返回的轮次上限。
            before (int | None): 只读取编号小于该值的轮次，为 None 时从最新开始。

        Returns:
            ConversationHistory: 正序排列的轮次列表与下一页游标 next_before。
        """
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
        """
        读取会话中最近若干条已回答的轮次作为 Agent 上下文。

        只筛选 response 非 NULL 的记录，按 id 倒序取 limit 条后反转为时间正序，
        逐行交给 _decode_turn 还原；不自行校验会话存在性，通常由调用方的
        lock_conversation 保证调用时机。

        Args:
            conversation_id (UUID): 待读取的会话 ID。
            limit (int): 最多返回的已回答轮次数。

        Returns:
            list[ConversationTurn]: 时间正序排列的最近已回答轮次列表。
        """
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
        """
        读取指定轮次的聊天响应，用于续画等需要恢复响应的场景。

        按会话 ID 与轮次编号查询 id、response 两列；命中时把响应 JSON 交给
        _decode_response 解析并补全 turn_id，未命中或该轮无响应时返回 None。

        Args:
            conversation_id (UUID): 轮次所属的会话 ID。
            turn_id (int): 轮次编号。

        Returns:
            ChatResponse | None: 该轮的聊天响应，轮次不存在或未回答时为 None。
        """
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, response FROM conversation_turns WHERE conversation_id = ? AND id = ?",
                (str(conversation_id), turn_id),
            ).fetchone()
        return _decode_response(row) if row is not None else None

    def plot_mappings(self, dataset_id: str | None) -> dict[str, DimensionMapping]:
        """
        取出某数据集下各变量已确认的维度角色映射。

        dataset_id 为 None 时直接返回空字典，避免无当前数据集时查库；否则读取
        plot_dimension_mappings 中该数据集的记录，把 dimensions JSON 反序列化后
        以变量名为键组成字典，供聊天请求补全选择中的维度映射。

        Args:
            dataset_id (str | None): 当前引用的数据集 ID，可为 None。

        Returns:
            dict[str, DimensionMapping]: 变量名到维度角色映射的字典，无记录时为空字典。
        """
        if dataset_id is None:
            return {}
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT variable, dimensions FROM plot_dimension_mappings WHERE dataset_id = ?",
                (dataset_id,),
            )
            return {row["variable"]: json.loads(row["dimensions"]) for row in rows}

    def variable_mapping(self, dataset_id: str, variable: str) -> DimensionMapping | None:
        """
        查询单个变量已保存的维度角色映射。

        打开连接后委托给 _read_mapping，由后者按 dataset_id 与 variable 主键查找
        并反序列化 dimensions 字段；查询接口据此返回可空映射。

        Args:
            dataset_id (str): 数据集 ID。
            variable (str): 数据变量名。

        Returns:
            DimensionMapping | None: 已保存的维度角色映射，未保存时为 None。
        """
        with self._connect() as connection:
            return self._read_mapping(connection, dataset_id, variable)

    def save_variable_mapping(self, dataset_id: str, variable: str, dimensions: DimensionMapping) -> None:
        """
        保存或覆盖单个变量的维度角色映射。

        在自己的连接事务中委托给 _write_mapping，由后者用 INSERT ... ON CONFLICT
        DO UPDATE 实现按 dataset_id 与 variable 主键的 upsert；用于空间分析等场景
        记录用户已确认的维度映射。

        Args:
            dataset_id (str): 数据集 ID。
            variable (str): 数据变量名。
            dimensions (DimensionMapping): 时间、纬度、经度等角色到维度名的映射。

        Returns:
            None: 无返回值。
        """
        with self._connect() as connection:
            self._write_mapping(connection, dataset_id, variable, dimensions)

    @staticmethod
    def _read_mapping(
        connection: sqlite3.Connection, dataset_id: str, variable: str
    ) -> DimensionMapping | None:
        """
        在给定连接上读取并反序列化维度角色映射。

        按 dataset_id 与 variable 联合主键查询 dimensions 列，命中时解析 JSON
        文本，未命中时返回 None；静态方法复用调用方的事务，不自行开关连接。

        Args:
            connection (sqlite3.Connection): 已打开的数据库连接。
            dataset_id (str): 数据集 ID。
            variable (str): 数据变量名。

        Returns:
            DimensionMapping | None: 已保存的维度角色映射，未保存时为 None。
        """
        row = connection.execute(
            "SELECT dimensions FROM plot_dimension_mappings WHERE dataset_id = ? AND variable = ?",
            (dataset_id, variable),
        ).fetchone()
        return json.loads(row["dimensions"]) if row is not None else None

    @staticmethod
    def _write_mapping(
        connection: sqlite3.Connection, dataset_id: str, variable: str, dimensions: DimensionMapping
    ) -> None:
        """
        在给定连接上以 upsert 方式写入维度角色映射。

        使用 INSERT ... ON CONFLICT(dataset_id, variable) DO UPDATE 覆盖
        dimensions，JSON 以 ensure_ascii=False 编码以保留非 ASCII 维度名；静态
        方法，事务提交由调用方的连接上下文负责。

        Args:
            connection (sqlite3.Connection): 已打开的数据库连接。
            dataset_id (str): 数据集 ID。
            variable (str): 数据变量名。
            dimensions (DimensionMapping): 待持久化的维度角色映射。

        Returns:
            None: 无返回值。
        """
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
        """
        在同一事务中保存续画后的响应与已确认的维度映射。

        更新该轮的 response JSON 和会话的 updated_at；随后按结果中的 dataset_id
        与 selection.variable 读取已有映射，用 merge_dimension_mapping 合并本次
        确认的维度（并清除与新指定维度冲突的旧角色）后写回。所有写操作共用一个
        连接事务，避免响应与映射状态不一致。

        Args:
            conversation_id (UUID): 轮次所属的会话 ID。
            turn_id (int): 被更新的轮次编号。
            response (ChatResponse): 续画完成后待持久化的完整聊天响应。
            result (PlotResult): 续画得到的图表结果，提供数据集 ID 与变量名。
            dimensions (DimensionMapping): 本次用户确认的维度角色映射。

        Returns:
            None: 无返回值。
        """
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
        """
        保存一个会话轮次并返回新轮次的数据库编号。

        以当前 UTC 时间生成时间戳，并把消息压缩空白后截取前 48 字符作为会话标题。
        在同一事务内：create_conversation 为真时用 ON CONFLICT DO NOTHING 插入会话，
        再仅当会话还没有任何轮次时写入首次标题、并刷新 updated_at；最后把消息、
        上下文 JSON、文件名以及 response 或 error 的 JSON 写入 conversation_turns，
        依赖表中二选一约束保证每轮恰好记录一种结果。

        Args:
            conversation_id (UUID): 轮次所属的会话 ID。
            request (ChatRequest): 本轮聊天请求，提供消息、上下文与是否新建会话。
            filename (str | None): 当前引用数据集的文件名，可为空。
            response (ChatResponse | None): 成功时的聊天响应，与 error 二选一。
            error (ErrorDetail | None): 失败时的错误详情，与 response 二选一。

        Returns:
            int: 新插入轮次的自增主键 id。
        """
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
