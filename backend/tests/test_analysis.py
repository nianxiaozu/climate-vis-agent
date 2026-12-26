"""使用已知周期的真实 NetCDF 验证三条时序分析链路。"""

from pathlib import Path

import numpy as np
import pytest
import xarray as xr
from fastapi.testclient import TestClient
from scipy.signal import welch
from scipy.stats import chi2

from app.processing.analysis.periodicity import _separated_peaks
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
    missing_edge[:2] = [np.nan, np.inf]
    missing_edge[-3:] = np.nan
    gapped_edge = missing_edge.copy()
    gapped_edge[40] = np.nan
    short = np.full_like(signal, np.nan)
    short[10:17] = signal[10:17]
    wide = missing_edge.copy()
    wide[[4, 250]] = np.nan
    narrow = 2 * signal
    narrow[:4] = narrow[-5:] = np.nan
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
            "gapped_edge": ("year", gapped_edge),
            "short": ("year", short),
            "missing": ("year", np.full_like(signal, np.nan)),
            "pointwise_edges": (("year", "cell"), np.column_stack((wide, narrow, np.full_like(signal, np.nan)))),
            "constant": ("year", np.full_like(signal, 0.1)),
            "no_peaks": ("year", np.arange(256.0)),
            "monthly": ("date", np.sin(2 * np.pi * np.arange(144) / 12)),
            "descending": ("backward", signal[::-1]),
            "descending_edge": ("backward", missing_edge[::-1]),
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
    assert body["time_range"] == [2000, 2510]
    assert body["significance"] is None
    assert body["mctest"] is False
    freq = np.array(body["freq"])
    values = np.sin(2 * np.pi * np.arange(256) / 16)
    rho = np.dot(values[1:], values[:-1]) / np.dot(values, values)
    background = (
        4
        * values.var()
        * (1 - rho**2)
        / (1 + rho**2 - 2 * rho * np.cos(4 * np.pi * freq))
    )
    for level in (90, 95, 99):
        curve = body["thresholds"][str(level)]
        assert curve[:-1] == pytest.approx(
            background[:-1] * chi2.ppf(level / 100, 2) / 2
        )
        assert curve[-1] == pytest.approx(background[-1] / 2 * chi2.ppf(level / 100, 1))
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
    for curve in body["thresholds"].values():
        assert np.shape(curve) == np.shape(body["power"])
        assert curve[1] == body["power"][1]
        assert curve[0][1] == pytest.approx(4 * np.array(curve[0][0]))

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


def test_pointwise_spectrum_uses_shared_bounds_and_handles_internal_gaps_at_their_edges(client, analysis_id):
    response = post(client, analysis_id, "power-spectrum", "pointwise_edges")
    assert response.json()["error"]["code"] == "MISSING_SERIES_VALUES"
    result = post(client, analysis_id, "power-spectrum", "pointwise_edges", missing="linear")
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["time_range"] == [2008, 2500]
    assert body["sample_count"] == 247
    assert body["power"][2] == [None] * len(body["freq"])
    signal = np.sin(2 * np.pi * np.arange(256) / 16)
    signal[4] = (signal[3] + signal[5]) / 2
    signal[250] = (signal[249] + signal[251]) / 2
    freq, power = welch(signal[4:251], fs=0.5, window="boxcar", nperseg=247)
    assert body["freq"] == pytest.approx(freq[1:])
    assert body["power"][0] == pytest.approx(power[1:])


