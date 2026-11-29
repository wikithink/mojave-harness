"""外网代理：默认关闭零回归；开启后直连优先、连不上再用本地代理重试一次。

覆盖同步/异步执行器、四个外网调用点（搜索 / 模型流式 / 复核 / 技能 URL
导入）、配置校验、设置页，以及一条硬约束：SSE 中途断开绝不换代理重发。
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from harness import config, llm, net, review, tools


def _off(monkeypatch):
    monkeypatch.delitem(config.RUNTIME, "PROXY_ENABLED", raising=False)
    monkeypatch.delitem(config.RUNTIME, "WEB_PROXY", raising=False)


def _on(monkeypatch, url="http://127.0.0.1:7890"):
    monkeypatch.setitem(config.RUNTIME, "PROXY_ENABLED", True)
    monkeypatch.setitem(config.RUNTIME, "WEB_PROXY", url)


# ---------------------------------------------------------------- 配置与策略

def test_default_off_is_byte_for_byte_compatible(monkeypatch):
    _off(monkeypatch)
    assert config.DEFAULTS["PROXY_ENABLED"] is False
    assert config.DEFAULTS["WEB_PROXY"] == "http://127.0.0.1:7890"
    assert "PROXY_ENABLED" in config.BOOL_KEYS
    assert net.enabled() is False
    assert net.option_plan() == [{}]                # 空的 kwargs，调用方构造完全不变
    assert "代理未启用" in net.describe()


def test_enabled_plan_is_direct_then_proxy(monkeypatch):
    _on(monkeypatch)
    assert net.enabled() is True
    assert net.proxy_url() == "http://127.0.0.1:7890"
    assert net.option_plan() == [{}, {"proxy": "http://127.0.0.1:7890",
                                      "trust_env": False}]
    assert "直连优先" in net.describe()


def test_invalid_proxy_disables_itself(monkeypatch):
    for bad in ("", "   ", "ftp://127.0.0.1:7890", "127.0.0.1:7890", "http://"):
        _on(monkeypatch, bad)
        assert net.enabled() is False, bad
        assert net.option_plan() == [{}], bad


def test_config_validation():
    assert config.validate_cfg("WEB_PROXY", "")[0] is True
    assert config.validate_cfg("WEB_PROXY", "http://127.0.0.1:7890")[0] is True
    assert config.validate_cfg("WEB_PROXY", "https://proxy.local:8080")[0] is True
    for bad in ("ftp://x", "127.0.0.1:7890", "http://", "socks5://127.0.0.1:7890"):
        ok, msg = config.validate_cfg("WEB_PROXY", bad)
        assert not ok, bad
        assert "http" in msg
    assert config.validate_cfg("PROXY_ENABLED", True)[0] is True
    assert config.validate_cfg("PROXY_ENABLED", "yes")[0] is False


def test_public_config_exposes_both_keys():
    pub = config.public_config()
    assert pub["PROXY_ENABLED"]["value"] is False
    assert pub["PROXY_ENABLED"]["editable"] is True
    assert pub["WEB_PROXY"]["value"] == "http://127.0.0.1:7890"
    assert "DEEPSEEK_API_KEY" not in pub


# ---------------------------------------------------------------- 执行器

def test_run_switches_to_proxy_on_connect_error(monkeypatch):
    _on(monkeypatch)
    seen: list[dict] = []

    def fn(opts):
        seen.append(dict(opts))
        if not opts:
            raise httpx.ConnectError("direct blocked")
        return "via proxy"

    assert net.run(fn, "测试") == "via proxy"
    assert seen == [{}, {"proxy": "http://127.0.0.1:7890", "trust_env": False}]


def test_run_does_not_switch_on_logic_error(monkeypatch):
    _on(monkeypatch)
    calls = []

    def fn(opts):
        calls.append(opts)
        raise ValueError("bad request")

    with pytest.raises(ValueError, match="bad request"):
        net.run(fn, "测试")
    assert len(calls) == 1                         # 非网络失败，代理也救不了


def test_arun_switches_to_proxy(monkeypatch):
    _on(monkeypatch)
    seen = []

    async def fn(opts):
        seen.append(dict(opts))
        if not opts:
            raise httpx.ConnectTimeout("direct timeout")
        return 42

    assert asyncio.run(net.arun(fn, "测试")) == 42
    assert len(seen) == 2 and seen[1]["proxy"] == "http://127.0.0.1:7890"


def test_arun_can_retry_guard(monkeypatch):
    """流开始消费后调用方可以关掉换代理这扇门。"""
    _on(monkeypatch)
    seen = []

    async def fn(opts):
        seen.append(opts)
        raise httpx.ReadError("stream died")

    with pytest.raises(httpx.ReadError):
        asyncio.run(net.arun(fn, "测试", can_retry=lambda e: False))
    assert len(seen) == 1


def test_status_and_exception_classification():
    for c in (408, 425, 429, 500, 502, 503, 504):
        assert net.is_retryable_status(c)
    for c in (200, 400, 401, 403, 404, 422):
        assert not net.is_retryable_status(c)
    assert net.is_network_failure(httpx.ConnectError("x"))
    assert net.is_network_failure(net.NetworkFailure("x"))
    assert isinstance(net.NetworkFailure("x"), RuntimeError)
    e = RuntimeError("wrapped")
    e.__cause__ = httpx.ConnectTimeout("x")
    assert net.is_network_failure(e)
    assert not net.is_network_failure(ValueError("x"))


# ---------------------------------------------------------------- 搜索：整轮直连 → 整轮代理

BING_HTML = ('<li class="b_algo"><h2><a href="https://example.com/a">'
             '代理生效</a></h2><p>这是通过代理拿到的结果</p></li>')


class _Resp:
    def __init__(self, text=""):
        self.text = text

    def raise_for_status(self):
        return None


class _SearchClient:
    def __init__(self, **kw):
        self.opts = kw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def _r(self):
        if not self.opts.get("proxy"):
            raise httpx.ConnectError("ddg/bing direct blocked")
        return _Resp(BING_HTML)

    def get(self, *a, **kw):
        return self._r()

    def post(self, *a, **kw):
        return self._r()


def test_auto_search_uses_proxy_after_direct_round_fails(monkeypatch):
    _on(monkeypatch)
    seen: list[dict] = []

    def factory(**kw):
        seen.append(kw)
        return _SearchClient(**kw)

    monkeypatch.setattr(tools.httpx, "Client", factory)
    monkeypatch.setitem(config.RUNTIME, "SEARCH_TIMEOUT", 8.0)
    out, detail = tools._auto_search("测试查询", 5, 8.0)
    assert out and "代理生效" in "\n".join(out)
    assert any(x.get("proxy") for x in seen)      # 确实换了代理
    assert seen[0].get("proxy") is None            # 第一轮是直连


def test_auto_search_direct_success_never_touches_proxy(monkeypatch):
    """bing 直连能通时完全不碰代理，避免无谓延迟。"""
    _on(monkeypatch)
    calls = []

    class DirectOnly(_SearchClient):
        def _r(self):
            if self.opts.get("proxy"):
                raise AssertionError("不该走代理")
            return _Resp(BING_HTML)

    def factory(**kw):
        calls.append(kw)
        return DirectOnly(**kw)

    monkeypatch.setattr(tools.httpx, "Client", factory)
    out, _ = tools._auto_search("测试", 5, 8.0)
    assert out
    assert all(not c.get("proxy") for c in calls)


# ---------------------------------------------------------------- 模型流式：换代理，但不重发 SSE

class _FakeResp:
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
        return self._data if self._data is not None else json.loads(self._body or "{}")


class _FakeClient:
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
        self.sends.append({"json": dict(json or {})})
        return object()

    async def send(self, req, stream=False):
        if self.exc_first:
            e, self.exc_first = self.exc_first, None
            raise e
        return self.responses.pop(0)

    async def post(self, url, headers=None, json=None, **kw):
        self.posts.append(dict(json or {}))
        if self.exc_first:
            e, self.exc_first = self.exc_first, None
            raise e
        return self.responses.pop(0)


def _sse(text):
    return ["data: " + json.dumps({"choices": [{"delta": {"content": text}}]}),
            "data: [DONE]"]


def test_stream_chat_switches_to_proxy_after_direct_exhausts(monkeypatch):
    _on(monkeypatch)
    monkeypatch.setitem(config.RUNTIME, "LLM_RETRY_MAX", 0)   # 不额外退避
    made: list[dict] = []
    direct = _FakeClient([_FakeResp(503, body="down")])
    proxied = _FakeClient([_FakeResp(200, lines=_sse("代理链路可用"))])

    def factory(*a, **kw):
        made.append(kw)
        return proxied if kw.get("proxy") else direct

    monkeypatch.setattr(llm.httpx, "AsyncClient", factory)
    run = SimpleNamespace(cancel=asyncio.Event())

    async def emit(*a, **kw):
        return None

    acc = asyncio.run(llm.stream_chat([{"role": "user", "content": "hi"}], run, emit))
    assert acc["content"] == "代理链路可用"
    assert len(made) == 2 and made[0].get("proxy") is None
    assert made[1]["proxy"] == "http://127.0.0.1:7890"


def test_stream_chat_never_resends_after_sse_started(monkeypatch):
    """硬约束：流读到一半断了，不能换代理整轮重发（会重复吐 delta）。"""
    _on(monkeypatch)
    monkeypatch.setitem(config.RUNTIME, "LLM_RETRY_MAX", 0)

    class BrokenStream(_FakeResp):
        async def aiter_lines(self):
            yield "data: " + json.dumps({"choices": [{"delta": {"content": "半截"}}]})
            raise httpx.ReadError("connection reset mid stream")

    made: list[dict] = []

    def factory(*a, **kw):
        made.append(kw)
        return _FakeClient([BrokenStream(200)])

    monkeypatch.setattr(llm.httpx, "AsyncClient", factory)
    run = SimpleNamespace(cancel=asyncio.Event())

    async def emit(*a, **kw):
        return None

    with pytest.raises(RuntimeError, match="不重发"):
        asyncio.run(llm.stream_chat([{"role": "user", "content": "hi"}], run, emit))
    assert len(made) == 1                         # 只建了一个客户端，没换代理


# ---------------------------------------------------------------- 调用点与界面契约

def test_all_outbound_call_sites_use_net():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    t = (root / "harness/tools.py").read_text(encoding="utf-8")
    l = (root / "harness/llm.py").read_text(encoding="utf-8")
    r = (root / "harness/review.py").read_text(encoding="utf-8")
    lib = (root / "harness/library.py").read_text(encoding="utf-8")
    h = (root / "index.html").read_text(encoding="utf-8")
    for name, s in (("tools", t), ("llm", l), ("review", r), ("library", lib)):
        assert "net" in s, name
        assert "**opts" in s or "**(opts or {})" in s, name
    assert "net.option_plan()" in t and "net.run(once" in lib
    assert "net.arun(" in l and "net.arun(" in r
    # 设置页分组与标签
    assert "'网络代理':['PROXY_ENABLED','WEB_PROXY']" in h
    assert "PROXY_ENABLED:'启用本地代理" in h
    assert "WEB_PROXY:'代理地址" in h
    # 默认关闭时 describe 文案
    assert "直连优先" in (root / "harness/net.py").read_text(encoding="utf-8")


def test_config_roundtrip_via_api():
    """设置页保存后立即生效、重启后从库里读回；非法代理地址 400。"""
    from app import app

    async def impl():
        tr = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=tr, base_url="http://test") as c:
            try:
                r = await c.post("/config", json={"changes": {
                    "PROXY_ENABLED": True, "WEB_PROXY": "http://127.0.0.1:7890"}})
                assert r.status_code == 200, r.text
                assert r.json()["applied"]["PROXY_ENABLED"] is True
                j = (await c.get("/config")).json()
                assert j["PROXY_ENABLED"]["value"] is True
                assert j["WEB_PROXY"]["value"] == "http://127.0.0.1:7890"
                assert net.enabled() is True and len(net.option_plan()) == 2
                bad = await c.post("/config", json={"changes": {"WEB_PROXY": "ftp://x"}})
                assert bad.status_code == 400
                assert "WEB_PROXY" in bad.json()["errors"]
                # 非法值不能污染当前值
                assert net.proxy_url() == "http://127.0.0.1:7890"
            finally:
                await c.post("/config", json={"changes": {
                    "PROXY_ENABLED": False, "WEB_PROXY": "http://127.0.0.1:7890"}})
    asyncio.run(impl())


def test_system_hint_only_when_enabled(monkeypatch):
    _off(monkeypatch)
    assert net.system_hint() == ""                 # 关闭时 system prompt 一字不变
    _on(monkeypatch)
    hint = net.system_hint()
    assert "http://127.0.0.1:7890" in hint and "curl" in hint
    a = (__import__("pathlib").Path(__file__).resolve().parent.parent
         / "harness/agent.py").read_text(encoding="utf-8")
    assert "net.system_hint()" in a


def test_version_unchanged():
    import harness
    assert harness.__version__ == "0.5.12"
