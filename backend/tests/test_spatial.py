"""单变量计算 API 与空间处理函数测试（真实合成 NetCDF，不硬编码维度名）。"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cftime
import easyclimate as ecl
import numpy as np
import pytest
import xarray as xr
from fastapi.testclient import TestClient

from app.core.errors import ApiError
from app.processing.selection import resolve_selection
from app.processing.preprocess.spatial_field import (
    compute_climatology,
    compute_regional_mean,
)
from app.schemas.datasets import Selection
from app.services import spatial_analysis
from app.services.dataset_store import DatasetStore
from app.services.derived_cache import DerivedCache

TEMPERATURE_DIMS = {
    "time": "year",
    "lat": "latitude",
    "lon": "longitude",
}


@pytest.fixture
def sample_dataset() -> xr.Dataset:
    """
    构造维度名非默认的合成 xarray 数据集夹具。

    以 year/latitude/longitude 作为三维变量的维度名，包含 temperature 与
    precipitation；另提供二维 near_surface_series、含 NaN/Inf 的一维 quality，
    以及以 datetime64 的 when 为时间维、y/x 为空间维的 datetime_temperature，
    并设置整数年份、经纬度等坐标与 units、long_name 属性。用于覆盖自定义维度
    映射、ISO 时间范围、reduce_dims 和 JSON 安全转换等测试场景。

    Args:
        无。

    Returns:
        xr.Dataset: 包含多个不同维度结构变量与坐标的合成数据集。
    """
    temperature_values = (
        250.0 + np.arange(3 * 3 * 4, dtype=np.float64).reshape(3, 3, 4)
    )
    precipitation_values = (
        10.0 + np.arange(3 * 3 * 4, dtype=np.float64).reshape(3, 3, 4) * 0.5
    )
    datetime_values = np.array(
        [
            [[1.0, 2.0], [3.0, 4.0]],
            [[5.0, 6.0], [7.0, 8.0]],
            [[9.0, 10.0], [11.0, 12.0]],
        ],
        dtype=np.float64,
    )
    return xr.Dataset(
        data_vars={
            "temperature": (
                ("year", "latitude", "longitude"),
                temperature_values,
                {"units": "K", "long_name": "Near-surface temperature"},
            ),
            "precipitation": (
                ("year", "latitude", "longitude"),
                precipitation_values,
                {"units": "mm", "long_name": "Precipitation"},
            ),
            "near_surface_series": (
                ("year", "latitude"),
                np.array(
                    [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]],
                    dtype=np.float64,
                ),
                {"units": "K", "long_name": "Zonal mean series"},
            ),
            "quality": (
                ("year",),
                np.array([1.0, np.nan, np.inf], dtype=np.float64),
                {"units": "1", "long_name": "Quality flags"},
            ),
            "datetime_temperature": (
                ("when", "y", "x"),
                datetime_values,
                {"units": "K", "long_name": "Datetime temperature"},
            ),
        },
        coords={
            "year": np.array([2000, 2001, 2002], dtype=np.int64),
            "latitude": np.array([10.0, 20.0, 30.0]),
            "longitude": np.array([100.0, 110.0, 120.0, 130.0]),
            "when": np.array(
                ["2000-01-01", "2000-07-01", "2001-01-01"],
                dtype="datetime64[ns]",
            ),
            "y": np.array([5.0, 6.0]),
            "x": np.array([1.0, 2.0]),
        },
        attrs={"title": "Synthetic spatial dataset"},
    )


@pytest.fixture
def sample_netcdf(
    tmp_path: Path,
    sample_dataset: xr.Dataset,
) -> Path:
    """
    将合成数据集写成真实的 NetCDF 文件夹具。

    使用 netcdf4 引擎把 sample_dataset 保存到 pytest 临时目录下的
    sample_spatial.nc，供上传接口以及需要读回解码结果的测试复用；写入的文件
    路径随每个测试的临时目录隔离。

    Args:
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。
        sample_dataset (xr.Dataset): 待写入磁盘的合成数据集夹具。

    Returns:
        Path: 生成的 sample_spatial.nc 文件路径。
    """
    path = tmp_path / "sample_spatial.nc"
    sample_dataset.to_netcdf(path, engine="netcdf4")
    return path


@pytest.fixture
def uploaded(
    client: TestClient,
    sample_netcdf: Path,
) -> tuple[str, xr.Dataset]:
    """
    上传 NetCDF 文件并提供解码后的数据集夹具。

    通过上传接口以 application/x-netcdf 类型提交 sample_netcdf，断言返回 201，
    再用 xr.open_dataset 读回并 load 文件，确保后续断言所参照的数据与接口实际
    解码结果一致；同时把接口返回的 dataset_id 一并返回。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        sample_netcdf (Path): 上传到接口的 NetCDF 文件路径夹具。

    Returns:
        tuple[str, xr.Dataset]: 上传后的数据集 ID 与读回并载入内存的数据集。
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
    # 读回文件确认 NetCDF/xarray 解码后的真实数据与断言使用的一致
    with xr.open_dataset(sample_netcdf, engine="netcdf4") as dataset:
        decoded = dataset.load()
    return response.json()["dataset_id"], decoded


def _selection(**overrides):
    """
    生成带有默认温度变量与维度映射的接口请求体。

    固定以 temperature 为变量、TEMPERATURE_DIMS 为维度映射，再用传入的关键字
    参数覆盖或追加字段，便于各测试只声明差异项（如 time_range、reduce_dims），
    返回的是新字典而非修改模块级常量。

    Args:
        overrides (Any): 覆盖或追加到默认请求体的键值对。

    Returns:
        dict: 合并默认字段与覆盖项后的请求体字典。
    """
    payload = {
        "variable": "temperature",
        "dimensions": TEMPERATURE_DIMS,
    }
    payload.update(overrides)
    return payload


def _assert_error(response, *, code: str, field: str | None = None) -> None:
    """
    断言接口返回指定错误码的 422 响应。

    统一检查状态码为 422、error.code 与期望一致、error.message 非空；当给出
    field 时额外校验 error.details.field，用于集中复用各类参数校验失败的断言。

    Args:
        response (Any): 接口返回的响应对象。
        code (str): 期望的业务错误码。
        field (str | None): 期望出现在错误详情中的字段名；为 None 时不校验。

    Returns:
        None: 无返回值。
    """
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    if field is not None:
        assert body["error"]["details"]["field"] == field


