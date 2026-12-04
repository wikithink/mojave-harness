"""v0.6.5：Mermaid 多图修复 / LaTeX 公式 / VLM 入口的基础契约回归。

本文件只守住「对外契约不变」的部分；本轮新增的场景化能力在
tests/test_supp_v0_5_16.py 里逐条验证。
"""
from __future__ import annotations

import asyncio
import io
import re
import subprocess
import uuid
from pathlib import Path

import httpx

from app import app
from harness import config, db, vlm, vlm_image

ROOT = Path(__file__).resolve().parent.parent
VER = "0.6.5"


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _app() -> str:
    return (ROOT / "app.py").read_text(encoding="utf-8")


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                             base_url="http://test", timeout=20.0)


def test_version_and_schema():
    import harness
    assert harness.__version__ == VER
    assert f'version="{VER}"' in _app()
    assert f"v{VER} · © 2026" in _html()
    assert db.SCHEMA_VERSION == 7                      # vlm_cache 表
    assert f"## v{VER}" in (ROOT / "docs/release.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- Mermaid 7 图 bug 修复

def test_mermaid_serial_queue_and_timeout_contract():
    h = _html()
    assert "function mmRenderOne(box)" in h and "function mmDrain()" in h
    assert "var _mmQueue=[],_mmBusy=false" in h
    assert "if(_mmBusy)return;" in h
    assert "MM_TIMEOUT=5000" in h
    assert "MM_ASPECT_LIMIT=3.5" in h and "MM_MIN_SCALE=0.45" in h
    assert "if(rest){mmRenderIn(_mmRoot,_mmMax);}" in h
    assert "requestAnimationFrame(()=>requestAnimationFrame(()=>{" in h


# ---------------------------------------------------------------- LaTeX（断网可用）

def test_mathjax_is_local_lazyloaded_and_macro_safe():
    b = (ROOT / "static/mathjax-3.2.2-tex-svg.js").read_bytes()
    assert len(b) == 2_108_580 and b"MathJax" in b and b"typeset" in b
    assert "Apache License" in (ROOT / "static/MATHJAX-LICENSE.txt").read_text(encoding="utf-8")
    assert '"mathjax-3.2.2-tex-svg.js": "application/javascript"' in _app()
    h = _html()
    # 懒加载：不再首屏无条件 defer 引入 2.1MB 运行时
    assert '<script defer src="static/mathjax-3.2.2-tex-svg.js"></script>' not in h
    assert "function ensureMathJax()" in h and "sc.src='static/mathjax-3.2.2-tex-svg.js'" in h
    assert "function hasTeX(" in h
    # 配置在懒加载脚本之前
    assert h.index("window.MathJax=") < h.index("function ensureMathJax")
    assert "inlineMath:[['$','$']" in h and "displayMath:[['$$','$$']" in h
    assert "startup:{typeset:false}" in h
    assert "https://cdn" not in h and "jsdelivr" not in h and "unpkg" not in h
    # 单文件离线构建没有 boldsymbol 分块：去掉 autoload，四个命令全部用 macros 落到 \mathbf
    assert "packages:{'[-]':['autoload']}" in h
    assert "packages:{'[+]':['boldsymbol']}" not in h   # 登记它会触发离线 404，仍然报红
    for macro in ("boldsymbol:", "bm:", "pmb:", "mathbfit:"):
        assert macro in h, macro
    assert "noundefined:{color:'',background:'',size:''}" in h
    assert "function protectMath(" in h and "function restoreMath(" in h
    assert "function mathMd(" in h and "window.renderMathIn=function(root)" in h
    assert "mjx-container[jax=\"SVG\"]{color:var(--fg)" in h


def test_node_mathmd_protects_tex_from_inline_markdown():
    h = _html()
    def grab(pat):
        m = re.search(pat, h, re.S)
        assert m, pat
        return m.group(0)
    pieces = [grab(r"function esc\(s\)\{[^\n]*\}"),
              grab(r"function inlineMd\(s\)\{.*?\n\}"),
              grab(r"const MJ_RE=[^\n]*;"),
              grab(r"function protectMath\(s\)\{.*?\n\}"),
              grab(r"function restoreMath\(html,parts\)\{.*?\n\}"),
              grab(r"function mathMd\(raw\)\{.*?\n\}"),
              grab(r"function markdown\(src\)\{.*?\n\}")]
    js = "\n".join(pieces) + r"""
const A=(x,m)=>{if(!x)throw new Error(m)};
const s='质能方程 $x_1 * x_2 * x_3$ 与 \(\frac{a}{b}\)，独占行 $$\int_0^1 x^2\,dx=\frac13$$ ，还有 **粗体**';
const html=mathMd(s);
A(html.includes('$x_1 * x_2 * x_3$'),'行内公式原样');
A(!html.includes('<em>'),'公式内不能生成 em');
A(html.includes('<strong>粗体</strong>'),'普通 Markdown 仍生效');
A(!html.includes('\u0001')&&!html.includes('\u0002'),'占位符全部还原');
const mixed=markdown('行内 $\alpha<\beta$ 与独占：\n\n$$y=ax+b$$');
A(mixed.includes('$\alpha&lt;\beta$'),'公式里的 < 经 esc');
A(mixed.includes('$$y=ax+b$$'),'独占行交给 displayMath');
console.log('MATHMD_OK');
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert "MATHMD_OK" in r.stdout


# ---------------------------------------------------------------- VLM 基础契约

def test_vlm_config_and_secret_handling():
    c = (ROOT / "harness/config.py").read_text(encoding="utf-8")
    for k, v in [("VLM_BASE_URL", '""'), ("VLM_MODEL", '""'), ("VLM_API_KEY", '""'),
                 ("VLM_AUTO", "False"),  # 已停用：上传不再自动解析
                 ("VLM_TIMEOUT", "150.0"), ("VLM_MAX_MB", "12"),
                 ("VLM_MAX_SIDE", "1920"), ("VLM_PDF_MAX_PAGES", "20"),
                 ("VLM_CACHE", "True"), ("VLM_RETRY_MAX", "2"),
                 ("VLM_PROMPT_VERSION", '"p2"')]:
        assert f'"{k}": {v}' in c, k
    assert '"VLM_API_KEY"' in c[c.index("SECRET_KEYS"):c.index("PERSIST_DENY")]
    pub = config.public_config()
    assert "VLM_API_KEY" not in pub and "has_vlm_key" in pub and "vlm_ready" in pub
    assert config.validate_cfg("VLM_BASE_URL", "ftp://x")[0] is False
    assert config.validate_cfg("VLM_BASE_URL", "http://113.59.64.88:8087/v1")[0] is True
    # 0 有明确语义（关闭缩放 / 关闭重试 / 不下发 max_tokens），必须能保存
    for k in ("VLM_MAX_SIDE", "VLM_MAX_TOKENS", "VLM_RETRY_MAX"):
        assert config.validate_cfg(k, 0)[0] is True, k


def test_vlm_api_key_from_env(monkeypatch):
    old = config.cfg("VLM_API_KEY")
    try:
        monkeypatch.setenv("VLM_API_KEY", "sk-from-env")
        config.load_env()
        assert config.cfg("VLM_API_KEY") == "sk-from-env"
        assert "VLM_API_KEY" not in config.public_config()
        assert config.public_config()["has_vlm_key"] is True
    finally:
        config.set_cfg("VLM_API_KEY", old)


def test_vlm_module_contract():
    src = (ROOT / "harness/vlm.py").read_text(encoding="utf-8")
    assert 'VLM_MARK = "[VLM 附件解析]"' in src
    assert 'VLM_FAIL_MARK = "[VLM 附件解析失败]"' in src
    assert '"type": "image_url"' in src and '"type": "text"' in src
    assert '"stream": False' in src
    assert "llm.RETRYABLE_STATUS" in src and "llm.retry_delay" in src
    assert "net.run(" in src and "vlm_cache_get" in src and "vlm_cache_put" in src
    assert "PROMPT_P2" in src and "OLD_DEFAULT_PROMPT" in src
    img = (ROOT / "harness/vlm_image.py").read_text(encoding="utf-8")
    assert "data:{mime};base64," in img          # 本地文件内嵌下发
    assert "exif_transpose" in img and "LANCZOS" in img
    pdf = (ROOT / "harness/vlm_pdf.py").read_text(encoding="utf-8")
    assert "classify_pages" in pdf and "render_page" in pdf and "resolve_range" in pdf
    assert vlm.supported("a.PNG") and vlm.supported("doc.pdf")
    assert not vlm.supported("a.txt") and not vlm.supported("a.exe")
    assert vlm.mime_of("x.png") == "image/png" and vlm.mime_of("x.pdf") == "application/pdf"


def test_vlm_p2_payload_and_custom_prompt():
    saved = config.cfg("VLM_PROMPT")
    try:
        # 提示词不再要求模型照抄方括号标签；旧照抄的标签会在出口被清洗
        for tag in ("[逐字]", "[结构]", "[存疑]"):
            assert tag not in vlm.prompt_text(), tag
        assert "第一部分 · 转写" in vlm.prompt_text()
        p = vlm.build_payload(["data:image/png;base64,AAAA"], mode="describe")
        assert p["model"] == config.cfg("VLM_MODEL")
        assert p["stream"] is False and p["temperature"] == 0.1
        assert p["max_tokens"] == 1600
        assert p["messages"][0]["content"][0]["type"] == "image_url"
        assert "[逐字]" not in p["messages"][0]["content"][-1]["text"]
        assert "不要给段落加方括号标签" in p["messages"][0]["content"][-1]["text"]
        config.set_cfg("VLM_PROMPT", "只说图里有几只猫")
        assert vlm.prompt_text() == "只说图里有几只猫"      # 自定义提示词不被覆盖
    finally:
        config.set_cfg("VLM_PROMPT", saved)


def test_vlm_parse_disabled_and_errors(monkeypatch):
    saved = {k: config.cfg(k) for k in ("VLM_API_KEY", "VLM_BASE_URL", "VLM_MODEL")}
    try:
        config.set_cfg("VLM_API_KEY", "")
        assert vlm.enabled() is False
        try:
            vlm.parse("a.png", b"x")
            raise AssertionError("未配置应报错")
        except RuntimeError as e:
            assert "未配置 VLM" in str(e)
        config.set_cfg("VLM_API_KEY", "sk"); config.set_cfg("VLM_BASE_URL", "http://x/v1")
        config.set_cfg("VLM_MODEL", "m")
        try:
            vlm.parse("a.txt", b"x")
            raise AssertionError("不支持的类型应报错")
        except RuntimeError as e:
            assert "不支持 VLM 解析" in str(e)
    finally:
        for k, val in saved.items():
            config.set_cfg(k, val)


def test_health_tools_and_routes():
    async def impl():
        async with _client() as c:
            j = (await c.get("/health")).json()
            assert j["version"] == VER and j["tools"] == 15
            pol = (await c.get("/upload-policy")).json()
            assert "vlm_ready" in pol and "vlm_auto" in pol
            r = await c.get("/vlm/result/" + "nobody")
            assert r.status_code == 200 and r.json()["state"] == "none"
    asyncio.run(impl())
