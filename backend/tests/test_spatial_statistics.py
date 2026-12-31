import numpy as np
import pytest
import xarray as xr
from scipy import stats


@pytest.fixture
def spatial_data(store):
    """
    构造空间统计所需的主数据集、参考数据集与索引序列夹具。

    index 为 16 个带正负号的浮点样本，据此生成含一个 NaN 的偏序列、滞后序列等
    四列并 reshape 成 (year, latitude, longitude) 立方体；主数据集包含 field、
    step 与二维 map，参考数据集包含以逆序 age 为时间维的 index 和转置后的
    pattern，用于检验跨文件坐标对齐。两个数据集分别通过 store 保存，返回各自的
    ID 以及原始 index，供依赖同一套构造数据的多个测试复用。

    Args:
        store (DatasetStore): 使用临时目录的数据集存储夹具。

    Returns:
        tuple: 主数据集 ID、参考数据集 ID 与原始 index 数组组成的三元组。
    """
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
    """
    发起空间统计分析接口请求。

    从 options 中取出可选的 selection，未提供时按 variable 与默认的
    year/latitude/longitude 维度映射构造选择体；再把 method、selection 及剩余
    选项（如 modes、reference、lags）组装成 JSON，POST 到指定数据集的
    analysis/spatial 路径。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        dataset_id (str): 待分析的数据集 ID。
        method (str): 空间统计方法名称。
        variable (str): 默认选择体中的变量名。
        options (Any): 额外的请求字段或自定义 selection。

    Returns:
        object: 接口返回的响应对象。
    """
    selection = options.pop("selection", {
        "variable": variable, "dimensions": {"time": "year", "lat": "latitude", "lon": "longitude"},
    })
    return client.post(
        f"/api/v1/datasets/{dataset_id}/analysis/spatial",
        json={"method": method, "selection": selection, **options},
    )


def layers(response):
    """
    校验响应成功并把图层列表转成按键索引的字典。

    先断言状态码为 200（失败时附带响应文本），再从 response.json()["layers"]
    中以每个图层的 key 为键构造映射，方便测试按名称直接取出某一图层。

    Args:
        response (object): 空间统计分析接口的响应对象。

    Returns:
        dict: 以图层 key 为键、图层内容为值的字典。
    """
    assert response.status_code == 200, response.text
    return {layer["key"]: layer for layer in response.json()["layers"]}


def test_eof_returns_loadings_coefficients_variance_and_cache(client, spatial_data):
    """
    验证 EOF 分析的方差占比、时间系数、缺测掩码与缓存。

    以 modes=3 请求 eof，检查 eof-1 图层的解释方差比例约为 1、时间系数与夹具
    index 的相关系数绝对值约为 1、缺测格点的值为 None，以及响应时间序列为
    2000 至 2030 的偶数年；重复相同请求时响应内容不变且仅 cache_hit 变为 True。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        spatial_data (tuple): 主数据集 ID、参考数据集 ID 与 index 数组夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _, index = spatial_data
    response = request(client, dataset_id, "eof", modes=3)
    mode = layers(response)["eof-1"]
    assert mode["explained_variance_ratio"] == pytest.approx(1)
    assert abs(np.corrcoef(mode["coefficients"], index)[0, 1]) == pytest.approx(1)
    assert mode["values"][0][1] is None
    assert response.json()["time"] == list(range(2000, 2032, 2))
    assert request(client, dataset_id, "eof", modes=3).json() == {**response.json(), "cache_hit": True}


def test_trend_uses_physical_time_mk_significance_and_sequential_break(client, spatial_data):
    """
    验证趋势斜率按物理时间计算并给出 MK 显著性与突变结果。

    对 step 变量请求 trend，检查 slope 图层首格点斜率约为 2（对应以年为单位的
    物理时间）、单位为 K/year、显著性矩阵符合预期；同时检查 change 图层突变位置
    的取值落在 8 或 9 之间，而无突变格点为 None。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        spatial_data (tuple): 主数据集 ID、参考数据集 ID 与 index 数组夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, _, _ = spatial_data
    result = layers(request(client, dataset_id, "trend", variable="step"))
    assert result["slope"]["values"][0][0] == pytest.approx(2)
    assert result["slope"]["units"] == "K/year"
    assert result["slope"]["significant"] == [[True, True], [True, False]]
    assert result["change"]["values"][0][1] in [8, 9]
    assert result["change"]["values"][1][1] is None


