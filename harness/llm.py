"""模型调用：OpenAI 兼容流式接口、分片 tool_calls 累积、真实 usage、可取消、摘要。"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from typing import Any, Callable

import httpx

from . import config, net, tools

log = logging.getLogger("harness.llm")

# 只对「等一下大概率能好」的状态重试。4xx 里除 408/425/429 外都是请求本身有问题
# （key 错、参数不支持、额度用完），重试只是白烧时间和上下文。
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
RETRYABLE_EXC = (
    httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
    httpx.WriteTimeout, httpx.PoolTimeout, httpx.RemoteProtocolError,
)
RETRY_MAX_DELAY = 8.0


def is_retryable_status(code: int) -> bool:
    return code in RETRYABLE_STATUS


def retry_delay(resp, attempt: int, base: float) -> float:
    """指数退避 + 少量抖动。有 Retry-After 先尊重它（只认秒数，日期格式忽略），上限 8s。"""
    delay = min(base * (2 ** attempt), RETRY_MAX_DELAY)
    if resp is not None:
        headers = getattr(resp, "headers", None)
        raw = headers.get("retry-after") if headers is not None else None
        if raw:
            try:
                delay = min(max(float(raw), 0.0), RETRY_MAX_DELAY)
            except (TypeError, ValueError):
                pass
    return round(min(delay + random.uniform(0, 0.25), RETRY_MAX_DELAY), 3)


async def wait_retry(run, seconds: float) -> bool:
    """可被「停止」打断的等待。返回 True 表示用户取消了本轮。"""
    if run is None:
        await asyncio.sleep(seconds)
        return False
    if seconds <= 0:
        return run.cancel.is_set()
    try:
        await asyncio.wait_for(run.cancel.wait(), timeout=seconds)
        return True
    except asyncio.TimeoutError:
        return False


def _retry_budget() -> tuple[int, float]:
    return (max(0, int(config.cfg("LLM_RETRY_MAX"))),
            max(0.0, float(config.cfg("LLM_RETRY_BASE_DELAY"))))


async def _post_json(client, url: str, payload: dict, *, tag: str, run=None):
    """非流式请求 + 短重试（标题 / 摘要用）。返回 Response，调用方自己解析。"""
    max_retry, base = _retry_budget()
    attempt = 0
    while True:
        try:
            r = await client.post(url, headers=_headers(), json=payload)
        except RETRYABLE_EXC as e:
            if attempt >= max_retry:
                raise net.NetworkFailure(
                    f"{tag}连接失败（已重试 {attempt} 次）：{type(e).__name__}: {e}") from e
            d = retry_delay(None, attempt, base)
            log.warning("%s 连接异常，%.1fs 后第 %d 次重试：%s", tag, d, attempt + 1, e)
            if await wait_retry(run, d):
                raise asyncio.CancelledError()
            attempt += 1
            continue
        if is_retryable_status(r.status_code):
            if attempt >= max_retry:
                return r
            d = retry_delay(r, attempt, base)
            log.warning("%s 返回 %s，%.1fs 后第 %d 次重试", tag, r.status_code, d, attempt + 1)
            if await wait_retry(run, d):
                raise asyncio.CancelledError()
            attempt += 1
            continue
        return r


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {config.cfg('DEEPSEEK_API_KEY')}",
            "Content-Type": "application/json"}


def _chat_url() -> str:
    """主对话与标题请求共用同一个端点，保证 key / base_url 完全一致。"""
    return str(config.cfg("DS_BASE_URL")).rstrip("/") + "/chat/completions"


def _payload(messages: list[dict], stream: bool, model: str) -> dict[str, Any]:
    p: dict[str, Any] = {
        "model": model, "messages": messages,
        "tools": tools.TOOLS, "tool_choice": "auto", "stream": stream,
    }
    if config.cfg("THINKING"):
        p["thinking"] = {"type": "enabled"}
    # v0.5.7：推理强度是独立设置项（默认 high），对应 reasoning_effort。
    # 之前它被硬编码在 THINKING 分支里 —— 关掉思考就完全不发，设置项会形同虚设。
    # 现在与「是否输出思考过程」解耦，始终随主对话请求发送；端点不认时下方自动去掉重试。
    p["reasoning_effort"] = str(config.cfg("REASONING_EFFORT") or "high").strip()
    if stream:
        p["stream_options"] = {"include_usage": True}
    return p


def _usage(chunk: dict) -> tuple[int, int]:
    u = chunk.get("usage") or {}
    if not u:
        return 0, 0
    return int(u.get("prompt_tokens", 0) or 0), int(u.get("completion_tokens", 0) or 0)


async def _stream_once(messages: list[dict], run, emit: Callable, opts: dict) -> dict:
    """一轮完整的上游请求：建立连接 → M01 退避重试 → 逐行读 SSE。

    `opts` 由外层 `net.arun` 给：第一次是空字典（直连），失败后是代理参数。
    """
    model = str(config.cfg("DS_MODEL"))
    acc: dict[str, Any] = {"content": "", "reasoning": "", "tool_calls": [],
                           "usage": {"in": 0, "out": 0}}
    url = _chat_url()
    timeout = httpx.Timeout(180.0, connect=20.0)
    payload = _payload(messages, True, model)

    max_retry, base = _retry_budget()
    attempt = 0
    async with httpx.AsyncClient(timeout=timeout, **opts) as client:
        async def send(body: dict):
            req = client.build_request("POST", url, headers=_headers(), json=body)
            return await client.send(req, stream=True)

        # 重试只覆盖「请求建立阶段」：此刻流还没开始消费，重发是幂等的。
        # 一旦开始逐行读 SSE，中途断掉就不能整轮重发 —— 会重复吐出已经推给前端的
        # delta，宁可报错让本轮结束，也不制造两份回答。
        while True:
            try:
                r = await send(payload)
            except RETRYABLE_EXC as e:
                if attempt >= max_retry:
                    raise net.NetworkFailure(
                        f"模型接口连接失败（已重试 {attempt} 次）：{type(e).__name__}: {e}") from e
                d = retry_delay(None, attempt, base)
                log.warning("模型接口连接异常，%.1fs 后第 %d 次重试：%s", d, attempt + 1, e)
                if await wait_retry(run, d):
                    return acc
                attempt += 1
                continue

            if r.status_code == 400:
                # 部分兼容端点不支持 stream_options / reasoning_effort。
                # 按报错里提到的字段逐个去掉后重发一次（v0.5.7：推理强度独立后新增后者）。
                body = (await r.aread()).decode("utf-8", "replace")
                await r.aclose()
                low = body.lower()
                drop = []
                if "stream_options" in low or "stream options" in low:
                    drop.append("stream_options")
                if ("reasoning_effort" in low or "reasoning effort" in low
                        or ("reasoning" in low and "effort" in low)):
                    drop.append("reasoning_effort")
                drop = [k for k in drop if k in payload]
                if not drop:
                    raise RuntimeError(f"模型接口 400: {body[:600]}")
                for k in drop:
                    payload.pop(k, None)
                # payload 已改，回到循环顶部重发，顺带复用上面的连接异常重试
                continue

            if is_retryable_status(r.status_code):
                if attempt >= max_retry:
                    body = (await r.aread()).decode("utf-8", "replace")
                    await r.aclose()
                    raise net.NetworkFailure(
                        f"模型接口 {r.status_code}（已重试 {attempt} 次）: {body[:600]}")
                d = retry_delay(r, attempt, base)
                log.warning("模型接口 %s，%.1fs 后第 %d 次重试", r.status_code, d, attempt + 1)
                await r.aclose()
                if await wait_retry(run, d):
                    return acc
                attempt += 1
                continue

            if r.status_code != 200:
                body = (await r.aread()).decode("utf-8", "replace")
                await r.aclose()
                raise RuntimeError(f"模型接口 {r.status_code}: {body[:600]}")
            break

        # 流一旦开始逐行读，就绝不能整轮重发：会重复吐出已推给前端的 delta。
        # 这里把中途断开包装成普通 RuntimeError 并切断 __cause__，外层 arun
        # 认不出网络失败，自然既不会换代理、也不会重发。`from None` 是刻意的。
        try:
            try:
                async for line in r.aiter_lines():
                    if run.cancel.is_set():
                        await r.aclose()
                        break
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    tin, tout = _usage(chunk)
                    if tin or tout:
                        acc["usage"]["in"] += tin
                        acc["usage"]["out"] += tout
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    d = choices[0].get("delta") or {}
                    if d.get("content"):
                        acc["content"] += d["content"]
                        await emit(run, "answer", {"text": d["content"]}, persist=False)
                    if config.cfg("THINKING") and d.get("reasoning_content"):
                        acc["reasoning"] += d["reasoning_content"]
                        await emit(run, "thought", {"text": d["reasoning_content"]}, persist=False)
                    for tc in d.get("tool_calls") or []:
                        i = int(tc.get("index", 0))
                        while len(acc["tool_calls"]) <= i:
                            acc["tool_calls"].append({"id": "", "name": "", "arguments": ""})
                        t = acc["tool_calls"][i]
                        t["id"] = tc.get("id") or t["id"]
                        f = tc.get("function") or {}
                        t["name"] = f.get("name") or t["name"]
                        t["arguments"] += f.get("arguments") or ""
            except Exception as e:                  # noqa: BLE001
                raise RuntimeError(
                    "模型接口 SSE 流中途断开，本轮结束（不重发，避免重复输出）："
                    f"{type(e).__name__}: {e}") from None
        finally:
            await r.aclose()
    return acc


async def stream_chat(messages: list[dict], run, emit: Callable) -> dict:
    """上游 SSE 逐 delta 推给前端；返回累积的内容 / 思考 / 工具调用 / usage。

    外层 `net.arun` 负责「直连优先，连不上换代理再试一轮」，内层是 M01 的
    429 / 5xx 退避重试。两者都只在请求建立阶段生效，SSE 开始读后不重发。
    """
    acc = await net.arun(lambda opts: _stream_once(messages, run, emit, opts),
                         "模型接口")
    acc["tool_calls"] = [t for t in acc["tool_calls"] if t["name"]]
    return acc


SUMMARIZER = """把下面的 Agent 会话片段压缩成一份结构化中文摘要，供后续继续工作使用。
必须保留：用户目标、已确认的事实、涉及的文件路径与关键命令、已发生的错误与结论、
已批准/已拒绝的操作、后台任务与 job_id、尚未完成的待办。不要复述寒暄，不要编造没出现过的内容。
输出纯文本，分点，控制在 1200 字以内。

