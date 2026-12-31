"""使用真实 NetCDF 验证时序分析链路。"""

from pathlib import Path

import numpy as np
import pytest
import xarray as xr
from fastapi.testclient import TestClient
from scipy.signal import welch
from scipy.stats import chi2

from app.processing.analysis.periodicity import _separated_peaks
from app.schemas.analysis import PeriodRequest, SummaryRequest
from app.services.analysis import AnalysisError, get_period, get_summary
from app.services.dataset_store import DatasetStore
from config.app_config import app_config


def test_emd_delegates_to_easyclimate_and_preserves_signal_level(client, store):
    """
    验证 EMD 端点委托 EasyClimate 且保留非零信号水平与时间坐标。

    构造带线性趋势与正弦分量、单位为 K 的 96 点序列并保存为派生数据集，直接调用
    easyclimate.filter.filter_emd 得到期望分量；再以相同 max_imf 与 spline_kind 请求
    /emd 端点，断言方法、时间轴、输入值、单位与空噪声宽度，并逐一比对各 IMF、验证
    所有分量之和重建输入序列，从而确认未去均值且分解结果一致。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具，用于保存派生数据集。

    Returns:
        None: 无返回值。
    """
    from easyclimate.filter import filter_emd

    step = np.arange(96, dtype=float)
    data = xr.DataArray(10 + step / 8 + np.sin(step), dims="year", coords={"year": 1800 + step})
    data.attrs["units"] = "K"
    dataset_id = store.save_derived_dataset(data.to_dataset(name="signal"), "emd.nc").dataset_id
    expected = filter_emd(data, time_dim="year", time_step="Y", max_imf=1, spline_kind="linear")

    response = post(client, dataset_id, "emd", "signal", max_imf=1, spline_kind="linear")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["method"] == "emd"
    assert result["time"] == data.year.values.tolist()
    assert result["input"] == data.values.tolist()
    assert result["unit"] == "K"
    assert result["noise_width"] is None
    assert list(result["components"]) == ["imf0", "imf1"]
    component_variances = {name: float(expected[name].var()) for name in result["components"]}
    for name, values in result["components"].items():
        np.testing.assert_allclose(values, expected[name].values)
        assert result["variance_contributions"][name] == pytest.approx({
            "original_ratio": component_variances[name] / float(data.var()),
            "normalized_ratio": component_variances[name] / sum(component_variances.values()),
        })
    np.testing.assert_allclose(np.sum(list(result["components"].values()), axis=0), result["input"])


def test_eemd_matches_easyclimate_and_caps_imfs_with_trend(client, analysis_id):
    """
    验证 EEMD 结果与 EasyClimate 一致、限制 IMF 数量并保留趋势与缓存。

    以 256 个两年间隔年份的 32 周期正弦序列计算默认噪声宽度，调用 filter_eemd 取得
    期望结果；用相同 trials、noise_seed、separate_trends 并设置 max_imf=1 请求端点，
    断言噪声宽度、分量仅为 eimf0 与 trend、两分量分别与期望值一致，再重复请求一次
    验证命中派生缓存且仅 cache_hit 不同。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 分析用 NetCDF 数据集夹具提供的数据集 ID。

    Returns:
        None: 无返回值。
    """
    from easyclimate.filter import filter_eemd

    years = np.arange(256) * 2
    series = xr.DataArray(np.sin(2 * np.pi * years / 32), dims="time", coords={"time": years})
    width = float(0.2 * series.std() / (series.max() - series.min()))
    expected = filter_eemd(
        series, time_step="Y", time_array=years, trials=8, noise_seed=0,
        separate_trends=True, noise_width=width,
    )

    options = dict(method="eemd", trials=8, noise_seed=0, separate_trends=True, max_imf=1)
    response = post(client, analysis_id, "emd", "signal", **options)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["noise_width"] == pytest.approx(width)
    assert list(result["components"]) == ["eimf0", "trend"]
    np.testing.assert_allclose(result["components"]["eimf0"], expected["eimf0"].values)
    np.testing.assert_allclose(result["components"]["trend"], list(expected.data_vars.values())[-1].values)
    variances = [float(component.var()) for name, component in expected.data_vars.items() if name != "input"]
    assert set(result["variance_contributions"]) == {"eimf0", "trend"}
    for name, variance in (("eimf0", variances[0]), ("trend", variances[-1])):
        assert result["variance_contributions"][name] == pytest.approx({
            "original_ratio": variance / float(series.var()),
            "normalized_ratio": variance / sum(variances),
        })
    assert sum(item["normalized_ratio"] for item in result["variance_contributions"].values()) < 1
    cached = post(client, analysis_id, "emd", "signal", **options).json()
    assert cached == {**result, "cache_hit": True}


