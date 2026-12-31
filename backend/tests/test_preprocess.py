"""预处理管线 API 与算子测试（真实合成 NetCDF）。"""

import json
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest
import xarray as xr
from fastapi.testclient import TestClient
from scipy import signal

from app.processing.preprocess.time_series import InterpParams, interp
from app.services import preprocess_service
from config.app_config import app_config

SERIES_DIMS = {"time": "year"}
FIELD_DIMS = {"time": "year", "lat": "latitude", "lon": "longitude"}


@pytest.fixture
def sample_netcdf(tmp_path: Path) -> Path:
    """
    合成覆盖多种预处理场景的样例 NetCDF 夹具。

    用 xarray 构造 2000–2004 年的一维线性、带噪声、中间缺测与坐标缺失序列，
    48 个月度季节序列、含两个正弦分量的 subdaily 序列，以及三维 temperature、
    signed_field、constant_field 场；坐标包含 year、gap_year、time、day、latitude、
    longitude 与有符号经度，并附带 units、long_name 等属性。文件以 netcdf4 引擎
    写入 tmp_path/preprocess.nc，供上传夹具与全部预处理用例复用。

    Args:
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。

    Returns:
        Path: 合成 NetCDF 文件路径。
    """
    years = np.arange(2000, 2005, dtype=np.int64)
    series = 2.0 * np.arange(5, dtype=np.float64) + 1.0  # [1,3,5,7,9] 线性
    noisy = series + np.array([0.0, 0.5, -0.4, 0.3, -0.2])  # 带噪声，去趋势后仍非零方差
    gappy = np.array([1.0, 3.0, np.nan, 7.0, 9.0])  # 中间缺测，用于插值
    times = xr.date_range("2000-01-01", periods=48, freq="ME")
    monthly = 10.0 + 2.0 * np.arange(48.0) + 5.0 * np.sin(
        2 * np.pi * np.arange(48.0) / 12.0
    )
    latitude = np.array([10.0, 20.0, 30.0])
    longitude = np.array([100.0, 110.0, 120.0, 130.0])
    field = np.arange(5 * 3 * 4, dtype=np.float64).reshape(5, 3, 4) + 250.0
    days = np.arange(480) / 4
    mixed = np.sin(2 * np.pi * days / 24) + np.sin(2 * np.pi * days / 4)
    dataset = xr.Dataset(
        data_vars={
            "series": (("year",), series, {"units": "K", "long_name": "Linear series"}),
            "noisy": (("year",), noisy, {"units": "K", "long_name": "Noisy series"}),
            "gappy": (("year",), gappy, {"units": "K", "long_name": "Gappy series"}),
            "missing_rows": (("gap_year",), [1.0, 3.0, 9.0]),
            "monthly": (("time",), monthly, {"units": "K", "long_name": "Monthly series"}),
            "subdaily": (("day",), mixed),
            "temperature": (
                ("year", "latitude", "longitude"),
                field,
                {"units": "K", "long_name": "Temperature"},
            ),
            "signed_field": (("year", "latitude", "signed_longitude"), field),
            "constant_field": (
                ("year", "latitude", "signed_longitude"),
                np.full_like(field, 12.0),
            ),
        },
        coords={
            "year": years,
            "gap_year": ("gap_year", [2000, 2001, 2004], {"long_name": "Model year"}),
            "time": times,
            "day": days,
            "latitude": latitude,
            "longitude": longitude,
            "signed_longitude": [-20.0, 0.0, 20.0, 40.0],
        },
    )
    path = tmp_path / "preprocess.nc"
    dataset.to_netcdf(path, engine="netcdf4")
    return path


@pytest.fixture
def uploaded(client: TestClient, sample_netcdf: Path) -> tuple[str, xr.Dataset]:
    """
    上传样例 NetCDF 并返回数据集 ID 与本地解码后的数据集。

    把 sample_netcdf 的字节以 multipart 提交到上传接口并断言 201，随后用 netcdf4
    引擎打开同一文件并 load 到内存；返回 (dataset_id, dataset) 二元组，方便用例
    直接以 xarray 计算期望值，同时用 ID 调用预处理接口。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        sample_netcdf (Path): 合成 NetCDF 文件路径夹具。

    Returns:
        tuple[str, xr.Dataset]: 数据集 ID 与已载入内存的原始数据集。
    """
    response = client.post(
        "/api/v1/datasets/upload",
        files={
            "file": (
                sample_netcdf.name,
                sample_netcdf.read_bytes(),
                "application/x-netcdf",
            )
        },
    )
    assert response.status_code == 201
    with xr.open_dataset(sample_netcdf, engine="netcdf4") as dataset:
        decoded = dataset.load()
    return response.json()["dataset_id"], decoded


def _preprocess(client, dataset_id, variable, dimensions, operations):
    """
    向指定数据集的预处理接口提交一次带操作列表的 POST 请求。

    按 variable、dimensions 组装 selection，把 operations 原样放进请求体，
    路径中的 dataset_id 决定目标数据集；返回原始响应供调用方断言状态码、
    错误码、values、coordinates 与缓存字段，本身不做任何校验。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        dataset_id (str): 目标数据集 ID。
        variable (str): 待处理的变量名。
        dimensions (dict): 逻辑维度名到数据集坐标名的映射。
        operations (list): 依次执行的预处理操作及其参数字典列表。

    Returns:
        httpx.Response: 预处理接口的 HTTP 响应。
    """
    return client.post(
        f"/api/v1/datasets/{dataset_id}/preprocess",
        json={
            "selection": {"variable": variable, "dimensions": dimensions},
            "operations": operations,
        },
    )


def _assert_error(response, *, code: str) -> None:
    """
    断言响应是 422 且携带指定错误码与非空错误信息。

    校验状态码为 422，读取 JSON 后断言 error.code 等于给定 code，并要求
    error.message 非空；供各参数非法、约束不满足与未知算子的用例复用。

    Args:
        response (httpx.Response): 待测的预处理接口响应。
        code (str): 期望的错误码，仅以关键字方式传入。

    Returns:
        None: 无返回值。
    """
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == code
    assert body["error"]["message"]


