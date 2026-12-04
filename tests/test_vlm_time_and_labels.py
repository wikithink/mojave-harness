"""v0.6.5 同版本修订（四）：解析结果显示开始/完成/耗时；去掉 VLM 正文里的 [逐字] 标签。"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("HARNESS_TEST_MODE", "1")
ROOT = Path(__file__).resolve().parent.parent
VER = "0.6.5"


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=__import__("app").app),
                             base_url="http://test", timeout=20.0)


# ---------------------------------------------------------------- 1. 标签清洗

def test_clean_labels_is_idempotent_and_does_not_eat_real_brackets():
    from harness import vlm
    raw = "[逐字] A 表\n[结构] B 节点\n[存疑] 无"
    assert vlm.clean_labels(raw) == "A 表\nB 节点\n无"
    assert vlm.clean_labels(vlm.clean_labels(raw)) == "A 表\nB 节点\n无"
    assert vlm.clean_labels("**[逐字]**：原文") == "原文"
    assert vlm.clean_labels("权重 [-10,10] 与 [0,1]，(AdamW) 测试") == \
           "权重 [-10,10] 与 [0,1]，(AdamW) 测试"
    assert vlm.clean_labels("") == ""


def test_default_prompt_no_longer_asks_for_bracket_labels():
    from harness import vlm
    p = vlm.prompt_text()
    for tag in ("[逐字]", "[结构]", "[存疑]"):
        assert tag not in p, tag
    assert "不要给段落加方括号标签" in p
    assert "第一部分 · 转写" in p
    payload = vlm.build_payload(["data:image/png;base64,x"])["messages"][0]["content"][-1]["text"]
    assert "[逐字]" not in payload
    tr = vlm.prompt_text("transcribe")
    assert "[逐字]" not in tr


def test_parse_full_cleans_cached_or_disobedient_output(monkeypatch):
    from harness import vlm
    monkeypatch.setattr(vlm, "enabled", lambda: True)
    monkeypatch.setattr(vlm, "supported", lambda name: True)
    monkeypatch.setattr(vlm, "describe_image",
                        lambda *a, **kw: ("[逐字] 缓存里的旧结果", {"kind": "image", "cached": True}))
    text, meta = vlm.parse_full("a.png", b"x")
    assert text == "缓存里的旧结果" and meta["cached"] is True


def test_run_vision_cleans_labels_and_reports_timing(monkeypatch):
    from harness import config, tools, vlm
    monkeypatch.setattr(config, "cfg", lambda k, d=None: {
        "VLM_PROMPT": "", "MAX_OBS_CHARS": 32000}.get(k, d if d is not None else 1))
    monkeypatch.setattr(vlm, "vision",
                        lambda p, **kw: ("[逐字] 原文\n[结构] 关系\n[存疑] 无",
                                         {"kind": "image", "cached": False, "ms": 9}))

    class _P:
        name = "x.png"
        def is_file(self): return True
        def read_bytes(self): return b""
    monkeypatch.setattr(tools, "safe", lambda p: _P())
    r = tools.run_vision({"path": "uploads/x.png"})
    assert "[逐字]" not in r.text and "原文\n关系\n无" in r.text
    assert r.meta["started_at"] <= r.meta["finished_at"]
    assert isinstance(r.meta["ms"], int)


# ---------------------------------------------------------------- 2. 时间落库 / 接口

def test_agent_emits_timing_fields():
    src = (ROOT / "harness/agent.py").read_text(encoding="utf-8")
    for k in ('"started_at": vm.get("started_at")',
              '"finished_at": vm.get("finished_at")', '"ms": vm.get("ms")'):
        assert k in src, k


def test_manual_parse_returns_timing_and_head_has_clock(monkeypatch):
    import app
    from harness import vlm

    def fake(name, data, **kw):
        return "识别正文", {"kind": "image", "model": "qwen", "ms": 10}
    monkeypatch.setattr(vlm, "enabled", lambda: True)
    monkeypatch.setattr(vlm, "supported", lambda name: True)
    monkeypatch.setattr(vlm, "parse_full", fake)
    monkeypatch.setattr(app, "_vlm_read_upload", lambda sid, rel: ("a.png", b"PNG"))
    monkeypatch.setattr(app, "_attach_vlm_text", lambda *a, **kw: None)

    async def impl():
        async with _client() as c:
            r = await c.post("/vlm/parse/s1", json={"path": "uploads/a.png"})
            assert r.status_code == 200, r.text
            j = r.json()
            m = j["meta"]
            assert m["started_at"] and m["finished_at"] >= m["started_at"]
            assert "ms" in m
            return m
    m = asyncio.run(impl())
    assert m["finished_at"] - m["started_at"] >= 0


def test_attach_vlm_text_writes_clock_into_head(monkeypatch):
    import app
    from harness import config, db
    saved = []
    monkeypatch.setattr(db, "load_messages", lambda sid: [])
    monkeypatch.setattr(db, "save_messages", lambda sid, msgs: saved.append(msgs))
    monkeypatch.setattr(config, "cfg", lambda k, d=None: 32000 if k == "MAX_OBS_CHARS" else "m")
    t0 = time.time() - 12.4
    app._attach_vlm_text("s1", "a.png", "识别正文",
                         {"ms": 12400, "started_at": t0, "finished_at": t0 + 12.4})
    head = saved[0][0]["content"]
    assert "开始 " in head and "完成 " in head and "12.4s" in head


def test_history_vision_results_keep_timing_payload():
    """events 里的 vision_result payload 原样透传给 /history，时间字段不会丢。"""
    from harness import config, db
    sid = "s-vlm-time-" + str(int(time.time() * 1000))
    db.ensure_session(sid, "t")
    db.append_event(sid, "vision_result", {
        "path": "uploads/a.png", "text": "正文", "user_ts": 1000.0,
        "started_at": 1000.1, "finished_at": 1012.5, "ms": 12400,
        "truncated": False, "ts": 1012.5})
    rows = db.vision_results_for_sid(sid)
    assert len(rows) == 1
    assert rows[0]["started_at"] == 1000.1
    assert rows[0]["finished_at"] == 1012.5
    assert rows[0]["ms"] == 12400
    assert rows[0]["ts"]


# ---------------------------------------------------------------- 3. 前端卡片（Node 真跑）

def test_vlm_card_title_shows_timing_and_strips_labels():
    h = _html()
    assert 'class="vlmtime"' in h and '.vlmcard>summary .vlmtime' in h
    assert "return '开始 '+a+' · 完成 '+b+' · 耗时 '+dur" in h
    a = h.index("function attachVlmCard(text,opt){")
    b = h.index("function vlmResultCard(", a)
    src = h[a:b]
    js = r"""
