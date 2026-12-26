"""使用已知周期的真实 NetCDF 验证三条时序分析链路。"""

from pathlib import Path

import numpy as np
import pytest
import xarray as xr
from fastapi.testclient import TestClient

from app.schemas.analysis import PeriodRequest
from app.services.analysis import AnalysisError, get_period
from app.services.dataset_store import DatasetStore
from config.app_config import app_config


@pytest.fixture
def analysis_id(store: DatasetStore) -> str:
    time = 2000 + np.arange(256) * 2
    signal = np.sin(2 * np.pi * (time - time[0]) / 32)
    irregular_time = time[:128] + 0.3 * np.sin(time[:128])
    irregular = np.sin(2 * np.pi * (irregular_time - irregular_time[0]) / 32)
    gapped = signal.copy()
    gapped[40] = np.nan
    missing_edge = signal.copy()
    missing_edge[0] = np.nan
    monthly = xr.date_range(
        "2000-01-01", periods=144, freq="ME", calendar="360_day", use_cftime=True
    )
    data = xr.Dataset(
        {
            "signal": ("year", signal),
            "field": (
                ("year", "lat", "member"),
                np.stack(
                    [
                        signal,
                        2 * signal,
                        np.full_like(signal, np.nan),
                        np.ones_like(signal),
                    ],
                    axis=1,
                ).reshape(256, 2, 2),
            ),
            "irregular": ("age", irregular),
            "gapped": ("year", gapped),
            "missing_edge": ("year", missing_edge),
            "constant": ("year", np.full_like(signal, 0.1)),
            "no_peaks": ("year", np.arange(256.0)),
            "monthly": ("date", np.sin(2 * np.pi * np.arange(144) / 12)),
            "descending": ("backward", signal[::-1]),
        },
        coords={
            "year": ("year", time, {"units": "year"}),
            "age": ("age", irregular_time, {"units": "yr BP"}),
            "backward": ("backward", time[::-1], {"units": "year"}),
            "lat": [-10, 10],
            "date": monthly,
        },
    )
    return store.save_derived_dataset(data, "analysis.nc").dataset_id


def post(
    client: TestClient,
    dataset_id: str,
    tool: str,
    variable: str,
    time: str = "year",
    **opts,
):
    selection = {
        "variable": variable,
        "dimensions": {"time": time},
        **opts.pop("selection", {}),
    }
    return client.post(
        f"/api/v1/datasets/{dataset_id}/analysis/{tool}",
        json={"selection": selection, **opts},
    )


def test_periodogram_uses_time_units_and_reuses_cache(client, analysis_id, store):
    response = post(client, analysis_id, "power-spectrum", "signal")
    assert response.status_code == 200, response.text
    body = response.json()
    assert 1 / body["freq"][np.argmax(body["power"])] == pytest.approx(32)
    # 单边 PSD 在频率上的积分等于信号方差。
    assert sum(body["power"]) * body["freq"][0] == pytest.approx(0.5)
    assert body["time_unit"] == "year"
    assert body["sampling_interval"] == 2
    assert body["significance"] is None
    assert not body["cache_hit"]
    repeated = post(client, analysis_id, "power-spectrum", "signal").json()
    assert repeated == {**body, "cache_hit": True}
    cache = Path(store.output_dir) / analysis_id / "derived"
    assert (
        cache / f"analysis_power_spectrum_{body['cache_key']}" / "result.zarr"
    ).is_dir()