def test_detrend_matches_manual(client, uploaded):
    """
    验证去趋势结果与手工一阶多项式拟合残差一致。

    对 series 变量请求 dim=year 的 detrend，断言 200；以 xr.polyval 结合
    polyfit 系数手工构造期望残差并比较数值，同时校验 year 维度、坐标列表、
    units、long_name 以及首次请求未命中缓存且 cache_key 为 32 位。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS, [{"op": "detrend", "params": {"dim": "year"}}]
    )
    assert response.status_code == 200
    body = response.json()
    expected = dataset["series"] - xr.polyval(
        dataset["year"], dataset["series"].polyfit(dim="year", deg=1).polyfit_coefficients
    )
    np.testing.assert_allclose(body["values"], expected.values, atol=1e-6)
    assert body["dims"] == ["year"]
    assert body["coordinates"]["year"] == [2000, 2001, 2002, 2003, 2004]
    assert body["units"] == "K"
    assert body["long_name"] == "Linear series"
    assert body["cache_hit"] is False
    assert len(body["cache_key"]) == 32


def test_standardize_zscore_default(client, uploaded):
    """
    验证默认标准化方法为 zscore 且输出无量纲。

    对 series 请求仅带 dim 的 standardize，断言 200 后把 values 转为浮点数组，
    校验样本均值约为 0、ddof=1 的样本标准差约为 1，并确认 units 变为 "1"。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS, [{"op": "standardize", "params": {"dim": "year"}}]
    )
    assert response.status_code == 200
    body = response.json()
    values = np.asarray(body["values"], dtype=float)
    assert values.mean() == pytest.approx(0.0, abs=1e-9)
    assert np.std(values, ddof=1) == pytest.approx(1.0, abs=1e-9)
    assert body["units"] == "1"


def test_deseasonalize_removes_monthly_climatology(client, uploaded):
    """
    验证去季节化按月份分组扣除气候态平均。

    对 48 个月的 monthly 序列请求 dim=time 的 deseasonalize，断言 200；
    用 groupby("time.month") 减去各组均值作为期望并比较数值，同时校验输出
    维度为 ["time"]、形状为 [48]。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "monthly", {"time": "time"},
        [{"op": "deseasonalize", "params": {"dim": "time"}}],
    )
    assert response.status_code == 200
    body = response.json()
    grouping = dataset["monthly"].groupby("time.month")
    expected = grouping - grouping.mean("time")
    np.testing.assert_allclose(body["values"], expected.values, atol=1e-6)
    assert body["dims"] == ["time"]
    assert body["shape"] == [48]


def test_pipeline_chains_and_caches(client, uploaded):
    """
    验证多算子流水线顺序执行且相同请求命中缓存。

    对 noisy 依次执行 detrend 与 standardize，断言首次 200、结果均值 0、
    样本标准差 1、units 为 "1"、operations 顺序与 cache_hit 为 False；
    重复同一请求后断言 cache_hit 为 True，且 cache_key 与 values 完全一致。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    operations = [
        {"op": "detrend", "params": {"dim": "year"}},
        {"op": "standardize", "params": {"dim": "year"}},
    ]
    first = _preprocess(client, dataset_id, "noisy", SERIES_DIMS, operations)
    assert first.status_code == 200
    first_body = first.json()
    values = np.asarray(first_body["values"], dtype=float)
    assert values.mean() == pytest.approx(0.0, abs=1e-9)
    assert np.std(values, ddof=1) == pytest.approx(1.0, abs=1e-9)
    assert first_body["cache_hit"] is False
    assert first_body["units"] == "1"
    assert [op["op"] for op in first_body["operations"]] == ["detrend", "standardize"]

    second = _preprocess(client, dataset_id, "noisy", SERIES_DIMS, operations)
    assert second.status_code == 200
    assert second.json()["cache_hit"] is True
    assert second.json()["cache_key"] == first_body["cache_key"]
    assert second.json()["values"] == first_body["values"]


def test_different_operations_do_not_share_cache(client, uploaded):
    """
    验证不同算子使用独立缓存键且各自重复请求命中自身缓存。

    对 series 分别提交 standardize 与 detrend，断言两者 cache_key 不同且
    首次都未命中缓存；再次提交 standardize 后断言命中缓存且键与首次一致，
    说明缓存键以操作列表为依据。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    standardize = _preprocess(
        client, dataset_id, "series", SERIES_DIMS, [{"op": "standardize", "params": {"dim": "year"}}]
    )
    detrend = _preprocess(
        client, dataset_id, "series", SERIES_DIMS, [{"op": "detrend", "params": {"dim": "year"}}]
    )
    assert standardize.json()["cache_key"] != detrend.json()["cache_key"]
    assert standardize.json()["cache_hit"] is False
    assert detrend.json()["cache_hit"] is False
    # 各自第二次命中各自的缓存
    repeat = _preprocess(
        client, dataset_id, "series", SERIES_DIMS, [{"op": "standardize", "params": {"dim": "year"}}]
    )
    assert repeat.json()["cache_hit"] is True
    assert repeat.json()["cache_key"] == standardize.json()["cache_key"]


def test_unknown_operation_rejected(client, uploaded):
    """
    验证未知算子返回 422 且在错误详情中给出可用算子列表。

    提交 op=not_an_op 的请求后调用 _assert_error 校验 UNKNOWN_OPERATION，
    并断言 error.details 含 available_operations 字段。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS, [{"op": "not_an_op", "params": {}}]
    )
    _assert_error(response, code="UNKNOWN_OPERATION")
    assert "available_operations" in response.json()["error"]["details"]