def test_spatial_field_methods_use_pointwise_statistics(client, store):
    """
    验证空间场逐点统计方法与基准差值、缓存及错误码。

    构造转置过维度顺序且含 NaN 的温度数据并保存为派生数据集，先用 std 方法
    检查逐点标准差、单位与时间步数；再以 2000 年为基准做 difference，检查数值、
    经纬度、基准范围和首次未命中缓存，重复请求仅 cache_hit 变为 True，换基准
    后 cache_key 不同。最后校验越界基准范围、缺失基准范围以及非法 reduce_dims
    分别返回 INVALID_RANGE、VALIDATION_ERROR 与 INVALID_REDUCE_DIMS。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        store (DatasetStore): 使用临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    data = xr.DataArray(
        [
            [[2.0, np.nan], [10.0, np.nan]],
            [[4.0, 30.0], [14.0, np.nan]],
            [[8.0, 34.0], [6.0, np.nan]],
        ],
        dims=("year", "latitude", "longitude"),
        coords={"year": [2000, 2001, 2002], "latitude": [10, 20], "longitude": [100, 110]},
        attrs={"units": "K", "long_name": "Temperature"},
    ).transpose("longitude", "year", "latitude")
    dataset_id = store.save_derived_dataset(data.to_dataset(name="temperature"), "fields.nc").dataset_id
    url = f"/api/v1/datasets/{dataset_id}/spatial-field"
    selection = _selection(time_range=[2001, 2002])
    std = client.post(url, json={**selection, "method": "std"})
    assert std.status_code == 200, std.text
    assert std.json()["values"] == [[2.0, 2.0], [4.0, None]]
    assert std.json()["units"] == "K"
    assert std.json()["time_count"] == 2

    difference = {**selection, "method": "difference", "baseline_time_range": [2000, 2000]}
    first = client.post(url, json=difference)
    assert first.status_code == 200, first.text
    assert first.json()["values"] == [[4.0, None], [0.0, None]]
    assert first.json()["lat"] == [10, 20]
    assert first.json()["lon"] == [100, 110]
    assert first.json()["baseline_time_range"] == [2000, 2000]
    assert first.json()["cache_hit"] is False
    assert client.post(url, json=difference).json() == {**first.json(), "cache_hit": True}

    second = client.post(url, json={**difference, "baseline_time_range": [2001, 2001]})
    assert second.status_code == 200, second.text
    assert second.json()["values"] == [[2.0, 2.0], [-4.0, None]]
    assert second.json()["cache_key"] != first.json()["cache_key"]
    _assert_error(
        client.post(url, json={**difference, "baseline_time_range": [1990, 1999]}),
        code="INVALID_RANGE", field="baseline_time_range",
    )
    _assert_error(client.post(url, json={**selection, "method": "difference"}), code="VALIDATION_ERROR")
    _assert_error(
        client.post(url, json={**selection, "method": "std", "reduce_dims": ["year"]}),
        code="INVALID_REDUCE_DIMS", field="reduce_dims",
    )


def test_spatial_field_supports_iso_baseline_and_reduces_extra_axes_before_time(client, store, uploaded):
    """
    验证空间场接口兼容 ISO 时间基准并在时间统计前归并额外维度。

    先用 datetime64 时间维与 ISO 时间范围调用旧的 climatology 接口，确认新的
    spatial-field 与其共享缓存结果且基准范围为空；再沿 member 维拼接成集合数据，
    通过 reduce_dims 先归并非时间轴，分别检查 std 与以 2000-01-01 为基准的
    difference 结果是否等于预期常数场。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        store (DatasetStore): 使用临时目录的数据集存储夹具。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。

    Returns:
        None: 无返回值。
    """
    original_id, dataset = uploaded
    selection = _selection(
        variable="datetime_temperature", dimensions={"time": "when", "lat": "y", "lon": "x"},
        time_range=["2000-07-01", "2001-01-01"],
    )
    original_url = f"/api/v1/datasets/{original_id}"
    legacy = client.post(f"{original_url}/climatology", json=selection)
    assert legacy.status_code == 200, legacy.text
    shared = client.post(f"{original_url}/spatial-field", json=selection)
    assert shared.json() == {**legacy.json(), "cache_hit": True, "baseline_time_range": None}

    data = dataset["datetime_temperature"]
    data = xr.concat([data, 3 * data], dim="member").assign_coords(member=[1, 2])
    dataset_id = store.save_derived_dataset(data.to_dataset(), "ensemble.nc").dataset_id
    url = f"/api/v1/datasets/{dataset_id}/spatial-field"
    payload = {**selection, "reduce_dims": ["member"]}
    std = client.post(url, json={**payload, "method": "std"})
    assert std.status_code == 200, std.text
    np.testing.assert_allclose(std.json()["values"], np.full((2, 2), 4))

    difference = client.post(url, json={
        **payload, "method": "difference", "baseline_time_range": ["2000-01-01", "2000-01-01"],
    })
    assert difference.status_code == 200, difference.text
    np.testing.assert_allclose(difference.json()["values"], np.full((2, 2), 12))


def _read_derived(
    store: DatasetStore,
    dataset_id: str,
    operation: str,
    cache_key: str,
    variable: str,
) -> tuple[xr.DataArray, dict]:
    """
    从派生缓存目录读取结果变量与元数据。

    根据操作名与 cache_key 拼出 derived 子目录，先断言 metadata.json 存在，再通过
    ecl.open_datanode 打开节点，载入指定变量为内存数组并把节点元数据转成字典；
    无论读取是否成功都在 finally 中关闭 result 节点，避免文件句柄泄漏。

    Args:
        store (DatasetStore): 提供 output_dir 的数据集存储实例。
        dataset_id (str): 数据集 ID。
        operation (str): 派生操作名称，用于定位缓存目录。
        cache_key (str): 派生结果的缓存键。
        variable (str): 需要从 result 节点中取出的变量名。

    Returns:
        tuple[xr.DataArray, dict]: 已载入内存的结果数组与节点元数据字典。
    """
    entry_dir = store.output_dir / dataset_id / "derived" / f"{operation}_{cache_key}"
    assert (entry_dir / "metadata.json").is_file()
    node = ecl.open_datanode(str(entry_dir))
    try:
        result = node["result"]
        return result[variable].load(), dict(node["metadata"])
    finally:
        node["result"].close()


# ---------------------------------------------------------------------------
# 计算正确性与真实缓存
# ---------------------------------------------------------------------------


def test_climatology_uses_mapped_custom_dims_and_matches_manual_mean(
    client: TestClient,
    uploaded: tuple[str, xr.Dataset],
    store: DatasetStore,
) -> None:
    """
    验证自定义维度映射下的气候态结果及其真实缓存内容。

    请求 climatology 后逐项检查经纬度坐标、与手工按 year 求均值一致的数值、
    时间步数、单位、长名称、首次未命中缓存以及 32 位十六进制 cache_key；重复
    请求需命中同一缓存且数值不变。随后打开根节点核对文件名与数据集，读取派生
    缓存核对结果数组与 operation、variable、time_count、dimensions 元数据，并
    检查根元数据属性集合与对应派生目录确实存在。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。
        store (DatasetStore): 使用临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    payload = _selection()

    response = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=payload,
    )

    assert response.status_code == 200
    body = response.json()
    expected = (
        dataset["temperature"]
        .mean(dim="year", keep_attrs=True)
        .transpose("latitude", "longitude")
    )
    assert body["lat"] == [10.0, 20.0, 30.0]
    assert body["lon"] == [100.0, 110.0, 120.0, 130.0]
    np.testing.assert_allclose(body["values"], expected.values)
    assert body["time_count"] == 3
    assert body["units"] == "K"
    assert body["long_name"] == "Near-surface temperature"
    assert body["cache_hit"] is False
    assert len(body["cache_key"]) == 32
    int(body["cache_key"], 16)

    second = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=payload,
    )
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["cache_hit"] is True
    assert second_body["cache_key"] == body["cache_key"]
    assert second_body["values"] == body["values"]
    assert second_body["time_count"] == 3

    node = ecl.open_datanode(str(store.output_dir / dataset_id))
    try:
        assert node["filename"] == "sample_spatial.nc"
        assert node["dataset"].equals(dataset)
    finally:
        node["dataset"].close()
    cached_field, metadata = _read_derived(
        store, dataset_id, "climatology", body["cache_key"], "temperature"
    )
    np.testing.assert_allclose(cached_field.values, expected.values)
    assert metadata["operation"] == "climatology"
    assert metadata["variable"] == "temperature"
    assert metadata["time_count"] == 3
    assert metadata["dimensions"] == TEMPERATURE_DIMS

    root_metadata = json.loads(
        (store.output_dir / dataset_id / "metadata.json").read_text(
            encoding="utf-8"
        )
    )
    assert set(root_metadata["attributes"]) == {"dataset", "filename"}
    derived_dir = store.output_dir / dataset_id / "derived"
    assert (derived_dir / f"climatology_{body['cache_key']}").is_dir()


