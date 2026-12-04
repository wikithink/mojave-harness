"""多模态 VLM：图片 / PDF → 文字。OpenAI 兼容 /v1/chat/completions。

v0.5.16 / v0.6.4 场景化改造（相对上一版）：
- R1：502/429/超时按 llm.RETRYABLE_STATUS 退避重试，不再一次就死；VLM_TIMEOUT 60→150。
- R5：图片 EXIF 转正 + 最长边 1920 归一化、p2 三段提示词协议、sha256 结果缓存。
- C ：PDF 逐页判文本层，文本页 0 次 VLM，扫描页渲染后逐页识别，页数上限显式截断。
- 契约不变：VLM_MARK、parse(name,data,prompt=None) 签名、/vlm/parse 端点。

密钥只来自启动环境变量 VLM_API_KEY（config.SECRET_KEYS），不落库、不回传前端、不进日志。
本地文件以 data:…;base64 内嵌下发，服务端无需反连本机，走 harness.net 的统一出网策略。
"""
from __future__ import annotations

import base64
import hashlib
import logging
import re
import threading
import time
from pathlib import Path

import httpx

from . import config, db, llm, net, vlm_image, vlm_pdf

log = logging.getLogger("harness.vlm")

DOC_MIME = {"pdf": "application/pdf"}
VLM_MARK = "[VLM 附件解析]"
VLM_FAIL_MARK = "[VLM 附件解析失败]"

OLD_DEFAULT_PROMPT = ("请帮我识别并描述这张图片中的内容；若是文档 / PDF，"
                      "请提取并整理其中的文字、表格与关键数据。")
PROMPT_P2 = """你是精确的图表/文档转写器。只输出图上确实存在的信息，禁止依据常识补全。
按下面三部分顺序输出，直接给内容：不要写任何标题或编号，也不要给段落加方括号标签；
三部分之间用一个空行分隔；不要寒暄、不要复述本提示。

第一部分 · 转写：从上到下、从左到右转写全部文字；表格用 Markdown；代码/公式原样保留。
                 看不清的字用 □，整行不可读写「(该区域不可辨)」。
第二部分 · 结构：图/流程图/架构图：每个节点「名称 | 类型 | 关键文字」；
                 每条连线「起点 -> 终点 | 线型 | 箭头(单向/双向/无) | 线上标签」。方向看不清写「方向不明」，不要猜。
第三部分 · 存疑：列出所有不确定项（颜色、方向、遮挡、字号过小），写清位置与原因；没有就写「无」。

硬约束：颜色/图标仅在能明确分辨时描述；图里没有的模块/角色/箭头/数字一律不得出现；
不要总结、不要评价这幅图"展示了什么理念"。"""

# 旧提示词要求模型照抄「逐字 / 结构 / 存疑」方括号标签，模型会把标签一起输出，
# 看起来就像图里凭空多出来的文字。这里做幂等清洗：新提示词不再要求标签，
# 旧缓存 / 自定义提示词 / 模型没听话时，返回正文前也一律剥掉。
LABEL_RE = re.compile(r"\*{0,2}\[(?:逐字|结构|存疑)\]\*{0,2}[ \t]*[:：]?[ \t]*")


def clean_labels(text: str) -> str:
    """去掉 VLM 正文里的段落标签（不是图片内容）。可重复调用，缓存命中也过一遍。"""
    return LABEL_RE.sub("", str(text or ""))

_GATE_VAL = [0]
_GATE_LOCK = threading.Lock()
_GATE = threading.Semaphore(2)


def supported(name: str) -> bool:
    ext = Path(name or "").suffix.lower().lstrip(".")
    return ext in vlm_image.IMAGE_MIME or ext in DOC_MIME


def mime_of(name: str) -> str:
    ext = Path(name or "").suffix.lower().lstrip(".")
    return vlm_image.IMAGE_MIME.get(ext) or DOC_MIME.get(ext) or "application/octet-stream"


def enabled() -> bool:
    return bool(config.cfg("VLM_API_KEY")) and bool(config.cfg("VLM_BASE_URL")) \
        and bool(config.cfg("VLM_MODEL"))