def test_invalid_dimension_rejected(client, uploaded):
    """
    验证引用不存在维度的算子参数被拒绝。

    对 series 提交 dim=not_a_dim 的 detrend，调用 _assert_error 断言 422 与
    INVALID_PREPROCESS_PARAMS，说明算子参数中的维度需为真实存在的坐标。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS,
        [{"op": "detrend", "params": {"dim": "not_a_dim"}}],
    )
    _assert_error(response, code="INVALID_PREPROCESS_PARAMS")


@pytest.mark.parametrize("params", [{}, {"dim": "year", "degree": 1}])
def test_entire_pipeline_is_validated_before_opening_dataset(client, uploaded, store, monkeypatch, params):
    """
    验证整条算子流水线在打开 NetCDF 之前完成参数校验。

    由参数化分别提供空参数与含非法 degree 的 detrend 参数，用 monkeypatch
    把 store.open_dataset 换成一旦调用即 pytest.fail 的桩；请求先 smooth 再
    detrend 的流水线后断言 422 与 INVALID_PREPROCESS_PARAMS，并校验 details
    中 operation_index 为 1、op 为 detrend 且 errors 非空，表明不会读取数据集。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        monkeypatch (pytest.MonkeyPatch): 用于替换 open_dataset 的 pytest 夹具。
        params (dict): 由参数化提供的 detrend 参数字典。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded

    def unexpected_open(*_args):
        """
        作为 open_dataset 的替换桩，阻止校验阶段读取 NetCDF。

        忽略传入的位置参数，一旦被调用就立即 pytest.fail 并说明非法流水线
        应在打开文件前被拒绝，从而在断言阶段暴露过早的读取行为。

        Args:
            *_args (Any): 被替换方法接收的位置参数，桩函数不使用。

        Returns:
            None: 无返回值。
        """
        pytest.fail("invalid pipeline should be rejected before opening the NetCDF")

    monkeypatch.setattr(store, "open_dataset", unexpected_open)
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS,
        [
            {"op": "smooth", "params": {"dim": "year", "window": 2}},
            {"op": "detrend", "params": params},
        ],
    )
    _assert_error(response, code="INVALID_PREPROCESS_PARAMS")
    details = response.json()["error"]["details"]
    assert details["operation_index"] == 1
    assert details["op"] == "detrend"
    assert details["errors"]


@pytest.mark.parametrize(
    ("operator", "params"),
    [
        ("filter", {"dim": "year", "period": 6}),
        ("detrend", {"dim": "year", "order": 5}),
        ("deseasonalize", {"dim": "year"}),
    ],
)
def test_data_dependent_constraints_return_422(client, uploaded, operator, params):
    """
    验证依赖数据特征的算子约束以 422 拒绝并在详情中回显算子名。

    由参数化覆盖周期超出序列样本数的 filter、阶数过大的 detrend 与
    dim 非日历时间轴的 deseasonalize；每组都调用 _assert_error 断言
    INVALID_PREPROCESS_PARAMS，并校验 error.details 的 op 等于给定算子名。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        operator (str): 由参数化提供的算子名。
        params (dict): 由参数化提供的该算子参数字典。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS, [{"op": operator, "params": params}]
    )
    _assert_error(response, code="INVALID_PREPROCESS_PARAMS")
    assert response.json()["error"]["details"]["op"] == operator


@pytest.mark.parametrize(
    ("method", "extra_params", "expected"),
    [
        ("minmax", {"feature_range": [0, 1]}, [0.0, 0.25, 0.5, 0.75, 1.0]),
        ("robust", {}, [-1.0, -0.5, 0.0, 0.5, 1.0]),
        ("mean", {}, [-0.5, -0.25, 0.0, 0.25, 0.5]),
    ],
)
def test_standardize_methods(client, uploaded, method, extra_params, expected):
    """
    验证 minmax、robust 与 mean 三种标准化的数值结果与单位。

    由参数化给出方法名、额外参数与期望序列，把它们合并进 dim=year 的
    standardize 请求；断言 200 后比较 values 与期望数组，并确认 units 为 "1"。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        method (str): 由参数化提供的标准化方法名。
        extra_params (dict): 由参数化提供的附加参数，如 feature_range。
        expected (list): 由参数化提供的期望输出数值列表。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS,
        [{"op": "standardize", "params": {"dim": "year", "method": method, **extra_params}}],
    )
    assert response.status_code == 200
    np.testing.assert_allclose(response.json()["values"], expected, atol=1e-6)
    assert response.json()["units"] == "1"


def test_standardize_invalid_method_rejected(client, uploaded):
    """
    验证标准化方法名为未知值时被拒绝。

    对 series 提交 method=bogus 的 standardize，调用 _assert_error 断言 422 与
    INVALID_PREPROCESS_PARAMS，说明方法名需在参数校验阶段被枚举值约束。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS,
        [{"op": "standardize", "params": {"dim": "year", "method": "bogus"}}],
    )
    _assert_error(response, code="INVALID_PREPROCESS_PARAMS")


def test_filter_butter_lowpass_preserves_units(client, uploaded):
    """
    验证 butter 低通滤波数值等价于 scipy 参考实现且保留原始单位。

    对 monthly 序列请求 dim=time、period=6、sampling_frequency=1 的 filter，
    断言 200；用 signal.butter(3, 1/6, fs=1, output="sos") 与 sosfiltfilt
    手工计算期望序列并比较数值，同时校验响应 units 仍为 "K"。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "monthly", {"time": "time"},
        [{"op": "filter", "params": {
            "dim": "time", "method": "butter", "pass_type": "low",
            "period": 6, "sampling_frequency": 1,
        }}],
    )
    assert response.status_code == 200
    expected = signal.sosfiltfilt(signal.butter(3, 1 / 6, fs=1, output="sos"), dataset["monthly"])
    np.testing.assert_allclose(response.json()["values"], expected, atol=1e-6)
    assert response.json()["units"] == "K"


@pytest.mark.parametrize(
    ("pass_type", "period", "cutoff", "period_steps"),
    [
        ("low", 6, 1 / 6, 24),
        ("high", 6, 1 / 6, 24),
        ("band", [6, 30], [1 / 30, 1 / 6], [24, 120]),
    ],
)
def test_butterworth_delegates_to_easyclimate_at_four_samples_per_day(
    client, uploaded, monkeypatch, pass_type, period, cutoff, period_steps
):
    """
    验证 butter 算子按每日四采样换算周期并委托给 easyclimate。

    由参数化覆盖 low、high 与 band 三种通带及其周期、归一化截止频率与换算后
    的采样点数；用 Mock(wraps=...) 包裹 butter_filter 中对应的
    calc_butter_*pass 函数，请求 subdaily 序列后断言该函数仅被调用一次、
    除首个数据数组外的位置参数为 (1, period_steps)、关键字参数为 {"N": 3, "dim": "day"}；
    再以 fs=4 的 scipy.butter 与 sosfiltfilt 构造期望值，严格比较输出数值。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        monkeypatch (pytest.MonkeyPatch): 用于替换 easyclimate 滤波函数的 pytest 夹具。
        pass_type (str): 由参数化提供的通带类型。
        period (int | list): 由参数化提供的周期，带通时为列表。
        cutoff (float | list): 由参数化提供的归一化截止频率，带通时为列表。
        period_steps (int | list): 由参数化提供的换算后周期采样点数，带通时为列表。

    Returns:
        None: 无返回值。
    """
    from easyclimate.filter import butter_filter

    name = f"calc_butter_{pass_type}pass"
    library_filter = Mock(wraps=getattr(butter_filter, name))
    monkeypatch.setattr(butter_filter, name, library_filter)
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "subdaily", {"time": "day"},
        [{"op": "filter", "params": {
            "dim": "day", "pass_type": pass_type, "period": period, "sampling_frequency": 4,
        }}],
    )
    assert response.status_code == 200
    library_filter.assert_called_once()
    assert library_filter.call_args.args[1:] == (1, period_steps)
    assert library_filter.call_args.kwargs == {"N": 3, "dim": "day"}
    sos = signal.butter(3, cutoff, btype=pass_type, fs=4, output="sos")
    expected = signal.sosfiltfilt(sos, dataset["subdaily"])
    np.testing.assert_allclose(response.json()["values"], expected, atol=1e-9)


