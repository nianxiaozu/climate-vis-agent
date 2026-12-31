"""空间统计的输入对齐、规模限制、缓存和响应。"""

from contextlib import ExitStack
from importlib.metadata import version

import numpy as np
import xarray as xr

from app.processing.analysis.series import Series, SeriesError, raw_series
from app.processing.selection import ResolvedSelection, resolve_selection
from app.processing.serialization import coordinate_values, text_attribute, to_json_safe
from app.schemas.spatial_statistics import SpatialLayer, SpatialStatisticsRequest, SpatialStatisticsResponse
from app.services.analysis.errors import AnalysisError
from app.services.analysis.runner import MAX_INPUT_VALUES
from app.services.dataset_store import DatasetStore
from app.services.derived_cache import DerivedCache
from app.services.nodes import DatasetNodeReadError
from app.services.preprocess_service import open_preprocessed_output
from config.app_config import app_config

SPATIAL_ANALYSIS_VERSION = 1
MAX_PAIR_OPERATIONS = 100_000_000


def _array(selected: ResolvedSelection, roles: tuple[str, ...], *, pattern: bool = False) -> xr.DataArray:
    """
    把已切片的选择整理为按角色命名的规范化实数数组。

    依次校验变量为实数且规模不超过 MAX_INPUT_VALUES、所需角色均已映射、保留
    维度不与 reduce_dims 冲突、其余维度都已归约，以及各角色坐标存在、一维
    非空、唯一且经纬度数值有效（lat 绝对值不超过 90）。随后把数据转为 float64
    并屏蔽非有限值，对归约维度做跳缺测平均，最后按 roles 重命名维度并带上
    角色坐标与属性，供各空间统计方法统一使用。校验失败时抛出带稳定错误码的
    AnalysisError；pattern 需以关键字传入，为 True 时会额外把时间维加入
    归约维度，用于只比较空间型态。

    Args:
        selected (ResolvedSelection): 已完成解析与切片的数据选择。
        roles (tuple[str, ...]): 需要保留的维度角色及其顺序。
        pattern (bool): 是否为空间型态比较；为 True 时把时间维并入平均维度。

    Returns:
        xr.DataArray: 维度名为角色名、坐标与数值已规范化的数组。
    """
    data = selected.data
    if data.dtype.kind not in "iuf":
        raise AnalysisError("UNSUPPORTED_VARIABLE_TYPE", "空间分析需要实数变量。")
    if data.size > MAX_INPUT_VALUES:
        raise AnalysisError("ANALYSIS_TOO_LARGE", "输入规模超限，请缩小数据范围。")
    mapping = selected.dimensions
    if any(role not in mapping for role in roles):
        raise AnalysisError("MISSING_ROLE_DIMENSION", f"请映射所需的维度角色（{'、'.join(roles)}）。")
    dims = [mapping[role] for role in roles]
    reduce_dims = list(selected.reduce_dims)
    if pattern and "time" in mapping and mapping["time"] not in reduce_dims:
        reduce_dims.append(mapping["time"])
    if set(dims) & set(reduce_dims):
        raise AnalysisError("INVALID_REDUCE_DIMS", "保留的分析维度不能参与平均。")
    if set(data.dims) - set(dims) - set(reduce_dims):
        raise AnalysisError("INVALID_DIMENSION_MAPPING", "请映射分析维度或归约其余维度。")
    coords = {}
    for role, dim in zip(roles, dims):
        if dim not in data.coords or data[dim].dims != (dim,) or not data.sizes[dim]:
            raise AnalysisError("MISSING_COORDINATE", f"{role} 需要非空的一维坐标。")
        coordinate = data[dim]
        if not coordinate.to_index().is_unique:
            raise AnalysisError("INVALID_COORDINATE", f"{role} 坐标不能重复。")
        if role != "time" and (
            coordinate.dtype.kind not in "iuf" or not np.isfinite(coordinate.values).all()
            or (role == "lat" and np.abs(coordinate.values).max() > 90)
        ):
            raise AnalysisError("INVALID_COORDINATE", f"{role} 需要有效的经纬度坐标。")
        coords[role] = (role, coordinate.values, dict(coordinate.attrs))
    data = data.astype(np.float64).where(np.isfinite(data))
    if reduce_dims:
        data = data.mean(reduce_dims, skipna=True, keep_attrs=True)
    return xr.DataArray(data.transpose(*dims).data, dims=roles, coords=coords, attrs=data.attrs)