def test_pointwise_spectrum_and_explicit_reduction(client, analysis_id):
    body = post(client, analysis_id, "power-spectrum", "field").json()
    assert body["dims"] == ["lat", "member", "freq"]
    assert body["coordinates"]["member"] == [0, 1]
    assert body["power"][1][0] == [None] * len(body["freq"])
    assert body["power"][1][1] == [None] * len(body["freq"])
    assert np.array(body["power"][0][1]) == pytest.approx(
        4 * np.array(body["power"][0][0])
    )

    rejected = post(client, analysis_id, "period", "field")
    assert rejected.json()["error"]["code"] == "ANALYSIS_REQUIRES_1D"
    response = post(
        client,
        analysis_id,
        "period",
        "field",
        selection={"reduce_dims": ["lat", "member"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["period"] == pytest.approx(32)


def test_redfit_returns_threshold_for_an_uneven_axis(client, analysis_id):
    response = post(
        client, analysis_id, "power-spectrum", "irregular", "age", method="redfit"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    peak = np.argmax(body["power"])
    assert 1 / body["freq"][peak] == pytest.approx(32, rel=0.05)
    assert len(body["freq"]) == len(body["significance"])
    assert body["power"][peak] > body["significance"][peak]
    assert body["time_unit"] == "yr BP"
    assert body["sampling_interval"] is None
    assert post(
        client, analysis_id, "power-spectrum", "irregular", "age", method="redfit"
    ).json()["cache_hit"]


def test_wavelet_preserves_cf_dates_coi_and_scale_order(client, analysis_id):
    response = post(client, analysis_id, "wavelet", "monthly", "date")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["time"][0] == "2000-01-30T00:00:00"
    assert body["sample_count"] == 144
    assert body["time_unit"] == "month"
    assert body["sampling_interval"] == 1
    power = np.array(body["power"])
    peak = np.argmax(power[:, 72])
    assert body["period"][peak] == pytest.approx(12, rel=0.12)
    assert (
        np.shape(body["significance"])
        == power.shape
        == (len(body["period"]), len(body["time"]))
    )
    assert body["significance"][peak][72] > 1
    assert body["coi"][0] < body["period"][peak] < body["coi"][72]
    assert len(body["global_ws"]) == len(body["period"])
    assert len(body["global_signif"]) == len(body["period"])
    assert post(client, analysis_id, "wavelet", "monthly", "date").json() == {
        **body,
        "cache_hit": True,
    }


@pytest.mark.parametrize("method", ["spectral_peak", "autocorrelation"])
def test_recovers_a_known_period_with_analysis_specific_significance(
    client, analysis_id, method
):
    response = post(client, analysis_id, "period", "signal", method=method)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["period"] == pytest.approx(32)
    assert body["method"] == method
    significance = body["significance"]
    assert significance["model"] == "ar1_monte_carlo"
    assert 0 < significance["p_value"] <= 1
    assert significance["simulations"] == 199
    assert (
        post(client, analysis_id, "period", "signal", method=method, seed=5).json()[
            "cache_key"
        ]
        != body["cache_key"]
    )


def test_autocorrelation_without_a_peak_returns_null(client, analysis_id):
    response = post(client, analysis_id, "period", "no_peaks", method="autocorrelation")
    assert response.status_code == 200, response.text
    assert response.json()["period"] is None
    assert response.json()["significance"] is None


def test_direct_service_and_http_share_the_same_result_cache(
    client, analysis_id, store
):
    request = PeriodRequest.model_validate(
        {"selection": {"variable": "signal", "dimensions": {"time": "year"}}}
    )
    result = get_period(store, analysis_id, request)
    assert result.period == pytest.approx(32)
    assert not result.cache_hit

    response = post(client, analysis_id, "period", "signal")
    assert response.status_code == 200, response.text
    assert response.json() == {**result.model_dump(mode="json"), "cache_hit": True}


def test_direct_service_returns_selection_errors_without_http(analysis_id, store):
    request = PeriodRequest.model_validate(
        {"selection": {"variable": "unknown", "dimensions": {"time": "year"}}}
    )
    with pytest.raises(AnalysisError) as caught:
        get_period(store, analysis_id, request)
    assert caught.value.code == "VARIABLE_NOT_FOUND"
    assert caught.value.details["requested"] == "unknown"


def test_validates_sampling_missing_values_and_size(client, analysis_id, monkeypatch):
    for tool in ("power-spectrum", "wavelet", "period"):
        response = post(client, analysis_id, tool, "irregular", "age")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "IRREGULAR_SAMPLING"
    for variable, missing, code in [
        ("gapped", "error", "MISSING_SERIES_VALUES"),
        ("missing_edge", "linear", "MISSING_SERIES_EDGE"),
        ("signal", "drop", "INVALID_MISSING_POLICY"),
        ("constant", "error", "NO_USABLE_SERIES"),
    ]:
        response = post(
            client, analysis_id, "power-spectrum", variable, missing=missing
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == code
    response = post(client, analysis_id, "power-spectrum", "gapped", missing="linear")
    assert response.status_code == 200, response.text
    assert response.json()["sample_count"] == 256
    assert post(client, analysis_id, "period", "descending", "backward").json()[
        "period"
    ] == pytest.approx(32)
    monkeypatch.setattr(app_config, "max_result_values", 64)
    oversized = post(client, analysis_id, "wavelet", "signal")
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "ANALYSIS_RESULT_TOO_LARGE"