def test_filter_lanczos_bandpass_matches_easyclimate(client, uploaded):
    """
    验证 lanczos 带通滤波与 easyclimate 计算结果一致。

    对 monthly 序列请求 period=[6, 24]、window_length=21 的 lanczos 带通
    滤波，断言 200；直接调用 calc_lanczos_bandpass 得到期望，把响应中的
    None 经 np.asarray 转为 NaN 后以 equal_nan=True 比较数值。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    from easyclimate.filter.lanczos_filter import calc_lanczos_bandpass

    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "monthly", {"time": "time"},
        [{"op": "filter", "params": {
            "dim": "time", "method": "lanczos", "pass_type": "band",
            "period": [6, 24], "window_length": 21,
        }}],
    )
    assert response.status_code == 200
    expected = calc_lanczos_bandpass(dataset["monthly"], 21, [6, 24], dim="time")
    values = np.asarray(response.json()["values"], dtype=float)  # None -> NaN
    np.testing.assert_allclose(values, expected.values, atol=1e-6, equal_nan=True)


def test_smooth_matches_rolling_mean(client, uploaded):
    """
    验证滑动平均等价于 xarray 居中滚动均值。

    对 series 请求 window=3 的 smooth，断言 200；以 rolling(year=3,
    center=True).mean() 构造期望，把响应中的 None 转为 NaN 后以
    equal_nan=True 比较，覆盖边界处的缺测值。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS,
        [{"op": "smooth", "params": {"dim": "year", "window": 3}}],
    )
    assert response.status_code == 200
    expected = dataset["series"].rolling(year=3, center=True).mean()
    values = np.asarray(response.json()["values"], dtype=float)  # None -> NaN
    np.testing.assert_allclose(values, expected.values, atol=1e-6, equal_nan=True)


def test_interp_fills_missing(client, uploaded):
    """
    验证插值补齐序列中间的缺测值。

    对含中间 NaN 的 gappy 变量请求 dim=year 的 interp，断言 200 及
    values 恰为 [1.0, 3.0, 5.0, 7.0, 9.0]，即线性补齐原本缺测的 5.0。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "gappy", SERIES_DIMS,
        [{"op": "interp", "params": {"dim": "year"}}],
    )
    assert response.status_code == 200
    assert response.json()["values"] == [1.0, 3.0, 5.0, 7.0, 9.0]


def test_interp_completes_missing_coordinates_in_preview_and_saved_dataset(client, uploaded):
    """
    验证插值补齐缺失坐标在预览与另存数据集中一致生效。

    对 missing_rows 变量先以默认参数请求 interp，断言坐标仍为
    [2000, 2001, 2004]；再指定 coordinate_step=1，断言预览坐标补全为
    2000–2004、数值为 [1.0, 3.0, 5.0, 7.0, 9.0] 且缓存键与默认请求不同。
    随后调用 preprocess/save 另存数据集，断言 201，并用 variable-data 校验
    新数据集的坐标与数值和预览一致；元数据中坐标 dtype 为 int64、
    long_name 为 Model year，preprocess_history 记录补齐后的完整参数。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    dimensions = {"time": "gap_year"}
    default = _preprocess(client, dataset_id, "missing_rows", dimensions, [
        {"op": "interp", "params": {"dim": "gap_year"}},
    ])
    assert default.status_code == 200
    assert default.json()["coordinates"]["gap_year"] == [2000, 2001, 2004]

    operations = [{"op": "interp", "params": {"dim": "gap_year", "coordinate_step": 1}}]
    preview = _preprocess(client, dataset_id, "missing_rows", dimensions, operations)
    assert preview.status_code == 200
    assert preview.json()["coordinates"]["gap_year"] == list(range(2000, 2005))
    assert preview.json()["values"] == [1.0, 3.0, 5.0, 7.0, 9.0]
    assert preview.json()["cache_key"] != default.json()["cache_key"]

    selection = {"variable": "missing_rows", "dimensions": dimensions}
    saved = client.post(f"/api/v1/datasets/{dataset_id}/preprocess/save", json={
        "selection": selection, "operations": operations,
    })
    assert saved.status_code == 201
    new_id = saved.json()["dataset_id"]
    actual = client.post(f"/api/v1/datasets/{new_id}/variable-data", json=selection)
    assert actual.status_code == 200
    assert actual.json()["coordinates"] == preview.json()["coordinates"]
    assert actual.json()["values"] == preview.json()["values"]
    metadata = client.get(f"/api/v1/datasets/{new_id}").json()
    assert metadata["coordinates"][0]["dtype"] == "int64"
    assert metadata["coordinates"][0]["attributes"]["long_name"] == "Model year"
    assert json.loads(metadata["attributes"]["preprocess_history"]) == [
        {"op": "interp", "params": {"dim": "gap_year", "method": "linear", "coordinate_step": 1.0}},
    ]