def test_climatology_cache_misses_for_other_variable_or_range(
    client: TestClient,
    uploaded: tuple[str, xr.Dataset],
) -> None:
    """
    验证变量或时间范围变化时的气候态缓存键隔离。

    先取得默认请求的缓存键，再依次请求 precipitation 变量、缩短到 2000—2001 的
    时间范围和等价的浮点时间范围，检查前两者均未命中且缓存键各不相同、数值与
    手工均值一致、单位与时间步数正确；浮点整数写法应命中缩短范围的缓存，最后
    重复默认请求仍命中最初的缓存键。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded

    first = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=_selection(),
    )
    assert first.status_code == 200
    first_key = first.json()["cache_key"]
    assert first.json()["cache_hit"] is False

    other_variable = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=_selection(variable="precipitation"),
    )
    assert other_variable.status_code == 200
    other_body = other_variable.json()
    assert other_body["cache_hit"] is False
    assert other_body["cache_key"] != first_key
    assert other_body["units"] == "mm"
    expected_other = (
        dataset["precipitation"]
        .mean(dim="year", keep_attrs=True)
        .transpose("latitude", "longitude")
    )
    np.testing.assert_allclose(other_body["values"], expected_other.values)

    narrower = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=_selection(time_range=[2000, 2001]),
    )
    assert narrower.status_code == 200
    narrow_body = narrower.json()
    assert narrow_body["cache_hit"] is False
    assert narrow_body["cache_key"] not in {first_key, other_body["cache_key"]}
    assert narrow_body["time_count"] == 2
    expected_narrow = (
        dataset["temperature"]
        .sel(year=slice(2000, 2001))
        .mean(dim="year", keep_attrs=True)
    )
    np.testing.assert_allclose(narrow_body["values"], expected_narrow.values)

    normalized = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=_selection(time_range=[2000.0, 2001.0]),
    )
    assert normalized.status_code == 200
    assert normalized.json()["cache_hit"] is True
    assert normalized.json()["cache_key"] == narrow_body["cache_key"]

    repeat_first = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=_selection(),
    )
    assert repeat_first.status_code == 200
    assert repeat_first.json()["cache_hit"] is True
    assert repeat_first.json()["cache_key"] == first_key


def test_regional_mean_matches_manual_series_and_overall_mean(
    client: TestClient,
    uploaded: tuple[str, xr.Dataset],
    store: DatasetStore,
) -> None:
    """
    验证区域均值序列、总体均值与两级缓存的落盘结果。

    以时间范围与经纬度范围切片后的手工区域均值和总体均值作为预期，检查
    regional-mean 首次响应的时间坐标、数值、总体均值、单位、长名称以及两个
    缓存标记均为未命中；重复请求时气候态缓存与区域均值缓存同时命中。之后确认
    climatology 接口复用同一气候态缓存、根节点数据一致、派生目录中恰有一个
    regional_mean_ 条目且其元数据中的操作名与总体均值正确。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。
        store (DatasetStore): 使用临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    payload = _selection(
        time_range=[2000, 2001],
        spatial_range={"lat": [10, 20], "lon": [100, 120]},
    )
    expected_sliced = dataset["temperature"].sel(
        year=slice(2000, 2001),
        latitude=slice(10, 20),
        longitude=slice(100, 120),
    )
    expected_series = expected_sliced.mean(
        dim=["latitude", "longitude"], keep_attrs=True
    )
    expected_overall = float(expected_series.mean().values)

    first = client.post(
        f"/api/v1/datasets/{dataset_id}/regional-mean",
        json=payload,
    )
    assert first.status_code == 200
    body = first.json()
    assert body["time"] == [2000, 2001]
    np.testing.assert_allclose(body["values"], expected_series.values)
    assert body["overall_mean"] == pytest.approx(expected_overall)
    assert body["units"] == "K"
    assert body["long_name"] == "Near-surface temperature"
    assert body["climatology_cache_hit"] is False
    assert body["cache_hit"] is False

    second = client.post(
        f"/api/v1/datasets/{dataset_id}/regional-mean",
        json=payload,
    )
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["climatology_cache_hit"] is True
    assert second_body["cache_hit"] is True
    assert second_body["values"] == body["values"]
    assert second_body["overall_mean"] == pytest.approx(expected_overall)

    climatology = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=payload,
    )
    assert climatology.status_code == 200
    assert climatology.json()["cache_hit"] is True
    assert climatology.json()["time_count"] == 2

    node = ecl.open_datanode(str(store.output_dir / dataset_id))
    try:
        assert node["filename"] == "sample_spatial.nc"
        assert node["dataset"].equals(dataset)
    finally:
        node["dataset"].close()
    derived_dir = store.output_dir / dataset_id / "derived"
    entries = [path for path in derived_dir.iterdir() if path.is_dir()]
    assert any(path.name.startswith("climatology_") for path in entries)
    regional_entries = [
        path for path in entries if path.name.startswith("regional_mean_")
    ]
    assert len(regional_entries) == 1
    regional_node = ecl.open_datanode(str(regional_entries[0]))
    try:
        assert regional_node["metadata"]["operation"] == "regional_mean"
        assert regional_node["metadata"]["overall_mean"] == pytest.approx(
            expected_overall
        )
    finally:
        regional_node["result"].close()


def test_variable_data_slicing_reduce_dims_and_cache(
    client: TestClient,
    uploaded: tuple[str, xr.Dataset],
    store: DatasetStore,
) -> None:
    """
    验证变量数据切片、降维缓存以及二维结果的别名坐标。

    对 near_surface_series 指定时间与纬度范围并按 latitude 降维，检查响应中的
    变量名、维度映射、dims、shape、坐标、时间别名、与手工均值一致的数值、单位、
    长名称和首次未命中缓存；重复请求应命中缓存且只生成一个 variable_data_ 派生
    目录。不传 reduce_dims 时则返回二维切片与对应坐标，且纯切片不写缓存，重复
    请求依然未命中、派生目录列表不变。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。
        store (DatasetStore): 使用临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    payload = {
        "variable": "near_surface_series",
        "dimensions": {"time": "year", "lat": "latitude"},
        "time_range": [2000, 2001],
        "spatial_range": {"lat": [10, 20]},
        "reduce_dims": ["latitude"],
    }
    expected = (
        dataset["near_surface_series"]
        .sel(year=slice(2000, 2001), latitude=slice(10, 20))
        .mean(dim="latitude", keep_attrs=True)
    )

    first = client.post(
        f"/api/v1/datasets/{dataset_id}/variable-data",
        json=payload,
    )
    assert first.status_code == 200
    body = first.json()
    assert body["variable"] == "near_surface_series"
    assert body["dimensions"] == {"time": "year", "lat": "latitude"}
    assert body["dims"] == ["year"]
    assert body["shape"] == [2]
    assert body["coordinates"] == {"year": [2000, 2001]}
    assert body["year"] == [2000, 2001]
    assert body["time"] == [2000, 2001]
    np.testing.assert_allclose(body["values"], expected.values)
    assert body["units"] == "K"
    assert body["long_name"] == "Zonal mean series"
    assert body["cache_hit"] is False

    second = client.post(
        f"/api/v1/datasets/{dataset_id}/variable-data",
        json=payload,
    )
    assert second.status_code == 200
    assert second.json()["cache_hit"] is True
    assert second.json()["values"] == body["values"]
    derived_dir = store.output_dir / dataset_id / "derived"
    reduced_entries = list(derived_dir.glob("variable_data_*"))
    assert len(reduced_entries) == 1

    # 不传 reduce_dims 时返回二维切片及对应坐标
    two_dimensional = {
        "variable": "near_surface_series",
        "dimensions": {"time": "year", "lat": "latitude"},
        "time_range": [2001, 2002],
        "spatial_range": {"lat": [10, 20]},
    }
    expected_2d = dataset["near_surface_series"].sel(
        year=slice(2001, 2002), latitude=slice(10, 20)
    )
    response_2d = client.post(
        f"/api/v1/datasets/{dataset_id}/variable-data",
        json=two_dimensional,
    )
    assert response_2d.status_code == 200
    body_2d = response_2d.json()
    assert body_2d["dims"] == ["year", "latitude"]
    assert body_2d["shape"] == [2, 2]
    assert body_2d["coordinates"] == {
        "year": [2001, 2002],
        "latitude": [10.0, 20.0],
    }
    assert body_2d["year"] == [2001, 2002]
    assert body_2d["latitude"] == [10.0, 20.0]
    assert body_2d["time"] == [2001, 2002]
    assert body_2d["lat"] == [10.0, 20.0]
    np.testing.assert_allclose(body_2d["values"], expected_2d.values)

    # 纯切片不写派生缓存，重复请求也不命中
    response_2d_again = client.post(
        f"/api/v1/datasets/{dataset_id}/variable-data",
        json=two_dimensional,
    )
    assert response_2d_again.status_code == 200
    assert response_2d_again.json()["cache_hit"] is False
    assert list(derived_dir.glob("variable_data_*")) == reduced_entries


def test_variable_data_rejects_dimension_not_in_selected_variable(
    client: TestClient,
    uploaded: tuple[str, xr.Dataset],
) -> None:
    """
    验证维度映射中出现所选变量不存在的维度时返回明确错误。

    对仅有 year 与 latitude 维度的 near_surface_series 请求映射 longitude，
    通过 _assert_error 断言返回 INVALID_DIMENSION_MAPPING 且字段为
    dimensions.lon，并检查错误详情中的 available_dimensions 恰为 year 与
    latitude，便于定位无效映射。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = client.post(
        f"/api/v1/datasets/{dataset_id}/variable-data",
        json={
            "variable": "near_surface_series",
            "dimensions": {
                "time": "year",
                "lat": "latitude",
                "lon": "longitude",
            },
        },
    )
    _assert_error(
        response,
        code="INVALID_DIMENSION_MAPPING",
        field="dimensions.lon",
    )
    assert response.json()["error"]["details"]["available_dimensions"] == [
        "year",
        "latitude",
    ]


