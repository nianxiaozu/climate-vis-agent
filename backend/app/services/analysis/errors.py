"""与调用协议无关的分析错误。"""

from pydantic import JsonValue


class AnalysisError(Exception):
    def __init__(
        self, code: str, message: str, *, details: dict[str, JsonValue] | None = None
    ) -> None:
        """
        用稳定的错误码、提示信息与可选细节初始化分析异常。

        将 message 交给基类 Exception 保存为提示信息，code 与 details 分别作为 API 层
        可识别的稳定错误码和结构化补充信息；未传 details 时统一存为空字典，使下游
        访问时无需再判断 None。该异常不绑定具体的调用协议。

        Args:
            code (str): 可供 API 层映射的稳定错误码。
            message (str): 面向调用方的安全提示信息。
            details (dict[str, JsonValue] | None): 可 JSON 序列化的补充错误细节，缺省为空字典。

        Returns:
            None: 无返回值。
        """
        super().__init__(message)
        self.code = code
        self.details = details or {}