def _time_series(data: xr.DataArray) -> Series:
    """
    把时间维放到末轴并构造分析用的序列对象。

    调用 raw_series 生成保留原始数值与缺测的 Series（含 offsets、time_unit、
    dt 等信息）；SeriesError 会被转换为保留其错误码和消息的 AnalysisError，
    并保留原异常链。

    Args:
        data (xr.DataArray): 含 time 维的数组。

    Returns:
        Series: 时间轴信息及按末轴组织的序列数据。
    """
    try:
        return raw_series(data.transpose(..., "time"))
    except SeriesError as exc:
        raise AnalysisError(exc.code, str(exc)) from exc


def _align_time(field: xr.DataArray, reference: xr.DataArray) -> tuple[xr.DataArray, xr.DataArray]:
    """
    校验两个数组的时间坐标，并按交集对齐。

    若两侧时间坐标都是数值且各自带有 units 属性但单位不一致，直接抛出
    INCOMPATIBLE_TIME_COORDINATES，避免错误地按数值对齐；随后用
    xr.align(..., join="inner") 取共同时间，ValueError 或 TypeError 统一
    转换为同错误码的 AnalysisError，提示坐标类型或日历不兼容。

    Args:
        field (xr.DataArray): 主分析场。
        reference (xr.DataArray): 参考场或参考序列。

    Returns:
        tuple[xr.DataArray, xr.DataArray]: 按时间交集对齐后的主分析场与参考场。
    """
    first_unit = text_attribute(field.time, "units")
    second_unit = text_attribute(reference.time, "units")
    numeric = field.time.dtype.kind in "iuf" and reference.time.dtype.kind in "iuf"
    if numeric and first_unit and second_unit and first_unit != second_unit:
        raise AnalysisError("INCOMPATIBLE_TIME_COORDINATES", "数值时间轴的单位需要一致。")
    try:
        return xr.align(field, reference, join="inner")
    except (ValueError, TypeError) as exc:
        raise AnalysisError("INCOMPATIBLE_TIME_COORDINATES", "两个时间轴的坐标类型或日历不兼容。") from exc


def _output_limit(count: int) -> None:
    """
    按数值个数限制空间分析结果的响应规模。

    将 count 与 app_config.max_result_values 比较，超限时抛出
    ANALYSIS_RESULT_TOO_LARGE 错误，提示缩小空间范围或减少模态、滞后步数；
    用于在实际计算和序列化之前估算输出规模。

    Args:
        count (int): 预计输出的数据值个数。

    Returns:
        None: 无返回值。
    """
    if count > app_config.max_result_values:
        raise AnalysisError("ANALYSIS_RESULT_TOO_LARGE", "空间分析结果超限，请缩小空间范围或减少模态、滞后步数。")


def _check_result(result: xr.Dataset) -> None:
    """
    校验已缓存或新计算的结果数据集规模。

    累加各数据变量的 size 后交给 _output_limit 检查，因此同时覆盖多个图层或
    模态产生的数值；作为 DerivedCache.read_dataset 的 validate 回调使用，
    超限时不返回过大结果。

    Args:
        result (xr.Dataset): 待检查的空间统计结果数据集。

    Returns:
        None: 无返回值。
    """
    _output_limit(sum(variable.size for variable in result.data_vars.values()))