const target={parentNode:{},after:null,insertAdjacentElement(pos,n){this.after=n;return n;}};
const LAST_USER_EL=target,RENDER_TARGET=null,thread={appendChild(){}};
const esc=s=>String(s);
const markdown=s=>'<p>'+String(s)+'</p>';
const document={createElement:function(){const o={className:'',innerHTML:'',open:false,
  addEventListener(){},_q:{},querySelector(sel){
    return this._q[sel]||(this._q[sel]={innerHTML:''});}};return o;}};
const window={};
""" + src + r"""
const A=(x,m)=>{if(!x)throw new Error(m)};
const t0=1764930000,t1=t0+12.4;
const c=attachVlmCard('[逐字] 原文\n[存疑] 无',{path:'uploads/a.png',last:target,
  started_at:t0,finished_at:t1,ms:12400});
A(c.innerHTML.indexOf('🔎 附件解析 · a.png · 已完成')>=0,'标题前缀');
A(c.innerHTML.indexOf('开始 ')>=0 && c.innerHTML.indexOf('完成 ')>=0,'要有开始/完成时间');
A(c.innerHTML.indexOf('耗时 12.4s')>=0,'要有耗时');
A(c.innerHTML.indexOf('[逐字]')<0,'正文里的标签要剥掉');
A(c.querySelector('.vlmbody').innerHTML.indexOf('[逐字]')<0,'渲染后的正文不能有标签');
A(c.querySelector('.vlmbody').innerHTML.indexOf('原文')>=0,'转写正文要保留');
const c2=attachVlmCard('第二次',{path:'uploads/a.png',last:target,
  started_at:t0+100,finished_at:t0+108,ms:8000});
A(c2.innerHTML!==c.innerHTML,'再次调用标题应能区分');
A(c2.innerHTML.indexOf('耗时 8.0s')>=0,'第二次耗时');
const c3=attachVlmCard('模型 qwen · 6.0s · prompt p2\n\n正文',{path:'uploads/b.pdf',last:target,ts:t1});
A(c3.innerHTML.indexOf('耗时 6.0s')>=0,'旧事件靠 head 里的耗时回推');
console.log('VLM_TIME_LABELS_OK');
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True,
                       timeout=30, cwd=str(ROOT / "tests"))
    assert r.returncode == 0, r.stderr[-900:]
    assert "VLM_TIME_LABELS_OK" in r.stdout


def test_all_call_sites_pass_timing():
    h = _html()
    assert "started_at:p.started_at,finished_at:p.finished_at,ms:p.ms" in h
    assert "started_at:v.started_at,finished_at:v.finished_at,ms:v.ms" in h
    assert "started_at:m.started_at,finished_at:m.finished_at,ms:m.ms" in h
    assert "started_at:j.started_at,finished_at:j.finished_at,ms:j.ms" in h
    a = (ROOT / "app.py").read_text(encoding="utf-8")
    assert '"started_at": payload.get("started_at")' in a


def test_version_unchanged():
    import harness
    assert harness.__version__ == VER
    assert (ROOT / "VERSION").read_text(encoding="utf-8").strip() == VER
