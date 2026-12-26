"""与调用协议无关的分析错误。"""

from pydantic import JsonValue


class AnalysisError(Exception):
    def __init__(
        self, code: str, message: str, *, details: dict[str, JsonValue] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}
