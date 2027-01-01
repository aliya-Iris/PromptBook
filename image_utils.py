"""Pillow 图片预览生成与安全清理。

界面里的缩略图、详情大图和全屏放大图都只读取这里生成的预览图，
不会回头读取 original_path 指向的原文件。
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from database import get_base_dir

PREVIEW_MAX_EDGE = 1600
PREVIEW_JPEG_QUALITY = 88
ALPHA_BACKGROUND = (245, 245, 245)  # 浅灰白 #F5F5F5
SUPPORTED_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


class ImageImportError(Exception):
    """原图无法读取或无法生成预览图。"""


def get_previews_dir() -> Path:
    """默认预览目录：程序同级 data/previews。"""
    return get_base_dir() / "data" / "previews"


def _base_previews_dir(previews_dir: str | Path | None) -> Path:
    if previews_dir is None:
        return get_previews_dir()
    return Path(previews_dir)


def preview_path(
    filename: str,
    previews_dir: str | Path | None = None,
) -> Path:
    """把数据库里的预览文件名解析成目录内的安全路径。"""
    if not isinstance(filename, str) or not filename:
        raise ValueError("预览文件名不能为空")
    if Path(filename).name != filename or Path(filename).suffix.lower() != ".jpg":
        raise ValueError("预览文件名不合法")
    base = _base_previews_dir(previews_dir).resolve()
    candidate = (base / filename).resolve()
    if candidate.parent != base:
        raise ValueError("预览文件必须位于预览目录内")
    return candidate


def _flatten_to_rgb(image: Image.Image) -> Image.Image:
    """透明或带透明调色板的图片铺浅灰白底，其余统一转 RGB。"""
    has_alpha = (
        image.mode in ("RGBA", "LA", "PA", "RGBa", "La")
        or "transparency" in image.info
    )
    if has_alpha:
        rgba = image.convert("RGBA")
        background = Image.new(
            "RGBA", rgba.size, ALPHA_BACKGROUND + (255,)
        )
        return Image.alpha_composite(background, rgba).convert("RGB")
    return image.convert("RGB")


def _resize_to_limit(image: Image.Image) -> Image.Image:
    width, height = image.size
    longest = max(width, height)
    if longest <= PREVIEW_MAX_EDGE:
        return image

    scale = PREVIEW_MAX_EDGE / longest
    new_width = min(PREVIEW_MAX_EDGE, max(1, round(width * scale)))
    new_height = min(PREVIEW_MAX_EDGE, max(1, round(height * scale)))
    return image.resize((new_width, new_height), Image.Resampling.LANCZOS)


def import_image(
    source_path: str | Path,
    previews_dir: str | Path | None = None,
) -> tuple[str, str, str]:
    """生成预览图并返回 (preview_filename, original_path, original_filename)。

    步骤严格为：Pillow 读取 → EXIF 转正 → 透明铺底转 RGB →
    等比缩小到最长边不超过 1600px → JPEG(quality=88)。
    失败不会留下半成品预览文件，也不会修改原图。
    """
    source = Path(source_path).expanduser().resolve()
    original_path = str(source)
    original_filename = source.name
    target_dir = _base_previews_dir(previews_dir)
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ImageImportError(f"无法创建预览目录：{exc}") from exc

    preview_filename = f"{uuid.uuid4()}.jpg"
    target = target_dir / preview_filename
    try:
        with Image.open(source) as opened:
            image = ImageOps.exif_transpose(opened)
            image = _flatten_to_rgb(image)
            image = _resize_to_limit(image)
            image.save(
                target,
                format="JPEG",
                quality=PREVIEW_JPEG_QUALITY,
            )
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombError,
    ) as exc:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise ImageImportError(
            "无法读取或转换这张图片，请确认它是有效的 PNG、JPG、WEBP 或 BMP 图片。"
        ) from exc

    return preview_filename, original_path, original_filename


def delete_preview(
    filename: str,
    previews_dir: str | Path | None = None,
) -> bool:
    """安全删除一张预览图；已不存在视为成功，真实删除失败返回 False。"""
    if not filename:
        return True
    try:
        target = preview_path(filename, previews_dir)
    except ValueError:
        return False
    try:
        target.unlink()
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def delete_previews(
    filenames: Iterable[str],
    previews_dir: str | Path | None = None,
) -> list[str]:
    """批量清理预览图，返回真正删除失败的预览文件名。"""
    failed: list[str] = []
    for filename in filenames:
        if filename and not delete_preview(filename, previews_dir):
            failed.append(filename)
    return failed