def test_unseeded_eemd_recalculates_and_preserves_cf_dates(client, analysis_id, monkeypatch):
    """
    验证未设噪声种子的 EEMD 每次重算且保留 cftime 日期与粗单位校验。

    用 monkeypatch 替换 easyclimate.filter.filter_eemd 以记录调用参数并返回随调用次数
    变化的假分量；先以默认 Y 单位请求 monthly/date 的 cftime 月历数据，断言因相邻时间点
    无法区分而返回 INVALID_EMD_TIME_STEP，再以 M 单位连发两次请求，断言保留形如
    2000-01-30 的 CF 日期字符串、两次都未命中缓存、调用参数使用默认 trials 与
    separate_trends 且 noise_seed 为空，两次分量互不相同，从而确认随机结果不被缓存。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含 cftime 月历坐标的分析用数据集 ID。
        monkeypatch (pytest.MonkeyPatch): 用于替换 EasyClimate 分解函数的 pytest 夹具。

    Returns:
        None: 无返回值。
    """
    import easyclimate.filter

    calls = []

    def fake_eemd(data, **kwargs):
        """
        记录调用参数并返回随调用次数变化的假 EEMD 结果。

        把每次调用的关键字参数追加到闭包中的 calls 列表，再构造含 input 与 eimf0 的
        xr.Dataset；eimf0 按 data 乘以调用次数生成，使连续调用产生可区分的分量，便于
        验证未设种子时不会复用缓存。

        Args:
            data (xr.DataArray): 输入序列数据，作为 input 与分量的基础。
            **kwargs (Any): 被调用时传入的分解参数，仅用于记录。

        Returns:
            xr.Dataset: 含 input 与 eimf0 两个变量的假分解结果。
        """
        calls.append(kwargs)
        return xr.Dataset({"input": data, "eimf0": data * len(calls)})

    monkeypatch.setattr(easyclimate.filter, "filter_eemd", fake_eemd)
    coarse = post(client, analysis_id, "emd", "monthly", "date", method="eemd")
    assert coarse.status_code == 422
    assert coarse.json()["error"]["code"] == "INVALID_EMD_TIME_STEP"
    results = [
        post(client, analysis_id, "emd", "monthly", "date", method="eemd", time_step="M")
        for _ in range(2)
    ]
    assert all(response.status_code == 200 for response in results)
    first, second = (response.json() for response in results)
    assert first["time"][:2] == ["2000-01-30T00:00:00", "2000-02-30T00:00:00"]
    assert not first["cache_hit"] and not second["cache_hit"]
    assert calls[0]["noise_seed"] is calls[1]["noise_seed"] is None
    assert calls[0]["trials"] == 200
    assert calls[0]["separate_trends"] is False
    assert first["components"] != second["components"]


def test_eemd_preserves_zero_trend_for_constant_series(client, store):
    """
    验证常数序列的 EEMD 在分离趋势时仍返回零趋势。

    构造仅含两个零值样本的数据集并保存为派生数据集，以 method=eemd、
    separate_trends=True 请求分解端点；断言噪声宽度为 0 且分量只包含取值为零的 trend，
    覆盖 PyEMD 无法为全零输入提取趋势的特殊处理分支。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具，用于保存常数数据集。

    Returns:
        None: 无返回值。
    """
    data = xr.Dataset({"signal": ("year", [0.0, 0.0])}, coords={"year": [2000, 2001]})
    dataset_id = store.save_derived_dataset(data, "constant.nc").dataset_id
    response = post(client, dataset_id, "emd", "signal", method="eemd", separate_trends=True)
    assert response.status_code == 200, response.text
    assert response.json()["noise_width"] == 0
    assert response.json()["components"] == {"trend": [0.0, 0.0]}
    assert response.json()["variance_contributions"] == {
        "trend": {"original_ratio": None, "normalized_ratio": None},
    }


