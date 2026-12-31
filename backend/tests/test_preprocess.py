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
    """合成含一维线性/噪声序列与月度季节序列的 NetCDF。"""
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
    return client.post(
        f"/api/v1/datasets/{dataset_id}/preprocess",
        json={
            "selection": {"variable": variable, "dimensions": dimensions},
            "operations": operations,
        },
    )


def _assert_error(response, *, code: str) -> None:
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == code
    assert body["error"]["message"]


def test_detrend_matches_manual(client, uploaded):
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
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS, [{"op": "not_an_op", "params": {}}]
    )
    _assert_error(response, code="UNKNOWN_OPERATION")
    assert "available_operations" in response.json()["error"]["details"]


def test_invalid_dimension_rejected(client, uploaded):
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS,
        [{"op": "detrend", "params": {"dim": "not_a_dim"}}],
    )
    _assert_error(response, code="INVALID_PREPROCESS_PARAMS")


@pytest.mark.parametrize("params", [{}, {"dim": "year", "degree": 1}])
def test_entire_pipeline_is_validated_before_opening_dataset(client, uploaded, store, monkeypatch, params):
    dataset_id, _ = uploaded

    def unexpected_open(*_args):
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
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS,
        [{"op": "standardize", "params": {"dim": "year", "method": method, **extra_params}}],
    )
    assert response.status_code == 200
    np.testing.assert_allclose(response.json()["values"], expected, atol=1e-6)
    assert response.json()["units"] == "1"


def test_standardize_invalid_method_rejected(client, uploaded):
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS,
        [{"op": "standardize", "params": {"dim": "year", "method": "bogus"}}],
    )
    _assert_error(response, code="INVALID_PREPROCESS_PARAMS")


def test_filter_butter_lowpass_preserves_units(client, uploaded):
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
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "gappy", SERIES_DIMS,
        [{"op": "interp", "params": {"dim": "year"}}],
    )
    assert response.status_code == 200
    assert response.json()["values"] == [1.0, 3.0, 5.0, 7.0, 9.0]


def test_interp_completes_missing_coordinates_in_preview_and_saved_dataset(client, uploaded):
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
    dataset_id, _ = uploaded
    response = _preprocess(client, dataset_id, "missing_rows", {"time": "gap_year"}, [
        {"op": "interp", "params": {"dim": "gap_year", "coordinate_step": step}},
    ])
    _assert_error(response, code="INVALID_PREPROCESS_PARAMS")


def test_interp_preserves_observed_floating_coordinates():
    coordinates = np.array([0.1, 0.2, 0.4], dtype=np.float32)
    data = xr.DataArray([1.0, 2.0, 4.0], dims="time", coords={"time": coordinates})

    result = interp(data, InterpParams(coordinate_step=0.1))

    np.testing.assert_array_equal(result["time"].values[[0, 1, 3]], coordinates)
    np.testing.assert_allclose(result["time"], [0.1, 0.2, 0.3, 0.4])
    np.testing.assert_allclose(result, [1.0, 2.0, 3.0, 4.0])


def test_interp_checks_expanded_shape_before_reindexing(client, uploaded, monkeypatch):
    dataset_id, _ = uploaded
    monkeypatch.setattr(app_config, "max_preprocess_values", 4)

    def unexpected_reindex(*_args, **_kwargs):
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
    dataset_id, _ = uploaded
    response = _preprocess(
        client, dataset_id, "monthly", {"time": "time"},
        [{"op": "filter", "params": {
            "dim": "time", **params,
        }}],
    )
    _assert_error(response, code="INVALID_PREPROCESS_PARAMS")


def test_weighted_mean_matches_manual(client, uploaded):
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
    dataset_id, dataset = uploaded
    response = _preprocess(
        client, dataset_id, "temperature", FIELD_DIMS,
        [{"op": "anomaly", "params": {"dim": "year"}}],
    )
    assert response.status_code == 200
    expected = dataset["temperature"] - dataset["temperature"].mean(dim="year")
    np.testing.assert_allclose(response.json()["values"], expected.values, atol=1e-9)


def test_regrid_returns_missing_values_beyond_source_extent(client, uploaded):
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
    dataset_id, _ = uploaded
    operations = [{"op": "smooth", "params": {"dim": "year", "window": 2}}]
    assert _preprocess(client, dataset_id, "series", SERIES_DIMS, operations).status_code == 200

    monkeypatch.setattr(app_config, "max_result_values", 4)
    load = xr.DataArray.load

    def check_load(data, **kwargs):
        assert data.name != "series", "oversized cached data should not be loaded"
        return load(data, **kwargs)

    monkeypatch.setattr(xr.DataArray, "load", check_load)
    response = _preprocess(client, dataset_id, "series", SERIES_DIMS, operations)
    _assert_error(response, code="RESULT_TOO_LARGE")
    assert response.json()["error"]["details"] == {"count": 5, "limit": 4}


def test_input_work_limit_is_checked_before_loading_values(client, uploaded, monkeypatch):
    dataset_id, _ = uploaded
    monkeypatch.setattr(app_config, "max_preprocess_values", 4)
    load = xr.DataArray.load

    def check_load(data, **kwargs):
        assert data.name != "series", "oversized source data should not be loaded"
        return load(data, **kwargs)

    monkeypatch.setattr(xr.DataArray, "load", check_load)
    response = _preprocess(
        client, dataset_id, "series", SERIES_DIMS,
        [{"op": "smooth", "params": {"dim": "year", "window": 2}}],
    )
    _assert_error(response, code="PREPROCESS_TOO_LARGE")


def test_reduction_can_read_more_values_than_response_limit(client, uploaded, monkeypatch):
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
    dataset_id, _ = uploaded
    monkeypatch.setattr(app_config, limit_name, limit)

    def unexpected_interp(*_args, **_kwargs):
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
    response = _preprocess(
        client, "0" * 32, "series", SERIES_DIMS, [{"op": "detrend", "params": {"dim": "year"}}]
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_save_preprocess_as_dataset(client, uploaded):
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
