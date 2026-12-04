"""PDF 分页流水线：逐页判文本层 → 文本页直出 / 扫描页渲染 → 交给 VLM。

三级降级链（缺依赖不能让场景整个挂掉）：
    pypdfium2 可用  → 正常逐页渲染
    只有 pypdf      → 文本型直出；图像型仅 pno==1 可试 sips（macOS）
    都没有          → sips 首页（macOS）或明确报错，并在结果里标注「仅第 1 页」
"""
from __future__ import annotations

import io
import re
import subprocess
import tempfile
from pathlib import Path

from . import config

try:
    import pypdfium2 as pdfium
except Exception:                                   # noqa: BLE001
    pdfium = None
try:
    from pypdf import PdfReader
except Exception:                                   # noqa: BLE001
    PdfReader = None

PAGE_RANGE_RE = re.compile(r"^(\d{1,3})(?:-(\d{1,3}))?$")
_READABLE = re.compile(r"[0-9A-Za-z\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")


class PdfUnavailable(RuntimeError):
    pass


def probe(data: bytes) -> dict:
    """{'pages': int, 'engine': 'pypdfium2'|'pypdf'|'sips', 'text_capable': bool}"""
    if pdfium is not None:
        try:
            doc = pdfium.PdfDocument(data)
            n = len(doc)
            doc.close()
            return {"pages": n, "engine": "pypdfium2", "text_capable": PdfReader is not None}
        except Exception:                           # noqa: BLE001
            pass
    if PdfReader is not None:
        try:
            return {"pages": len(PdfReader(io.BytesIO(data)).pages),
                    "engine": "pypdf", "text_capable": True}
        except Exception:                           # noqa: BLE001
            pass
    return {"pages": 1, "engine": "sips", "text_capable": False}


def readable_ratio(s: str) -> float:
    """可读字符占比；空白不计入分母，避免整页留白把比例稀释成误判。"""
    chars = [c for c in s if not c.isspace()]
    if not chars:
        return 0.0
    return sum(1 for c in chars if _READABLE.match(c)) / len(chars)


def has_garbled_run(s: str, run: int = 20) -> bool:
    """连续 N 个不可读字符 → 判乱码（防「半正常半乱码」骗过整页比例）。"""
    n = 0
    for c in s:
        n = n + 1 if (not _READABLE.match(c) and not c.isspace()) else 0
        if n >= run:
            return True
    return False


def classify_pages(data: bytes, max_pages: int) -> dict[int, str]:
    """{页码: 'text'|'garbled'|'scan'}，逐页判定，绝不把乱码喂给模型。"""
    if PdfReader is None:
        return {}
    min_chars = int(config.cfg("VLM_PDF_TEXT_MIN_CHARS") or 100)
    ratio_min = float(config.cfg("VLM_PDF_TEXT_RATIO") or 0.8)
    reader = PdfReader(io.BytesIO(data))
    out: dict[int, str] = {}
    for pno in range(1, min(len(reader.pages), max_pages) + 1):
        try:
            t = reader.pages[pno - 1].extract_text() or ""
        except Exception:                           # noqa: BLE001 - 单页异常当扫描页
            out[pno] = "scan"; continue
        if len(t.strip()) < min_chars:
            out[pno] = "scan"
        elif readable_ratio(t) < ratio_min or has_garbled_run(t):
            out[pno] = "garbled"
        else:
            out[pno] = "text"
    return out


def page_text(data: bytes, pno: int) -> str:
    if PdfReader is None:
        return ""
    try:
        return (PdfReader(io.BytesIO(data)).pages[pno - 1].extract_text() or "").strip()
    except Exception:                               # noqa: BLE001
        return ""


def render_page(data: bytes, pno: int, dpi: int) -> bytes:
    """pypdfium2 → PNG bytes；缺依赖且 pno==1 时 sips 兜底，其余抛 PdfUnavailable。"""
    if pdfium is not None:
        try:
            doc = pdfium.PdfDocument(data)
            if pno > len(doc):
                doc.close(); raise PdfUnavailable(f"第 {pno} 页不存在")
            page = doc[pno - 1]
            bitmap = page.render(scale=float(dpi) / 72.0)
            pil = bitmap.to_pil()
            doc.close()
            buf = io.BytesIO()
            pil.convert("RGB").save(buf, "PNG", optimize=True)
            return buf.getvalue()
        except PdfUnavailable:
            raise
        except Exception as e:                      # noqa: BLE001
            raise PdfUnavailable(f"第 {pno} 页渲染失败：{e}") from e
    if pno == 1 and _sips_available():
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.pdf"; dst = Path(td) / "p1.png"
            src.write_bytes(data)
            r = subprocess.run(["sips", "-s", "format", "png", str(src), "--out", str(dst)],
                               capture_output=True, timeout=30)
            if r.returncode == 0 and dst.is_file():
                return dst.read_bytes()
    raise PdfUnavailable("缺少 pypdfium2，无法渲染该页；请安装依赖或改用文本型 PDF")


def _sips_available() -> bool:
    import shutil
    return shutil.which("sips") is not None


def resolve_range(spec: str | None, total: int, hard_max: int) -> tuple[int, int, int, bool]:
    """返回 (start, end, total, truncated)。用户范围 ∩ 硬上限 ∩ 实际页数。"""
    total = max(1, int(total or 1))
    start, end = 1, min(total, hard_max)
    if spec:
        m = PAGE_RANGE_RE.match(str(spec).strip())
        if m:
            a = max(1, int(m.group(1)))
            b = int(m.group(2)) if m.group(2) else a
            start, end = min(a, b), max(a, b)
            end = min(end, start + hard_max - 1, total)
    truncated = total > end or (bool(spec) and end < total)
    return start, min(end, total), total, truncated
