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
    """保留纳秒，避免把远古日期强转为范围更窄的 datetime64[ns]。"""
    return None if np.isnat(value) else pd.Timestamp(value).isoformat()


def to_json_safe(value: Any) -> JsonValue:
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
    return [to_json_safe(value) for value in data.coords[dimension].values]


def text_attribute(data: xr.DataArray, name: str) -> str | None:
    value = data.attrs.get(name)
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)