def _compute(
    field: xr.DataArray, reference: xr.DataArray | None, request: SpatialStatisticsRequest,
) -> xr.Dataset:
    """
    按请求方法执行空间统计计算，并在计算前完成各项前提校验。

    在函数内部延迟导入 spatial_statistics 算法模块。pattern-correlation 会先
    估算两个场的规模上限并直接调用 stats.pattern；其余方法在提供参考场时先
    各自校验时间轴再按时间交集对齐，然后根据方法所需的最小时间样本数、
    输出图层规模、Theil–Sen 成对计算量以及滞后步数可用性逐项检查，并确认
    场内存在有效数据。随后分派到 eof、trend、regression、correlation 或
    moments，最后为结果补上时间坐标与 time_unit 属性。各类不满足前提的情况
    以 AnalysisError 抛出，避免进入昂贵的计算。

    Args:
        field (xr.DataArray): 已规范化的主分析场。
        reference (xr.DataArray | None): 双变量方法的参考场或参考序列；单变量方法为 None。
        request (SpatialStatisticsRequest): 方法、模态数、滞后步数、显著性水平等选项。

    Returns:
        xr.Dataset: 统计结果图层、坐标及 time_unit 属性。
    """
    from app.processing.analysis import spatial_statistics as stats

    method = request.method
    if method == "pattern-correlation":
        assert reference is not None
        _output_limit(min(field.size, reference.size) * 2 + 1)
        return stats.pattern(field.load(), reference.load())
    if reference is not None:
        # 校验各自的轴，避免排序或对齐掩盖无效坐标。
        _time_series(field)
        _time_series(reference)
        field, reference = _align_time(field, reference)
    size = field.sizes["time"]
    minimum = {"eof": 2, "kurtosis": 4, "trend": 6}.get(method, 3)
    if size < minimum:
        raise AnalysisError("INSUFFICIENT_SAMPLES", f"所选方法至少需要 {minimum} 个时间样本。")
    axis = _time_series(field)
    field = axis.data.transpose("time", "lat", "lon")
    if reference is not None:
        reference = reference.sel(time=field.time).load()
    cells = field.sizes["lat"] * field.sizes["lon"]
    map_count = {
        "trend": 3, "linear-regression": 4, "theil-sen": 4, "correlation": 2,
        "lag-correlation": len(request.lags) * 2, "skewness": 2, "kurtosis": 1,
    }.get(method, min(request.modes, size - 1, cells))
    _output_limit(cells * map_count + ((size + 2) * map_count if method == "eof" else 0))
    if method == "theil-sen" and cells * size * (size - 1) // 2 > MAX_PAIR_OPERATIONS:
        raise AnalysisError("ANALYSIS_TOO_LARGE", "Theil–Sen 成对斜率计算规模超限，请缩小时间或空间范围。")
    if method == "lag-correlation" and (axis.dt is None or max(map(abs, request.lags)) > size - 3):
        raise AnalysisError("INVALID_LAG", "滞后相关需要等间隔时间轴，每个滞后至少保留三个对齐样本。")
    field = field.load()
    if not bool(field.notnull().any()):
        raise AnalysisError("NO_USABLE_FIELD", "所选空间场没有有效数据。")
    if method == "eof":
        result = stats.eof(field, request.modes, request.latitude_weighted)
    elif method == "trend":
        elapsed = field.time.copy(data=axis.offsets)
        result = stats.trend(field, elapsed, request.significance_level)
    elif method in {"linear-regression", "theil-sen"}:
        assert reference is not None
        result = stats.regression(field, reference, robust=method == "theil-sen", alpha=request.significance_level)
    elif method in {"correlation", "lag-correlation"}:
        assert reference is not None
        lags = request.lags if method == "lag-correlation" else None
        result = stats.correlation(field, reference, lags)
    else:
        result = stats.moments(field, skewness=method == "skewness")
    return result.assign_coords(time=field.time).assign_attrs(time_unit=axis.time_unit)