@pytest.fixture
def analysis_id(store: DatasetStore) -> str:
    """
    构造包含多种时间轴与缺测形态的分析用 NetCDF 数据集夹具。

    以 256 个两年间隔的年份坐标生成周期为 32 的正弦基准信号，并派生不规则时间轴、
    内部缺口、首尾缺测、短序列、多维变量、cftime 月历坐标及降序轴等变量，
    用于覆盖功率谱、周期、小波和统计摘要的边界情形；数据集经 save_derived_dataset
    写入 store 的更新目录后返回其 ID，供依赖该夹具的接口测试复用。

    Args:
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        str: 新建派生数据集的 32 位十六进制 ID。
    """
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
    """
    向指定数据集的分析端点发送 POST 请求。

    把变量与时间维度组装成 selection，允许通过 opts 中的 selection 覆盖或补充选择条件；
    其余关键字选项直接合并进请求体，便于测试缺测策略、方法、周期范围等参数。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        dataset_id (str): 目标数据集 ID。
        tool (str): 分析工具名，如 power-spectrum、wavelet、period、summary。
        variable (str): 待分析的变量名。
        time (str): 作为时间维度的坐标名，默认为 year。
        **opts (Any): 其他请求体选项；其中的 selection 会与默认选择条件合并。

    Returns:
        httpx.Response: 分析端点的 HTTP 响应。
    """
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
    """
    验证周期图采用时间坐标单位并复用缓存结果。

    对 32 单位周期信号断言峰值频率、单边功率谱积分等于信号方差、时间单位与采样间隔、
    时间范围以及红噪声阈值曲线的三种置信水平，并确认首次未命中缓存；重复请求除
    cache_hit 外完全一致，且 derived 目录下存在对应 cache_key 的 result.zarr。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    检查逐点功率谱的维度、空序列与显式降维。

    对多维 field 变量断言输出维度、member 坐标、全缺测分量为 None 列表及倍幅信号的
    4 倍功率关系，并校验阈值曲线形状；随后验证 period 工具对多维变量返回
    ANALYSIS_REQUIRES_1D，而通过 selection 指定 reduce_dims 后可得到 32 的周期。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    验证逐点谱使用共享时间边界并在边界处处理内部缺口。

    pointwise_edges 的原始请求因缺测被拒绝；指定 missing="linear" 后断言共同裁剪的
    时间范围、样本数、全缺测分量以及经线性插值的首列频谱与 scipy.signal.welch
    的箱窗参考结果一致，用以确认各分量按同一边界裁剪后计算。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    验证 REDFIT 对非均匀时间轴返回显著性阈值。

    在 age 轴上以 redfit 方法请求不规则序列，断言主峰周期接近 32、significance 与
    频率等长且等于 95% 阈值、三个阈值键齐全、峰值超过阈值、时间单位为 yr BP、
    采样间隔为 None，并确认重复请求命中缓存。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    检查 REDFIT 蒙特卡洛模式按配置生成频率网格与阈值。

    以 period_range、n50、iwin、ofac、mctest、nsim 等选项请求不规则序列，按时间偏移量
    验证 hifac、频率落在 1/50 至 1/8.5 之间、主峰周期接近 32；并断言三种置信水平
    阈值形状正确、逐级递增，且 significance 对应 95% 阈值。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    验证周期图蒙特卡洛模式的分段窗函数与周期范围裁剪。

    对 field 变量启用 mctest，断言 hifac，并以 Hann 窗、128 点分段、64 点重叠的
    Welch 参考谱核对频率与功率；检查三档阈值递增、多维分量的倍数关系和全缺测分量，
    再比较关闭 mctest 与增大 nsim 时缓存键、功率与阈值的差异。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    检查功率谱请求参数的取值约束与 hifac 生效。

    依次传入倒置周期范围、非正 ofac/nsim/hifac、未知窗函数、过大 n50 及过短周期范围，
    断言均返回 422；最后以 hifac=0.5 验证频率上限被裁剪到 0.125。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    验证小波分析保留 cftime 日期、影响锥与尺度顺序。

    对月历变量断言首个时间字符串、样本数、时间单位与采样间隔、时间范围、12 月附近的
    峰值尺度、显著性数组形状与峰值显著性、周期在影响锥边界之间的位置、全局谱长度；
    最后确认重复请求命中缓存且响应其余部分不变。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    验证两种周期估计方法都能恢复已知周期并给出方法专属显著性。

    由 parametrize 分别以 spectral_peak 与 autocorrelation 请求 period 工具，
    断言 32 的周期、回显的方法、ar1_monte_carlo 模型、p 值范围和 199 次模拟；
    附带 seed=5 的请求须产生不同的缓存键。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。
        method (str): 由参数化提供的周期估计方法名。

    Returns:
        None: 无返回值。
    """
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
    """
    验证自相关法在无峰值序列上返回空周期。

    对线性递增的 no_peaks 变量请求 period，断言请求成功而 period 与 significance
    均为 None，即不把无显著峰的输入误判为周期信号。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
    response = post(client, analysis_id, "period", "no_peaks", method="autocorrelation")
    assert response.status_code == 200, response.text
    assert response.json()["period"] is None
    assert response.json()["significance"] is None


def test_period_comparison_uses_the_target_range_and_keeps_multiple_significant_peaks(client, analysis_id):
    """
    检查周期对比模式遵守目标范围并保留多个显著峰。

    以 method="both"、周期范围 [25.5, 70] 与 0.99 显著性水平请求，断言方法与范围回显、
    谱峰为 32、自相关峰为 [32, 64]、各峰 p 值不超过 0.01 及缓存命中；再验证窄范围
    只剩 64、过窄范围峰列表为空、倒置范围返回 422。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    验证谱峰筛选优先保留强峰并排除等间距的相邻峰。

    直接构造周期、得分与 p 值数组调用 _separated_peaks，要求显著水平 0.95、
    周期范围 (20, 220)，断言选中集合为 [20.5, 31, 70, 81]，即高分峰优先且
    相邻等间距候选被抑制；此用例不依赖 HTTP 客户端或数据集夹具。

    Args:
        无。

    Returns:
        None: 无返回值。
    """
    periods = np.array([20.5, 29.5, 30.5, 31, 60, 70, 81, 120])
    scores = np.array([12, 9, 7, 6, 2, 4, 3, 13])
    p_values = np.array([0.01, 0.05, 0.02, 0.02, 0.06, 0.01, 0.04, 0.1])
    selected = _separated_peaks(periods, scores, p_values, 0.95, (20, 220))
    assert periods[selected].tolist() == [20.5, 31, 70, 81]


def test_direct_service_and_http_share_the_same_result_cache(
    client, analysis_id, store
):
    """
    验证周期服务直调与 HTTP 接口共享结果缓存。

    先以 PeriodRequest 调用 get_period，断言周期 32 且未命中缓存；再通过 post 请求
    同一信号变量，断言响应等于服务结果的 JSON 序列化并带 cache_hit=True，说明
    直调写入的缓存可被接口复用。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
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
    """
    验证周期服务直调对无效选择抛出带错误码的异常。

    构造指向 unknown 变量的 PeriodRequest 调用 get_period，断言抛出 AnalysisError，
    且 code 为 VARIABLE_NOT_FOUND、details["requested"] 为 unknown，说明错误在
    服务层即可获得结构化信息而不依赖 HTTP 映射。

    Args:
        analysis_id (str): 含分析变量的数据集 ID 夹具。
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    request = PeriodRequest.model_validate(
        {"selection": {"variable": "unknown", "dimensions": {"time": "year"}}}
    )
    with pytest.raises(AnalysisError) as caught:
        get_period(store, analysis_id, request)
    assert caught.value.code == "VARIABLE_NOT_FOUND"
    assert caught.value.details["requested"] == "unknown"


@pytest.mark.parametrize("tool", ["power-spectrum", "wavelet", "period"])
def test_trims_contiguous_edges_and_preserves_the_internal_missing_policy(client, analysis_id, tool):
    """
    验证三种分析工具裁剪连续首尾缺测并维持内部缺测策略。

    由 parametrize 依次对 missing_edge 请求，断言 200、样本数 251、时间范围
    [2004, 2504]，小波结果还需给出逐年时间列表；对含内部缺口的 gapped_edge
    断言 422 与 MISSING_SERIES_VALUES，改用 missing="linear" 后成功且样本数和
    时间范围与裁剪结果一致。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。
        tool (str): 由参数化提供的分析工具名。

    Returns:
        None: 无返回值。
    """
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
    """
    验证 REDFIT 在裁剪首尾后按 drop 策略丢弃内部缺口。

    对 gapped_edge 变量以 redfit 方法并指定 missing="drop" 请求，断言请求成功、
    样本数由 251 降为 250、时间范围保持 [2004, 2504]，且不规则采样下
    sampling_interval 为 None。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
    response = post(client, analysis_id, "power-spectrum", "gapped_edge", method="redfit", missing="drop")
    assert response.status_code == 200, response.text
    assert response.json()["sample_count"] == 250
    assert response.json()["time_range"] == [2004, 2504]
    assert response.json()["sampling_interval"] is None