def test_variable_data_json_safe_values_and_datetime_iso_range(
    client: TestClient,
    uploaded: tuple[str, xr.Dataset],
    store: DatasetStore,
) -> None:
    """
    验证非有限值的 JSON 安全转换与 datetime 维度的 ISO 时间范围。

    含 NaN/Inf 的 quality 变量应转成 [1.0, None, None]，响应文本不得出现 NaN 或
    Infinity，且重复请求仍是纯切片、不生成 variable_data_ 派生缓存；随后以 ISO
    字符串范围请求 datetime_temperature 的 climatology，核对时间步数、与手工均值
    一致的场值和经纬度坐标，并确认 regional-mean 的时间序列以 ISO 字符串返回。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。
        store (DatasetStore): 使用临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded

    quality = client.post(
        f"/api/v1/datasets/{dataset_id}/variable-data",
        json={
            "variable": "quality",
            "dimensions": {"time": "year"},
        },
    )
    assert quality.status_code == 200
    quality_body = quality.json()
    assert quality_body["values"] == [1.0, None, None]
    assert quality_body["dims"] == ["year"]
    assert quality_body["coordinates"] == {"year": [2000, 2001, 2002]}
    assert "NaN" not in quality.text
    assert "Infinity" not in quality.text

    second_quality = client.post(
        f"/api/v1/datasets/{dataset_id}/variable-data",
        json={
            "variable": "quality",
            "dimensions": {"time": "year"},
        },
    )
    assert second_quality.status_code == 200
    assert second_quality.json()["cache_hit"] is False
    assert second_quality.json()["values"] == [1.0, None, None]
    derived_dir = store.output_dir / dataset_id / "derived"
    assert (not list(derived_dir.glob("variable_data_*"))) if derived_dir.exists() else True

    datetime_payload = {
        "variable": "datetime_temperature",
        "dimensions": {"time": "when", "lat": "y", "lon": "x"},
        "time_range": ["2000-01-01", "2000-12-31"],
    }
    datetime_response = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=datetime_payload,
    )
    assert datetime_response.status_code == 200
    expected = (
        dataset["datetime_temperature"]
        .sel(when=slice("2000-01-01", "2000-12-31"))
        .mean(dim="when", keep_attrs=True)
        .transpose("y", "x")
    )
    assert datetime_response.json()["time_count"] == 2
    np.testing.assert_allclose(datetime_response.json()["values"], expected.values)
    assert datetime_response.json()["lat"] == [5.0, 6.0]
    assert datetime_response.json()["lon"] == [1.0, 2.0]

    datetime_series = client.post(
        f"/api/v1/datasets/{dataset_id}/regional-mean",
        json={
            "variable": "datetime_temperature",
            "dimensions": {"time": "when", "lat": "y", "lon": "x"},
            "time_range": ["2000-01-01", "2000-12-31"],
        },
    )
    assert datetime_series.status_code == 200
    assert datetime_series.json()["time"] == [
        "2000-01-01T00:00:00",
        "2000-07-01T00:00:00",
    ]


def test_range_selection_sorts_descending_and_unsorted_coordinates(
    client: TestClient,
    store: DatasetStore,
    tmp_path: Path,
) -> None:
    """
    验证乱序或降序坐标在范围选择前被正确排序。

    构造年份、纬度、经度均未按升序排列的数据集，写成 NetCDF 后上传并断言 201；
    以时间范围与空间范围请求 climatology，检查返回的经纬度为升序、时间步数为 2、
    数值与先 sortby 再切片求均值的结果一致，且首次未命中缓存、重复请求命中缓存。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        store (DatasetStore): 使用临时目录的数据集存储夹具。
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。

    Returns:
        None: 无返回值。
    """
    years = np.array([2002, 2000, 2001], dtype=np.int64)
    latitudes = np.array([30.0, 20.0, 10.0])
    longitudes = np.array([120.0, 100.0, 130.0, 110.0])
    values = (
        years[:, None, None]
        + latitudes[None, :, None] * 0.01
        + longitudes[None, None, :] * 0.0001
    )
    dataset = xr.Dataset(
        {"temperature": (("year", "latitude", "longitude"), values, {"units": "K"})},
        coords={
            "year": years,
            "latitude": latitudes,
            "longitude": longitudes,
        },
    )
    path = tmp_path / "unsorted.nc"
    dataset.to_netcdf(path, engine="netcdf4")
    upload = client.post(
        "/api/v1/datasets/upload",
        files={"file": ("unsorted.nc", path.read_bytes(), "application/x-netcdf")},
    )
    assert upload.status_code == 201
    dataset_id = upload.json()["dataset_id"]
    request = {
        "variable": "temperature",
        "dimensions": {"time": "year", "lat": "latitude", "lon": "longitude"},
        "time_range": [2000, 2001],
        "spatial_range": {"lat": [10, 20], "lon": [100, 120]},
    }

    response = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=request,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["lat"] == [10.0, 20.0]
    assert body["lon"] == [100.0, 110.0, 120.0]
    assert body["time_count"] == 2
    expected = (
        dataset.sortby(["year", "latitude", "longitude"])["temperature"]
        .sel(
            year=slice(2000, 2001),
            latitude=slice(10, 20),
            longitude=slice(100, 120),
        )
        .mean(dim="year", keep_attrs=True)
    )
    np.testing.assert_allclose(body["values"], expected.values)
    assert body["cache_hit"] is False

    second = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json=request,
    )
    assert second.status_code == 200
    assert second.json()["cache_hit"] is True


def test_variable_data_intersects_requested_ranges_and_caches_clipped_bounds(client, store, sample_dataset):
    """
    验证请求范围与数据范围求交后缓存键使用裁剪后的边界。

    把经度坐标改为跨越 0/360 边界的值并保存为派生数据集，以超出数据实际范围的
    时间与空间范围请求 variable-data，检查返回坐标被裁剪到有效点、数值与手工
    切片一致；再在 reduce_dims 场景中比较原始超界请求与显式给出裁剪范围的请求，
    断言首次未命中而后者命中同一缓存，且数值等于裁剪切片按 year 求均值。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        store (DatasetStore): 使用临时目录的数据集存储夹具。
        sample_dataset (xr.Dataset): 合成数据集夹具，用于构造特殊经度坐标。

    Returns:
        None: 无返回值。
    """
    dataset = sample_dataset.assign_coords(longitude=[0.0, 280.0, 350.0, 357.5])
    dataset_id = store.save_derived_dataset(dataset, "longitude_boundary.nc").dataset_id
    url = f"/api/v1/datasets/{dataset_id}/variable-data"
    requested = _selection(time_range=[1999, 2001.5], spatial_range={"lat": [-90, 20.5], "lon": [280, 360]})
    response = client.post(url, json=requested)
    assert response.status_code == 200, response.text
    assert response.json()["coordinates"] == {
        "year": [2000, 2001], "latitude": [10.0, 20.0], "longitude": [280.0, 350.0, 357.5],
    }
    expected = dataset.temperature.sel(year=slice(2000, 2001), latitude=slice(10, 20), longitude=slice(280, 357.5))
    np.testing.assert_allclose(response.json()["values"], expected.values)

    first = client.post(url, json={**requested, "reduce_dims": ["year"]})
    effective = _selection(time_range=[2000, 2001.5], spatial_range={"lat": [10, 20.5], "lon": [280, 357.5]})
    second = client.post(url, json={**effective, "reduce_dims": ["year"]})
    assert first.status_code == second.status_code == 200
    assert first.json()["cache_hit"] is False
    assert second.json()["cache_hit"] is True
    np.testing.assert_allclose(second.json()["values"], expected.mean("year").values)


def test_regional_mean_cache_write_handles_irregular_dask_chunks(
    tmp_path: Path,
) -> None:
    """
    验证不规则 dask 分块下区域均值缓存仍能写入并复用。

    在临时目录建立独立 DatasetStore 与固定 ID 的 Zarr 节点，写入按 time=5 分块的
    12 个时间步数据，使 (2, 9) 时间范围截断后末块大于首块；调用
    spatial_analysis.get_regional_mean 两次，首次检查时间序列、与手工计算一致的
    数值、总体均值、两个缓存标记均未命中，并确认 regional_mean 派生目录已生成；
    第二次检查两级缓存命中且结果与首次一致。

    Args:
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。

    Returns:
        None: 无返回值。
    """
    store = DatasetStore(
        tmp_path / "data" / "update",
        tmp_path / "data" / "output",
    )
    dataset_id = "e" * 32
    values = (
        np.arange(12 * 2 * 2, dtype=np.float32).reshape(12, 2, 2) + 1.0
    )
    source = xr.Dataset(
        {
            "temperature": (
                ("time", "lat", "lon"),
                values,
                {"units": "K", "long_name": "Chunked temperature"},
            )
        },
        coords={
            "time": np.arange(12),
            "lat": np.array([10.0, 20.0]),
            "lon": np.array([100.0, 110.0]),
        },
    ).chunk({"time": 5})
    node_dir = store.output_dir / dataset_id
    node = ecl.DataNode(name=dataset_id)
    node.dataset = source
    node.filename = "chunked.nc"
    node.to_zarr(node_dir)

    selection = Selection(
        variable="temperature",
        dimensions={"time": "time", "lat": "lat", "lon": "lon"},
        time_range=(2, 9),
    )
    expected = (
        source["temperature"]
        .sel(time=slice(2, 9))
        .mean(dim=["lat", "lon"])
        .compute()
    )

    first = spatial_analysis.get_regional_mean(store, dataset_id, selection)
    assert first.time == list(range(2, 10))
    np.testing.assert_allclose(first.values, expected.values)
    assert first.cache_hit is False
    assert first.climatology_cache_hit is False
    assert first.overall_mean == pytest.approx(float(expected.mean().values))
    selected = resolve_selection(source, selection, spatial=True)
    cache = DerivedCache(node_dir, selected)
    assert cache.path("regional_mean").is_dir()

    second = spatial_analysis.get_regional_mean(store, dataset_id, selection)
    assert second.cache_hit is True
    assert second.climatology_cache_hit is True
    assert second.values == first.values
    assert second.overall_mean == pytest.approx(first.overall_mean)


def test_datetime_coordinate_accepts_only_iso_strings(
    client: TestClient,
    uploaded: tuple[str, xr.Dataset],
) -> None:
    """
    验证 datetime64 时间坐标拒绝数值形式的时间范围。

    对以 when 为 datetime 时间维的 datetime_temperature 传入 [2000, 2001] 作为
    time_range 请求 climatology，通过 _assert_error 断言返回 INVALID_RANGE 且错误
    字段为 time_range，确保此类坐标只接受 ISO 时间字符串。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = client.post(
        f"/api/v1/datasets/{dataset_id}/climatology",
        json={
            "variable": "datetime_temperature",
            "dimensions": {"time": "when", "lat": "y", "lon": "x"},
            "time_range": [2000, 2001],
        },
    )
    _assert_error(response, code="INVALID_RANGE", field="time_range")