--- 会话片段 ---
"""


# v0.4.2：把「要求」放 system，把「内容」放 user。之前把指令与对话一起塞进 user，
# 模型（尤其 flash 类快模型）会直接把要求复述成答案 —— 实机出现过标题变成
# 「我们需要回答中文标题，不超过18字，」。再叠一层严格校验，凡是在复述指令一律丢弃。
# v0.4.3：按用户指定的方案收敛 —— 提示词就这一句，第一轮「问题-回答」放 user，
# 用与 Agent 完全相同的 key / base_url / model，等回复，回复即标题。
# 之前那版把长指令塞进 user，flash 类模型直接把要求复述成标题（实机出现过
# 「我们需要回答中文标题，不超过18字，」）。短提示 + 指令与内容分角色，是最稳的组合。
TITLE_PROMPT = "依据下述对话内容取一个中文标题，不要超过25字。只允许回复标题本身，不要回复其它任何内容。"

# v0.5.5 实机 bug：「Mojave版Chrome高CPU原」是 clean_title 按 18 码点硬切出来的。
# v0.5.6 用户要求：提示词放宽到 25 字，且 clean_title 完全不干预长度 ——
# 不硬切、不按长度拒绝、不改写，尽可能保留模型给的完整标题。
# 长度约束由 TITLE_PROMPT 交给模型；代码只做格式清洗与「复述指令」拦截。
# TITLE_MAX_CHARS 仅用于 local_title 本地兜底的自然断点，clean_title 不引用它。
TITLE_MAX_CHARS = 40

# 只拦「明显在复述指令 / 解释」的回复，不误伤正常标题（正常标题里也可能有「起一个」）。
# 命中这些词就判定模型没按提示词办事，交给本地兜底，界面上绝不显示指令残片。
TITLE_META_WORDS = (
    "不超过", "字以内", "个字", "请输出", "只输出", "不要输出", "不要解释", "不要引号",
    "根据下面", "这一轮", "概括用户", "回答中文", "中文标题", "我们需要", "我需要",
    "标题要求", "生成标题", "以下是", "输出标题", "请给出", "要求如下", "摘要如下",
    "作为标题", "会话标题", "依据下述", "对话内容", "标题如下", "建议标题",
    "标题可以是", "取一个中文",
)


def clean_title(raw: str) -> str | None:
    """把模型回复变成可直接显示的标题。

    顺序很关键：先在原文里救引号中的候选标题，最后才剥首尾包装引号。
    之前先 strip 引号会把「…可能"XXX"」的右引号剥掉，导致救不回来。
    """
    if not raw:
        return None
    s = str(raw).strip()
    s = s.splitlines()[0].strip() if s else ""
    # 「标题：xxx」「建议标题为：xxx」等常见包装
    s = re.sub(r"^(建议)?(标题|title|会话标题|答案)\s*(可以是|为|如下|是)?\s*[:：]?\s*",
               "", s, flags=re.I).strip()
    s = s.rstrip("。.!！,，、：:；;~ ")
    if not s:
        return None
    # 复述式回复（模型把思考过程写在 content 里）：从引号里救回它给出的标题，
    # 救不回才判无效走本地兜底，界面绝不显示指令残片。
    if any(k in s for k in TITLE_META_WORDS):
        # 上限放开：引号里的候选标题原样救回，不再因长度被截断
        cand = re.findall(r"[\"'「」《》]([^\"'「」《》]{2,})[\"'「」《》]", s)
        if not cand:
            return None
        s = cand[-1].strip().rstrip("。.!！,，、：:；;~ ")
    # 到这里才剥首尾包装引号（"xxx" / 「xxx」）
    s = s.strip().strip('"\'“”「」《》`*# ').strip()
    if not s or any(k in s for k in TITLE_META_WORDS):
        return None
    # v0.5.6：长度完全交给 TITLE_PROMPT（25 字），这里既不硬切也不按长度拒绝。
    # 模型给了多长就保留多长；前端列表 15 码点显示 …，hover 可见完整值。
    # 只有「复述指令 / 解释」才由上面的 TITLE_META_WORDS 拦掉，那是内容质量，不是长度。
    return s or None


def local_title(user_text: str) -> str:
    """本地兜底：去掉礼貌前缀 + 取第一个分句，比直接截前 18 字可读得多。"""
    flat = " ".join(str(user_text or "").split())
    flat = re.sub(r"^(请帮我|帮我|请|麻烦你|麻烦|能不能|可以帮我|你可以|给我|我想|我要)\s*", "", flat)
    for sep in ("\n", "。", "！", "？", "；", "，", ",", "、"):
        if sep in flat:
            head = flat.split(sep)[0].strip()
            if len(head) >= 4:
                flat = head
                break
    flat = flat.strip().rstrip("。.!！,，、：:；;")
    if len(flat) > TITLE_MAX_CHARS:
        # 兜底也不生切：找最后一个自然断点（空格 / 中英交界 / 标点），断在完整词后加 …
        cut = flat[:TITLE_MAX_CHARS]
        bp = max(cut.rfind(" "), cut.rfind("，"), cut.rfind("。"), cut.rfind("、"),
                 cut.rfind("/"), cut.rfind("-"))
        if bp >= 8:
            cut = cut[:bp]
        else:
            # 没有自然断点时回退到「中英文交界」，避免把 Chrome / CPU 劈成两半
            m = list(re.finditer(r"(?<=[\u4e00-\u9fff])(?=[A-Za-z])|(?<=[A-Za-z])(?=[\u4e00-\u9fff])", cut))
            if m and m[-1].end() >= 8:
                cut = cut[:m[-1].end()]
        flat = cut.rstrip(".,/-_ ") + "…"
    return flat or "新会话"


async def generate_title(user_text: str, answer_text: str) -> tuple[str | None, tuple[int, int], str]:
    """把第一轮「问题-回答」发给同一个模型，等回复，回复清洗后作为会话标题。

    与 Agent 主链路共用 _chat_url() / _headers() / DS_MODEL —— key、接口、模型三者同源。
    v0.5.1：标题请求**显式关闭思考**（"thinking": {"type": "disabled"}）。主会话开了
    THINKING 时，deepseek-flash 会把整段思考写进 reasoning_content、content 为空，
    上一版因此报「模型只返回了思考内容」。标题是几秒钟的轻量请求，不需要思考。
    端点若不认识 thinking 参数（400），自动去掉该字段重试一次。
    """
    timeout = max(3.0, float(config.cfg("AUTO_TITLE_TIMEOUT") or 20))
    conversation = ("【用户问题】\n" + str(user_text)[:800]
                    + "\n\n【Agent 回答】\n" + str(answer_text)[:800])
    payload = {
        "model": str(config.cfg("DS_MODEL")), "stream": False,
        "messages": [
            {"role": "system", "content": TITLE_PROMPT},
            {"role": "user", "content": conversation},
        ],
        # 64：32 在模型偶尔啰嗦时会被服务端按 token 掐断，同样可能留半截词
        "max_tokens": 64,
        "thinking": {"type": "disabled"},      # 关键：标题不走思考
    }
    async def once(opts: dict) -> dict:
        pl = dict(payload)
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10.0), **opts) as c:
            r = await _post_json(c, _chat_url(), pl, tag="标题接口")
            if r.status_code == 400 and "thinking" in pl:
                body = (await r.aread()).decode("utf-8", "replace")
                if "thinking" in body.lower():       # 兼容端点不认识该参数
                    pl = {k: v for k, v in pl.items() if k != "thinking"}
                    r = await _post_json(c, _chat_url(), pl, tag="标题接口")
            if r.status_code != 200:
                body = (await r.aread()).decode("utf-8", "replace")
                if net.is_retryable_status(r.status_code):
                    raise net.NetworkFailure(f"标题接口 {r.status_code}: {body[:300]}")
                raise RuntimeError(f"标题接口 {r.status_code}: {body[:300]}")
            return r.json()

    try:
        data = await net.arun(once, "标题接口")
        u = data.get("usage") or {}
        msg = ((data.get("choices") or [{}])[0].get("message") or {})
        raw = msg.get("content") or ""
        if not raw:
            # 标题请求已显式关闭思考；若端点仍只回 reasoning_content，那是思考过程，
            # 绝不拿来当标题（「思考后起个名字」这类残片会污染左侧列表）。
            # 直接走本地兜底，失败原因写日志便于排查端点兼容问题。
            return None, (0, 0), "模型只返回了思考内容（reasoning_content），没有 content；标题请求已禁用思考"
        title = clean_title(raw)
        if not title:
            return None, (0, 0), f"回复不像标题，已丢弃：{str(raw)[:200]!r}"
        return title, (int(u.get("prompt_tokens", 0) or 0),
                       int(u.get("completion_tokens", 0) or 0)), ""
    except Exception as e:
        return None, (0, 0), f"{type(e).__name__}: {e}"


async def summarize(text: str) -> tuple[str | None, tuple[int, int]]:
    model = str(config.cfg("SUMMARIZE_MODEL") or config.cfg("DS_MODEL"))
    payload = {
        "model": model, "stream": False,
        "messages": [{"role": "system", "content": SUMMARIZER},
                     {"role": "user", "content": text[-int(config.cfg("SUMMARIZE_MAX_INPUT")):]}],
    }
    url = str(config.cfg("DS_BASE_URL")).rstrip("/") + "/chat/completions"

    async def once(opts: dict):
        async with httpx.AsyncClient(timeout=60.0, **opts) as c:
            r = await _post_json(c, url, payload, tag="摘要接口")
            if r.status_code != 200:
                if net.is_retryable_status(r.status_code):
                    raise net.NetworkFailure(f"摘要接口 {r.status_code}")
                log.warning("摘要接口 %s，本轮降级为硬截断", r.status_code)
                return None, (0, 0)
            data = r.json()
            u = data.get("usage") or {}
            return (data["choices"][0]["message"]["content"],
                    (int(u.get("prompt_tokens", 0) or 0), int(u.get("completion_tokens", 0) or 0)))

    try:
        return await net.arun(once, "摘要接口")
    except Exception:
        return None, (0, 0)
