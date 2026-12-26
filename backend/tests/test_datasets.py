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
    payload = _upload_sample(client, sample_netcdf)
    dataset_id = payload["dataset_id"]

    stored_file = store.update_dir / dataset_id / "sample_climate.nc"
    assert stored_file.read_bytes() == sample_netcdf.read_bytes()
    assert not (store.output_dir / dataset_id).exists()


def test_list_datasets_is_empty_before_upload(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/datasets/datalist")

    assert response.status_code == 200
    assert response.json() == []


def test_list_datasets_returns_uploaded_files_sorted_by_id(
    client: TestClient,
    sample_netcdf: Path,
) -> None:
    first = _upload_sample(client, sample_netcdf)
    second = _upload_sample(client, sample_netcdf)

    response = client.get("/api/v1/datasets/datalist")

    assert response.status_code == 200
    expected = sorted([first, second], key=lambda item: item["dataset_id"])
    assert response.json() == expected


def test_list_update_files_skips_invalid_and_incomplete_entries(
    store: DatasetStore,
) -> None:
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
    dataset_id = _upload_sample(client, sample_netcdf)["dataset_id"]
    assert not (store.output_dir / dataset_id).exists()

    response = client.delete(f"/api/v1/datasets/delete/{dataset_id}")

    assert response.status_code == 204
    assert not (store.update_dir / dataset_id).exists()
    assert client.get("/api/v1/datasets/datalist").json() == []


def test_delete_dataset_removes_cached_output_when_source_is_missing(
    store: DatasetStore,
) -> None:
    dataset_id = "d" * 32
    output_dir = store.output_dir / dataset_id
    output_dir.mkdir(parents=True)
    (output_dir / "metadata.json").write_text("{}", encoding="utf-8")

    store.delete_dataset(dataset_id)

    assert not output_dir.exists()


def test_delete_dataset_reports_missing_or_invalid_id(
    client: TestClient,
) -> None:
    for dataset_id in ("0" * 32, "not-a-uuid"):
        response = client.delete(f"/api/v1/datasets/delete/{dataset_id}")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_dataset_builds_datanode_and_returns_metadata(
    client: TestClient,
    store: DatasetStore,
    sample_netcdf: Path,
) -> None:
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
    missing = client.get(f"/api/v1/datasets/{'0' * 32}")
    invalid = client.get("/api/v1/datasets/not-a-uuid")

    for response in (missing, invalid):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_download_reports_missing_id(client: TestClient) -> None:
    response = client.get(f"/api/v1/datasets/download/{'0' * 32}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_upload_rejects_unsupported_extension(
    client: TestClient,
    store: DatasetStore,
) -> None:
    response = client.post(
        "/api/v1/datasets/upload",
        files={"file": ("notes.txt", b"not a NetCDF file", "text/plain")},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
    assert not store.update_dir.exists()


def test_upload_requires_file(client: TestClient) -> None:
    response = client.post("/api/v1/datasets/upload")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_dataset_rejects_invalid_netcdf_and_cleans_output(
    client: TestClient,
    store: DatasetStore,
) -> None:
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
    import easyclimate as ecl

    dataset_id = _upload_sample(client, sample_netcdf)["dataset_id"]

    def fail_write(self, path):
        raise OSError("disk full")

    monkeypatch.setattr(ecl.DataNode, "to_zarr", fail_write)
    response = client.get(f"/api/v1/datasets/{dataset_id}")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "DATANODE_WRITE_ERROR"
    assert not (store.output_dir / dataset_id).exists()
    assert store.get_download_file(dataset_id).read_bytes() == sample_netcdf.read_bytes()


def test_corrupt_cache_is_reported_as_read_failure(client, store, sample_netcdf):
    dataset_id = _upload_sample(client, sample_netcdf)["dataset_id"]
    url = f"/api/v1/datasets/{dataset_id}"
    assert client.get(url).status_code == 200
    (store.output_dir / dataset_id / "metadata.json").write_text("{", encoding="utf-8")
    response = client.get(url)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "DATANODE_READ_ERROR"