def test_cftime_time_range_works_in_processing() -> None:
    """
    验证 cftime 非标准历法坐标在底层处理函数中可用。

    以 DatetimeNoLeap 时间坐标构造 tas 数据，并用 ISO 字符串时间范围创建
    Selection；先经 resolve_selection 以 spatial=True 解析，再分别调用
    compute_climatology 与 compute_regional_mean，检查气候态场、区域均值序列与前
    两个时间步的手工均值一致，总体均值也匹配序列均值。测试直接针对处理函数，
    不经过 HTTP 接口。

    Args:
        无。

    Returns:
        None: 无返回值。
    """
    times = [
        cftime.DatetimeNoLeap(2000, 1, 1),
        cftime.DatetimeNoLeap(2001, 1, 1),
        cftime.DatetimeNoLeap(2002, 1, 1),
    ]
    values = np.arange(3 * 2 * 2, dtype=np.float64).reshape(3, 2, 2)
    dataset = xr.Dataset(
        {"tas": (("t", "y", "x"), values)},
        coords={"t": times, "y": [1.0, 2.0], "x": [3.0, 4.0]},
    )
    selection = Selection(
        variable="tas",
        dimensions={"time": "t", "lat": "y", "lon": "x"},
        time_range=("2000-01-01", "2001-12-31"),
    )

    selected = resolve_selection(dataset, selection, spatial=True)
    climatology = compute_climatology(selected)
    expected = dataset["tas"].isel(t=[0, 1]).mean(dim="t", keep_attrs=True)
    xr.testing.assert_allclose(climatology, expected)

    series, overall = compute_regional_mean(selected, climatology)
    expected_series = dataset["tas"].isel(t=[0, 1]).mean(dim=["y", "x"])
    xr.testing.assert_allclose(series, expected_series)
    assert overall == pytest.approx(float(expected_series.mean().values))


