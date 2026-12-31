"""NetCDF、NumPy 和 CF 日历值的 JSON 表示。"""

import math
from datetime import date, time
from typing import Any

import cftime
import numpy as np
import pandas as pd
import xarray as xr
from pydantic import JsonValue


def format_datetime(value: np.datetime64) -> str | None:
    """
    把 numpy 日期时间值格式化为 ISO 字符串。

    NaT 返回 None；其余值经 pd.Timestamp.isoformat 输出，保留纳秒精度，避免先把远古
    日期强转为范围更窄的 datetime64[ns] 造成溢出。用于 datetime64 标量与数组的 JSON
    序列化。

    Args:
        value (np.datetime64): 待格式化的 numpy 日期时间值。

    Returns:
        str | None: ISO 8601 字符串，值为 NaT 时返回 None。
    """
    return None if np.isnat(value) else pd.Timestamp(value).isoformat()


def to_json_safe(value: Any) -> JsonValue:
    """
    递归把 NetCDF、NumPy 与 CF 日历值转换为可 JSON 序列化的基础类型。

    numpy 数组按 dtype 分派：datetime64 逐元素调用 format_datetime（含 0 维处理），避免
    tolist 把日期变成整数；其他数组先 tolist 再递归。dict 的键转为字符串，list / tuple
    逐项递归；标量依次处理 np.datetime64、浮点（非有限值转为 None）、其他 np.generic
    （先 item()）、date / time / cftime.datetime（isoformat）、bytes（utf-8 解码并替换
    错误字符）以及 None / str / bool / int；无法识别的对象回退为 str(value)。

    Args:
        value (Any): 待转换的任意值，可嵌套包含数组、字典、列表或时间类型。

    Returns:
        JsonValue: 仅含 JSON 基础类型及 None 的等价表示。
    """
    if isinstance(value, np.ndarray):
        # datetime64[ns].tolist() 会把日期转成整数。
        if value.dtype.kind == "M":
            if value.ndim == 0:
                return format_datetime(value[()])
            return [to_json_safe(item) for item in value]
        return to_json_safe(value.tolist())
    if isinstance(value, dict):
        return {str(key): to_json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_safe(item) for item in value]
    if isinstance(value, np.datetime64):
        return format_datetime(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, np.generic):
        return to_json_safe(value.item())
    if isinstance(value, (date, time, cftime.datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if value is None or isinstance(value, (str, bool, int)):
        return value
    return str(value)


def coordinate_values(data: xr.DataArray, dimension: str) -> list[JsonValue]:
    """
    输出指定坐标维度的 JSON 安全取值列表。

    逐个取出 data.coords[dimension].values 的元素并交给 to_json_safe，使日期、cftime
    与非有限浮点分别以字符串或 None 表示；常用于把经纬度、时间坐标写入 API 响应。

    Args:
        data (xr.DataArray): 含目标坐标的数据。
        dimension (str): 坐标维度名。

    Returns:
        list[JsonValue]: 与坐标顺序一致的 JSON 安全值列表。
    """
    return [to_json_safe(value) for value in data.coords[dimension].values]


def text_attribute(data: xr.DataArray, name: str) -> str | None:
    """
    读取属性并以文本形式返回。

    属性缺失或值为 None 时返回 None；bytes 用 utf-8 解码并替换非法字节，其他类型统一
    经 str 转换，便于把 NetCDF 的 units、long_name 等属性写入 API 响应；不做 JSON 编码
    或数值解析。

    Args:
        data (xr.DataArray): 带 attrs 的数据数组或坐标。
        name (str): 要读取的属性名。

    Returns:
        str | None: 属性的字符串表示，缺失或值为 None 时返回 None。
    """
    value = data.attrs.get(name)
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)
