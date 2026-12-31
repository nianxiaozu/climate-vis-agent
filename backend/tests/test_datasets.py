import re
import shutil
from pathlib import Path

import numpy as np
import pytest
import xarray as xr
from fastapi.testclient import TestClient

from app.services.dataset_store import DatasetStore

EXPECTED_METADATA = {
    "filename": "sample_climate.nc",
    "dimensions": {"time": 2, "lat": 2},
    "variables": [
        {
            "name": "temperature",
            "dimensions": ["time", "lat"],
            "shape": [2, 2],
            "dtype": "float32",
            "attributes": {
                "units": "K",
                "valid_range": [1.0, 5.0],
            },
        }
    ],
    "coordinates": [
        {
            "name": "lat",
            "dimensions": ["lat"],
            "shape": [2],
            "dtype": "float64",
            "attributes": {"units": "degrees_north"},
        },
        {
            "name": "time",
            "dimensions": ["time"],
            "shape": [2],
            "dtype": "int64",
            "attributes": {"long_name": "sample time"},
        },
    ],
    "attributes": {
        "title": "Synthetic climate sample",
        "version": 2,
    },
}


@pytest.fixture
def sample_netcdf(tmp_path: Path) -> Path:
    """
    生成用于上传与元数据断言的样例 NetCDF 夹具。

    以 xarray 构造含 time、lat 坐标的二维 float32 temperature 变量，附带 units 与
    valid_range 变量属性、坐标属性以及 title、version 全局属性；文件以 netcdf4 引擎
    写入 tmp_path/sample_climate.nc，其结构与 EXPECTED_METADATA 对应。

    Args:
        tmp_path (Path): pytest 提供的临时目录。

    Returns:
        Path: 样例 NetCDF 文件路径。
    """
    dataset = xr.Dataset(
        data_vars={
            "temperature": (
                ("time", "lat"),
                np.array(
                    [[1.5, 2.5], [3.5, 4.5]],
                    dtype=np.float32,
                ),
                {
                    "units": "K",
                    "valid_range": np.array(
                        [1.0, 5.0],
                        dtype=np.float32,
                    ),
                },
            )
        },
        coords={
            "time": (
                "time",
                np.array([0, 1]),
                {"long_name": "sample time"},
            ),
            "lat": (
                "lat",
                np.array([10.0, 20.0]),
                {"units": "degrees_north"},
            ),
        },
        attrs={
            "title": "Synthetic climate sample",
            "version": np.int64(2),
        },
    )
    path = tmp_path / "sample_climate.nc"
    dataset.to_netcdf(path, engine="netcdf4")
    return path