# ---------------------------------------------------------------------------
# 参数校验错误码
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("endpoint", "payload", "code", "field"),
    [
        (
            "climatology",
            _selection(variable="missing_variable"),
            "VARIABLE_NOT_FOUND",
            "variable",
        ),
        (
            "climatology",
            _selection(variable="latitude"),
            "VARIABLE_NOT_FOUND",
            "variable",
        ),
        (
            "climatology",
            _selection(
                dimensions={
                    "time": "year",
                    "lat": "latitude",
                    "lon": "not_a_dimension",
                }
            ),
            "INVALID_DIMENSION_MAPPING",
            "dimensions.lon",
        ),
        (
            "climatology",
            _selection(
                dimensions={
                    "time": "year",
                    "lat": "year",
                    "lon": "longitude",
                }
            ),
            "INVALID_DIMENSION_MAPPING",
            "dimensions",
        ),
        (
            "climatology",
            _selection(
                dimensions={
                    "time": "year",
                    "lat": "latitude",
                    "lon": "longitude",
                    "depth": "year",
                }
            ),
            "INVALID_DIMENSION_MAPPING",
            "dimensions",
        ),
        (
            "climatology",
            _selection(
                dimensions={"time": "year", "lat": "latitude"}
            ),
            "MISSING_ROLE_DIMENSION",
            "dimensions.lon",
        ),
        (
            "regional-mean",
            _selection(
                dimensions={"time": "year", "lon": "longitude"}
            ),
            "MISSING_ROLE_DIMENSION",
            "dimensions.lat",
        ),
        (
            "variable-data",
            {
                "variable": "temperature",
                "dimensions": {"lat": "latitude", "lon": "longitude"},
                "time_range": [2000, 2001],
            },
            "MISSING_ROLE_DIMENSION",
            "dimensions.time",
        ),
        (
            "variable-data",
            {
                "variable": "near_surface_series",
                "dimensions": {"time": "year"},
                "spatial_range": {"lat": [10, 20]},
            },
            "MISSING_ROLE_DIMENSION",
            "dimensions.lat",
        ),
        (
            "climatology",
            _selection(time_range=[2002, 2000]),
            "INVALID_RANGE",
            "time_range",
        ),
        (
            "climatology",
            _selection(time_range=[1998, 1999]),
            "INVALID_RANGE",
            "time_range",
        ),
        (
            "climatology",
            _selection(time_range=[2000.5, 2000.9]),
            "INVALID_RANGE",
            "time_range",
        ),
        (
            "climatology",
            _selection(spatial_range={"lat": [20, 10]}),
            "INVALID_RANGE",
            "spatial_range.lat",
        ),
        (
            "climatology",
            _selection(spatial_range={"lat": [5, 8]}),
            "INVALID_RANGE",
            "spatial_range.lat",
        ),
        (
            "climatology",
            _selection(spatial_range={"depth": [0, 1]}),
            "INVALID_RANGE",
            "spatial_range",
        ),
        (
            "climatology",
            _selection(time_range=["2000", "2001"]),
            "INVALID_RANGE",
            "time_range",
        ),
        (
            "variable-data",
            {
                "variable": "near_surface_series",
                "dimensions": {"time": "year", "lat": "latitude"},
                "reduce_dims": ["missing_dimension"],
            },
            "INVALID_REDUCE_DIMS",
            "reduce_dims",
        ),
    ],
)
def test_selection_validation_errors(
    client: TestClient,
    uploaded: tuple[str, xr.Dataset],
    endpoint: str,
    payload: dict,
    code: str,
    field: str,
) -> None:
    """
    参数化验证选择参数各类校验错误码与错误详情。

    由 parametrize 提供 endpoint、请求体、期望错误码和字段，覆盖不存在的变量、
    维度映射无效或缺失角色、时间与空间范围非法、reduce_dims 无效等情形；先统一
    断言 422 及 error.code、error.details.field，再按错误码检查
    available_variables、available_dimensions、required_roles、available_range
    或 invalid_keys、invalid_dimensions 等详情字段是否符合约定。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。
        endpoint (str): 参数化给出的接口路径后缀。
        payload (dict): 参数化给出的请求体。
        code (str): 参数化给出的期望错误码。
        field (str): 参数化给出的期望错误字段名。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    response = client.post(
        f"/api/v1/datasets/{dataset_id}/{endpoint}",
        json=payload,
    )
    _assert_error(response, code=code, field=field)
    details = response.json()["error"]["details"]
    if code == "VARIABLE_NOT_FOUND":
        assert "available_variables" in details
        assert "temperature" in details["available_variables"]
    elif code == "INVALID_DIMENSION_MAPPING":
        assert "available_dimensions" in details
    elif code == "MISSING_ROLE_DIMENSION":
        assert "required_roles" in details
        assert "available_dimensions" in details
    elif code == "INVALID_RANGE":
        if "spatial_range" not in field:
            assert "available_range" in details or "invalid_keys" in details
    elif code == "INVALID_REDUCE_DIMS":
        assert details["invalid_dimensions"] == ["missing_dimension"]


def test_nonexistent_dataset_returns_404(
    client: TestClient,
) -> None:
    """
    验证不存在或格式非法的数据集 ID 均返回 404。

    对全零的 32 位 ID 与 not-a-uuid 分别请求 climatology，断言两次响应状态码为
    404 且 error.code 均为 DATASET_NOT_FOUND，避免非法 ID 泄漏成其他错误类型。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。

    Returns:
        None: 无返回值。
    """
    response = client.post(
        f"/api/v1/datasets/{'0' * 32}/climatology",
        json=_selection(),
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"

    invalid_id = client.post(
        "/api/v1/datasets/not-a-uuid/climatology",
        json=_selection(),
    )
    assert invalid_id.status_code == 404
    assert invalid_id.json()["error"]["code"] == "DATASET_NOT_FOUND"


# ---------------------------------------------------------------------------
# 并发与缓存完整性
# ---------------------------------------------------------------------------


def test_concurrent_identical_climatology_requests_share_cache(
    client: TestClient,
    uploaded: tuple[str, xr.Dataset],
    store: DatasetStore,
) -> None:
    """
    验证并发的相同气候态请求只写一次缓存。

    先通过数据集详情接口让可跨线程共享的 DataNode 就绪，再用 4 个工作线程同时
    调用 spatial_analysis.get_climatology；断言所有结果共享同一 cache_key 与数值，
    恰好 1 次未命中、3 次命中缓存，最后核对根节点文件名与数据集一致且对应派生
    目录中的 metadata.json 已落盘。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。
        store (DatasetStore): 使用临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, dataset = uploaded
    selection = Selection(variable="temperature", dimensions=TEMPERATURE_DIMS)

    # 先让缓存可被独立线程共享的 DataNode 就绪
    response = client.get(f"/api/v1/datasets/{dataset_id}")
    assert response.status_code == 200

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(
            executor.map(
                lambda _: spatial_analysis.get_climatology(
                    store, dataset_id, selection
                ),
                range(4),
            )
        )

    assert all(result.cache_key == results[0].cache_key for result in results)
    assert all(result.values == results[0].values for result in results)
    assert sum(not result.cache_hit for result in results) == 1
    assert sum(result.cache_hit for result in results) == 3

    node = ecl.open_datanode(str(store.output_dir / dataset_id))
    try:
        assert node["filename"] == "sample_spatial.nc"
        assert node["dataset"].equals(dataset)
    finally:
        node["dataset"].close()
    entry_dir = (
        store.output_dir / dataset_id / "derived" / f"climatology_{results[0].cache_key}"
    )
    assert (entry_dir / "metadata.json").is_file()