def endpoint() -> str:
    base = str(config.cfg("VLM_BASE_URL") or "").strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def prompt_version() -> str:
    return str(config.cfg("VLM_PROMPT_VERSION") or "p2")


def prompt_text(mode: str = "describe") -> str:
    """没改过默认提示词的用户升到 p2；自己写过的一律尊重原样。"""
    custom = str(config.cfg("VLM_PROMPT") or "").strip()
    base = PROMPT_P2 if (not custom or custom == OLD_DEFAULT_PROMPT) else custom
    if mode == "transcribe":
        base += "\n\n（本页请完整转写文字，表格用 Markdown，不要省略行。）"
    return base


def cache_key(data: bytes, *, mode: str, page: int | None = None, tag: str = "") -> str:
    h = hashlib.sha256(data).hexdigest()
    return f"{h}:{config.cfg('VLM_MODEL')}:{prompt_version()}:{mode}:{page or 0}:{tag}"


def _gate() -> threading.Semaphore:
    """全局唯一的并发闸门，PDF 页级与图片共用，别开两道。"""
    global _GATE
    n = max(1, int(config.cfg("VLM_CONCURRENCY") or 1))
    with _GATE_LOCK:
        if n != _GATE_VAL[0]:
            _GATE_VAL[0] = n
            _GATE = threading.Semaphore(n)
    return _GATE


class _FinalError(RuntimeError):
    """不该重试的错误（4xx 非重试类 / 网关明确拒绝）。"""


def _post(payload: dict, timeout: float, opts: dict) -> httpx.Response:
    headers = {
        "Authorization": f"Bearer {config.cfg('VLM_API_KEY')}",
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=httpx.Timeout(timeout, connect=10.0), **opts) as c:
        return c.post(endpoint(), headers=headers, json=payload)


def _content_to_text(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict) and c.get("type") == "text":
                parts.append(str(c.get("text") or ""))
            elif isinstance(c, str):
                parts.append(c)
        return "\n".join(p for p in parts if p).strip()
    return ""


def build_payload(uris: list[str], *, mode: str = "describe", text: str | None = None) -> dict:
    """构造 OpenAI 兼容请求体。测试可直接调用校验提示词协议与参数。"""
    content = [{"type": "image_url", "image_url": {"url": u}} for u in uris]
    if len(uris) > 1:
        content.insert(0, {"type": "text", "text":
                           f"（以下是同一张长图按顺序切成的 {len(uris)} 片，相邻片有重叠，请合并理解，不要重复计行。）"})
    content.append({"type": "text", "text": text or prompt_text(mode)})
    body = {
        "model": config.cfg("VLM_MODEL"),
        "messages": [{"role": "user", "content": content}],
        "stream": False,
        "temperature": float(config.cfg("VLM_TEMPERATURE")),
    }
    mt = int(config.cfg("VLM_MAX_TOKENS") or 0)
    if mt > 0:
        body["max_tokens"] = mt
    return body


def _call(payload: dict, timeout: float) -> tuple[str, dict]:
    """一次识别，带 429/5xx/网络退避重试。复用 llm.RETRYABLE_STATUS / retry_delay。"""
    retry_max = max(0, int(config.cfg("VLM_RETRY_MAX")))
    base = max(0.0, float(config.cfg("VLM_RETRY_BASE_DELAY")))
    t0 = time.monotonic()
    last = ""
    for attempt in range(retry_max + 1):
        try:
            r = net.run(lambda opts: _post(payload, timeout, opts), "VLM 接口")
            if r.status_code >= 400:
                msg = f"VLM 接口 HTTP {r.status_code}：{r.text[:300]}"
                if r.status_code in llm.RETRYABLE_STATUS and attempt < retry_max:
                    last = msg
                    time.sleep(llm.retry_delay(r, attempt, base))
                    continue
                raise _FinalError(msg)
            j = r.json()
            choices = j.get("choices") or []
            if not choices:
                raise _FinalError(f"VLM 接口没有返回 choices：{str(j)[:300]}")
            out = _content_to_text((choices[0].get("message") or {}).get("content"))
            if not out:
                raise _FinalError("VLM 返回了空的解析结果")
            return out, {"ms": int((time.monotonic() - t0) * 1000),
                         "attempts": attempt + 1,
                         "usage": j.get("usage") or {}}
        except _FinalError as e:
            raise RuntimeError(str(e)) from e
        except Exception as e:                      # noqa: BLE001 - 网络抖动也重试
            last = str(e)
            if attempt >= retry_max:
                raise RuntimeError(f"VLM 调用失败：{last}") from e
            time.sleep(llm.retry_delay(None, attempt, base))
    raise RuntimeError(f"VLM 调用失败：{last}")


