"""编排数据选择、派生结果复用与 API 响应构建。"""

from math import prod
from typing import Any

import xarray as xr

from app.core.errors import ApiError
from app.processing.selection import ResolvedSelection, resolve_selection
from app.processing.serialization import coordinate_values, text_attribute, to_json_safe
from app.processing.preprocess.spatial_field import (
    compute_climatology,
    compute_regional_mean,
    compute_spatial_difference,
    compute_spatial_std,
)
from app.schemas.datasets import (
    ClimatologyResponse,
    DimensionMapping,
    RegionalMeanResponse,
    Selection,
    SpatialFieldRequest,
    SpatialFieldResponse,
    VariableDataRequest,
    VariableDataResponse,
    VariablePreviewResponse,
)
from app.services.conversation_store import ConversationStore
from app.services.dataset_store import DatasetStore
from app.services.derived_cache import DerivedCache
from app.services.nodes import DatasetNodeReadError
from config.app_config import app_config


def save_dimension_mapping(
    store: DatasetStore,
    mappings: ConversationStore,
    dataset_id: str,
    variable: str,
    dimensions: DimensionMapping,
) -> None:
    """
    校验变量与维度角色映射，校验通过后保存到会话存储。

    在 store.open_dataset 的上下文中先调用 resolve_selection，验证变量和
    dimensions 能用于数据选择，避免把无效映射写入数据库；通过后再由
    mappings.save_variable_mapping 按数据集 ID 与变量名持久化映射。写库是本
    函数唯一的外部副作用，校验失败时不会写入。

    Args:
        store (DatasetStore): 数据集存储，用于打开数据集做校验。
        mappings (ConversationStore): 维度映射的持久化存储。
        dataset_id (str): 目标数据集 ID。
        variable (str): 要保存映射的变量名。
        dimensions (DimensionMapping): 角色到维度名的映射。

    Returns:
        None: 无返回值。
    """
    with store.open_dataset(dataset_id) as opened:
        resolve_selection(opened.dataset, Selection(variable=variable, dimensions=dimensions))
        mappings.save_variable_mapping(dataset_id, variable, dimensions)


def _check_output(data: xr.DataArray, dims: list[str]) -> None:
    """
    在加载数据前检查输出维度的坐标与数值规模。

    逐个确认 dims 中的维度在 data 中存在坐标，否则抛出 MISSING_COORDINATE；
    再按这些维度尺寸的乘积与 app_config.max_result_values 比较，超过上限时
    抛出 RESULT_TOO_LARGE 并附带数量与上限，提示缩小范围或增加平均维度。
    只读取 coords 与 sizes，不触发实际数组计算，用于避免生成过大的 JSON 响应。

    Args:
        data (xr.DataArray): 已完成切片与可选降维的数据数组。
        dims (list[str]): 最终响应保留的维度名列表。

    Returns:
        None: 无返回值。
    """
    for dim in dims:
        if dim not in data.coords:
            raise ApiError(
                status_code=422,
                code="MISSING_COORDINATE",
                message="输出维度缺少坐标数组。",
                details={"field": "coordinates", "dimension": dim},
            )
    count = prod(data.sizes[dim] for dim in dims)
    limit = app_config.max_result_values
    if count > limit:
        raise ApiError(
            status_code=422,
            code="RESULT_TOO_LARGE",
            message=f"结果超过 {limit} 个数据值，请缩小范围或增加平均维度。",
            details={"field": "variable", "count": count, "limit": limit},
        )