def _upload_cube(client, tmp_path, times, values):
    """
    上传单格点、多时间步的最小真实 NetCDF 数据集。

    按 TEMPERATURE_DIMS 中的维度顺序把 values 扩展成 (year, latitude, longitude)
    形状的三维数组，时间坐标取 times，空间仅保留一个纬度 1.0 与一个经度 2.0；
    以 netcdf4 引擎写入临时目录的 cube.nc 后上传，断言返回 201 并给出数据集 ID，
    供时间坐标相关的多个测试复用。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。
        times (object): 时间坐标序列，可为整数年份、datetime64 字符串或 cftime 日期。
        values (object): 与各时间步一一对应的单格点标量值序列。

    Returns:
        str: 上传成功后接口返回的数据集 ID。
    """
    dataset = xr.Dataset(
        {"temperature": (tuple(TEMPERATURE_DIMS.values()), np.array(values)[:, None, None])},
        coords={"year": times, "latitude": [1.0], "longitude": [2.0]},
    )
    path = tmp_path / "cube.nc"
    dataset.to_netcdf(path, engine="netcdf4")
    response = client.post(
        "/api/v1/datasets/upload", files={"file": (path.name, path.read_bytes())}
    )
    assert response.status_code == 201
    return response.json()["dataset_id"]


def test_nanosecond_ranges_do_not_share_cached_values(client, tmp_path):
    """
    验证纳秒级时间范围各自拥有独立缓存且不被截断混淆。

    用相差 1 纳秒的两个 ISO 时间字符串构造时间坐标并上传，逐个以单点时间范围
    请求 climatology，断言返回相应的值、首次未命中缓存、重复请求命中缓存，且两
    个 cache_key 互不相同；最后检查 regional-mean 的时间序列仍返回原始纳秒字符串。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。

    Returns:
        None: 无返回值。
    """
    times = ["2000-01-01T00:00:00.000000001", "2000-01-01T00:00:00.000000002"]
    dataset_id = _upload_cube(client, tmp_path, np.array(times, dtype="datetime64[ns]"), [1, 2])
    path = f"/api/v1/datasets/{dataset_id}"
    keys = set()
    for expected, timestamp in enumerate(times, 1):
        payload = _selection(time_range=[timestamp, timestamp])
        result = client.post(f"{path}/climatology", json=payload).json()
        assert result["values"] == [[expected]]
        assert not result["cache_hit"]
        keys.add(result["cache_key"])
        assert client.post(f"{path}/climatology", json=payload).json()["cache_hit"]
    assert len(keys) == 2
    assert client.post(f"{path}/regional-mean", json=_selection()).json()["time"] == times


def test_non_gregorian_range_uses_dataset_calendar(client, tmp_path):
    """
    验证非公历历法的合法日期与越界日期被正确区分。

    以 Datetime360Day 的 2 月 29、30 日构造时间坐标并上传，请求仅含 2000-02-30
    的 regional-mean，断言返回对应数值与 ISO 时间字符串；把上界扩展到 3 月的请求
    应裁剪到同一结果并命中缓存，而非公历中不存在的 2000-02-31 则通过
    _assert_error 校验为 INVALID_RANGE 且字段为 time_range。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。

    Returns:
        None: 无返回值。
    """
    dates = [cftime.Datetime360Day(2000, 2, day) for day in [29, 30]]
    dataset_id = _upload_cube(client, tmp_path, dates, [1, 2])
    url = f"/api/v1/datasets/{dataset_id}/regional-mean"
    result = client.post(url, json=_selection(time_range=["2000-02-30"] * 2))
    assert result.status_code == 200
    assert result.json()["values"] == [2.0]
    assert result.json()["time"] == ["2000-02-30T00:00:00"]
    clipped = client.post(url, json=_selection(time_range=["2000-02-30", "2000-03-02"]))
    assert clipped.status_code == 200, clipped.text
    assert clipped.json()["time"] == result.json()["time"]
    assert clipped.json()["cache_hit"] is True
    invalid = client.post(url, json=_selection(time_range=["2000-02-31"] * 2))
    _assert_error(invalid, code="INVALID_RANGE", field="time_range")


def test_string_data_can_be_sliced_but_not_averaged(client, tmp_path):
    """
    验证字符串变量允许切片但拒绝任何求均值运算。

    上传时间步为 A、B 的字符串立方体，以 include_aliases=false 请求
    variable-data，检查嵌套数值、year 坐标以及响应中不含 time/year 别名；随后
    遍历 climatology、regional-mean 和带 reduce_dims 的 variable-data，断言均返回
    UNSUPPORTED_VARIABLE_TYPE 且错误字段为 variable。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。

    Returns:
        None: 无返回值。
    """
    dataset_id = _upload_cube(client, tmp_path, [2000, 2001], ["A", "B"])
    path = f"/api/v1/datasets/{dataset_id}"
    response = client.post(f"{path}/variable-data?include_aliases=false", json=_selection())
    assert response.json()["values"] == [[["A"]], [["B"]]]
    assert response.json()["coordinates"]["year"] == [2000, 2001]
    assert "time" not in response.json() and "year" not in response.json()
    for endpoint in ("climatology", "regional-mean", "variable-data"):
        payload = _selection()
        if endpoint == "variable-data":
            payload["reduce_dims"] = ["year"]
        result = client.post(f"{path}/{endpoint}", json=payload)
        _assert_error(result, code="UNSUPPORTED_VARIABLE_TYPE", field="variable")


@pytest.mark.parametrize(
    "bounds",
    [
        {"time_range": [False, True]},
        {"spatial_range": {"lat": [False, True]}},
        {"spatial_range": {"lon": ["100", "110"]}},
    ],
)
def test_range_types_are_checked_before_opening_dataset(client, bounds):
    """
    参数化验证范围参数的类型校验先于数据集打开。

    由 parametrize 给出含布尔值或字符串等非法范围类型的覆盖项，对不存在的全零
    ID 请求 variable-data；断言返回 VALIDATION_ERROR 而非 DATASET_NOT_FOUND，
    说明请求体类型在进入数据集读取逻辑之前已被拒绝。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        bounds (dict): 参数化给出的非法范围覆盖项字典。

    Returns:
        None: 无返回值。
    """
    response = client.post(
        f"/api/v1/datasets/{'0' * 32}/variable-data", json=_selection(**bounds)
    )
    _assert_error(response, code="VALIDATION_ERROR")


def test_result_limit_applies_after_selection_and_reduction(client, uploaded, monkeypatch):
    """
    验证结果数量上限在切片与降维之后才生效。

    通过 monkeypatch 把 app_config.max_result_values 调为 3，检查 variable-data 与
    climatology 分别以 36 和 12 的计数返回 RESULT_TOO_LARGE；随后在 reduce_dims
    中消去经纬度轴使 variable-data 的 shape 变为 [3]，并确认 regional-mean 仍可
    正常返回 200，说明限制针对最终输出而非原始数据规模。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。
        monkeypatch (pytest.MonkeyPatch): 用于临时修改应用配置的 pytest 夹具。

    Returns:
        None: 无返回值。
    """
    from config.app_config import app_config

    dataset_id, _ = uploaded
    monkeypatch.setattr(app_config, "max_result_values", 3)
    path = f"/api/v1/datasets/{dataset_id}"
    for operation, count in [("variable-data", 36), ("climatology", 12)]:
        response = client.post(f"{path}/{operation}", json=_selection())
        _assert_error(response, code="RESULT_TOO_LARGE")
        assert response.json()["error"]["details"]["count"] == count
    payload = _selection(reduce_dims=["latitude", "longitude"])
    assert client.post(f"{path}/variable-data", json=payload).json()["shape"] == [3]
    assert client.post(f"{path}/regional-mean", json=_selection()).status_code == 200