def _check_size(data: bytes) -> None:
    cap = int(config.cfg("VLM_MAX_MB")) * 1024 * 1024
    if len(data) > cap:
        raise RuntimeError(f"文件超过 VLM_MAX_MB={config.cfg('VLM_MAX_MB')} 上限（{len(data)} 字节），请先压缩或转图片")


def describe_image(data: bytes, *, mode: str = "describe", page_no: int | None = None,
                   force: bool = False, name: str | None = None,
                   skip_normalize: bool = False,
                   prompt_override: str | None = None) -> tuple[str, dict]:
    """图片 → 文字。归一化 → 缓存 → _call → 写缓存。"""
    _check_size(data)
    tiles = ([(data, "image/png", (0, 0))]
             if skip_normalize else vlm_image.normalize_tiles(data, name))
    blob = b"".join(t[0] for t in tiles)
    # 显式提示词覆盖必须进缓存键，否则不同 prompt 会串用同一份结果
    tag = f"t{len(tiles)}"
    if prompt_override:
        tag += ":p" + hashlib.sha256(prompt_override.encode("utf-8")).hexdigest()[:8]
    key = cache_key(blob, mode=mode, page=page_no, tag=tag)
    meta: dict = {"kind": "image", "tiles": len(tiles), "page": page_no,
                  "side": int(config.cfg("VLM_MAX_SIDE") or 0),
                  "model": config.cfg("VLM_MODEL"), "prompt_version": prompt_version()}
    if bool(config.cfg("VLM_CACHE")) and not force:
        try:
            hit = db.vlm_cache_get(key)
        except Exception as e:                  # noqa: BLE001 - 缓存故障不影响识别
            log.warning("vlm cache get failed: %s", e)
            hit = None
        if hit:
            meta.update(cached=True, ms=0, text_from_cache=hit.get("kind"))
            return hit["text"], meta
    uris = [vlm_image.to_data_uri(b, m) for b, m, _ in tiles]
    with _gate():
        text, call_meta = _call(build_payload(uris, mode=mode, text=prompt_override),
                                float(config.cfg("VLM_TIMEOUT")))
    meta.update(call_meta); meta["cached"] = False
    if bool(config.cfg("VLM_CACHE")):
        try:
            db.vlm_cache_put(key, text, kind="image" if page_no is None else "pdf-page",
                             model=str(meta.get("model") or ""), ms=int(meta.get("ms") or 0))
        except Exception as e:                  # noqa: BLE001
            log.warning("vlm cache put failed: %s", e)
    return text, meta


