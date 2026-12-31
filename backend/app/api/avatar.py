"""当前工作台的用户头像。"""

import os
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from PIL import Image, ImageOps
from starlette.concurrency import run_in_threadpool

from app.core.errors import ApiError

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])
MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 16_000_000


@router.get("/avatar", summary="读取用户头像")
def get_avatar(request: Request) -> Response:
    path = request.app.state.settings_path.with_name("user-avatar.png")
    headers = {"Cache-Control": "no-store"}
    try:
        return Response(path.read_bytes(), media_type="image/png", headers=headers)
    except FileNotFoundError:
        return RedirectResponse("/user-icon.svg", headers=headers)


def save_avatar(data: bytearray, path: Path) -> None:
    try:
        with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as source:
            if source.width * source.height > MAX_PIXELS:
                raise ApiError(status_code=422, code="AVATAR_DIMENSIONS", message="图片超过 1600 万像素，请缩小后上传。")
            oriented = ImageOps.exif_transpose(source)
            avatar = ImageOps.fit(oriented.convert("RGBA"), (256, 256), method=Image.Resampling.LANCZOS)
            avatar.info.clear()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ApiError(status_code=422, code="INVALID_AVATAR", message="无法读取图片，请上传有效的 PNG、JPEG 或 WebP 图片。") from None

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            try:
                avatar.save(temp, format="PNG")
                temp.close()
                os.replace(temp.name, path)
            finally:
                Path(temp.name).unlink(missing_ok=True)
    except OSError:
        raise ApiError(status_code=500, code="AVATAR_WRITE_FAILED", message="头像保存失败，请检查后端目录权限。") from None


@router.put("/avatar", status_code=204, summary="上传用户头像")
async def upload_avatar(request: Request) -> Response:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise ApiError(status_code=413, code="AVATAR_TOO_LARGE", message="头像文件不能超过 5 MB。")
        data.extend(chunk)
    path = request.app.state.settings_path.with_name("user-avatar.png")
    await run_in_threadpool(save_avatar, data, path)
    return Response(status_code=204)