@pytest.mark.parametrize("step", [0, 3, 1.5])
def test_interp_rejects_invalid_or_misaligned_step(client, uploaded, step):
    """
    验证插值步长非法或与观测坐标不对齐时被拒绝。

    由参数化分别提供 0、过大且不整除的 3 与非整数 1.5 三种
    coordinate_step，对 missing_rows 发起 interp 请求后调用 _assert_error
    断言 422 与 INVALID_PREPROCESS_PARAMS。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        step (int | float): 由参数化提供的坐标步长。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = _preprocess(client, dataset_id, "missing_rows", {"time": "gap_year"}, [
        {"op": "interp", "params": {"dim": "gap_year", "coordinate_step": step}},
    ])
    _assert_error(response, code="INVALID_PREPROCESS_PARAMS")


def test_interp_preserves_observed_floating_coordinates():
    """
    验证插值不会改动已观测的浮点坐标取值。

    用 float32 坐标 [0.1, 0.2, 0.4] 构造 DataArray，以
    InterpParams(coordinate_step=0.1) 直接调用 interp 算子；断言补全后
    第 0、1、3 个坐标与原始浮点值完全相等、坐标整体为
    [0.1, 0.2, 0.3, 0.4]、数值为 [1.0, 2.0, 3.0, 4.0]，
    覆盖浮点精度不被重新生成破坏的情形。此用例不依赖任何夹具。

    Args:
        无。

    Returns:
        None: 无返回值。
    """
    coordinates = np.array([0.1, 0.2, 0.4], dtype=np.float32)
    data = xr.DataArray([1.0, 2.0, 4.0], dims="time", coords={"time": coordinates})

    result = interp(data, InterpParams(coordinate_step=0.1))

    np.testing.assert_array_equal(result["time"].values[[0, 1, 3]], coordinates)
    np.testing.assert_allclose(result["time"], [0.1, 0.2, 0.3, 0.4])
    np.testing.assert_allclose(result, [1.0, 2.0, 3.0, 4.0])


def test_interp_checks_expanded_shape_before_reindexing(client, uploaded, monkeypatch):
    """
    验证插值在 reindex 之前按展开后的形状拒绝超限请求。

    把 app_config.max_preprocess_values 降为 4，并用 monkeypatch 把
    xr.DataArray.reindex 换成一旦调用即 pytest.fail 的桩；对 missing_rows
    以 coordinate_step=1 请求 interp 后调用 _assert_error 断言
    PREPROCESS_TOO_LARGE，说明限额判断早于实际重索引。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        monkeypatch (pytest.MonkeyPatch): 用于替换配置与 reindex 的 pytest 夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    monkeypatch.setattr(app_config, "max_preprocess_values", 4)

    def unexpected_reindex(*_args, **_kwargs):
        """
        作为 xr.DataArray.reindex 的替换桩，阻止超限请求进入重索引。

        忽略所有位置与关键字参数，一旦被调用就 pytest.fail 并说明超限插值
        应在重索引前被拒绝，以此暴露限额校验顺序错误。

        Args:
            *_args (Any): 被替换方法接收的位置参数，桩函数不使用。
            **_kwargs (Any): 被替换方法接收的关键字参数，桩函数不使用。

        Returns:
            None: 无返回值。
        """
        pytest.fail("oversized interpolation should be rejected before reindexing")

    monkeypatch.setattr(xr.DataArray, "reindex", unexpected_reindex)
    response = _preprocess(client, dataset_id, "missing_rows", {"time": "gap_year"}, [
        {"op": "interp", "params": {"dim": "gap_year", "coordinate_step": 1}},
    ])
    _assert_error(response, code="PREPROCESS_TOO_LARGE")


@pytest.mark.parametrize(
    "params",
    [
        {"pass_type": "band", "period": 6},
        {"pass_type": "band", "period": [24, 6]},
        {"period": 0},
        {"period": 0.5, "sampling_frequency": 4},
    ],
)
def test_filter_invalid_params_rejected(client, uploaded, params):
    """
    验证四类非法滤波参数统一返回 422。

    由参数化提供带通却缺少双端周期、带通周期逆序、周期为 0 以及周期 0.5
    与采样频率 4 组合等情形；对 monthly 发起 filter 请求后
    调用 _assert_error 断言 INVALID_PREPROCESS_PARAMS。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        params (dict): 由参数化提供的非法滤波参数字典。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "monthly", {"time": "time"},
        [{"op": "filter", "params": {
            "dim": "time", **params,
        }}],
    )
    _assert_error(response, code="INVALID_PREPROCESS_PARAMS")


def test_weighted_mean_matches_manual(client, uploaded):
    """
    验证纬度余弦加权的空间均值与手工计算一致。

    对 temperature 请求带 lat_dim、lon_dim 的 weighted_mean，断言 200；
    以 cos(deg2rad(latitude)) 构造权重并用 weighted(weights).mean
    对两个空间维求均值作为期望，比较数值并校验输出维度只有 ["year"]。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "weighted_mean", "params": {"lat_dim": "latitude", "lon_dim": "longitude"}}],
    )
    assert response.status_code == 200
    body = response.json()
    weights = np.cos(np.deg2rad(dataset["latitude"]))
    expected = dataset["temperature"].weighted(weights).mean(dim=["latitude", "longitude"])
    np.testing.assert_allclose(body["values"], expected.values, atol=1e-9)
    assert body["dims"] == ["year"]


def test_weighted_std_matches_manual(client, uploaded):
    """
    验证纬度余弦加权的空间标准差与手工计算一致。

    对 temperature 请求 weighted_std，断言 200；以纬度余弦为权重调用
    weighted(weights).std(dim=["latitude", "longitude"]) 构造期望并
    严格比较输出数值，覆盖加权离散度的实现路径。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "weighted_std", "params": {"lat_dim": "latitude", "lon_dim": "longitude"}}],
    )
    assert response.status_code == 200
    weights = np.cos(np.deg2rad(dataset["latitude"]))
    expected = dataset["temperature"].weighted(weights).std(dim=["latitude", "longitude"])
    np.testing.assert_allclose(response.json()["values"], expected.values, atol=1e-9)


def test_std_field_matches_manual(client, uploaded):
    """
    验证沿时间维的逐点标准差场与手工计算一致。

    对 temperature 请求 dim=year 的 std_field，断言 200；以
    dataset["temperature"].std(dim="year") 作为期望比较数值，并校验
    输出维度为 ["latitude", "longitude"]，即时间维被消去。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "std_field", "params": {"dim": "year"}}],
    )
    assert response.status_code == 200
    body = response.json()
    expected = dataset["temperature"].std(dim="year")
    np.testing.assert_allclose(body["values"], expected.values, atol=1e-9)
    assert body["dims"] == ["latitude", "longitude"]