def test_redfit_returns_threshold_for_an_uneven_axis(client, analysis_id):
    response = post(
        client, analysis_id, "power-spectrum", "irregular", "age", method="redfit"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    peak = np.argmax(body["power"])
    assert 1 / body["freq"][peak] == pytest.approx(32, rel=0.05)
    assert len(body["freq"]) == len(body["significance"])
    assert body["thresholds"]["95"] == body["significance"]
    assert set(body["thresholds"]) == {"90", "95", "99"}
    assert body["power"][peak] > body["significance"][peak]
    assert body["time_unit"] == "yr BP"
    assert body["sampling_interval"] is None
    assert post(
        client, analysis_id, "power-spectrum", "irregular", "age", method="redfit"
    ).json()["cache_hit"]


def test_redfit_mc_with_configured_grid(client, analysis_id):
    options = dict(
        method="redfit",
        period_range=[8.5, 50],
        n50=3,
        iwin="hanning",
        ofac=2,
        mctest=True,
        nsim=199,
    )
    response = post(
        client, analysis_id, "power-spectrum", "irregular", "age", **options
    )
    assert response.status_code == 200, response.text
    body = response.json()
    time = 2000 + 2 * np.arange(128)
    offsets = time + 0.3 * np.sin(time)
    assert body["hifac"] == pytest.approx(2 * np.diff(offsets).mean() / 8.5)
    freq = np.array(body["freq"])
    assert np.all((1 / 50 <= freq) & (freq <= 1 / 8.5 + 1e-7))
    assert 1 / freq[np.argmax(body["power"])] == pytest.approx(32, rel=0.12)
    curves = np.array([body["thresholds"][str(level)] for level in (90, 95, 99)])
    assert curves.shape == (3, freq.size)
    assert np.all(np.diff(curves, axis=0) > 0)
    assert body["mctest"] and body["significance"] == body["thresholds"]["95"]


def test_periodogram_mc_uses_window_segments_and_period_range(client, analysis_id):
    options = dict(period_range=[8.5, 64], ofac=2, n50=3, iwin="hanning", nsim=199)
    response = post(
        client, analysis_id, "power-spectrum", "field", **options, mctest=True
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mctest"] and body["hifac"] == pytest.approx(4 / 8.5)
    values = np.sin(2 * np.pi * np.arange(256) / 16)
    freq, power = welch(
        values, fs=0.5, window="hann", nperseg=128, noverlap=64, nfft=256, detrend=False
    )
    keep = (freq >= 1 / 64) & (freq <= 1 / 8.5)
    assert body["freq"] == pytest.approx(freq[keep])
    assert body["power"][0][0] == pytest.approx(power[keep])
    curves = body["thresholds"]
    assert np.all(
        np.diff([curves[str(level)][0][0] for level in (90, 95, 99)], axis=0) > 0
    )
    for curve in curves.values():
        assert curve[0][1] == pytest.approx(4 * np.array(curve[0][0]))
        assert curve[1] == body["power"][1]
    chi = post(
        client, analysis_id, "power-spectrum", "field", **options, mctest=False
    ).json()
    assert chi["cache_key"] != body["cache_key"] and chi["power"] == body["power"]
    assert chi["thresholds"] != curves
    options["nsim"] = 400
    more = post(client, analysis_id, "power-spectrum", "field", **options, mctest=True).json()
    assert more["power"] == body["power"] and more["thresholds"] != curves


def test_spectrum_parameter_limits(client, analysis_id):
    for options in (
        {"period_range": [10, 2]},
        {"ofac": 0},
        {"nsim": 0},
        {"iwin": "other"},
        {"n50": 1000},
        {"hifac": 0},
        {"period_range": [0.25, 0.5]},
    ):
        response = post(client, analysis_id, "power-spectrum", "signal", **options)
        assert response.status_code == 422, (options, response.text)
    limited = post(client, analysis_id, "power-spectrum", "signal", hifac=0.5)
    assert max(limited.json()["freq"]) == pytest.approx(0.125)


def test_wavelet_preserves_cf_dates_coi_and_scale_order(client, analysis_id):
    response = post(client, analysis_id, "wavelet", "monthly", "date")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["time"][0] == "2000-01-30T00:00:00"
    assert body["sample_count"] == 144
    assert body["time_unit"] == "month"
    assert body["sampling_interval"] == 1
    assert body["time_range"] == [body["time"][0], body["time"][-1]]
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


def test_period_comparison_uses_the_target_range_and_keeps_multiple_significant_peaks(client, analysis_id):
    options = {"method": "both", "period_range": [25.5, 70], "significance_level": 0.99}
    response = post(client, analysis_id, "period", "signal", **options)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["method"] == "both"
    assert body["period_range"] == [25.5, 70]
    assert body["significance_level"] == 0.99
    assert [peak["period"] for peak in body["peaks"]["spectral_peak"]] == [32]
    assert [peak["period"] for peak in body["peaks"]["autocorrelation"]] == [32, 64]
    for peaks in body["peaks"].values():
        assert all(0 < peak["p_value"] <= 0.01 for peak in peaks)
    assert post(client, analysis_id, "period", "signal", **options).json() == {**body, "cache_hit": True}

    narrow = post(client, analysis_id, "period", "signal", method="both", period_range=[60, 64])
    assert narrow.status_code == 200, narrow.text
    assert narrow.json()["peaks"]["spectral_peak"] == []
    assert [peak["period"] for peak in narrow.json()["peaks"]["autocorrelation"]] == [64]

    empty = post(client, analysis_id, "period", "signal", method="both", period_range=[1, 2])
    assert empty.status_code == 200, empty.text
    assert empty.json()["peaks"] == {"spectral_peak": [], "autocorrelation": []}
    invalid = post(client, analysis_id, "period", "signal", method="both", period_range=[20, 10])
    assert invalid.status_code == 422


def test_period_peak_spacing_prioritizes_stronger_peaks_and_rejects_equal_spacing():
    periods = np.array([20.5, 29.5, 30.5, 31, 60, 70, 81, 120])
    scores = np.array([12, 9, 7, 6, 2, 4, 3, 13])
    p_values = np.array([0.01, 0.05, 0.02, 0.02, 0.06, 0.01, 0.04, 0.1])
    selected = _separated_peaks(periods, scores, p_values, 0.95, (20, 220))
    assert periods[selected].tolist() == [20.5, 31, 70, 81]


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


@pytest.mark.parametrize("tool", ["power-spectrum", "wavelet", "period"])
def test_trims_contiguous_edges_and_preserves_the_internal_missing_policy(client, analysis_id, tool):
    response = post(client, analysis_id, tool, "missing_edge")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["sample_count"] == 251
    assert body["time_range"] == [2004, 2504]
    if tool == "wavelet":
        assert body["time"] == list(range(2004, 2505, 2))

    invalid = post(client, analysis_id, tool, "gapped_edge")
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "MISSING_SERIES_VALUES"
    interpolated = post(client, analysis_id, tool, "gapped_edge", missing="linear")
    assert interpolated.status_code == 200, interpolated.text
    assert interpolated.json()["sample_count"] == 251
    assert interpolated.json()["time_range"] == body["time_range"]


def test_redfit_drops_internal_gaps_after_trimming_edges(client, analysis_id):
    response = post(client, analysis_id, "power-spectrum", "gapped_edge", method="redfit", missing="drop")
    assert response.status_code == 200, response.text
    assert response.json()["sample_count"] == 250
    assert response.json()["time_range"] == [2004, 2504]
    assert response.json()["sampling_interval"] is None


def test_validates_sampling_missing_values_and_size(client, analysis_id, monkeypatch):
    for tool in ("power-spectrum", "wavelet", "period"):
        response = post(client, analysis_id, tool, "irregular", "age")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "IRREGULAR_SAMPLING"
    for variable, missing, code in [
        ("gapped", "error", "MISSING_SERIES_VALUES"),
        ("signal", "drop", "INVALID_MISSING_POLICY"),
        ("constant", "error", "NO_USABLE_SERIES"),
        ("missing", "error", "NO_USABLE_SERIES"),
        ("short", "error", "INSUFFICIENT_SAMPLES"),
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
    descending = post(client, analysis_id, "period", "descending_edge", "backward")
    assert descending.status_code == 200, descending.text
    assert descending.json()["time_range"] == [2004, 2504]
    monkeypatch.setattr(app_config, "max_result_values", 64)
    oversized = post(client, analysis_id, "wavelet", "signal")
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "ANALYSIS_RESULT_TOO_LARGE"
