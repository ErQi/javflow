"""图片处理：校验、2:3 裁剪与 JPEG 输出（Pillow）。"""

from __future__ import annotations

import io

from PIL import Image


class ImageError(RuntimeError):
    """图片无法解析。"""


def open_image(data: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as exc:  # noqa: BLE001 - Pillow 的异常类型较多
        raise ImageError(f"无法解析图片：{exc}") from exc
    return image.convert("RGB")


def crop_to_ratio(image: Image.Image, ratio: float = 2 / 3, *, bias: float = 0.45) -> Image.Image:
    """裁剪到指定宽高比（默认 2:3），``bias`` 控制纵向保留位置（0 顶部，1 底部）。"""
    width, height = image.size
    if width <= 0 or height <= 0:
        raise ImageError("图片尺寸无效")
    current = width / height
    if abs(current - ratio) < 0.02:
        return image.copy()
    if current > ratio:  # 太宽：裁两侧
        new_width = max(1, round(height * ratio))
        left = (width - new_width) // 2
        return image.crop((left, 0, left + new_width, height))
    # 太高：裁上下，按 bias 保留主体
    new_height = max(1, round(width / ratio))
    top = max(0, min(height - new_height, round((height - new_height) * bias)))
    return image.crop((0, top, width, top + new_height))


def encode_jpeg(image: Image.Image, quality: int = 92) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality, optimize=True)
    return buffer.getvalue()