def get_variable_data(
    store: DatasetStore, dataset_id: str, request: VariableDataRequest
) -> VariableDataResponse:
    """
    返回变量切片（可选平均降维）后的数据、坐标与属性。

    在 store.open_dataset 的上下文中解析请求，输出维度为结果维度中去掉
    reduce_dims 的部分，先由 _check_output 校验坐标与规模；存在归约维度时通过
    DerivedCache 复用 "variable_data" 结果，未命中则对归约维度求保留属性的
    均值并写入缓存。最后把坐标、JSON 安全的值、单位、long_name、形状和缓存
    命中标志组装为 VariableDataResponse。

    Args:
        store (DatasetStore): 数据集存储，用于打开原始 DataNode。
        dataset_id (str): 数据集 ID。
        request (VariableDataRequest): 变量选择、范围与可选的平均维度。

    Returns:
        VariableDataResponse: 切片（或降维）结果及其坐标、属性和缓存状态。
    """
    with store.open_dataset(dataset_id) as opened:
        selected = resolve_selection(opened.dataset, request)
        result = selected.data
        dims = [dim for dim in result.dims if dim not in selected.reduce_dims]
        _check_output(result, dims)
        hit = False
        if selected.reduce_dims:
            cache = DerivedCache(opened.node_dir, selected)
            cached = cache.read("variable_data")
            if cached is None:
                average = result.mean(dim=selected.reduce_dims, keep_attrs=True)
                result = cache.write("variable_data", average, method="slice_and_optional_mean")
            else:
                result, _ = cached
                hit = True

        return VariableDataResponse(
            variable=selected.variable,
            dimensions=selected.dimensions,
            dims=dims,
            coordinates={dim: coordinate_values(result, dim) for dim in dims},
            values=to_json_safe(result.values),
            units=text_attribute(result, "units"),
            long_name=text_attribute(result, "long_name"),
            shape=list(result.shape),
            cache_hit=hit,
        )


def get_variable_preview(
    store: DatasetStore, dataset_id: str, variable: str
) -> VariablePreviewResponse:
    """
    返回原始变量形状及有界的边缘样本值供前端预览。

    从选择结果中取出变量的底层数组并读取形状；空数组直接返回空 values。
    非空时按维度从高到低构造索引器：剩余维度多于 3 时只取首片，否则仅在长度
    足够时取首尾各若干个元素（最后两维为 3 个，其余为 1 个），因此最多读取
    2 × 6 × 6 个原始值，再经 to_json_safe 转成 JSON。保留各维度，不做平均或
    重采样。

    Args:
        store (DatasetStore): 数据集存储，用于打开原始 DataNode。
        dataset_id (str): 数据集 ID。
        variable (str): 要预览的数据变量名。

    Returns:
        VariablePreviewResponse: 变量的完整形状与采样得到的数值。
    """
    with store.open_dataset(dataset_id) as opened:
        data = resolve_selection(opened.dataset, Selection(variable=variable)).data.variable
        shape = list(data.shape)
        if data.size == 0:
            return VariablePreviewResponse(shape=shape, values=[])

        # 保留各维度；最多读取 2 × 6 × 6 个原始值，再将样本转换为 JSON。
        indexers: list[slice | list[int]] = []
        for axis, size in enumerate(shape):
            axes_left = data.ndim - axis
            edge = 3 if axes_left <= 2 else 1
            if axes_left > 3:
                indexers.append(slice(0, 1))
            elif size > 2 * edge:
                indexers.append([*range(edge), *range(size - edge, size)])
            else:
                indexers.append(slice(None))

        values = to_json_safe(data[tuple(indexers)].values)
        return VariablePreviewResponse(shape=shape, values=values)


def _get_climatology(
    selected: ResolvedSelection, cache: DerivedCache
) -> tuple[xr.DataArray, bool]:
    """
    读取气候态派生缓存，未命中时按时间维计算并写入。

    先以 "climatology" 操作名查缓存，命中时直接返回结果并标记 True；未命中时
    调用 compute_climatology 对所选数据求时间平均，再由 cache.write 写入缓存，
    附带计算方法、时间步数及等权/无空间权重等元信息，返回时标记 False。

    Args:
        selected (ResolvedSelection): 已完成解析与切片的空间数据选择。
        cache (DerivedCache): 绑定该选择的派生缓存。

    Returns:
        tuple[xr.DataArray, bool]: 气候态空间场，以及是否命中已有缓存。
    """
    cached = cache.read("climatology")
    if cached is not None:
        return cached[0], True

    field = cache.write(
        "climatology",
        compute_climatology(selected),
        method="arithmetic_mean_over_time",
        time_count=selected.data.sizes[selected.dimensions["time"]],
        time_weighting="equal",
        spatial_weighting="none",
    )
    return field, False


