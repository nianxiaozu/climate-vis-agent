"""当前工作台的用户头像。"""

import os
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated

from fastapi import APIRouter, Request, Response
from fastapi import Path as PathParam
from fastapi.responses import RedirectResponse
from PIL import Image, ImageOps
from starlette.concurrency import run_in_threadpool

from app.core.errors import ApiError

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])
MAX_BYTES = 5 * 1024 * 1024
MAX_DIMENSION = 1024
DEFAULT_PRESET = 1
PRESET_COUNT = 7
PRESET_NUMBERS = {str(number).encode(): number for number in range(1, PRESET_COUNT + 1)}


def avatar_path(request: Request) -> Path:
    return request.app.state.settings_path.with_name("user-avatar")


def read_avatar(path: Path) -> bytes:
    # Keep previously uploaded avatars until the user changes their avatar.
    for candidate in (path, path.with_suffix(".png")):
        try:
            return candidate.read_bytes()
        except FileNotFoundError:
            continue
    return str(DEFAULT_PRESET).encode()


@router.get("/avatar", summary="读取用户头像")
def get_avatar(request: Request) -> Response:
    data = read_avatar(avatar_path(request))
    headers = {"Cache-Control": "no-store"}
    preset = PRESET_NUMBERS.get(data)
    if preset is not None:
        return RedirectResponse(f"/user-icon{preset}.svg", headers=headers)
    return Response(data, media_type="image/png", headers=headers)


@router.get("/avatar/selection", summary="读取当前预设头像编号")
def get_avatar_selection(request: Request, response: Response) -> dict[str, int | None]:
    response.headers["Cache-Control"] = "no-store"
    return {"preset": PRESET_NUMBERS.get(read_avatar(avatar_path(request)))}


def save_avatar(data: bytearray, path: Path) -> None:
    try:
        with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as source:
            if max(source.size) > MAX_DIMENSION:
                raise ApiError(status_code=422, code="AVATAR_DIMENSIONS", message="图片宽度和高度均不能超过 1024 像素。")
            oriented = ImageOps.exif_transpose(source)
            avatar = ImageOps.fit(oriented.convert("RGBA"), (256, 256), method=Image.Resampling.LANCZOS)
            avatar.info.clear()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ApiError(status_code=422, code="INVALID_AVATAR", message="无法读取图片，请上传有效的 PNG、JPEG 或 WebP 图片。") from None

    encoded = BytesIO()
    avatar.save(encoded, format="PNG")
    write_avatar(path, encoded.getvalue())


def write_avatar(path: Path, data: bytes) -> None:
    # Store the PNG or the preset number through the same atomic replacement.
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            try:
                temp.write(data)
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
    await run_in_threadpool(save_avatar, data, avatar_path(request))
    return Response(status_code=204)


@router.put("/avatar/preset/{preset}", status_code=204, summary="选择预设用户头像")
def select_avatar(request: Request, preset: Annotated[int, PathParam(ge=1, le=PRESET_COUNT)]) -> Response:
    write_avatar(avatar_path(request), str(preset).encode())
    return Response(status_code=204)


@router.delete("/avatar", status_code=204, summary="恢复默认用户头像")
def reset_avatar(request: Request) -> Response:
    return select_avatar(request, DEFAULT_PRESET)