def _response(
    result: xr.Dataset, request: SpatialStatisticsRequest, selected: ResolvedSelection,
    other: ResolvedSelection | None, cache: DerivedCache, hit: bool,
) -> SpatialStatisticsResponse:
    """
    把统计结果数据集转换为按方法组织的 API 响应。

    先取出单位、参考变量单位、time_unit 和显著性水平，并用嵌套函数 layer 把
    每个结果变量按 lat/lon 转置为 JSON 安全的二维数值，必要时按 p 值与
    alpha 生成显著性掩膜。再依方法组装图层：eof 逐模态附时间系数与解释方差，
    trend 给出斜率、MK p 值及突变时间步，回归/相关/滞后相关/型态相关/偏度/
    峰度各自定义图层，型态相关还会读取相关系数与配对格点数。最终响应包含
    坐标、时间轴、图层、缓存命中标志与缓存键；time 坐标不存在时为空列表。

    Args:
        result (xr.Dataset): 已完成计算的统计结果。
        request (SpatialStatisticsRequest): 请求中的方法与显著性水平等选项。
        selected (ResolvedSelection): 主变量的选择，提供变量名和单位。
        other (ResolvedSelection | None): 参考变量的选择，无参考变量时为 None。
        cache (DerivedCache): 派生缓存，提供缓存键。
        hit (bool): 本次结果是否来自已有缓存。

    Returns:
        SpatialStatisticsResponse: 按方法组织的结果图层、坐标与缓存信息。
    """
    method = request.method
    units = text_attribute(selected.data, "units")
    reference_units = text_attribute(other.data, "units") if other is not None else None
    time_unit = result.attrs.get("time_unit")
    alpha = request.significance_level

    def layer(key, label, unit=None, *, values=None, p=None, **extra):
        """
        把单个结果变量封装为可序列化的空间图层。

        未显式给出 values 时按 key 从结果数据集取值；给出 p 时按显著性水平
        alpha 与有效值掩膜计算 significant，图层数值统一按 lat、lon 转置后
        经 to_json_safe 转换。其余关键字参数原样传给 SpatialLayer，用于附加
        时间系数或解释方差等字段。

        Args:
            key (str): 结果集中的变量名，同时作为图层标识。
            label (str): 前端展示的图层名称。
            unit (str | None): 图层单位，无单位时为 None。
            values (xr.DataArray | None): 指定使用的结果变量；为 None 时按 key 读取。
            p (xr.DataArray | None): p 值数组；非 None 时生成显著性掩膜。
            extra (Any): 透传给 SpatialLayer 的附加字段，如系数或解释方差。

        Returns:
            SpatialLayer: 单个二维图层及其可选的显著性掩膜。
        """
        values = result[key] if values is None else values
        significant = None if p is None else to_json_safe(
            ((p <= alpha) & values.notnull()).transpose("lat", "lon").values,
        )
        return SpatialLayer(
            key=key, label=label, units=unit, values=to_json_safe(values.transpose("lat", "lon").values),
            significant=significant, **extra,
        )

    correlation_score = None
    paired_cells = None
    if method == "eof":
        layers = []
        for index in result.mode.values:
            mode = result.sel(mode=index)
            layers.append(layer(
                f"eof-{index}", f"EOF {index}", values=mode["EOF"],
                coefficients=to_json_safe(mode["PC"].transpose("time").values),
                explained_variance=to_json_safe(mode["explained_variance"].item()),
                explained_variance_ratio=to_json_safe(mode["explained_variance_ratio"].item()),
            ))
    elif method == "trend":
        layers = [
            layer("slope", "线性趋势", f"{units or '变量单位'}/{time_unit}", p=result.mk_p),
            layer("mk_p", "MK 趋势 p 值"),
            layer("change", "顺序 MK 候选突变时间步", "时间步"),
        ]
    elif method in {"linear-regression", "theil-sen"}:
        slope_units = f"{units or '场变量单位'}/{reference_units or '参考变量单位'}"
        p = result.get("pvalue")
        layers = [layer("slope", "回归斜率", slope_units, p=p), layer("intercept", "截距", units)]
        if p is not None:
            layers.extend([layer("rvalue", "相关系数"), layer("pvalue", "回归 p 值")])
        else:
            layers.extend([
                layer("low_slope", "斜率置信区间下限", slope_units),
                layer("high_slope", "斜率置信区间上限", slope_units),
            ])
    elif method == "correlation":
        layers = [layer("corr", "Pearson 相关", p=result.pvalue), layer("pvalue", "相关 p 值")]
    elif method == "lag-correlation":
        layers = []
        for lag in result.leadlag.values:
            part = result.sel(leadlag=lag)
            layers.append(layer(f"lag-{lag}", f"滞后 {int(lag):+d} 步", values=part["corr"], p=part["pvalue"]))
    elif method == "pattern-correlation":
        layers = [layer("target", "目标型态", units), layer("reference", "参考型态", reference_units)]
        correlation_score = to_json_safe(result.pattern_correlation.item())
        paired_cells = int(result.attrs["paired_cells"])
    elif method == "skewness":
        layers = [layer("skewness", "偏度"), layer("pvalue", "正态性检验 p 值")]
    else:
        layers = [layer("kurtosis", "峰度（正态分布为 3）")]

    return SpatialStatisticsResponse(
        method=method, variable=selected.variable, reference_variable=other.variable if other is not None else None,
        lat=coordinate_values(result, "lat"), lon=coordinate_values(result, "lon"),
        time=coordinate_values(result, "time") if "time" in result.coords else [],
        time_unit=time_unit, coefficient_units=units if method == "eof" else None,
        layers=layers, significance_level=alpha,
        pattern_correlation=correlation_score, paired_cells=paired_cells,
        cache_hit=hit, cache_key=cache.key,
    )