def test_cached_series_opens_source_and_series_only(client, uploaded, monkeypatch):
    """
    验证命中区域均值缓存时只打开源节点与序列节点。

    首次请求 regional-mean 预热缓存，再用 monkeypatch 替换 ecl.open_datanode 为
    记录路径名的包装函数；第二次请求断言两个缓存标记均为命中，且恰好打开 2 次
    节点：先是数据集 ID 对应的源节点，再是 regional_mean_ 前缀的派生序列节点。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        uploaded (tuple[str, xr.Dataset]): 已上传数据集 ID 与解码后数据集夹具。
        monkeypatch (pytest.MonkeyPatch): 用于替换 ecl.open_datanode 的 pytest 夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _ = uploaded
    url = f"/api/v1/datasets/{dataset_id}/regional-mean"
    assert client.post(url, json=_selection()).status_code == 200
    opened = []
    original = ecl.open_datanode

    def record_open(path):
        """
        记录被打开的 DataNode 路径名并委托给原函数。

        在 monkeypatch 替换期间把 path 的末段名称追加到外层 opened 列表，用于
        断言缓存命中场景的节点打开顺序，然后调用闭包中保存的原始 open_datanode。

        Args:
            path (str): 要打开的 DataNode 目录路径。

        Returns:
            object: 原始 open_datanode 返回的节点对象。
        """
        opened.append(Path(path).name)
        return original(path)

    monkeypatch.setattr(ecl, "open_datanode", record_open)
    result = client.post(url, json=_selection()).json()
    assert result["cache_hit"] and result["climatology_cache_hit"]
    assert len(opened) == 2
    assert opened[0] == dataset_id
    assert opened[1].startswith("regional_mean_")


def test_distinct_datasets_can_be_open_at_the_same_time(store, sample_netcdf):
    """
    验证两个不同数据集节点可被并发打开。

    把同一 NetCDF 文件通过 store.save_upload 保存两次得到不同 ID，并用 Barrier(2)
    让两个线程在各自上下文管理器内同时持有打开的数据集；在 ThreadPoolExecutor
    中执行嵌套 read，断言两个结果都读到 year 维度长度为 3，且屏障超时为 5 秒。

    Args:
        store (DatasetStore): 使用临时目录的数据集存储夹具。
        sample_netcdf (Path): 用于重复上传的 NetCDF 文件路径夹具。

    Returns:
        None: 无返回值。
    """
    from threading import Barrier

    ids = []
    for _ in range(2):
        with sample_netcdf.open("rb") as source:
            item = store.save_upload(source, sample_netcdf.name)
        ids.append(item.dataset_id)

    both_open = Barrier(2, timeout=5)

    def read(dataset_id):
        """
        在屏障处并发持有数据集并返回 year 维度长度。

        通过 store.open_dataset 的上下文管理器打开指定数据集，先在外层屏障等待
        另一个线程也完成打开，再读取 dataset.sizes["year"] 供执行器汇总比较。

        Args:
            dataset_id (str): 要打开的数据集 ID。

        Returns:
            int: 打开的数据集 year 维度长度。
        """
        with store.open_dataset(dataset_id) as opened:
            both_open.wait()
            return opened.dataset.sizes["year"]

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert list(executor.map(read, ids)) == [3, 3]


def test_overall_mean_weights_grid_cells_equally_with_missing_data(client, tmp_path):
    """
    验证含缺测格点时总体均值按有效格点等权计算。

    构造两个时间步、一个纬度和两个经度，其中第二个时间步的第二个经度为 NaN，
    写入 NetCDF 并上传；请求 regional-mean 后断言逐时间均值为 [5.0, 0.0]，总体
    均值为 5.0，即缺测值不拉低均值且不额外加权。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。

    Returns:
        None: 无返回值。
    """
    data = xr.Dataset(
        {"temperature": (tuple(TEMPERATURE_DIMS.values()), [[[0.0, 10.0]], [[0.0, np.nan]]])},
        coords={"year": [2000, 2001], "latitude": [1.0], "longitude": [2.0, 3.0]},
    )
    path = tmp_path / "missing.nc"
    data.to_netcdf(path, engine="netcdf4")
    uploaded = client.post(
        "/api/v1/datasets/upload", files={"file": (path.name, path.read_bytes())}
    )
    url = f"/api/v1/datasets/{uploaded.json()['dataset_id']}/regional-mean"
    result = client.post(url, json=_selection()).json()
    assert result["values"] == [5.0, 0.0]
    assert result["overall_mean"] == 5.0


@pytest.mark.parametrize(
    "bound",
    [
        "0001-01-01T00:00:00.000000001",  # 直接用 NumPy 解析会溢出到 1754 年
        "2000-01-01T00:00:00.0000000001",
        "today",
    ],
)
def test_reject_lossy_or_relative_dates(bound):
    """
    参数化验证有损或相对时间字符串在解析阶段被拒绝。

    以 datetime64[s] 时间坐标构造最小数据集，用 parametrize 给出的边界
    （纳秒溢出、超精度小数秒或 today 等相对日期）设置 Selection.time_range；
    断言 resolve_selection 抛出 ApiError，且 details 中的 reason 为
    invalid_iso_time_string。

    Args:
        bound (str): 参数化给出的可疑 ISO 时间字符串边界。

    Returns:
        None: 无返回值。
    """
    dates = np.array(["1000-01-01", "2100-01-01"], dtype="datetime64[s]")
    dataset = xr.Dataset({"v": ("t", [1, 2])}, coords={"t": dates})
    request = Selection(variable="v", dimensions={"time": "t"}, time_range=(bound, bound))
    with pytest.raises(ApiError) as error:
        resolve_selection(dataset, request)
    assert error.value.details["reason"] == "invalid_iso_time_string"


def test_bce_360day_range_with_utc_offset():
    """
    验证公元前 360 天历日期与 UTC 偏移的时间范围解析。

    以 Datetime360Day(-100, 2, 30) 与 (-100, 3, 1) 构造时间坐标，Selection 的
    时间上下界分别带 +01:00 时区偏移和不带偏移；调用 resolve_selection 后断言
    结果数据值列表为 [1]，即偏移被换算后只选中第一个时间步。

    Args:
        无。

    Returns:
        None: 无返回值。
    """
    dates = [cftime.Datetime360Day(-100, 2, 30), cftime.Datetime360Day(-100, 3, 1)]
    dataset = xr.Dataset({"v": ("t", [1, 2])}, coords={"t": dates})
    request = Selection(
        variable="v",
        dimensions={"time": "t"},
        time_range=("-0100-02-30T01:00:00+01:00", "-0100-02-30T12:00:00"),
    )
    assert resolve_selection(dataset, request).data.values.tolist() == [1]


def test_missing_output_coordinate_is_rejected_before_cache_write(client, tmp_path, store):
    """
    验证输出坐标缺失在写缓存之前被拒绝，且全降维仍可缓存标量。

    上传 x 维无坐标标签的数据集后，仅按 t 降维请求 variable-data，断言返回
    MISSING_COORDINATE 且字段为 coordinates，并确认 derived 目录尚未创建；随后
    按 t 与 x 全部降维得到标量，循环检查首次未命中、再次命中缓存，且 dims 为空、
    数值为 1.5。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        tmp_path (Path): pytest 为当前测试创建的临时目录路径。
        store (DatasetStore): 使用临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    dataset = xr.Dataset({"v": (("t", "x"), [[1.0, 2.0]])}, coords={"t": [0]})
    path = tmp_path / "unlabelled.nc"
    dataset.to_netcdf(path)
    result = client.post(
        "/api/v1/datasets/upload", files={"file": (path.name, path.read_bytes())}
    )
    dataset_id = result.json()["dataset_id"]
    url = f"/api/v1/datasets/{dataset_id}/variable-data"
    response = client.post(url, json={"variable": "v", "reduce_dims": ["t"]})
    _assert_error(response, code="MISSING_COORDINATE", field="coordinates")
    assert not (store.output_dir / dataset_id / "derived").exists()
    # 被降维的轴无需输出坐标，全部降维得到标量。
    for hit in [False, True]:
        scalar = client.post(url, json={"variable": "v", "reduce_dims": ["t", "x"]}).json()
        assert scalar["cache_hit"] is hit
        assert scalar["dims"] == []
        assert scalar["values"] == 1.5