def _field_payload(
    result: xr.DataArray, selected: ResolvedSelection, cache: DerivedCache, hit: bool,
) -> dict[str, Any]:
    """
    把空间场结果整理为气候态/空间场响应共用的字段字典。

    按选择中的 lat、lon 角色转置结果，导出两维坐标、JSON 安全的值、原始时间
    步数、单位与 long_name，并附上缓存命中标志和缓存键；返回的字典可直接
    展开传给 ClimatologyResponse 或其子类 SpatialFieldResponse，后者再补充
    baseline_time_range。

    Args:
        result (xr.DataArray): 已计算或回读的二维空间场。
        selected (ResolvedSelection): 已完成解析的数据选择，提供维度角色与原始时间步数。
        cache (DerivedCache): 派生缓存，提供缓存键。
        hit (bool): 本次结果是否来自已有缓存。

    Returns:
        dict[str, Any]: 空间场响应的公共字段字典。
    """
    lat, lon = selected.dimensions["lat"], selected.dimensions["lon"]
    field = result.transpose(lat, lon)
    return {
        "lat": coordinate_values(field, lat),
        "lon": coordinate_values(field, lon),
        "values": to_json_safe(field.values),
        "time_count": selected.data.sizes[selected.dimensions["time"]],
        "units": text_attribute(field, "units"),
        "long_name": text_attribute(field, "long_name"),
        "cache_hit": hit,
        "cache_key": cache.key,
    }


def get_climatology(
    store: DatasetStore, dataset_id: str, selection: Selection,
) -> ClimatologyResponse:
    """
    计算或复用气候态时间平均场并返回气候态响应。

    在 store.open_dataset 的上下文中按 spatial=True 解析选择，先用 lat、lon
    两维检查坐标和输出规模，再基于该选择创建 DerivedCache 并交给
    _get_climatology 计算或回读，最后用 _field_payload 组装
    ClimatologyResponse。

    Args:
        store (DatasetStore): 数据集存储，用于打开原始 DataNode。
        dataset_id (str): 数据集 ID。
        selection (Selection): 变量、维度角色及范围选择。

    Returns:
        ClimatologyResponse: 气候态场坐标、数值、时间步数与缓存信息。
    """
    with store.open_dataset(dataset_id) as opened:
        selected = resolve_selection(opened.dataset, selection, spatial=True)
        lat, lon = selected.dimensions["lat"], selected.dimensions["lon"]
        _check_output(selected.data, [lat, lon])
        cache = DerivedCache(opened.node_dir, selected)
        result, hit = _get_climatology(selected, cache)
        return ClimatologyResponse(**_field_payload(result, selected, cache, hit))


def _resolve_baseline(dataset: xr.Dataset, request: SpatialFieldRequest) -> ResolvedSelection:
    """
    用请求中的基准时段解析基准期数据选择，并改写时间范围错误字段。

    复制请求并把 time_range 替换为 baseline_time_range，再按 spatial=True 调用
    resolve_selection；仅当 ApiError 的 details 中 field 为 "time_range" 时，
    以相同状态码和错误码重新抛出并把提示与 field 改为
    "baseline_time_range"，其他错误原样传播，便于前端定位基准时段参数。

    Args:
        dataset (xr.Dataset): 已打开的数据集。
        request (SpatialFieldRequest): 含方法、基准时段与选择信息的空间场请求。

    Returns:
        ResolvedSelection: 基准时段对应的已切片数据选择。
    """
    baseline_request = request.model_copy(update={"time_range": request.baseline_time_range})
    try:
        return resolve_selection(dataset, baseline_request, spatial=True)
    except ApiError as exc:
        if exc.details.get("field") != "time_range":
            raise
        raise ApiError(
            status_code=exc.status_code, code=exc.code, message="基准时段范围无效。",
            details={**exc.details, "field": "baseline_time_range"},
        ) from exc


