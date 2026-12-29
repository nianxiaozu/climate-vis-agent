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
    return DatasetStore(
        update_dir=tmp_path / "data" / "update",
        output_dir=tmp_path / "data" / "output",
    )


@pytest.fixture
def client(store: DatasetStore, tmp_path: Path, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setattr("app.main.CHAT_DB_PATH", tmp_path / "history.sqlite3")
    app.dependency_overrides[get_dataset_store] = lambda: store
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_dataset_store, None)