def _upload_sample(
    client: TestClient,
    sample_netcdf: Path,
) -> dict[str, str]:
    """
    上传样例 NetCDF 并校验基本响应后返回其载荷。

    以 multipart 形式把文件字节提交到 /api/v1/datasets/upload，断言 201、dataset_id
    为 32 位十六进制串、filename 为 sample_climate.nc；供多个需要已上传数据集的用例复用。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。

    Returns:
        dict[str, str]: 上传接口返回的 dataset_id 与 filename。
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
    payload = response.json()
    assert re.fullmatch(r"[0-9a-f]{32}", payload["dataset_id"])
    assert payload["filename"] == "sample_climate.nc"
    return payload


def test_upload_saves_file_under_update_dir(
    client: TestClient,
    store: DatasetStore,
    sample_netcdf: Path,
) -> None:
    """
    验证上传文件按数据集 ID 存入 update 目录且不预先生成缓存。

    调用 _upload_sample 后读取 store.update_dir 下对应 ID 的 sample_climate.nc，
    断言字节与原文件一致，并确认 output_dir 下尚无该数据集目录。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。

    Returns:
        None: 无返回值。
    """
    payload = _upload_sample(client, sample_netcdf)
    dataset_id = payload["dataset_id"]

    stored_file = store.update_dir / dataset_id / "sample_climate.nc"
    assert stored_file.read_bytes() == sample_netcdf.read_bytes()
    assert not (store.output_dir / dataset_id).exists()


def test_list_datasets_is_empty_before_upload(
    client: TestClient,
) -> None:
    """
    验证未上传任何文件时数据集列表为空。

    直接请求 /api/v1/datasets/datalist，断言 200 且 JSON 为空列表，作为列表接口
    的初始状态前置条件。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。

    Returns:
        None: 无返回值。
    """
    response = client.get("/api/v1/datasets/datalist")

    assert response.status_code == 200
    assert response.json() == []


def test_list_datasets_returns_uploaded_files_sorted_by_id(
    client: TestClient,
    sample_netcdf: Path,
) -> None:
    """
    验证数据集列表返回已上传项并按 ID 排序。

    用同一样例文件连续上传两次，请求 datalist 后按 dataset_id 对两次上传载荷排序，
    断言响应与排序结果一致，即接口顺序不依赖文件系统遍历顺序。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。

    Returns:
        None: 无返回值。
    """
    first = _upload_sample(client, sample_netcdf)
    second = _upload_sample(client, sample_netcdf)

    response = client.get("/api/v1/datasets/datalist")

    assert response.status_code == 200
    expected = sorted([first, second], key=lambda item: item["dataset_id"])
    assert response.json() == expected


def test_list_update_files_skips_invalid_and_incomplete_entries(
    store: DatasetStore,
) -> None:
    """
    验证 list_update_files 跳过非法与不完整目录项。

    在 update 目录下构造 .gitkeep、非 ID 名称目录、无文件的空 ID 目录、含两个文件的
    歧义 ID 目录以及恰好一个 .nc 文件的合法 ID 目录；调用 store.list_update_files()
    后断言只返回合法目录的 dataset_id 与 filename。

    Args:
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    store.update_dir.mkdir(parents=True)
    (store.update_dir / ".gitkeep").write_text("", encoding="utf-8")
    (store.update_dir / "not-a-dataset").mkdir()
    (store.update_dir / "not-a-dataset" / "ignored.nc").write_bytes(b"")

    empty_dataset = store.update_dir / ("a" * 32)
    empty_dataset.mkdir()

    ambiguous_dataset = store.update_dir / ("b" * 32)
    ambiguous_dataset.mkdir()
    (ambiguous_dataset / "one.nc").write_bytes(b"")
    (ambiguous_dataset / "two.nc").write_bytes(b"")

    valid_dataset = store.update_dir / ("c" * 32)
    valid_dataset.mkdir()
    (valid_dataset / "real.nc").write_bytes(b"")

    items = store.list_update_files()

    assert [item.model_dump() for item in items] == [
        {"dataset_id": "c" * 32, "filename": "real.nc"}
    ]


def test_upload_keeps_same_named_files_separate(
    client: TestClient,
    store: DatasetStore,
    sample_netcdf: Path,
) -> None:
    """
    验证同名文件多次上传后互不覆盖。

    连续上传同一样例两次，断言两次 dataset_id 不同，且各自 ID 目录下都存在
    sample_climate.nc，说明存储以生成的 ID 隔离同名源文件。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。

    Returns:
        None: 无返回值。
    """
    first = _upload_sample(client, sample_netcdf)
    second = _upload_sample(client, sample_netcdf)

    assert first["dataset_id"] != second["dataset_id"]
    assert (
        store.update_dir / first["dataset_id"] / "sample_climate.nc"
    ).is_file()
    assert (
        store.update_dir / second["dataset_id"] / "sample_climate.nc"
    ).is_file()


def test_download_returns_original_uploaded_file(
    client: TestClient,
    sample_netcdf: Path,
) -> None:
    """
    验证下载接口返回与上传内容完全一致的原始文件。

    上传样例后请求 download 路径，断言 200、响应内容等于原文件字节、
    content-type 以 application/x-netcdf 开头，且 content-disposition 含原文件名。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id = _upload_sample(client, sample_netcdf)["dataset_id"]

    response = client.get(f"/api/v1/datasets/download/{dataset_id}")

    assert response.status_code == 200
    assert response.content == sample_netcdf.read_bytes()
    assert response.headers["content-type"].startswith("application/x-netcdf")
    assert "sample_climate.nc" in response.headers["content-disposition"]


def test_delete_dataset_removes_source_and_cached_datanode(
    client: TestClient,
    store: DatasetStore,
    sample_netcdf: Path,
) -> None:
    """
    验证删除接口同时清除源文件与已构建的 DataNode 缓存。

    上传后先请求元数据以触发缓存构建，确认 update 与 output 目录均存在；
    再发送 DELETE，断言 204、空响应体、两处目录都被移除、列表为空，
    且元数据与下载请求均返回 404。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id = _upload_sample(client, sample_netcdf)["dataset_id"]
    metadata_response = client.get(f"/api/v1/datasets/{dataset_id}")
    assert metadata_response.status_code == 200
    assert (store.update_dir / dataset_id).is_dir()
    assert (store.output_dir / dataset_id).is_dir()

    response = client.delete(f"/api/v1/datasets/delete/{dataset_id}")

    assert response.status_code == 204
    assert response.content == b""
    assert not (store.update_dir / dataset_id).exists()
    assert not (store.output_dir / dataset_id).exists()
    assert client.get("/api/v1/datasets/datalist").json() == []
    assert client.get(f"/api/v1/datasets/{dataset_id}").status_code == 404
    assert (
        client.get(f"/api/v1/datasets/download/{dataset_id}").status_code
        == 404
    )


