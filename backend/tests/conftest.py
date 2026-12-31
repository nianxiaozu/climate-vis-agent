"""让每个接口测试在独立临时目录中读写，避免使用工作台的真实文件。"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.datasets import get_dataset_store
from app.main import app
from app.services.dataset_store import DatasetStore


@pytest.fixture
def store(tmp_path: Path) -> DatasetStore:
    """
    创建指向临时目录的数据集存储夹具。

    把更新目录与输出目录都设在 pytest 提供的临时路径下（tmp_path/data/update 与
    tmp_path/data/output），使每个接口测试都在独立的临时目录中读写，避免触及工作台
    的真实文件；该夹具同时供 client 夹具做依赖注入使用。

    Args:
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。

    Returns:
        DatasetStore: 使用临时更新目录与输出目录的数据集存储实例。
    """
    return DatasetStore(
        update_dir=tmp_path / "data" / "update",
        output_dir=tmp_path / "data" / "output",
    )


@pytest.fixture
def client(store: DatasetStore, tmp_path: Path, monkeypatch) -> Iterator[TestClient]:
    """
    提供隔离了会话数据库与数据集存储的 FastAPI 测试客户端。

    先把 app.main.CHAT_DB_PATH 重定向到临时目录中的 history.sqlite3，再用
    app.dependency_overrides 把 get_dataset_store 覆盖为返回 store 夹具的 lambda；
    在 TestClient(app) 上下文内产出客户端，退出时于 finally 中移除该覆盖，
    防止依赖覆盖残留污染其他测试。

    Args:
        store (DatasetStore): 使用临时目录的数据集存储夹具。
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。
        monkeypatch (pytest.MonkeyPatch): 用于替换模块属性的 pytest 夹具。

    Returns:
        Iterator[TestClient]: 产出带隔离会话数据库与依赖覆盖的测试客户端。
    """
    monkeypatch.setattr("app.main.CHAT_DB_PATH", tmp_path / "history.sqlite3")
    app.dependency_overrides[get_dataset_store] = lambda: store
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_dataset_store, None)
