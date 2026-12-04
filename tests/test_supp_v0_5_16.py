"""v0.6.5：七项实机反馈 + VLM 场景化改造（v2 施工单）逐条验收。"""
from __future__ import annotations

import asyncio
import io
import re
import subprocess
import time
import uuid
from pathlib import Path

import httpx

import pytest
from PIL import Image

from app import app
from harness import agent, config, db, tools, vlm, vlm_image, vlm_pdf

ROOT = Path(__file__).resolve().parent.parent
VER = "0.6.5"


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _app() -> str:
    return (ROOT / "app.py").read_text(encoding="utf-8")


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                             base_url="http://test", timeout=20.0)


def _png(w=100, h=80, color=(10, 20, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


class _Resp:
    def __init__(self, code=200, payload=None, text=""):
        self.status_code = code
        self._payload = payload
        self.text = text
        self.headers = {}
    def json(self):
        return self._payload


def _ok(text="机器识别文本"):
    return _Resp(200, {"choices": [{"message": {"content": text}}], "usage": {}})


def _vlm_on(monkeypatch, *, retry=0, cache=True, timeout=150.0):
    for k, v in [("VLM_API_KEY", "sk-test"), ("VLM_BASE_URL", "http://127.0.0.1:9/v1"),
                 ("VLM_MODEL", "qwen3-vl-8b"), ("VLM_RETRY_MAX", retry),
                 ("VLM_RETRY_BASE_DELAY", 0.0), ("VLM_CACHE", cache),
                 ("VLM_TIMEOUT", timeout), ("VLM_AUTO", False), ("VLM_MAX_MB", 12),
                 ("VLM_CONCURRENCY", 2)]:
        monkeypatch.setattr(config, "RUNTIME", {**config.RUNTIME, k: v})
    monkeypatch.setattr(vlm_image, "normalize_tiles",
                        lambda data, name=None: [(data, "image/png", (0, 0))])


# ---------------------------------------------------------------- 1. workdir 文案

def test_workdir_wording_uses_session_base_not_workspace_root():
    t = (ROOT / "harness/tools.py").read_text(encoding="utf-8")
    a = (ROOT / "harness/agent.py").read_text(encoding="utf-8")
    c = (ROOT / "harness/config.py").read_text(encoding="utf-8")
    assert "相对当前会话工作目录的子目录" in t
    assert "相对当前会话工作目录的路径" in t
    assert "相对工作区的子目录" not in t and '"相对工作区的路径"' not in t
    assert "workdir 参数（相对当前会话工作目录" in a
    assert "省略 workdir 时默认就是会话工作目录" in a
    assert "路径一律相对工作区；不要用绝对路径写工作区外。" in a   # 越界硬规则保留
    assert "session_base() / q" in c                                # 解析逻辑一行未动
    assert "相对工作区的子目录" not in (ROOT / "docs/architecture.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 2. 全屏白底

def test_mmzoom_light_theme_is_white_and_dark_unchanged():
    h = _html()
    assert "html[data-theme=\"light\"] #mmZoom{background:rgba(255,255,255,.88)}" in h
    assert "#mmZoom .mzstage{background:rgba(255,255,255,.25)}" in h
    assert "#mmZoom{position:fixed;inset:0;z-index:99;display:none;background:rgba(6,9,14,.9)}" in h
    assert "function mmInitTheme(mm)" in h          # 全屏主题逻辑本身没动


# ---------------------------------------------------------------- 3. 性能优化

def test_latex_lazyload_and_stream_idle_throttle():
    h = _html()
    assert "function ensureMathJax()" in h and "function scheduleStreamIdle(" in h
    assert "function flushStreamIdle()" in h
    assert "_idleTimer=setTimeout(flushStreamIdle,600)" in h
    assert "scheduleStreamIdle(node);" in h
    assert "if(window.renderMathIn)window.renderMathIn(node);" not in h  # 不再每帧排版
    assert "window.renderMermaidIn(n)" in h
    assert "window.renderMathIn(document.body)" not in h                 # 去掉重复全页排版
    assert "case 'done':\n      flushStreamIdle();" in h
    assert "case 'answer_full':\n      flushStreamIdle();" in h
    assert "background_tasks.add_task(_vlm_bg_parse" not in _app()      # 上传不再自动解析
    assert "上传只落盘" in _app()


# ---------------------------------------------------------------- 4. 上传竞态

def test_node_render_session_files_race_is_guarded():
    """Node 真跑：慢的空结果与快的有结果并发，慢的不能删掉刚插入的面板。"""
    h = _html()
    st = h.index("let filesEpoch=0;")
    fn = h.index("async function renderSessionFiles(){", st)
    en = h.index("\n}\n", fn) + 2
    src = h[st:en]
    js = r"""
let SID='s1', epochCalls=0;
const box={children:[],insertBefore(n){this.children.unshift(n);}};
const $=function(sel){
  if(sel==='#sessionFiles')return box.children.find(x=>x.id==='sessionFiles')||null;
  return null;
};
const document={createElement:function(){return {className:'',id:'',title:'',textContent:'',innerHTML:'',setAttribute:function(){},classList:{toggle:function(){}},appendChild:function(n){(this.children||(this.children=[])).push(n);},querySelector:function(){return {onclick:null};}};}};
const thread=box;
function esc(s){return String(s);}
function fetch(){epochCalls++;const n=epochCalls;
  return new Promise(function(resolve){
    setTimeout(function(){
      resolve({json:()=>Promise.resolve({files:n===1?[]:[{path:'uploads/a.png',size:10}]})});
    },n===1?30:0);
  });
}
""" + src + r"""
const A=(x,m)=>{if(!x)throw new Error(m)};
(async function(){
  // 第一次（有结果）故意慢返回，第二次（空结果）快返回：旧实现会删掉面板
  await Promise.all([renderSessionFiles(), renderSessionFiles()]);
  const panels=(box.children||[]).filter(x=>x.id==='sessionFiles');
  A(panels.length===1,'应恰好留下一个附件面板，实际 '+panels.length);
  console.log('FILES_EPOCH_OK');
})().catch(e=>{console.error(e);process.exit(1);});
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert "FILES_EPOCH_OK" in r.stdout


def test_upload_note_dedupes_sse_and_onchange():
    h = _html()
    assert "data-upload=" in h and "querySelectorAll('.note[data-upload]')" in h
    assert "getAttribute('data-upload')===String(path)" in h
    assert "pollVlmResult(path)" not in h        # 上传不再轮询自动解析
    assert "上传只落盘" in h


# ---------------------------------------------------------------- 5. vision 意图直达

def test_vision_tool_and_system_attachment_rules():
    names = [t["function"]["name"] for t in tools.TOOLS]
    assert "vision" in names and len(names) == 15
    assert "vision" in tools.RUNNERS
    assert "vision" not in agent.PARALLEL_SAFE          # 单卡串行，不并发
    s = agent.SYSTEM
    assert "【附件直达】" in s and "vision(path" in s
    assert "禁止**先用 bash" in s and "[VLM 附件解析失败]" in s
    assert "[已截断]" in s and "【公式与 Markdown】" in s
    v = next(t for t in tools.TOOLS if t["function"]["name"] == "vision")
    d = v["function"]["description"]
    assert "第一步就调用本工具" in d and "不要先用 bash" in d
    assert set(v["function"]["parameters"]["properties"]) == {"path", "mode", "pages", "force"}


def test_run_vision_returns_hint_and_meta(monkeypatch):
    _vlm_on(monkeypatch)
    monkeypatch.setattr(vlm, "vision",
                        lambda p, **kw: ("[逐字] A\n[结构] B\n[存疑] 无",
                                         {"kind": "image", "cached": True, "ms": 12}))
    class _FakePath:
        name = "x.png"
        def is_file(self): return True
        def read_bytes(self): return b""
    monkeypatch.setattr(tools, "safe", lambda p: _FakePath())
    r = tools.run_vision({"path": "uploads/x.png"})
    assert "不要逐字复述" in r.text and "[缓存命中]" in r.text
    assert "[逐字]" not in r.text and "A\nB\n无" in r.text
    assert r.meta["cached"] is True
    assert r.meta["started_at"] and r.meta["finished_at"] >= r.meta["started_at"]


def test_agent_waits_for_pending_vlm():
    a = (ROOT / "harness/agent.py").read_text(encoding="utf-8")
    assert "async def _await_vlm_attachments(" in a
    assert "VLM_PENDING_WAIT" in a
    assert "await _await_vlm_attachments(run.sid)" not in a   # 已无自动解析可等
    assert "run.user_text = text" in a
    assert "[本会话附件]" in a
    assert "msgs = db.load_messages(run.sid)" in a


# ---------------------------------------------------------------- 6. 断线重连

def test_network_retry_contract():
    h = _html()
    assert "async function resumeWithRetry(" in h
    assert "45000" in h and "reader.cancel()" in h
    assert "navigator.onLine" in h and "waitOnline" in h
    assert "window.addEventListener('offline'" in h and "window.addEventListener('online'" in h
    assert "Math.pow(1.6,tries-1)" in h and "tries<8" in h
    assert "/status/'+SID" in h and "attach(st.run_id,lastSeq)" in h
    assert "card('连接中断'" not in h and "card('连接错误'" not in h
    assert "网络中断，" in h


# ---------------------------------------------------------------- 7. MathJax 宏

def test_mathjax_bold_macros_and_agent_md():
    h = _html()
    assert "packages:{'[-]':['autoload']}" in h       # 离线不加载扩展分块
    assert "packages:{'[+]':['boldsymbol']}" not in h
    assert "boldsymbol:['{\\\\mathbf{#1}}',1]" in h
    assert "bm:['{\\\\mathbf{#1}}',1]" in h
    assert "pmb:['{\\\\mathbf{#1}}',1]" in h
    assert "mathbfit:['{\\\\mathbf{\\\\mathit{#1}}}',1]" in h
    from harness import library
    md = library.DEFAULT_MEMORY["agent.md"]          # 包里不带 memory/，以内置种子为准
    assert r"\bm" in md and r"\usepackage" in md and r"\mathbf" in md
    assert "映射" in md
    assert "vision(path" in md


# ---------------------------------------------------------------- VLM：图片归一化

def test_image_normalize_1920_and_no_reencode(monkeypatch):
    monkeypatch.setattr(config, "RUNTIME", {**config.RUNTIME, "VLM_MAX_SIDE": 1920,
                                            "VLM_JPEG_QUALITY": 88, "VLM_TILE_RATIO": 2.5})
    import os
    w, h = 2200, 1400
    noise = Image.frombytes("RGB", (w, h), os.urandom(w * h * 3))
    nbuf = io.BytesIO(); noise.save(nbuf, "PNG")
    big = nbuf.getvalue()
    out, mime, size = vlm_image.normalize(big, "big.png")
    assert max(size) == 1920 and size[0] == 1920
    assert len(out) < len(big) * 0.2                 # 噪点图体积降幅 >80%
    assert Image.open(io.BytesIO(out)).size == size
    small = _png(100, 80)
    out2, _, _ = vlm_image.normalize(small, "s.png")
    assert out2 == small                            # 未超限必须原字节


def test_long_image_tiles_have_overlap(monkeypatch):
    monkeypatch.setattr(config, "RUNTIME", {**config.RUNTIME, "VLM_MAX_SIDE": 1920,
                                            "VLM_TILE_RATIO": 2.5, "VLM_JPEG_QUALITY": 88})
    tiles = vlm_image.normalize_tiles(_png(1282, 5000), "long.png")
    assert len(tiles) >= 2
    for i in range(len(tiles) - 1):
        assert tiles[i][2][1] > tiles[i + 1][2][0], "相邻切片必须重叠"
        assert tiles[i + 1][2][0] > tiles[i][2][0], "y 递增"


# ---------------------------------------------------------------- VLM：重试 / 缓存

def test_call_retries_429_and_503(monkeypatch):
    _vlm_on(monkeypatch, retry=2, cache=False)
    seq = [_Resp(429, text="too many"), _Resp(429, text="too many"), _ok("最终成功")]
    calls = {"n": 0}
    def fake_post(payload, timeout, opts):
        calls["n"] += 1
        return seq[min(calls["n"] - 1, len(seq) - 1)]
    monkeypatch.setattr(vlm, "_post", fake_post)
    text, meta = vlm._call(vlm.build_payload(["data:image/png;base64,x"]), 10)
    assert text == "最终成功" and calls["n"] == 3 and meta["attempts"] == 3
    calls["n"] = 0
    def always_503(p, t, o):
        calls["n"] += 1
        return _Resp(503, text="bad gateway")
    monkeypatch.setattr(vlm, "_post", always_503)
    with pytest.raises(RuntimeError) as e:
        vlm._call(vlm.build_payload(["data:image/png;base64,x"]), 10)
    assert "503" in str(e.value)
    assert calls["n"] == 3                          # retry_max=2 → 共 3 次


def test_describe_image_cache_hit(monkeypatch):
    _vlm_on(monkeypatch, retry=0, cache=True)
    calls = {"n": 0}
    def fake_post(payload, timeout, opts):
        calls["n"] += 1
        return _ok("缓存内容")
    monkeypatch.setattr(vlm, "_post", fake_post)
    data = _png(120, 90, (7, 8, 9))
    a, m1 = vlm.describe_image(data, name="a.png")
    b, m2 = vlm.describe_image(data, name="a.png")
    assert a == b == "缓存内容"
    assert calls["n"] == 1 and m1["cached"] is False and m2["cached"] is True


def test_p2_prompt_and_parameters(monkeypatch):
    _vlm_on(monkeypatch)
    p = vlm.build_payload(["data:image/png;base64,x"], mode="describe")
    ptxt = p["messages"][0]["content"][-1]["text"]
    for tag in ("[逐字]", "[结构]", "[存疑]"):
        assert tag not in ptxt, tag
    assert "第一部分 · 转写" in ptxt and "第二部分 · 结构" in ptxt
    assert p["temperature"] == 0.1 and p["max_tokens"] == 1600 and p["stream"] is False
    long = vlm.build_payload(["data:image/png;base64,a", "data:image/png;base64,b"])
    assert "长图按顺序切成" in long["messages"][0]["content"][0]["text"]


# ---------------------------------------------------------------- VLM：PDF 流水线

def test_pdf_text_pages_cost_zero_vlm_and_truncate(monkeypatch):
    _vlm_on(monkeypatch)
    monkeypatch.setattr(vlm_pdf, "probe",
                        lambda data: {"pages": 25, "engine": "pypdfium2", "text_capable": True})
    monkeypatch.setattr(vlm_pdf, "classify_pages",
                        lambda data, max_pages: {i: "text" for i in range(1, max_pages + 1)})
    monkeypatch.setattr(vlm_pdf, "page_text", lambda data, pno: f"第 {pno} 页正文")
    monkeypatch.setattr(vlm, "_post", lambda p, t, o: (_ for _ in ()).throw(
        AssertionError("文本型 PDF 不该调用 VLM")))
    text, meta = vlm.parse_pdf_bytes(b"%PDF-1.4 fake", "doc.pdf")
    assert meta["vlm_pages"] == 0 and meta["text_pages"] == 20
    assert meta["total"] == 25 and meta["truncated"] is True
    assert "[已截断] 共 25 页" in text and "## 第 1 页（文本层）" in text


def test_pdf_mixed_pages_only_scan_page_uses_vlm(monkeypatch):
    _vlm_on(monkeypatch, cache=False)
    monkeypatch.setattr(vlm_pdf, "probe",
                        lambda data: {"pages": 3, "engine": "pypdfium2", "text_capable": True})
    monkeypatch.setattr(vlm_pdf, "classify_pages",
                        lambda data, max_pages: {1: "text", 2: "scan", 3: "garbled"})
    monkeypatch.setattr(vlm_pdf, "page_text", lambda data, pno: f"正文 {pno}")
    monkeypatch.setattr(vlm_pdf, "render_page",
                        lambda data, pno, dpi: _png(60, 40, (pno * 10, 0, 0)))
    calls = {"n": 0}
    def fake_post(payload, timeout, opts):
        calls["n"] += 1
        return _ok("OCR 结果")
    monkeypatch.setattr(vlm, "_post", fake_post)
    text, meta = vlm.parse_pdf_bytes(b"%PDF fake", "mix.pdf")
    assert calls["n"] == 2 and meta["text_pages"] == 1 and meta["vlm_pages"] == 2
    assert "## 第 1 页（文本层）" in text and "## 第 2 页（识别）" in text


def test_pdf_real_render_smoke():
    """真依赖冒烟：pypdf 造 3 页空白 PDF → pypdfium2 逐页渲染出 PNG。"""
    try:
        from pypdf import PdfWriter
        import pypdfium2
    except Exception:
        pytest.skip("本环境缺 pypdf / pypdfium2，降级链另测")
    w = PdfWriter()
    for _ in range(3):
        w.add_blank_page(width=200, height=300)
    buf = io.BytesIO(); w.write(buf)
    data = buf.getvalue()
    info = vlm_pdf.probe(data)
    assert info["pages"] == 3
    png = vlm_pdf.render_page(data, 2, 72)
    assert Image.open(io.BytesIO(png)).size[0] > 0


def test_pdf_page_failure_does_not_abort_book(monkeypatch):
    _vlm_on(monkeypatch)
    monkeypatch.setattr(vlm_pdf, "probe",
                        lambda data: {"pages": 3, "engine": "pypdfium2", "text_capable": True})
    monkeypatch.setattr(vlm_pdf, "classify_pages",
                        lambda data, max_pages: {i: "scan" for i in range(1, 4)})
    def render(data, pno, dpi):
        if pno == 3:
            raise vlm_pdf.PdfUnavailable("渲染失败")
        return _png(60, 40, (pno, 0, 0))
    monkeypatch.setattr(vlm_pdf, "render_page", render)
    monkeypatch.setattr(vlm, "_post", lambda p, t, o: _ok("页内容"))
    text, meta = vlm.parse_pdf_bytes(b"%PDF fake", "f.pdf")
    assert meta["failed_pages"] == 1 and "[第 3 页解析失败" in text
    assert "## 第 1 页（识别）" in text


# ---------------------------------------------------------------- VLM：异步上传 / 失败占位

def test_upload_no_auto_parse_and_manual_parse_still_works(monkeypatch):
    """上传只落盘：不调 VLM、不写 vlm_pending、不注入解析消息；手动重解析仍可用。"""
    calls = []
    def fake(name, data, **kw):
        calls.append((name, kw))
        return ("识别结果正文", {"kind": "image", "model": "qwen3-vl-8b",
                                "ms": 10, "prompt_version": "p2"})
    monkeypatch.setattr(vlm, "parse_full", fake)
    _vlm_on(monkeypatch)
    async def impl():
        async with _client() as c:
            sid = (await c.post("/sessions")).json()["sid"]
            r = await c.post("/upload/" + sid,
                             files={"file": ("图.png", io.BytesIO(_png()), "image/png")})
            assert r.status_code == 200, r.text
            j = r.json()
            assert "vlm" not in j and "vlm_error" not in j
            assert calls == [], "上传阶段不应调用 VLM"
            evs = (await c.get("/events/" + sid)).json()["events"]
            assert not any(e["kind"].startswith("vlm_") for e in evs)
            msgs = (await c.get("/history/" + sid)).json()["messages"]
            assert not any("[VLM 附件解析]" in m["content"] for m in msgs)
            r2 = await c.post("/vlm/parse/" + sid,
                              json={"path": j["path"], "mode": "auto"})
            assert r2.status_code == 200, r2.text
            assert calls and "识别结果正文" in r2.json()["text"]
    asyncio.run(impl())


# ---------------------------------------------------------------- library 种子升级

def test_library_agent_md_seed_and_upgrade(tmp_path, monkeypatch):
    """老库已有 .seeded 也要拿到新约定；用户自定义过的 agent.md 一律不动。"""
    from harness import library
    seed = library.DEFAULT_MEMORY["agent.md"]
    assert r"\bm" in seed and r"\mathbf" in seed and r"\usepackage" in seed
    assert "vision(path" in seed and "[VLM 附件解析]" in seed
    disk = ROOT / "memory/agent.md"
    if disk.is_file():                                # 开发树里顺带核对，部署包可没有
        assert disk.read_text(encoding="utf-8").strip() == seed.strip()

    d = tmp_path / "memory"; d.mkdir()
    (d / ".seeded").write_text("1", encoding="utf-8")
    (d / "agent.md").write_text(library.OLD_AGENT_MD, encoding="utf-8")
    library._upgrade_agent_md(d, library.DEFAULT_MEMORY)
    assert (d / "agent.md").read_text(encoding="utf-8") == seed, "旧种子应自动升级"

    custom = "# 我的私人约定\n\n- 只许用 python。\n"
    (d / "agent.md").write_text(custom, encoding="utf-8")
    library._upgrade_agent_md(d, library.DEFAULT_MEMORY)
    assert (d / "agent.md").read_text(encoding="utf-8") == custom, "自定义内容不能被覆盖"

    (d / "user.md").write_text("偏好中文", encoding="utf-8")
    library._upgrade_agent_md(d, library.DEFAULT_MEMORY)
    assert (d / "user.md").read_text(encoding="utf-8") == "偏好中文"


def test_vlm_cache_failure_does_not_break_parse(monkeypatch):
    """DB 小故障不能拖垮识别主链路。"""
    _vlm_on(monkeypatch, retry=0, cache=True)
    monkeypatch.setattr(db, "vlm_cache_get",
                        lambda key: (_ for _ in ()).throw(RuntimeError("db locked")))
    monkeypatch.setattr(db, "vlm_cache_put",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("db locked")))
    monkeypatch.setattr(vlm, "_post", lambda p, t, o: _ok("识别正文"))
    text, meta = vlm.describe_image(_png(80, 60, (1, 2, 3)), name="x.png")
    assert text == "识别正文" and meta["cached"] is False


def test_explicit_prompt_override_takes_effect(monkeypatch):
    """parse() 的旧签名 prompt 参数必须真的生效，且不能与默认 p2 串缓存。"""
    _vlm_on(monkeypatch, retry=0, cache=True)
    seen = []
    def fake_post(payload, timeout, opts):
        seen.append(payload["messages"][0]["content"][-1]["text"])
        return _ok("结果")
    monkeypatch.setattr(vlm, "_post", fake_post)
    data = _png(80, 60, (4, 5, 6))
    assert vlm.parse("a.png", data, prompt="只数图里有几只猫") == "结果"
    assert seen[-1] == "只数图里有几只猫"
    assert "[逐字]" not in seen[-1]
    vlm.parse("a.png", data)                       # 默认提示词：不能命中上一个缓存
    assert "[逐字]" not in seen[-1]                # 新提示词不再要求输出方括号标签
    assert "第一部分 · 转写" in seen[-1]
    assert len(seen) == 2


def test_await_vlm_attachments_handles_pending_events(monkeypatch):
    """events_since 只返回 seq/kind/payload，等待逻辑不能依赖不存在的 ts 字段。"""
    import time as _t
    from harness import agent as _agent
    config.RUNTIME["VLM_PENDING_WAIT"] = 0.5
    sid = "unit-pending-" + uuid.uuid4().hex
    db.append_event(sid, "vlm_pending", {"path": "uploads/x.png", "ts": _t.time()})
    t0 = _t.monotonic()
    asyncio.run(_agent._await_vlm_attachments(sid))
    elapsed = _t.monotonic() - t0
    assert 0.4 <= elapsed < 2.0, f"应在等待上限附近返回，实际 {elapsed:.2f}s"
    # 有 done 时立刻返回
    db.append_event(sid, "vlm_done", {"path": "uploads/x.png", "state": "ok"})
    t0 = _t.monotonic()
    asyncio.run(_agent._await_vlm_attachments(sid))
    assert _t.monotonic() - t0 < 0.2