def test_delete_dataset_removes_source_without_cached_datanode(
    client: TestClient,
    store: DatasetStore,
    sample_netcdf: Path,
) -> None:
    """
    验证删除接口在尚无缓存目录时仍能清除源文件。

    上传后确认 output_dir 下不存在数据集目录，直接发送 DELETE 并断言 204、
    update 目录被移除、数据集列表为空，用于覆盖仅删除源文件的分支。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id = _upload_sample(client, sample_netcdf)["dataset_id"]
    assert not (store.output_dir / dataset_id).exists()

    response = client.delete(f"/api/v1/datasets/delete/{dataset_id}")

    assert response.status_code == 204
    assert not (store.update_dir / dataset_id).exists()
    assert client.get("/api/v1/datasets/datalist").json() == []


def test_delete_dataset_removes_cached_output_when_source_is_missing(
    store: DatasetStore,
) -> None:
    """
    验证源文件缺失时服务层删除仍会清理残留缓存。

    在 output_dir 下手工创建仅含 metadata.json 的数据集目录，直接调用
    store.delete_dataset，断言目录被删除；此用例不经过 HTTP 接口。

    Args:
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id = "d" * 32
    output_dir = store.output_dir / dataset_id
    output_dir.mkdir(parents=True)
    (output_dir / "metadata.json").write_text("{}", encoding="utf-8")

    store.delete_dataset(dataset_id)

    assert not output_dir.exists()


def test_delete_dataset_reports_missing_or_invalid_id(
    client: TestClient,
) -> None:
    """
    验证删除接口对不存在或格式非法的 ID 统一报告 404。

    分别以 32 位全零字符串与 not-a-uuid 请求删除，断言状态码 404 且错误码为
    DATASET_NOT_FOUND，覆盖有效格式但不存在及格式无效两种情况。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。

    Returns:
        None: 无返回值。
    """
    for dataset_id in ("0" * 32, "not-a-uuid"):
        response = client.delete(f"/api/v1/datasets/delete/{dataset_id}")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_dataset_builds_datanode_and_returns_metadata(
    client: TestClient,
    store: DatasetStore,
    sample_netcdf: Path,
) -> None:
    """
    验证元数据接口构建 DataNode 缓存并返回完整元数据。

    上传样例后请求 /api/v1/datasets/{id}，断言响应等于 EXPECTED_METADATA，
    output 目录下存在 metadata.json 与 dataset.zarr，且 update 目录中的源文件保留。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id = _upload_sample(client, sample_netcdf)["dataset_id"]

    response = client.get(f"/api/v1/datasets/{dataset_id}")

    assert response.status_code == 200
    assert response.json() == EXPECTED_METADATA
    node_dir = store.output_dir / dataset_id
    assert (node_dir / "metadata.json").is_file()
    assert (node_dir / "dataset.zarr").is_dir()
    assert (
        store.update_dir / dataset_id / "sample_climate.nc"
    ).is_file()


def test_variable_preview_returns_bounded_edge_samples(client: TestClient, tmp_path: Path) -> None:
    """
    验证变量预览按边界采样限制返回规模。

    构造四维递增数组与标量变量写入 NetCDF 后上传，对 TS 请求 variable-preview，
    断言形状与由 np.ix_ 取边界索引得到的采样值一致；另断言标量变量返回空形状与
    标量值 0，说明预览对大数组的每个维度只取有限个边缘样本。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        tmp_path (Path): pytest 提供的临时目录，用于写入测试数据文件。

    Returns:
        None: 无返回值。
    """
    shape = (2, 4, 8, 10)
    values = np.arange(np.prod(shape), dtype=np.float32).reshape(shape)
    dataset = xr.Dataset({"TS": (("member", "time", "lat", "lon"), values), "scalar": 0})
    path = tmp_path / "sample_climate.nc"
    dataset.to_netcdf(path, engine="netcdf4")
    dataset_id = _upload_sample(client, path)["dataset_id"]
    url = f"/api/v1/datasets/{dataset_id}/variable-preview"

    response = client.get(url, params={"variable": "TS"})

    expected = values[np.ix_([0], [0, 3], [0, 1, 2, 5, 6, 7], [0, 1, 2, 7, 8, 9])]
    assert response.status_code == 200
    assert response.json() == {"shape": list(shape), "values": expected.tolist()}
    assert client.get(url, params={"variable": "scalar"}).json() == {"shape": [], "values": 0}


def test_dataset_reads_cached_datanode_without_update_file(
    client: TestClient,
    store: DatasetStore,
    sample_netcdf: Path,
) -> None:
    """
    验证源文件被移除后仍可从缓存 DataNode 读取元数据。

    上传并请求一次元数据以建立缓存，随后用 shutil.rmtree 删除 update 目录中的源文件，
    再次请求同一 ID，断言 200 且响应与首次完全一致。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id = _upload_sample(client, sample_netcdf)["dataset_id"]
    first_response = client.get(f"/api/v1/datasets/{dataset_id}")
    assert first_response.status_code == 200

    shutil.rmtree(store.update_dir / dataset_id)
    second_response = client.get(f"/api/v1/datasets/{dataset_id}")

    assert second_response.status_code == 200
    assert second_response.json() == first_response.json()