def parse_pdf_bytes(data: bytes, name: str, *, mode: str = "auto",
                    pages: str | None = None, force: bool = False,
                    prompt_override: str | None = None) -> tuple[str, dict]:
    """PDF → 分页文字。文本页 0 次 VLM；扫描 / 乱码页渲染后逐页识别。"""
    _check_size(data)
    info = vlm_pdf.probe(data)
    hard_max = max(1, int(config.cfg("VLM_PDF_MAX_PAGES") or 20))
    start, end, total, truncated = vlm_pdf.resolve_range(pages, info["pages"], hard_max)
    kinds = (vlm_pdf.classify_pages(data, end)
             if bool(config.cfg("VLM_PDF_TEXT_FIRST")) else {})
    dpi = int(config.cfg("VLM_PDF_DPI") or 150)
    t0 = time.monotonic()
    parts: list[str] = []
    n_text = n_vlm = n_err = 0
    for pno in range(start, end + 1):
        kind = kinds.get(pno, "scan")
        if kind == "text":
            text = vlm_pdf.page_text(data, pno)
            label = "文本层"
            n_text += 1
        else:
            try:
                png = vlm_pdf.render_page(data, pno, dpi)
                text, _ = describe_image(png, mode="transcribe", page_no=pno,
                                         force=force, name=f"{name}#p{pno}",
                                         skip_normalize=True,
                                         prompt_override=prompt_override)
                label = "识别"
                n_vlm += 1
            except Exception as e:                  # noqa: BLE001 - 单页失败不整本失败
                text = f"[第 {pno} 页解析失败：{e}]"
                label = "失败"
                n_err += 1
        parts.append(f"## 第 {pno} 页（{label}）\n\n{text}")
    ms = int((time.monotonic() - t0) * 1000)
    head = (f"模型 {config.cfg('VLM_MODEL')} · {end - start + 1}/{total} 页 · "
            f"文本型 {n_text} 页 / 图像型 {n_vlm} 页 · {ms / 1000:.1f}s · "
            f"prompt {prompt_version()} · 引擎 {info['engine']}"
            + (f" · 失败 {n_err} 页" if n_err else ""))
    tail = ""
    if truncated:
        tail = (f"\n\n---\n[已截断] 共 {total} 页，本次解析第 {start}–{end} 页"
                f"（VLM_PDF_MAX_PAGES={hard_max}）。如需后续页，"
                f"调用 vision(path, pages=\"{end + 1}-{total}\")。")
    if info["engine"] == "sips":
        tail += "\n\n[降级] 未安装 pypdfium2，系统工具只能输出第 1 页；完整解析请安装依赖。"
    body = head + "\n\n> 机器识别结果，引用原文/数字前请与 PDF 核对；带「存疑」的条目不要当事实使用。\n\n" \
           + "\n\n".join(parts) + tail
    meta = {"kind": "pdf", "pages": end - start + 1, "total": total,
            "text_pages": n_text, "vlm_pages": n_vlm, "failed_pages": n_err,
            "truncated": truncated, "engine": info["engine"], "ms": ms,
            "model": config.cfg("VLM_MODEL"), "prompt_version": prompt_version()}
    return body, meta


def parse_full(name: str, data: bytes, *, mode: str = "auto", pages: str | None = None,
               force: bool = False, prompt: str | None = None) -> tuple[str, dict]:
    """分派入口。返回 (正文, 元信息)。"""
    if not enabled():
        raise RuntimeError("未配置 VLM：请在启动环境变量设置 VLM_API_KEY，并在设置页填 VLM_BASE_URL / VLM_MODEL")
    if not supported(name):
        raise RuntimeError(f"该文件类型不支持 VLM 解析：{name}")
    ext = Path(name or "").suffix.lower().lstrip(".")
    log.info("vlm parse name=%s bytes=%d model=%s endpoint=%s mode=%s",
             name, len(data), config.cfg("VLM_MODEL"), endpoint(), mode)
    if ext in DOC_MIME:
        text, meta = parse_pdf_bytes(data, name, mode=mode, pages=pages, force=force,
                                     prompt_override=prompt)
    else:
        m = "transcribe" if mode == "transcribe" else "describe"
        text, meta = describe_image(data, mode=m, force=force, name=name,
                                    prompt_override=prompt)
    return clean_labels(text), meta


def parse(name: str, data: bytes, prompt: str | None = None) -> str:
    """兼容壳：签名与异常文案与上一版一致，返回纯正文。"""
    return parse_full(name, data, prompt=prompt)[0]


def vision(path: Path, *, mode: str = "auto", pages: str | None = None,
           force: bool = False, prompt: str | None = None) -> tuple[str, dict]:
    """给 vision 工具用：从磁盘读附件并解析。prompt 为用户本轮指令（None 则用默认 p2）。"""
    if not path.is_file():
        raise RuntimeError(f"附件不存在：{path}")
    return parse_full(path.name, path.read_bytes(), mode=mode, pages=pages,
                      force=force, prompt=prompt)