def test_validates_sampling_missing_values_and_size(client, analysis_id, monkeypatch):
    """
    覆盖采样、缺测策略、序列长度与结果规模的校验分支。

    先确认不规则 age 轴在三种工具上均返回 IRREGULAR_SAMPLING；再逐项检查内部缺测、
    非法 drop 策略、常量序列、全缺测和过短序列对应的错误码；之后验证线性插值成功、
    降序轴可识别 32 周期、降序含边缘缺测时时间范围正确；最后用 monkeypatch
    把 app_config.max_result_values 降为 64，断言小波结果返回 413 与
    ANALYSIS_RESULT_TOO_LARGE。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。
        monkeypatch (pytest.MonkeyPatch): 用于临时修改结果规模上限的夹具。

    Returns:
        None: 无返回值。
    """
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


def test_summary_returns_known_statistics(client, analysis_id):
    """
    验证统计摘要对线性序列返回已知统计量并复用缓存。

    对 no_peaks 变量断言变量名、时间单位与采样间隔、样本与时间范围、计数、
    均值 127.5、极值、极差、方差、标准差、五个默认分位数、直方图边与计数一致性；
    首次请求未命中缓存，重复请求除 cache_hit 外完全相同。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
    response = post(client, analysis_id, "summary", "no_peaks")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["variable"] == "no_peaks"
    assert body["time_unit"] == "year"
    assert body["sampling_interval"] == 2
    assert body["sample_count"] == 256
    assert body["time_range"] == [2000, 2510]
    assert body["total_count"] == 256
    assert body["valid_count"] == 256
    assert body["missing_count"] == 0
    assert body["mean"] == pytest.approx(127.5)
    assert body["minimum"] == pytest.approx(0)
    assert body["maximum"] == pytest.approx(255)
    assert body["range"] == pytest.approx(255)
    assert body["variance"] == pytest.approx(256 * 257 / 12)
    assert body["std"] == pytest.approx(np.sqrt(256 * 257 / 12))
    assert set(body["quantiles"]) == {"0.05", "0.25", "0.5", "0.75", "0.95"}
    assert body["quantiles"]["0.05"] == pytest.approx(12.75)
    assert body["quantiles"]["0.5"] == pytest.approx(127.5)
    assert body["quantiles"]["0.95"] == pytest.approx(242.25)
    histogram = body["histogram"]
    assert len(histogram["edges"]) == len(histogram["counts"]) + 1
    assert sum(histogram["counts"]) == 256
    assert not body["cache_hit"]
    assert post(client, analysis_id, "summary", "no_peaks").json() == {
        **body,
        "cache_hit": True,
    }


def test_summary_counts_missing_values(client, analysis_id):
    """
    验证统计摘要正确统计含单个缺测值的序列。

    对 gapped 变量断言总数 256、有效数 255、缺测数 1，且均值在剔除 NaN 后仍近似为 0。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
    body = post(client, analysis_id, "summary", "gapped").json()
    assert body["total_count"] == 256
    assert body["valid_count"] == 255
    assert body["missing_count"] == 1
    assert body["mean"] == pytest.approx(0, abs=1e-9)