def get_spatial_statistics(
    store: DatasetStore, dataset_id: str, request: SpatialStatisticsRequest,
    *, preprocess_key: str | None = None,
) -> SpatialStatisticsResponse:
    """
    编排空间统计的输入加载、缓存与响应构建。

    通过 ExitStack 按稳定顺序打开涉及的数据集（同一数据集只打开一次），必要时
    用 open_preprocessed_output 以 preprocess_key 替换主数据源，读取失败转为
    INPUT_RESULT_UNAVAILABLE。型态相关只要求筛选用到的角色并按 (lat, lon)
    规范化，其余方法要求 time/lat/lon 三个角色并按 (time, lat, lon) 规范化，
    参考变量单独解析。缓存键纳入版本号、请求选项、参考选择、依赖库版本及
    预处理键。未命中时由 _array 规范化主/参考数组、_compute 计算并校验结果
    规模，再以源文件名写入派生缓存；命中时直接回读。最后由 _response 组装
    响应，并标明缓存命中状态。

    Args:
        store (DatasetStore): 数据集存储，用于打开原始 DataNode。
        dataset_id (str): 主变量所在数据集 ID。
        request (SpatialStatisticsRequest): 分析选项、主变量选择及可选参考变量。
        preprocess_key (str | None): 预处理结果缓存键；为 None 时使用原始数据集。

    Returns:
        SpatialStatisticsResponse: 对应方法的统计图层、坐标与缓存信息。
    """
    reference_id = request.reference.dataset_id if request.reference else dataset_id
    is_pattern = request.method == "pattern-correlation"
    with ExitStack() as stack:
        # 同数据集只打开一次。跨文件按稳定顺序获取 DatasetStore 的锁。
        opened = {key: stack.enter_context(store.open_dataset(key)) for key in sorted({dataset_id, reference_id})}
        source = opened[dataset_id]
        target = source.dataset
        if preprocess_key is not None:
            try:
                target = stack.enter_context(open_preprocessed_output(source.node_dir, preprocess_key))
            except DatasetNodeReadError as exc:
                raise AnalysisError("INPUT_RESULT_UNAVAILABLE", "预处理结果无法读取，请重新执行预处理。") from exc
        selected = resolve_selection(target, request.selection, spatial=not is_pattern)
        other = None
        if request.reference:
            other = resolve_selection(opened[reference_id].dataset, request.reference.selection)
        options = request.model_dump(mode="json", exclude={"selection"})
        if other is not None:
            options["reference"] = {
                "dataset_id": reference_id, "variable": other.variable, "dimensions": other.dimensions,
                "ranges": other.ranges, "reduce_dims": sorted(other.reduce_dims),
            }
        cache = DerivedCache(source.node_dir, selected, extra_parameters={
            "spatial_analysis": SPATIAL_ANALYSIS_VERSION, "options": options,
            "libraries": {name: version(name) for name in ("easyclimate", "xeofs", "scipy", "numba")},
            **({"preprocess_key": preprocess_key} if preprocess_key is not None else {}),
        })
        operation = f"spatial_{request.method}"
        cached = cache.read_dataset(operation, validate=_check_result)
        if cached is None:
            roles = ("lat", "lon") if is_pattern else ("time", "lat", "lon")
            field = _array(selected, roles, pattern=is_pattern)
            reference = _array(other, roles if is_pattern else ("time",), pattern=is_pattern) if other is not None else None
            result = _compute(field, reference, request)
            _check_result(result)
            result = cache.write(operation, result, filename=source.filename)
        else:
            result, _ = cached
        return _response(result, request, selected, other, cache, cached is not None)