def test_fast_mk_score_matches_easyclimate_with_ties_and_missing():
    """
    验证快速 MK 统计量在并列值与缺测值场景下的正确性。

    直接在函数内导入 easyclimate 的 original_test 与项目内 _mk_statistics，对含
    重复值和一个 NaN 的样本序列，用 stats.norm.isf(0.025) 作为临界值计算 z，
    并断言其与 original_test 在 time 维上得到的 z 一致。

    Args:
        无。

    Returns:
        None: 无返回值。
    """
    from easyclimate.core.mk_test import original_test

    from app.processing.analysis.spatial_statistics import _mk_statistics

    values = np.array([1, 1, np.nan, 2, 3, 1, 3, 4, 4, 5, 3, 6], dtype=float)
    z, _ = _mk_statistics(values, stats.norm.isf(0.025))
    expected = original_test(xr.DataArray(values, dims="time"), dim="time")
    assert z == pytest.approx(expected.z.item())


@pytest.mark.parametrize("method", ["linear-regression", "theil-sen", "correlation", "lag-correlation"])
def test_paired_methods_align_coordinates_across_files(client, spatial_data, method):
    """
    参数化验证配对统计方法跨文件对齐时间坐标。

    以逆序 age 时间维的参考 index 及 lags=[-1, 0, 1] 调用 parametrize 给出的
    四种方法，断言响应时间序列仍为 2000 至 2030 的偶数年；回归类方法检查斜率
    [2, -3]、单位 K/hPa 及各自显著性约定，correlation 检查 [1, -1] 与显著性，
    lag-correlation 检查 lag-1 图层的值与显著性。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        spatial_data (tuple): 主数据集 ID、参考数据集 ID 与 index 数组夹具。
        method (str): 参数化给出的空间统计方法名称。

    Returns:
        None: 无返回值。
    """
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
    """
    验证空间型式相关分析共享坐标并保留缺测掩码。

    以二维 map（lat/latitude、lon/longitude）为主数据、参考 pattern（lat/y、
    lon/x）为参照请求 pattern-correlation，断言相关系数约为 1、参与配对的格点
    数为 3，且响应中的 reference 图层值把 NaN 表示为 None，说明两文件的空间
    坐标与掩码已正确对齐。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        spatial_data (tuple): 主数据集 ID、参考数据集 ID 与 index 数组夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    参数化验证矩统计按有效样本数处理不完整格点。

    删除 index 对应序列中第 6 个缺测样本后，用 scipy.stats.skew 或 fisher=False
    的 kurtosis 计算期望值；请求 parametrize 给出的 skewness 或 kurtosis 方法，
    断言图层对应格点值与期望一致，而全缺测格点返回 None。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        spatial_data (tuple): 主数据集 ID、参考数据集 ID 与 index 数组夹具。
        method (str): 参数化给出的矩统计方法名称。

    Returns:
        None: 无返回值。
    """
    dataset_id, _, index = spatial_data
    result = layers(request(client, dataset_id, method))
    partial = np.delete(1 - 3 * index, 6)
    expected = stats.skew(partial) if method == "skewness" else stats.kurtosis(partial, fisher=False)
    assert result[method]["values"][0][1] == pytest.approx(expected)
    assert result[method]["values"][1][1] is None


def test_lag_correlation_rejects_insufficient_overlap(client, spatial_data):
    """
    验证滞后相关在参考序列重叠不足时返回专门错误码。

    把参考 index 的 time_range 缩到 2010—2014 并以 lags=[1] 请求
    lag-correlation，断言状态码为 422 且 error.code 为 INVALID_LAG，避免重叠
    样本不足时仍产出统计量。

    Args:
        client (TestClient): 带临时存储依赖覆盖的 FastAPI 测试客户端。
        spatial_data (tuple): 主数据集 ID、参考数据集 ID 与 index 数组夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id, reference_id, _ = spatial_data
    response = request(client, dataset_id, "lag-correlation", reference={
        "dataset_id": reference_id,
        "selection": {"variable": "index", "dimensions": {"time": "age"}, "time_range": [2010, 2014]},
    }, lags=[1])
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_LAG"
