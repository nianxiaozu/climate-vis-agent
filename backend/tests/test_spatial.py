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
    """合成真实 NetCDF 数据集；实际维度名刻意使用 year/latitude/longitude。

    另含 datetime64 时间维度、二维变量、1D 变量与含 NaN/Inf 的变量，用于覆盖
    非默认维度名、ISO 时间范围、reduce_dims 与 JSON 安全转换。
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
    path = tmp_path / "sample_spatial.nc"
    sample_dataset.to_netcdf(path, engine="netcdf4")
    return path


@pytest.fixture
def uploaded(
    client: TestClient,
    sample_netcdf: Path,
) -> tuple[str, xr.Dataset]:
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
    payload = {
        "variable": "temperature",
        "dimensions": TEMPERATURE_DIMS,
    }
    payload.update(overrides)
    return payload


def _assert_error(response, *, code: str, field: str | None = None) -> None:
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    if field is not None:
        assert body["error"]["details"]["field"] == field


def test_spatial_field_methods_use_pointwise_statistics(client, store):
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
    """时间范围截断 dask 分块后末块大于首块，派生 Zarr 写入仍须成功。"""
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
    """用单格点、多个时间步构造最小的真实 NetCDF 文件。"""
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
    response = client.post(
        f"/api/v1/datasets/{'0' * 32}/variable-data", json=_selection(**bounds)
    )
    _assert_error(response, code="VALIDATION_ERROR")


def test_result_limit_applies_after_selection_and_reduction(client, uploaded, monkeypatch):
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
    dataset_id, _ = uploaded
    url = f"/api/v1/datasets/{dataset_id}/regional-mean"
    assert client.post(url, json=_selection()).status_code == 200
    opened = []
    original = ecl.open_datanode

    def record_open(path):
        opened.append(Path(path).name)
        return original(path)

    monkeypatch.setattr(ecl, "open_datanode", record_open)
    result = client.post(url, json=_selection()).json()
    assert result["cache_hit"] and result["climatology_cache_hit"]
    assert len(opened) == 2
    assert opened[0] == dataset_id
    assert opened[1].startswith("regional_mean_")


def test_distinct_datasets_can_be_open_at_the_same_time(store, sample_netcdf):
    from threading import Barrier

    ids = []
    for _ in range(2):
        with sample_netcdf.open("rb") as source:
            item = store.save_upload(source, sample_netcdf.name)
        ids.append(item.dataset_id)

    both_open = Barrier(2, timeout=5)

    def read(dataset_id):
        with store.open_dataset(dataset_id) as opened:
            both_open.wait()
            return opened.dataset.sizes["year"]

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert list(executor.map(read, ids)) == [3, 3]


def test_overall_mean_weights_grid_cells_equally_with_missing_data(client, tmp_path):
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
    dates = np.array(["1000-01-01", "2100-01-01"], dtype="datetime64[s]")
    dataset = xr.Dataset({"v": ("t", [1, 2])}, coords={"t": dates})
    request = Selection(variable="v", dimensions={"time": "t"}, time_range=(bound, bound))
    with pytest.raises(ApiError) as error:
        resolve_selection(dataset, request)
    assert error.value.details["reason"] == "invalid_iso_time_string"


def test_bce_360day_range_with_utc_offset():
    dates = [cftime.Datetime360Day(-100, 2, 30), cftime.Datetime360Day(-100, 3, 1)]
    dataset = xr.Dataset({"v": ("t", [1, 2])}, coords={"t": dates})
    request = Selection(
        variable="v",
        dimensions={"time": "t"},
        time_range=("-0100-02-30T01:00:00+01:00", "-0100-02-30T12:00:00"),
    )
    assert resolve_selection(dataset, request).data.values.tolist() == [1]


def test_missing_output_coordinate_is_rejected_before_cache_write(client, tmp_path, store):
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
