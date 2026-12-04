"""v0.5.7：设置页新增「推理强度」（reasoning_effort，默认 high）。

之前 _payload 把 reasoning_effort 硬编码成 "high" 且只在 THINKING=True 时发送 ——
关掉思考就完全不发，设置项无从谈起。本版把它独立成配置项，与思考展示解耦，
并给 400「端点不支持该参数」加自动去掉重试。
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from harness import config, llm
from tests import mock_model

PROMPT = [{"role": "user", "content": "hi"}]


def test_default_and_validation():
    assert config.DEFAULTS["REASONING_EFFORT"] == "high"
    assert config.cfg("REASONING_EFFORT") in ("low", "medium", "high")
    for v in ("low", "medium", "high"):
        assert config.validate_cfg("REASONING_EFFORT", v)[0], v
    assert not config.validate_cfg("REASONING_EFFORT", "ultra")[0]
    assert not config.validate_cfg("REASONING_EFFORT", "")[0]
    assert "REASONING_EFFORT" not in config.SECRET_KEYS
    assert "REASONING_EFFORT" not in config.STARTUP_ONLY
    pub = config.public_config()
    assert pub["REASONING_EFFORT"] == {"value": "high", "default": "high", "editable": True}


def test_payload_effort_is_independent_of_thinking(monkeypatch):
    monkeypatch.setattr(config, "RUNTIME", dict(config.RUNTIME))
    config.set_cfg("THINKING", False)
    config.set_cfg("REASONING_EFFORT", "high")
    p = llm._payload(PROMPT, True, "m")
    assert p["reasoning_effort"] == "high"       # 默认带，不再被 THINKING 绑架
    assert "thinking" not in p
    assert p["stream_options"] == {"include_usage": True}

    config.set_cfg("THINKING", True)             # 思考展示与推理强度互不覆盖
    p2 = llm._payload(PROMPT, True, "m")
    assert p2["thinking"] == {"type": "enabled"} and p2["reasoning_effort"] == "high"

    for v in ("low", "medium"):
        config.set_cfg("REASONING_EFFORT", v)
        assert llm._payload(PROMPT, True, "m")["reasoning_effort"] == v
        assert llm._payload(PROMPT, False, "m")["reasoning_effort"] == v
    # 空值兜底回 high，避免把空字符串发给端点
    config.set_cfg("REASONING_EFFORT", "")
    assert llm._payload(PROMPT, True, "m")["reasoning_effort"] == "high"


def test_auxiliary_requests_do_not_carry_effort():
    """标题（显式禁思考）与摘要请求都不带推理强度，保持轻量。"""
    src = (Path(__file__).resolve().parent.parent / "harness/llm.py").read_text(encoding="utf-8")
    assert '"max_tokens": 64' in src and '"thinking": {"type": "disabled"}' in src
    # generate_title 的 payload 字面量里没有 reasoning_effort
    i = src.index("async def generate_title")
    j = src.index("async def summarize", i)
    assert "reasoning_effort" not in src[i:j]


def test_config_route_saves_effort():
    import app as A

    async def impl():
        tr = httpx.ASGITransport(app=A.app)
        async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
            cfg = (await c.get("/config")).json()
            assert cfg["REASONING_EFFORT"]["value"] in ("low", "medium", "high")
            r = await c.post("/config", json={"changes": {"REASONING_EFFORT": "low"}})
            assert r.status_code == 200 and r.json()["applied"]["REASONING_EFFORT"] == "low"
            assert config.cfg("REASONING_EFFORT") == "low"
            assert llm._payload(PROMPT, True, "m")["reasoning_effort"] == "low"
            r2 = await c.post("/config", json={"changes": {"REASONING_EFFORT": "ultra"}})
            assert r2.status_code == 400 and "REASONING_EFFORT" in r2.json()["errors"]
            assert config.cfg("REASONING_EFFORT") == "low"     # 非法值不污染
            r3 = await c.post("/config", json={"changes": {"REASONING_EFFORT": "high"}})
            assert r3.status_code == 200
            assert config.cfg("REASONING_EFFORT") == "high"
    asyncio.run(impl())


def test_stream_chat_drops_effort_on_400(monkeypatch):
    """端点报「不支持 reasoning_effort」时自动去掉重试一次，主流程不中断。"""
    monkeypatch.setattr(config, "RUNTIME", dict(config.RUNTIME))
    config.set_cfg("THINKING", False)
    config.set_cfg("REASONING_EFFORT", "high")
    url, _, srv = mock_model.start()
    config.set_cfg("DS_BASE_URL", url)
    mock_model.STATE.set("reject_effort")

    class R:
        def __init__(self):
            self.cancel = asyncio.Event()

    async def emit(run, kind, payload, persist=True):
        pass

    async def impl():
        return await llm.stream_chat(PROMPT, R(), emit)
    try:
        acc = asyncio.run(impl())
        assert acc["content"] == "我先写一个文件。"
        assert acc["tool_calls"] and acc["tool_calls"][0]["name"] == "write_file"
        reqs = mock_model.STATE.requests
        assert len(reqs) == 2, reqs
        assert reqs[0].get("reasoning_effort") == "high"
        assert "reasoning_effort" not in reqs[1]
        assert reqs[1].get("stream_options") == {"include_usage": True}
    finally:
        srv.shutdown()
        mock_model.STATE.set("default")


def test_frontend_v057_static_contract():
    html = (Path(__file__).resolve().parent.parent / "index.html").read_text(encoding="utf-8")
    assert "'模型':['DS_MODEL','DS_BASE_URL','THINKING','REASONING_EFFORT','SUMMARIZE_MODEL'," in html
    assert "'VLM_BASE_URL','VLM_MODEL','VLM_TIMEOUT','VLM_MAX_MB','VLM_PROMPT'" in html
    assert "'VLM_AUTO'" not in html   # 上传不再自动解析，设置页去掉这个失效开关
    assert "const REASONING_EFFORTS=['low','medium','high'];" in html
    assert "REASONING_EFFORT:'推理强度（reasoning_effort）'" in html
    assert "else if(k==='REASONING_EFFORT')inp=`<select" in html
    assert "REASONING_EFFORTS.map(x=>" in html
    assert "端点若不接受该参数，会自动去掉并重试一次" in html
    assert 'id="asfoot"' in html and "mojave-harness · v" in html and "0.5.6 · ©" not in html
    # 保存逻辑按 GROUPS 遍历，新键自动进 changes，无需改提交代码
    assert "for(const k of Object.values(GROUPS).flat())" in html
