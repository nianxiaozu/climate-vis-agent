"""工作台的模型连接配置。未在设置页保存过时沿用环境配置。"""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Self

from dotenv import dotenv_values
from pydantic import BaseModel, SecretStr

from app.core.config import BACKEND_DIR


DEFAULT_BASE_URL = "https://api.openai.com/v1"


class ModelSettings(BaseModel):
    model_name: str
    base_url: str
    api_key: SecretStr
    reasoning_summary: bool

    @classmethod
    def load(cls, path: Path) -> Self:
        try:
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls.from_environment()

    @classmethod
    def from_environment(cls) -> Self:
        defaults = dotenv_values(BACKEND_DIR.parent / ".env")

        def read(name: str) -> str:
            return os.getenv(name, defaults.get(name) or "").strip()

        return cls(
            model_name=read("LLM_MODEL_NAME"),
            base_url=read("LLM_BASE_URL"),
            api_key=SecretStr(read("LLM_API_KEY")),
            reasoning_summary=read("LLM_REASONING_SUMMARY") == "auto",
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # 同目录临时文件默认为 0600，全部写入后再替换上一份配置。
        with NamedTemporaryFile(dir=path.parent, delete=False,
                                mode="w", encoding="utf-8") as pending:
            try:
                payload = self.model_dump(exclude={"api_key"})
                payload["api_key"] = self.api_key.get_secret_value()
                json.dump(payload, pending, ensure_ascii=False)
                pending.close()
                os.replace(pending.name, path)
            finally:
                Path(pending.name).unlink(missing_ok=True)