def test_anomaly_matches_manual(client, uploaded):
    """
    验证距平等于原场减去时间维均值。

    对 temperature 请求 dim=year 的 anomaly，断言 200；用
    dataset["temperature"] - dataset["temperature"].mean(dim="year")
    构造期望并严格比较输出数值。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "anomaly", "params": {"dim": "year"}}],
    )
    assert response.status_code == 200
    expected = dataset["temperature"] - dataset["temperature"].mean(dim="year")
    np.testing.assert_allclose(response.json()["values"], expected.values, atol=1e-9)


def test_regrid_returns_missing_values_beyond_source_extent(client, uploaded):
    """
    验证重网格超出源数据范围的位置返回缺测值。

    对 temperature 指定含 140 度经度与 30 度纬度的目标网格请求 regrid，
    断言 200；以 xarray 的 interp 构造期望，把响应中的 None 转为 NaN 后
    以 equal_nan=True 比较，并校验响应坐标与请求的纬度、经度列表一致。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    target_lat = [10.0, 30.0]
    target_lon = [100.0, 120.0, 140.0]
    response = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "regrid", "params": {
            "lat_dim": "latitude", "lon_dim": "longitude",
            "target_lat": target_lat, "target_lon": target_lon,
        }}],
    )
    assert response.status_code == 200
    body = response.json()
    expected = dataset["temperature"].interp(latitude=target_lat, longitude=target_lon)
    values = np.asarray(body["values"], dtype=float)  # 越界点插值为 None -> NaN
    np.testing.assert_allclose(values, expected.values, atol=1e-6, equal_nan=True)
    assert body["coordinates"]["latitude"] == target_lat
    assert body["coordinates"]["longitude"] == target_lon


@pytest.mark.parametrize("requested_west", [-15.0, 345.0])
def test_regrid_respects_custom_axes_and_signed_longitude(client, uploaded, requested_west):
    """
    验证自定义坐标名与两种西经写法都能正确重网格。

    由参数化分别以 -15.0 与 345.0 表示同一西侧经度，对 signed_field
    以空 dimensions 映射（沿用原始坐标名）并指定自定义目标纬度、经度；断言 200、输出维度
    顺序为 ["year", "latitude", "signed_longitude"]、坐标按请求顺序回显，
    并以归一化后的 [15.0, -15.0, 0.0, -100.0] 做 xarray interp 得到期望，
    以 equal_nan=True 比较数值，覆盖有符号经度的换算。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        requested_west (float): 由参数化提供的西侧经度表示。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    target_lat = [25.0, 15.0]
    target_lon = [15.0, requested_west, 0.0, -100.0]
    response = _preprocess(
        client, dataset_id, "signed_field", {},
        [{"op": "regrid", "params": {
            "lat_dim": "latitude", "lon_dim": "signed_longitude",
            "target_lat": target_lat, "target_lon": target_lon,
        }}],
    )
    assert response.status_code == 200
    body = response.json()
    assert body["dims"] == ["year", "latitude", "signed_longitude"]
    assert body["coordinates"]["latitude"] == target_lat
    assert body["coordinates"]["signed_longitude"] == target_lon
    expected = dataset["signed_field"].interp(
        latitude=target_lat, signed_longitude=[15.0, -15.0, 0.0, -100.0]
    )
    np.testing.assert_allclose(np.asarray(body["values"], dtype=float), expected, equal_nan=True)


def test_conservative_regrid_preserves_constant_and_requested_order(client, uploaded):
    """
    验证保守插值保持常值场并保留目标坐标的请求顺序。

    对 constant_field 以 method=conservative 指定降序纬度与交错经度请求
    regrid，断言 200、坐标按请求顺序回显，且输出数值为形状 (5, 2, 3)
    的全 12.0 常值场，说明重排坐标不会破坏数值。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    target_lat = [25.0, 15.0]
    target_lon = [25.0, -5.0, 5.0]
    response = _preprocess(
        client, dataset_id, "constant_field", {},
        [{"op": "regrid", "params": {
            "lat_dim": "latitude", "lon_dim": "signed_longitude", "method": "conservative",
            "target_lat": target_lat, "target_lon": target_lon,
        }}],
    )
    assert response.status_code == 200
    body = response.json()
    assert body["coordinates"]["latitude"] == target_lat
    assert body["coordinates"]["signed_longitude"] == target_lon
    np.testing.assert_allclose(body["values"], np.full((5, 2, 3), 12.0))


def test_spatial_smooth_matches_easyclimate(client, uploaded):
    """
    验证高斯空间平滑与 easyclimate 计算结果一致。

    对 temperature 请求 method=gaussian、n=3 的 spatial_smooth，断言 200；
    直接以相同维度名调用 calc_spatial_smooth_gaussian 得到期望并比较数值。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    from easyclimate.filter.smooth import calc_spatial_smooth_gaussian

    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "spatial_smooth", "params": {
            "lat_dim": "latitude", "lon_dim": "longitude", "method": "gaussian", "n": 3,
        }}],
    )
    assert response.status_code == 200
    expected = calc_spatial_smooth_gaussian(
        dataset["temperature"], n=3, lat_dim="latitude", lon_dim="longitude"
    )
    np.testing.assert_allclose(response.json()["values"], expected.values, atol=1e-6)


def test_five_or_nine_point_smoothing_defaults_to_five(client, uploaded):
    """
    验证 5or9 平滑默认等价于显式 n=5 且拒绝其他点数。

    对 temperature 分别以不指定 n 与显式 n=5 请求 spatial_smooth，
    断言两者均为 200、数值相同、缓存键相同且显式请求命中缓存，
    说明默认参数在生成缓存键前已补齐；再以 n=3 请求并调用
    _assert_error 断言 INVALID_PREPROCESS_PARAMS。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    params = {"lat_dim": "latitude", "lon_dim": "longitude", "method": "5or9"}
    default = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS, [{"op": "spatial_smooth", "params": params}]
    )
    explicit = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "spatial_smooth", "params": {**params, "n": 5}}],
    )
    assert default.status_code == explicit.status_code == 200
    assert default.json()["values"] == explicit.json()["values"]
    assert default.json()["cache_key"] == explicit.json()["cache_key"]
    assert explicit.json()["cache_hit"] is True
    invalid = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "spatial_smooth", "params": {**params, "n": 3}}],
    )
    _assert_error(invalid, code="INVALID_PREPROCESS_PARAMS")