def test_summary_constant_series_has_zero_dispersion(client, analysis_id):
    """
    验证常量序列的摘要统计不产生离散度与高阶矩。

    断言均值、最小值、最大值均为 0.1，极差、标准差与方差在容差内为 0，
    且偏度 skewness 与峰度 kurtosis 为 None，避免常量输入产生无意义的矩估计。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
    body = post(client, analysis_id, "summary", "constant").json()
    assert body["mean"] == pytest.approx(0.1)
    assert body["minimum"] == pytest.approx(0.1)
    assert body["maximum"] == pytest.approx(0.1)
    assert body["range"] == pytest.approx(0, abs=1e-12)
    assert body["std"] == pytest.approx(0, abs=1e-12)
    assert body["variance"] == pytest.approx(0, abs=1e-12)
    assert body["skewness"] is None
    assert body["kurtosis"] is None


def test_summary_custom_quantiles_and_bins(client, analysis_id):
    """
    验证统计摘要接受自定义分位数与直方图分箱数。

    以 quantiles=[0.5]、bins=5 请求 signal 变量，断言仅返回 "0.5" 一个分位数，
    且直方图计数长度为 5、边界长度为 6。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
    body = post(client, analysis_id, "summary", "signal", quantiles=[0.5], bins=5).json()
    assert set(body["quantiles"]) == {"0.5"}
    assert len(body["histogram"]["counts"]) == 5
    assert len(body["histogram"]["edges"]) == 6