def test_dataset_reports_missing_or_invalid_id(
    client: TestClient,
) -> None:
    """
    验证元数据接口对不存在或格式非法的 ID 报告 404。

    分别请求 32 位全零 ID 与 not-a-uuid，逐一断言状态码 404 且错误码为
    DATASET_NOT_FOUND。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。

    Returns:
        None: 无返回值。
    """
    missing = client.get(f"/api/v1/datasets/{'0' * 32}")
    invalid = client.get("/api/v1/datasets/not-a-uuid")

    for response in (missing, invalid):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_download_reports_missing_id(client: TestClient) -> None:
    """
    验证下载接口对不存在的 ID 报告 404。

    对 32 位全零 ID 请求 download，断言状态码 404 且错误码为 DATASET_NOT_FOUND。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。

    Returns:
        None: 无返回值。
    """
    response = client.get(f"/api/v1/datasets/download/{'0' * 32}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_upload_rejects_unsupported_extension(
    client: TestClient,
    store: DatasetStore,
) -> None:
    """
    验证上传接口拒绝不支持的文件后缀。

    以 text/plain 提交名为 notes.txt 的非 NetCDF 内容，断言 422、错误码
    UNSUPPORTED_FILE_TYPE，且 update_dir 未被创建，说明非法请求不产生落盘副作用。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    response = client.post(
        "/api/v1/datasets/upload",
        files={"file": ("notes.txt", b"not a NetCDF file", "text/plain")},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
    assert not store.update_dir.exists()


def test_upload_requires_file(client: TestClient) -> None:
    """
    验证上传接口在缺少文件字段时返回校验错误。

    不带 files 参数请求 upload，断言 422 且错误码为 VALIDATION_ERROR，
    覆盖 FastAPI 对必填 UploadFile 的校验。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。

    Returns:
        None: 无返回值。
    """
    response = client.post("/api/v1/datasets/upload")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_dataset_rejects_invalid_netcdf_and_cleans_output(
    client: TestClient,
    store: DatasetStore,
) -> None:
    """
    验证非法 NetCDF 内容在读取时报错并清理生成的输出目录。

    上传名为 broken.nc 但内容为普通文本的文件并断言 201，随后请求元数据，
    断言 422、错误码 INVALID_NETCDF_FILE，且 output_dir 下对应数据集目录不存在，
    说明构建缓存失败时不会留下残留目录。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。

    Returns:
        None: 无返回值。
    """
    upload_response = client.post(
        "/api/v1/datasets/upload",
        files={
            "file": (
                "broken.nc",
                b"this is not a NetCDF file",
                "application/x-netcdf",
            )
        },
    )
    assert upload_response.status_code == 201
    dataset_id = upload_response.json()["dataset_id"]

    response = client.get(f"/api/v1/datasets/{dataset_id}")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_NETCDF_FILE"
    assert not (store.output_dir / dataset_id).exists()


def test_dataset_routes_are_documented(client: TestClient) -> None:
    """
    验证数据集相关路由与请求体在 OpenAPI 文档中正确声明。

    读取 /openapi.json 的 paths，断言已移除的 inspect 路径不存在，并核对列表、
    上传、下载、元数据与删除路径的方法；再检查 upload 的 multipart/form-data
    请求体以及 datalist 的 200 响应数组 schema 引用 DatasetItem。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。

    Returns:
        None: 无返回值。
    """
    paths = client.get("/openapi.json").json()["paths"]

    assert "/api/v1/datasets/inspect" not in paths
    assert "get" in paths["/api/v1/datasets/datalist"]
    assert "post" in paths["/api/v1/datasets/upload"]
    assert "get" in paths["/api/v1/datasets/download/{dataset_id}"]
    assert "get" in paths["/api/v1/datasets/{dataset_id}"]
    assert "delete" in paths["/api/v1/datasets/delete/{dataset_id}"]
    upload_operation = paths["/api/v1/datasets/upload"]["post"]
    assert "multipart/form-data" in upload_operation["requestBody"]["content"]
    list_schema = paths["/api/v1/datasets/datalist"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    assert list_schema["type"] == "array"
    assert list_schema["items"] == {
        "$ref": "#/components/schemas/DatasetItem"
    }


def test_cache_write_failure_is_not_a_bad_upload(client, store, sample_netcdf, monkeypatch):
    """
    验证缓存写入失败被归为服务端错误且不影响已上传源文件。

    局部导入 easyclimate，用 monkeypatch 把 DataNode.to_zarr 替换为抛 OSError 的
    fail_write 以模拟磁盘写满；上传样例后请求元数据，断言 500、错误码
    DATANODE_WRITE_ERROR、output 目录下无残留，且 get_download_file 返回的源文件
    字节仍与上传内容一致。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。
        monkeypatch (pytest.MonkeyPatch): 用于替换 DataNode.to_zarr 的夹具。

    Returns:
        None: 无返回值。
    """
    import easyclimate as ecl

    dataset_id = _upload_sample(client, sample_netcdf)["dataset_id"]

    def fail_write(self, path):
        """
        模拟 DataNode 写盘失败。

        作为 easyclimate.DataNode.to_zarr 的替换桩，忽略传入的目标路径并固定抛出
        OSError("disk full")，使元数据请求走 DATANODE_WRITE_ERROR 分支；
        不执行任何写入操作。

        Args:
            path (Path): 缓存写入目标路径，桩函数不读取该参数。

        Returns:
            None: 无返回值。
        """
        raise OSError("disk full")

    monkeypatch.setattr(ecl.DataNode, "to_zarr", fail_write)
    response = client.get(f"/api/v1/datasets/{dataset_id}")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "DATANODE_WRITE_ERROR"
    assert not (store.output_dir / dataset_id).exists()
    assert store.get_download_file(dataset_id).read_bytes() == sample_netcdf.read_bytes()


def test_corrupt_cache_is_reported_as_read_failure(client, store, sample_netcdf):
    """
    验证损坏的缓存被报告为读取失败而非其他错误。

    上传并成功请求一次元数据生成缓存，随后把 metadata.json 覆写为不完整的 "{"，
    再次请求同一路径，断言 500 且错误码为 DATANODE_READ_ERROR。

    Args:
        client (TestClient): 使用临时存储的 HTTP 测试客户端。
        store (DatasetStore): 指向临时目录的数据集存储夹具。
        sample_netcdf (Path): 样例 NetCDF 文件路径夹具。

    Returns:
        None: 无返回值。
    """
    dataset_id = _upload_sample(client, sample_netcdf)["dataset_id"]
    url = f"/api/v1/datasets/{dataset_id}"
    assert client.get(url).status_code == 200
    (store.output_dir / dataset_id / "metadata.json").write_text("{", encoding="utf-8")
    response = client.get(url)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "DATANODE_READ_ERROR"