def test_equivalent_parameters_share_cache_and_version_change_invalidates_it(
    client, uploaded, monkeypatch
):
    """
    验证等价参数共享缓存而预处理版本号变更会使缓存失效。

    对 series 分别以隐式默认参数与显式 zscore、ddof=1 请求 standardize，
    断言缓存键相同、第二次命中缓存且 operations 回显为补齐后的显式参数；
    随后用 monkeypatch 把 preprocess_service.PREPROCESS_VERSION 加 1，
    断言再次请求未命中缓存且缓存键与之前不同。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        monkeypatch (pytest.MonkeyPatch): 用于替换 PREPROCESS_VERSION 的 pytest 夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    implicit = [{"op": "standardize", "params": {"dim": "year"}}]
    explicit = [{"op": "standardize", "params": {"dim": "year", "method": "zscore", "ddof": 1}}]
    first = _preprocess(client, dataset_id, "series", SERIES_DIMS, implicit).json()
    second = _preprocess(client, dataset_id, "series", SERIES_DIMS, explicit).json()
    assert first["cache_key"] == second["cache_key"]
    assert second["cache_hit"] is True
    assert second["operations"] == explicit

    monkeypatch.setattr(preprocess_service, "PREPROCESS_VERSION", preprocess_service.PREPROCESS_VERSION + 1)
    newer = _preprocess(client, dataset_id, "series", SERIES_DIMS, implicit).json()
    assert newer["cache_hit"] is False
    assert newer["cache_key"] != first["cache_key"]


def test_cached_response_limit_is_checked_before_loading_values(client, uploaded, monkeypatch):
    """
    验证缓存结果的限额在加载数值之前判定。

    先以 smooth 请求填充缓存并断言 200，再把 max_result_values 降为 4，
    保存原始 xr.DataArray.load 并替换为断言 data.name 不为 series 的
    check_load 桩；重复请求后调用 _assert_error 断言 RESULT_TOO_LARGE，
    并校验 details 为 {"count": 5, "limit": 4}，说明命中缓存时不会
    为超限结果加载数据。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        monkeypatch (pytest.MonkeyPatch): 用于替换配置与 load 的 pytest 夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    operations = [{"op": "smooth", "params": {"dim": "year", "window": 2}}]
    assert _preprocess(client, dataset_id, "series", SERIES_DIMS, operations).status_code == 200

    monkeypatch.setattr(app_config, "max_result_values", 4)
    load = xr.DataArray.load

    def check_load(data, **kwargs):
        """
        作为 xr.DataArray.load 的替换桩，禁止加载超限的缓存数据。

        断言传入数组的名称不是 series，即超限的缓存结果不应被载入；
        其余情况委托给替换前保存的原始 load 方法继续执行。

        Args:
            data (xr.DataArray): 待加载的数据数组。
            **kwargs (Any): 转发给原始 load 的关键字参数。

        Returns:
            xr.DataArray: 原始 load 返回的已加载数据数组。
        """
        assert data.name != "series", "oversized cached data should not be loaded"
        return load(data, **kwargs)

    monkeypatch.setattr(xr.DataArray, "load", check_load)
    response = _preprocess(client, dataset_id, "series", SERIES_DIMS, operations)
    _assert_error(response, code="RESULT_TOO_LARGE")
    assert response.json()["error"]["details"] == {"count": 5, "limit": 4}


def test_input_work_limit_is_checked_before_loading_values(client, uploaded, monkeypatch):
    """
    验证输入数据工作量限额在加载数值之前判定。

    把 max_preprocess_values 降为 4，保存原始 xr.DataArray.load 并替换为
    断言 data.name 不为 series 的 check_load 桩；对 series 请求 smooth 后
    调用 _assert_error 断言 PREPROCESS_TOO_LARGE，说明源数据超出限额时
    不会进入实际加载。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        monkeypatch (pytest.MonkeyPatch): 用于替换配置与 load 的 pytest 夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    monkeypatch.setattr(app_config, "max_preprocess_values", 4)
    load = xr.DataArray.load

    def check_load(data, **kwargs):
        """
        作为 xr.DataArray.load 的替换桩，禁止加载超限的源数据。

        断言传入数组的名称不是 series，即超限的源数据不应被载入；
        其余情况委托给替换前保存的原始 load 方法继续执行。

        Args:
            data (xr.DataArray): 待加载的数据数组。
            **kwargs (Any): 转发给原始 load 的关键字参数。

        Returns:
            xr.DataArray: 原始 load 返回的已加载数据数组。
        """
        assert data.name != "series", "oversized source data should not be loaded"
        return load(data, **kwargs)

    monkeypatch.setattr(xr.DataArray, "load", check_load)
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS,
        [{"op": "smooth", "params": {"dim": "year", "window": 2}}],
    )
    _assert_error(response, code="PREPROCESS_TOO_LARGE")


def test_reduction_can_read_more_values_than_response_limit(client, uploaded, monkeypatch):
    """
    验证降维算子可读取超过结果限额的输入数据。

    把 max_result_values 设为 12，对含 60 个源数值的 temperature 请求
    dim=year 的 std_field，断言 200 且输出形状为 [3, 4]，说明限额
    针对结果形状而非输入工作量，降维后仍可正常返回。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        monkeypatch (pytest.MonkeyPatch): 用于替换结果限额配置的 pytest 夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    monkeypatch.setattr(app_config, "max_result_values", 12)
    response = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "std_field", "params": {"dim": "year"}}],
    )
    assert response.status_code == 200
    assert response.json()["shape"] == [3, 4]


