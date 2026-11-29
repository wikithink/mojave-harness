"""M01 模型调用重试 / M04 长输出头尾保留。

M01：只对 408/425/429/5xx 与连接类异常重试，且仅在「流开始消费之前」。
     SSE 读到一半断掉不整轮重发，否则会把已推给前端的 delta 再吐一遍。
M04：pytest / 编译 / npm 的报错摘要在输出末尾，旧 clip 只留头部会把它们砍掉。
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from harness import config, llm, tools


# ---------------------------------------------------------------- 假响应 / 假客户端

class FakeResp:
    def __init__(self, status=200, lines=None, headers=None, body="", data=None):
        self.status_code = status
        self.headers = headers or {}
        self._lines = lines or []
        self._body = body
        self._data = data
        self.closed = False

    async def aread(self):
        return self._body.encode("utf-8", "replace")

    async def aclose(self):
        self.closed = True

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    def json(self):
        if self._data is not None:
            return self._data
        return json.loads(self._body or "{}")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(str(self.status_code), request=None, response=None)


class FakeClient:
    """按顺序返回预设响应；也可在第一次调用时抛连接异常。"""
    def __init__(self, responses, exc_first=None):
        self.responses = list(responses)
        self.exc_first = exc_first
        self.sends = []
        self.posts = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def build_request(self, method, url, headers=None, json=None, **kw):
        self.sends.append({"method": method, "url": url, "json": dict(json or {})})
        return object()

    async def send(self, req, stream=False):
        if self.exc_first:
            e, self.exc_first = self.exc_first, None
            raise e
        return self.responses.pop(0)

    async def post(self, url, headers=None, json=None, **kw):
        self.posts.append({"url": url, "json": dict(json or {})})
        if self.exc_first:
            e, self.exc_first = self.exc_first, None
            raise e
        return self.responses.pop(0)


def sse(content: str):
    return ["data: " + json.dumps({"choices": [{"delta": {"content": content}}]}),
            "data: [DONE]"]


def run_obj():
    return SimpleNamespace(cancel=asyncio.Event())


async def no_emit(run, kind, payload, persist=True):
    return None


def fast(monkeypatch, max_retry=2):
    monkeypatch.setitem(config.RUNTIME, "LLM_RETRY_BASE_DELAY", 0.0)
    monkeypatch.setitem(config.RUNTIME, "LLM_RETRY_MAX", max_retry)


# ---------------------------------------------------------------- M01 纯函数

def test_retryable_status_and_delay():
    for c in (408, 425, 429, 500, 502, 503, 504):
        assert llm.is_retryable_status(c)
    for c in (200, 400, 401, 403, 404, 422):
        assert not llm.is_retryable_status(c)
    assert llm.retry_delay(None, 0, 0.8) < 1.1
    assert llm.retry_delay(None, 2, 0.8) < 3.5
    assert llm.retry_delay(None, 20, 0.8) <= llm.RETRY_MAX_DELAY
    r = FakeResp(429, headers={"retry-after": "7"})
    assert 7.0 <= llm.retry_delay(r, 0, 0.8) <= llm.RETRY_MAX_DELAY
    assert llm.retry_delay(FakeResp(429, headers={"retry-after": "999"}), 0, 0.8) <= 8.0


def test_retry_config_defaults_and_zero_allowed():
    assert config.DEFAULTS["LLM_RETRY_MAX"] == 2
    assert config.DEFAULTS["LLM_RETRY_BASE_DELAY"] == 0.8
    assert config._coerce("LLM_RETRY_MAX", "0") == 0        # 0 = 关闭重试
    assert isinstance(config._coerce("CLIP_TAIL_RATIO", "0.5"), float)
    assert "LLM_RETRY_MAX" in config.NON_NEGATIVE_INT_KEYS


# ---------------------------------------------------------------- M01 流式主链路

def test_stream_chat_retries_429(monkeypatch):
    fast(monkeypatch)
    bad = FakeResp(429, headers={"retry-after": "0"}, body="rate limited")
    good = FakeResp(200, lines=sse("恢复成功"))
    cli = FakeClient([bad, good])
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda *a, **kw: cli)
    acc = asyncio.run(llm.stream_chat([{"role": "user", "content": "hi"}],
                                      run_obj(), no_emit))
    assert acc["content"] == "恢复成功"
    assert len(cli.sends) == 2 and bad.closed is True


def test_stream_chat_exhausts_and_reports(monkeypatch):
    fast(monkeypatch, max_retry=2)
    rsps = [FakeResp(503, body="down") for _ in range(3)]
    cli = FakeClient(rsps)
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda *a, **kw: cli)
    with pytest.raises(RuntimeError, match="已重试 2 次"):
        asyncio.run(llm.stream_chat([{"role": "user", "content": "hi"}],
                                    run_obj(), no_emit))
    assert len(cli.sends) == 3


def test_stream_chat_no_retry_on_auth_error(monkeypatch):
    fast(monkeypatch)
    cli = FakeClient([FakeResp(401, body="bad key")])
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda *a, **kw: cli)
    with pytest.raises(RuntimeError, match="401"):
        asyncio.run(llm.stream_chat([{"role": "user", "content": "hi"}],
                                    run_obj(), no_emit))
    assert len(cli.sends) == 1                       # 认证错误重试没意义


def test_stream_chat_retries_connection_error(monkeypatch):
    fast(monkeypatch)
    cli = FakeClient([FakeResp(200, lines=sse("OK"))],
                     exc_first=httpx.ConnectError("connection reset"))
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda *a, **kw: cli)
    acc = asyncio.run(llm.stream_chat([{"role": "user", "content": "hi"}],
                                      run_obj(), no_emit))
    assert acc["content"] == "OK" and len(cli.sends) == 2


def test_stream_chat_cancel_during_backoff(monkeypatch):
    fast(monkeypatch)
    bad = FakeResp(429, headers={"retry-after": "0"}, body="busy")
    cli = FakeClient([bad, FakeResp(200, lines=sse("不该出现"))])
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda *a, **kw: cli)
    run = run_obj()
    run.cancel.set()
    acc = asyncio.run(llm.stream_chat([{"role": "user", "content": "hi"}], run, no_emit))
    assert acc["content"] == "" and len(cli.sends) == 1     # 退避期间可被「停止」打断


def test_400_param_fallback_still_works(monkeypatch):
    """v0.5.7 回归：端点不认 reasoning_effort 时去掉该字段重发，不被重试循环吞掉。"""
    fast(monkeypatch)
    bad = FakeResp(400, body='{"error":"unsupported parameter: reasoning_effort"}')
    cli = FakeClient([bad, FakeResp(200, lines=sse("OK"))])
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda *a, **kw: cli)
    acc = asyncio.run(llm.stream_chat([{"role": "user", "content": "hi"}],
                                      run_obj(), no_emit))
    assert acc["content"] == "OK"
    assert "reasoning_effort" in cli.sends[0]["json"]
    assert "reasoning_effort" not in cli.sends[1]["json"]


def test_non_stream_requests_also_retry(monkeypatch):
    """标题 / 摘要是非流式请求，重试同样安全（不会重复输出 delta）。"""
    fast(monkeypatch)
    title_data = {"choices": [{"message": {"content": "创建 README 文档"}}],
                  "usage": {"prompt_tokens": 30, "completion_tokens": 8}}
    cli = FakeClient([FakeResp(429, headers={"retry-after": "0"}),
                      FakeResp(200, data=title_data)])
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda *a, **kw: cli)
    title, usage, err = asyncio.run(llm.generate_title("写个 README", "已写好"))
    assert title == "创建 README 文档" and not err
    assert len(cli.posts) == 2 and usage == (30, 8)


# ---------------------------------------------------------------- M04 clip

def test_clip_keeps_both_ends(monkeypatch):
    monkeypatch.setitem(config.RUNTIME, "MAX_OBS_CHARS", 300)
    monkeypatch.setitem(config.RUNTIME, "CLIP_TAIL_RATIO", 0.4)
    s = "HEAD-MARKER\n" + ("中间无关输出\n" * 200) + \
        "FAILED tests/test_demo.py::test_build - AssertionError\n1 failed in 3.2s\n"
    out = tools.clip(s)
    assert "HEAD-MARKER" in out                       # 头部还在
    assert "FAILED tests/test_demo.py::test_build" in out   # 尾部报错还在（旧版会丢）
    assert "尾部" in out and "已截断" in out
    assert len(out) <= 300
    assert "中间无关输出" in out                     # 中间只是省略，不是全删


def test_clip_short_text_untouched_and_tail_ratio(monkeypatch):
    monkeypatch.setitem(config.RUNTIME, "MAX_OBS_CHARS", 200)
    assert tools.clip("短文本") == "短文本"
    s = "A" * 100 + "B" * 100 + "Z" * 100
    monkeypatch.setitem(config.RUNTIME, "CLIP_TAIL_RATIO", 0.7)
    big = tools.clip(s)
    monkeypatch.setitem(config.RUNTIME, "CLIP_TAIL_RATIO", 0.1)
    small = tools.clip(s)
    assert len(big) <= 200 and len(small) <= 200
    assert big.count("Z") > small.count("Z")         # 尾部比例可调
    assert "A" in big and "A" in small


def test_clip_extreme_budget(monkeypatch):
    monkeypatch.setitem(config.RUNTIME, "MAX_OBS_CHARS", 20)
    out = tools.clip("X" * 1000)
    assert len(out) <= 20 and "已截断" in out


def test_version_unchanged():
    import harness
    assert harness.__version__ == "0.5.12"
