import numpy as np
import pytest
import xarray as xr
from scipy import stats


@pytest.fixture
def spatial_data(store):
    index = np.array([2, -1, 0, 4, -3, 5, 1, -2, 4, 0, 1, 5, 6, 1, -2, 3], dtype=float)
    partial = 1 - 3 * index
    partial[6] = np.nan
    cube = np.column_stack([2 * index + 1, partial, np.r_[np.nan, index[:-1]], np.ones(index.size)])
    step = np.repeat([1.0, 6.0], index.size // 2)
    trend = np.column_stack([np.arange(index.size) * 4, step, -step, np.ones(index.size)])
    times = 2000 + 2 * np.arange(index.size)
    units = {"units": "K"}
    ds = xr.Dataset({
        "field": (("year", "latitude", "longitude"), cube.reshape(-1, 2, 2), units),
        "step": (("year", "latitude", "longitude"), trend.reshape(-1, 2, 2), units),
        "map": (("latitude", "longitude"), [[1., 2.], [3., np.nan]], units),
    }, coords={"year": ("year", times, {"units": "year"}), "latitude": [-15, 25], "longitude": [90, 110]})
    reference = xr.Dataset({
        "index": ("age", index[::-1], {"units": "hPa"}),
        "pattern": (("x", "y"), np.array([[2., 4.], [6., 9.]]).T),
    }, coords={"age": ("age", times[::-1], {"units": "year"}), "x": [90, 110], "y": [-15, 25]})
    return (
        store.save_derived_dataset(ds, "spatial.nc").dataset_id,
        store.save_derived_dataset(reference, "reference.nc").dataset_id,
        index,
    )


def request(client, dataset_id, method, variable="field", **options):
    selection = options.pop("selection", {
        "variable": variable, "dimensions": {"time": "year", "lat": "latitude", "lon": "longitude"},
    })
    return client.post(
        f"/api/v1/datasets/{dataset_id}/analysis/spatial",
        json={"method": method, "selection": selection, **options},
    )


def layers(response):
    assert response.status_code == 200, response.text
    return {layer["key"]: layer for layer in response.json()["layers"]}


def test_eof_returns_loadings_coefficients_variance_and_cache(client, spatial_data):
    dataset_id, _, index = spatial_data
    response = request(client, dataset_id, "eof", modes=3)
    mode = layers(response)["eof-1"]
    assert mode["explained_variance_ratio"] == pytest.approx(1)
    assert abs(np.corrcoef(mode["coefficients"], index)[0, 1]) == pytest.approx(1)
    assert mode["values"][0][1] is None
    assert response.json()["time"] == list(range(2000, 2032, 2))
    assert request(client, dataset_id, "eof", modes=3).json() == {**response.json(), "cache_hit": True}


def test_trend_uses_physical_time_mk_significance_and_sequential_break(client, spatial_data):
    dataset_id, _, _ = spatial_data
    result = layers(request(client, dataset_id, "trend", variable="step"))
    assert result["slope"]["values"][0][0] == pytest.approx(2)
    assert result["slope"]["units"] == "K/year"
    assert result["slope"]["significant"] == [[True, True], [True, False]]
    assert result["change"]["values"][0][1] in [8, 9]
    assert result["change"]["values"][1][1] is None


def test_fast_mk_score_matches_easyclimate_with_ties_and_missing():
    from easyclimate.core.mk_test import original_test

    from app.processing.analysis.spatial_statistics import _mk_statistics

    values = np.array([1, 1, np.nan, 2, 3, 1, 3, 4, 4, 5, 3, 6], dtype=float)
    z, _ = _mk_statistics(values, stats.norm.isf(0.025))
    expected = original_test(xr.DataArray(values, dims="time"), dim="time")
    assert z == pytest.approx(expected.z.item())


@pytest.mark.parametrize("method", ["linear-regression", "theil-sen", "correlation", "lag-correlation"])
def test_paired_methods_align_coordinates_across_files(client, spatial_data, method):
    dataset_id, reference_id, _ = spatial_data
    response = request(client, dataset_id, method, reference={
        "dataset_id": reference_id, "selection": {"variable": "index", "dimensions": {"time": "age"}},
    }, lags=[-1, 0, 1])
    result = layers(response)
    assert response.json()["time"] == list(range(2000, 2032, 2))
    if method in {"linear-regression", "theil-sen"}:
        np.testing.assert_allclose(result["slope"]["values"][0], [2, -3])
        assert result["slope"]["units"] == "K/hPa"
        if method == "linear-regression":
            assert result["slope"]["significant"] == [[True, True], [False, False]]
        else:
            assert result["slope"]["significant"] is None
    elif method == "correlation":
        np.testing.assert_allclose(result["corr"]["values"][0], [1, -1])
        assert result["corr"]["significant"][0] == [True, True]
    else:
        assert result["lag-1"]["values"][1][0] == pytest.approx(1)
        assert result["lag-1"]["significant"][1][0]


def test_pattern_correlation_shares_spatial_coordinates_and_masks(client, spatial_data):
    dataset_id, reference_id, _ = spatial_data
    response = request(client, dataset_id, "pattern-correlation", selection={
        "variable": "map", "dimensions": {"lat": "latitude", "lon": "longitude"},
    }, reference={
        "dataset_id": reference_id, "selection": {"variable": "pattern", "dimensions": {"lat": "y", "lon": "x"}},
    })
    result = layers(response)
    assert response.json()["pattern_correlation"] == pytest.approx(1)
    assert response.json()["paired_cells"] == 3
    assert result["reference"]["values"] == [[2, 4], [6, None]]


@pytest.mark.parametrize("method", ["skewness", "kurtosis"])
def test_moments_use_effective_samples_for_incomplete_cells(client, spatial_data, method):
    dataset_id, _, index = spatial_data
    result = layers(request(client, dataset_id, method))
    partial = np.delete(1 - 3 * index, 6)
    expected = stats.skew(partial) if method == "skewness" else stats.kurtosis(partial, fisher=False)
    assert result[method]["values"][0][1] == pytest.approx(expected)
    assert result[method]["values"][1][1] is None


def test_lag_correlation_rejects_insufficient_overlap(client, spatial_data):
    dataset_id, reference_id, _ = spatial_data
    response = request(client, dataset_id, "lag-correlation", reference={
        "dataset_id": reference_id,
        "selection": {"variable": "index", "dimensions": {"time": "age"}, "time_range": [2010, 2014]},
    }, lags=[1])
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_LAG"