def get_spatial_field(
    store: DatasetStore, dataset_id: str, request: SpatialFieldRequest,
) -> SpatialFieldResponse:
    """
    按请求方法生成气候态、时间标准差或差值空间场响应。

    在 store.open_dataset 上下文中按 spatial=True 解析选择并检查二维输出规模。
    climatology 直接使用绑定选择的缓存调用 _get_climatology；其余方法在
    difference 时先用 _resolve_baseline 解析基准期，再把方法与基准时段范围
    写入缓存的额外参数，按 spatial_field_<method> 复用结果，未命中时分别
    计算差值场或标准差场并落盘。响应由 _field_payload 组装，并补上基准时段范围。

    Args:
        store (DatasetStore): 数据集存储，用于打开原始 DataNode。
        dataset_id (str): 数据集 ID。
        request (SpatialFieldRequest): 数据选择、方法与可选基准时段。

    Returns:
        SpatialFieldResponse: 空间场坐标、数值、时间步数、基准时段与缓存信息。
    """
    with store.open_dataset(dataset_id) as opened:
        selected = resolve_selection(opened.dataset, request, spatial=True)
        _check_output(selected.data, [selected.dimensions["lat"], selected.dimensions["lon"]])
        if request.method == "climatology":
            cache = DerivedCache(opened.node_dir, selected)
            result, hit = _get_climatology(selected, cache)
            return SpatialFieldResponse(**_field_payload(result, selected, cache, hit))

        baseline = _resolve_baseline(opened.dataset, request) if request.method == "difference" else None
        baseline_range = baseline.ranges["time"] if baseline is not None else None
        cache = DerivedCache(
            opened.node_dir, selected,
            extra_parameters={"method": request.method, "baseline_time_range": baseline_range},
        )
        operation = f"spatial_field_{request.method}"
        cached = cache.read(operation)
        if cached is None:
            field = compute_spatial_difference(selected, baseline) if baseline else compute_spatial_std(selected)
            result = cache.write(operation, field)
        else:
            result, _ = cached
        return SpatialFieldResponse(
            **_field_payload(result, selected, cache, cached is not None),
            baseline_time_range=baseline_range,
        )


def get_regional_mean(
    store: DatasetStore, dataset_id: str, selection: Selection
) -> RegionalMeanResponse:
    """
    计算或复用区域平均时间序列及其全时段平均值。

    在 store.open_dataset 上下文中按 spatial=True 解析选择，以 time 维检查输出
    规模并创建 DerivedCache。命中 "regional_mean" 缓存时同时检查元数据中的
    overall_mean，缺失即视为结构损坏并抛出 DatasetNodeReadError，气候态缓存
    状态仅通过文件是否存在判断；未命中时先取得气候态场，再由
    compute_regional_mean 求逐时间步空间平均与全场平均，并连同元信息写入缓存。
    响应包含时间坐标、序列值、总平均、单位、long_name 及两种缓存命中状态。

    Args:
        store (DatasetStore): 数据集存储，用于打开原始 DataNode。
        dataset_id (str): 数据集 ID。
        selection (Selection): 变量、维度角色及范围选择。

    Returns:
        RegionalMeanResponse: 区域平均序列、全时段平均值与缓存状态。
    """
    with store.open_dataset(dataset_id) as opened:
        selected = resolve_selection(opened.dataset, selection, spatial=True)
        time = selected.dimensions["time"]
        _check_output(selected.data, [time])
        cache = DerivedCache(opened.node_dir, selected)
        cached = cache.read("regional_mean")
        if cached is not None:
            series, metadata = cached
            if "overall_mean" not in metadata:
                raise DatasetNodeReadError(cache.path("regional_mean"))
            overall = metadata["overall_mean"]
            # 同时展示气候态缓存状态，命中序列时只检查文件是否存在。
            climate_hit = cache.exists("climatology")
        else:
            field, climate_hit = _get_climatology(selected, cache)
            series, overall = compute_regional_mean(selected, field)
            series = cache.write(
                "regional_mean",
                series,
                method="unweighted_spatial_mean",
                spatial_weighting="none",
                climatology_cache_key=cache.key,
                overall_mean=overall,
            )

        return RegionalMeanResponse(
            time=coordinate_values(series, time),
            values=to_json_safe(series.values),
            overall_mean=overall,
            units=text_attribute(series, "units"),
            long_name=text_attribute(series, "long_name"),
            climatology_cache_hit=climate_hit,
            cache_hit=cached is not None,
        )
