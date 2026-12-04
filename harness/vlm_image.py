"""图片归一化：EXIF 转正 → 最长边 1920 → PNG/JPEG 择一；长图纵向切片。

只缩不放。关掉 VLM_MAX_SIDE 时若图片没有 EXIF 旋转，直接返回原字节，
避免二次编码损失；旋转过的必须重编码，否则 VLM 看到的方向还是错的。
"""
from __future__ import annotations

import hashlib
import io

try:
    from PIL import Image, ImageOps
except Exception:                                   # noqa: BLE001 - 缺 Pillow 时走原字节
    Image = ImageOps = None

from . import config

IMAGE_MIME = {
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "gif": "image/gif", "bmp": "image/bmp", "webp": "image/webp",
    "tif": "image/tiff", "tiff": "image/tiff", "heic": "image/heic",
    "heif": "image/heif", "ico": "image/x-icon", "svg": "image/svg+xml",
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _mime_of(im, name: str | None) -> str:
    ext = (name or "").rsplit(".", 1)[-1].lower() if name and "." in name else ""
    if ext in IMAGE_MIME:
        return IMAGE_MIME[ext]
    fmt = (getattr(im, "format", "") or "").upper()
    return {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp",
            "GIF": "image/gif", "BMP": "image/bmp", "TIFF": "image/tiff"}.get(fmt, "image/png")


def _few_colors(im) -> bool:
    """颜色数 <=4096 视为截图/图表类，用 PNG 保住文字锐度。"""
    try:
        return im.convert("RGB").getcolors(maxcolors=4096) is not None
    except Exception:                               # noqa: BLE001
        return False


def _encode(im, mime_hint: str) -> tuple[bytes, str]:
    buf = io.BytesIO()
    if (im.mode in ("RGBA", "LA", "P") and _few_colors(im)) or mime_hint == "image/png" and _few_colors(im):
        im.convert("RGBA").save(buf, "PNG", optimize=True)
        return buf.getvalue(), "image/png"
    im.convert("RGB").save(
        buf, "JPEG",
        quality=int(config.cfg("VLM_JPEG_QUALITY") or 88),
        optimize=True, progressive=True)
    return buf.getvalue(), "image/jpeg"


def normalize(data: bytes, name: str | None = None) -> tuple[bytes, str, tuple[int, int]]:
    """返回 (规范化字节, mime, 尺寸)。缺 Pillow 时原样返回（降级）。"""
    if Image is None:
        mime = "image/png"
        ext = (name or "").rsplit(".", 1)[-1].lower() if name and "." in name else ""
        mime = IMAGE_MIME.get(ext, mime)
        return data, mime, (0, 0)
    side = int(config.cfg("VLM_MAX_SIDE") or 0)
    im0 = Image.open(io.BytesIO(data))
    w0, h0 = im0.size
    im = ImageOps.exif_transpose(im0)
    w, h = im.size
    mime = _mime_of(im, name)
    need_scale = bool(side and max(w, h) > side)
    rotated = (w, h) != (w0, h0)
    if not need_scale and not rotated:
        return data, mime, im.size               # 原字节，绝不二次编码
    if need_scale:
        im.thumbnail((side, side), Image.LANCZOS)   # 只缩不放
    out, out_mime = _encode(im, mime)
    return out, out_mime, im.size


def normalize_tiles(data: bytes, name: str | None = None) -> list[tuple[bytes, str, tuple[int, int]]]:
    """长图纵向切片。返回 [(bytes, mime, (y0,y1))]；普通图只有一片。

    相邻切片保留 12% 重叠，避免一行文字正好被切开；y 严格递增。
    """
    base = normalize(data, name)
    ratio = float(config.cfg("VLM_TILE_RATIO") or 0)
    if ratio <= 0 or Image is None:
        return [(base[0], base[1], (0, 0))]
    b, mime, size = base
    w, h = size
    if not w or not h or h / max(1, w) <= ratio:
        return [(b, mime, (0, h))]
    im = Image.open(io.BytesIO(b)); im.load()
    w, h = im.size
    side = int(config.cfg("VLM_MAX_SIDE") or 1920)
    tile_h = min(side, max(640, int(w * ratio)))
    overlap = max(1, int(tile_h * 0.12))
    step = max(1, tile_h - overlap)
    tiles: list[tuple[bytes, str, tuple[int, int]]] = []
    y = 0
    while y < h:
        y2 = min(h, y + tile_h)
        crop = im.crop((0, y, w, y2))
        out, out_mime = _encode(crop, mime)
        tiles.append((out, out_mime, (y, y2)))
        if y2 >= h:
            break
        y += step
    return tiles or [(b, mime, (0, h))]


def to_data_uri(data: bytes, mime: str) -> str:
    import base64
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