@pytest.mark.parametrize(
    ("limit_name", "limit", "error"),
    [
        ("max_result_values", 64, "RESULT_TOO_LARGE"),
        ("max_preprocess_values", 64, "PREPROCESS_TOO_LARGE"),
    ],
)
def test_regrid_checks_expanded_shape_before_interpolation(
    client, uploaded, monkeypatch, limit_name, limit, error
):
    """
    验证重网格在插值前按展开后的形状检查两类数值限额。

    由参数化分别把 max_result_values 与 max_preprocess_values 设为 64 并
    指定对应的期望错误码；用 monkeypatch 把 xr.DataArray.interp 换成一旦
    调用即 pytest.fail 的桩，再以 5×7 目标网格请求 regrid，调用
    _assert_error 断言给定错误码并校验 details 的 op 为 regrid。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。
        monkeypatch (pytest.MonkeyPatch): 用于替换配置与 interp 的 pytest 夹具。
        limit_name (str): 由参数化提供的待修改配置属性名。
        limit (int): 由参数化提供的限额数值。
        error (str): 由参数化提供的期望错误码。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    monkeypatch.setattr(app_config, limit_name, limit)

    def unexpected_interp(*_args, **_kwargs):
        """
        作为 xr.DataArray.interp 的替换桩，阻止超限请求进入插值。

        忽略所有位置与关键字参数，一旦被调用就 pytest.fail 并说明超限
        重网格应在插值前被拒绝，以此暴露形状检查顺序错误。

        Args:
            *_args (Any): 被替换方法接收的位置参数，桩函数不使用。
            **_kwargs (Any): 被替换方法接收的关键字参数，桩函数不使用。

        Returns:
            None: 无返回值。
        """
        pytest.fail("oversized regridding should be rejected before interpolation")

    monkeypatch.setattr(xr.DataArray, "interp", unexpected_interp)
    response = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "regrid", "params": {
            "lat_dim": "latitude", "lon_dim": "longitude",
            "target_lat": [10, 15, 20, 25, 30],
            "target_lon": [100, 105, 110, 115, 120, 125, 130],
        }}],
    )
    _assert_error(response, code=error)
    assert response.json()["error"]["details"]["op"] == "regrid"


def test_mask_keeps_box_and_masks_outside(client, uploaded):
    """
    验证矩形掩膜保留框内数值并把框外置为缺测。

    对 temperature 以 lon1=105、lon2=125、lat1=15、lat2=25 请求 mask，
    断言 200 后把响应转为浮点数组并统计有效值恰为 10 个（lat=20、
    lon=110/120 共 5×2），再用 sel 取框内切片断言 values[:, 1, 1:3]
    与原场对应位置一致，其余位置为 NaN。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "mask", "params": {
            "lat_dim": "latitude", "lon_dim": "longitude",
            "lon1": 105, "lon2": 125, "lat1": 15, "lat2": 25,
        }}],
    )
    assert response.status_code == 200
    values = np.asarray(response.json()["values"], dtype=float)
    # 框内 (lat=20, lon=110/120) 共 5*2=10 个有效值，其余 50 个为 NaN
    assert np.count_nonzero(~np.isnan(values)) == 10
    inside = dataset["temperature"].sel(latitude=20.0, longitude=[110.0, 120.0])
    np.testing.assert_allclose(values[:, 1, 1:3], inside.values, atol=1e-9)


def test_nonexistent_dataset_returns_404(client):
    """
    验证对不存在的数据集请求预处理返回 404。

    用 32 位全零的伪数据集 ID 提交 detrend，断言状态码为 404 且
    error.code 为 DATASET_NOT_FOUND；此用例不需要上传数据集夹具。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。

    Returns:
        None: 无返回值。
    """
    response = _preprocess(
        client, "0" * 32, "series", SERIES_DIMS, [{"op": "detrend", "params": {"dim": "year"}}]
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_save_preprocess_as_dataset(client, uploaded):
    """
    验证预处理结果可另存为新数据集并继续作为分析输入。

    以 noisy 变量的 detrend 操作请求 preprocess/save，断言 201、新 ID
    为 32 位、文件名为 preprocess_preprocess.nc；随后校验数据集列表
    包含新 ID、下载接口返回 200、元数据首个变量仍为 noisy，最后用
    variable-data 读回并断言数值等于手工计算的一阶去趋势残差。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    save = client.post(
        f"/api/v1/datasets/{dataset_id}/preprocess/save",
        json={
            "selection": {"variable": "noisy", "dimensions": SERIES_DIMS},
            "operations": [{"op": "detrend", "params": {"dim": "year"}}],
        },
    )
    assert save.status_code == 201
    new_id = save.json()["dataset_id"]
    assert len(new_id) == 32
    assert save.json()["filename"] == "preprocess_preprocess.nc"

    # 出现在数据集列表
    datalist = client.get("/api/v1/datasets/datalist").json()
    assert new_id in [item["dataset_id"] for item in datalist]

    # 可下载
    download = client.get(f"/api/v1/datasets/download/{new_id}")
    assert download.status_code == 200

    # 元数据可读，变量名保持
    meta = client.get(f"/api/v1/datasets/{new_id}").json()
    assert meta["variables"][0]["name"] == "noisy"

    # 可作为后续分析输入，读回的值等于去趋势结果
    expected = dataset["noisy"] - xr.polyval(
        dataset["year"], dataset["noisy"].polyfit(dim="year", deg=1).polyfit_coefficients
    )
    followup = client.post(
        f"/api/v1/datasets/{new_id}/variable-data",
        json={"variable": "noisy", "dimensions": SERIES_DIMS},
    )
    assert followup.status_code == 200
    np.testing.assert_allclose(followup.json()["values"], expected.values, atol=1e-6)


def test_save_preprocess_stores_history(client, uploaded):
    """
    验证另存数据集把补齐默认参数后的操作历史写入全局属性。

    以 detrend 与 standardize 两步操作请求 preprocess/save，断言 201
    后读取新数据集元数据并解析 preprocess_history；断言操作顺序为
    ["detrend", "standardize"]，detrend 保留 dim=year 与默认 order=1，
    standardize 保留 dim=year 与默认 method=zscore。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 数据集 ID 与原始数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    save = client.post(
        f"/api/v1/datasets/{dataset_id}/preprocess/save",
        json={
            "selection": {"variable": "noisy", "dimensions": SERIES_DIMS},
            "operations": [
                {"op": "detrend", "params": {"dim": "year"}},
                {"op": "standardize", "params": {"dim": "year"}},
            ],
        },
    )
    assert save.status_code == 201
    new_id = save.json()["dataset_id"]

    meta = client.get(f"/api/v1/datasets/{new_id}").json()
    history = json.loads(meta["attributes"]["preprocess_history"])
    # 次序与操作名一致，参数为补齐默认值后的完整参数。
    assert [op["op"] for op in history] == ["detrend", "standardize"]
    assert history[0]["params"]["dim"] == "year"
    assert history[0]["params"]["order"] == 1
    assert history[1]["params"]["dim"] == "year"
    assert history[1]["params"]["method"] == "zscore"