def test_summary_parameter_limits(client, analysis_id):
    """
    检查统计摘要对分箱数与分位数的取值约束。

    依次传入过小或过大的 bins 及越界的 quantiles 值，断言每种选项都返回 422，
    从而覆盖请求模型的校验规则。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
    for options in (
        {"bins": 1},
        {"bins": 201},
        {"quantiles": [1.5]},
        {"quantiles": [-0.1]},
    ):
        response = post(client, analysis_id, "summary", "signal", **options)
        assert response.status_code == 422, (options, response.text)


def test_summary_rejects_all_missing(client, analysis_id):
    """
    验证统计摘要拒绝全缺测序列。

    对 missing 变量请求 summary，断言返回 422 且错误码为 NO_USABLE_SERIES，
    确保没有有效样本时不会输出统计结果。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
    response = post(client, analysis_id, "summary", "missing")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "NO_USABLE_SERIES"


def test_summary_direct_service_and_http_share_the_same_cache(client, analysis_id, store):
    """
    验证摘要服务直调与 HTTP 接口共享结果缓存。

    以 SummaryRequest 调用 get_summary，断言样本数 256、均值近似 0 且未命中缓存；
    随后通过 post 请求同一变量，断言响应等于服务结果的 JSON 序列化并带
    cache_hit=True。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    request = SummaryRequest.model_validate(
        {"selection": {"variable": "signal", "dimensions": {"time": "year"}}}
    )
    result = get_summary(store, analysis_id, request)
    assert result.sample_count == 256
    assert result.mean == pytest.approx(0, abs=1e-9)
    assert not result.cache_hit

    response = post(client, analysis_id, "summary", "signal")
    assert response.status_code == 200, response.text
    assert response.json() == {**result.model_dump(mode="json"), "cache_hit": True}


@pytest.mark.parametrize("variable,date", [("monthly", "2000-01-30"), ("daily", "2001-01-01")])
def test_summary_accepts_one_calendar_sample(client, analysis_id, store, variable, date):
    """
    验证摘要接口能处理仅含一个日历时间点的数据集。

    由 parametrize 分别覆盖 360 天日历的 monthly 变量与 datetime64 的 daily 变量；
    daily 分支会额外构造单样本数据集并写入 store。请求时限定相同起止日期且不带分位数，
    断言起止时间相同、采样间隔为 None、有效计数为 1、标准差与方差为 None、
    分位数为空、直方图计数总和为 1。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        variable (str): 由参数化提供的变量名。
        date (str): 由参数化提供的单个日历日期字符串。

    Returns:
        None: 无返回值。
    """
    if variable == "daily":
        dataset = xr.Dataset(
            {"daily": ("date", [1.0], {"units": "K"})},
            coords={"date": np.array([date], dtype="datetime64[D]")},
        )
        analysis_id = store.save_derived_dataset(dataset, "single-date.nc").dataset_id
    response = post(
        client, analysis_id, "summary", variable, time="date",
        selection={"time_range": [date, date]}, quantiles=[],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["time_range"][0] == body["time_range"][1]
    assert body["sampling_interval"] is None
    assert body["total_count"] == body["valid_count"] == 1
    assert body["std"] is body["variance"] is None
    assert body["quantiles"] == {}
    assert sum(body["histogram"]["counts"]) == 1


def test_summary_keeps_missing_endpoints_and_irregular_sampling(client, analysis_id):
    """
    验证摘要保留缺失端点信息并容忍不规则采样。

    对 irregular 的非等距 age 轴断言请求成功且 sampling_interval 为 None；
    对降序且首尾缺测的 descending_edge 断言时间范围仍为 [2000, 2510]、
    missing_count 为 5，说明统计摘要不裁剪边缘、只统计缺测数量。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        analysis_id (str): 含分析变量的数据集 ID 夹具。

    Returns:
        None: 无返回值。
    """
    irregular = post(client, analysis_id, "summary", "irregular", time="age")
    assert irregular.status_code == 200, irregular.text
    assert irregular.json()["sampling_interval"] is None
    descending = post(client, analysis_id, "summary", "descending_edge", time="backward")
    assert descending.status_code == 200, descending.text
    assert descending.json()["time_range"] == [2000, 2510]
    assert descending.json()["missing_count"] == 5


@pytest.mark.parametrize(
    "values,expected_range,expected_std",
    [
        ([-1e308, 1e308], None, 1e308 * np.sqrt(2)),
        ([1e308] * 4, 0, 0),
        ([1e16, 1e16 + 2], 2, np.sqrt(2)),
        ([2**60, 2**60 + 1], 1, np.sqrt(0.5)),
    ],
)
def test_summary_handles_extreme_and_nearby_values(client, store, values, expected_range, expected_std):
    """
    验证摘要对极端量级与相邻数值保持数值稳定性。

    由 parametrize 提供对称极值、等值重复、大数相邻与 2 的幂相邻等序列，
    逐组构造数据集并写入 store，随后请求三个分位数；断言极差与标准差符合预期、
    均值按逐项缩放求和计算、中位数等于均值、直方图计数总和为样本数、
    边界比计数多一个且边界严格递增。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        values (list): 由参数化提供的数值序列。
        expected_range (float | int | None): 期望极差，无法计算时为 None。
        expected_std (float): 期望标准差。

    Returns:
        None: 无返回值。
    """
    dataset = xr.Dataset({"signal": ("year", values)}, coords={"year": np.arange(len(values))})
    dataset_id = store.save_derived_dataset(dataset, "values.nc").dataset_id
    response = post(client, dataset_id, "summary", "signal", quantiles=[0, 0.5, 1])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["range"] == expected_range
    assert body["std"] == pytest.approx(expected_std)
    assert body["mean"] == pytest.approx(sum(value / len(values) for value in values))
    assert body["quantiles"]["0.5"] == body["mean"]
    histogram = body["histogram"]
    assert sum(histogram["counts"]) == len(values)
    assert len(histogram["edges"]) == len(histogram["counts"]) + 1
    assert all(np.diff(histogram["edges"]) > 0)
