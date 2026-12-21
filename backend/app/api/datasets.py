from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory

from fastapi import APIRouter, File, UploadFile

from app.core.errors import ApiError, ErrorResponse
from app.schemas.datasets import DatasetMetadata
from app.services.files import NetCDFReadError, read_netcdf_metadata

router = APIRouter(prefix="/api/v1/datasets", tags=["datasets"])

ALLOWED_SUFFIXES = {".nc", ".nc4", ".cdf"}


@router.post(
    "/inspect",
    response_model=DatasetMetadata,
    summary="读取上传 NetCDF 文件的元数据",
    responses={
        422: {
            "model": ErrorResponse,
            "description": "请求校验失败、文件类型不支持或文件不是可读取的 NetCDF",
        }
    },
)
def inspect_dataset(file: UploadFile = File(...)) -> DatasetMetadata:
    """将上传的 NetCDF 文件读取到临时路径并返回元数据。"""
    filename = Path((file.filename or "").replace("\\", "/")).name
    suffix = Path(filename).suffix.lower()

    try:
        if not filename or suffix not in ALLOWED_SUFFIXES:
            raise ApiError(
                status_code=422,
                code="UNSUPPORTED_FILE_TYPE",
                message="仅支持 .nc、.nc4 或 .cdf 格式的 NetCDF 文件。",
                details={"filename": filename},
            )

        with TemporaryDirectory(prefix="climate-vis-inspect-") as temp_dir:
            temp_path = Path(temp_dir) / f"upload{suffix}"
            with temp_path.open("wb") as destination:
                copyfileobj(file.file, destination)

            try:
                return read_netcdf_metadata(temp_path, filename=filename)
            except NetCDFReadError as exc:
                raise ApiError(
                    status_code=422,
                    code="INVALID_NETCDF_FILE",
                    message="上传文件不是可读取的 NetCDF 文件。",
                    details={"filename": filename},
                ) from exc
    finally:
        file.file.close()
