"""新会话欢迎页：主页一律从空会话开始，正中放 Logo + 名称 + 欢迎语，发消息后消失。

之前 init 里是 `if(j.sessions.length)openSession(j.sessions[0].sid)`，
刷新就自动回到最近一条历史会话，中间也没有任何引导。
"""
from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def test_welcome_block_exists_and_styled():
    h = _html()
    assert '<body data-welcome="1">' in h            # 首屏不闪空白
    assert '<div class="welcome" id="welcome">' in h
    assert '<img class="wlogo" src="/favicon.svg" alt="">' in h   # 与左上角同一份绿色鲸鱼
    assert '<div class="wtitle">mojave-harness</div>' in h
    assert '<div class="wsub">欢迎使用个人AI助手</div>' in h
    # 居中、不挡底部输入框、管理页隐藏、不拦截点击
    for k in ('.welcome{position:absolute', 'bottom:var(--footer-h,170px)',
              'pointer-events:none', 'body[data-welcome="1"] .welcome{display:flex}',
              'body[data-view="panel"] .welcome{display:none}',
              '.welcome .wlogo{width:68px;height:68px',
              '.welcome .wtitle{font-size:24px', '.welcome .wsub{font-size:14px'):
        assert k in h, k


def test_startup_is_always_new_session():
    h = _html()
    # 旧行为：自动恢复最近会话 / 预建空会话
    assert 'if(j.sessions.length)openSession(j.sessions[0].sid)' not in h
    assert 'else{const r=await fetch(\'/sessions\',{method:\'POST\'});openSession' not in h
    assert '主页一律从「新会话」开始' in h
    assert 'showWelcome(true);\n  refreshSessions();renderSessionFiles();' in h


def test_welcome_toggles_at_all_entry_points():
    h = _html()
    assert 'function showWelcome(on){document.body.dataset.welcome=on?\'1\':\'0\';}' in h
    # 发出第一条消息后消失（ensureSession 成功之后、bubble 之前）
    send = h[h.index('async function send()'):h.index('async function send()') + 900]
    assert 'if(!await ensureSession())return;' in send
    assert 'showWelcome(false);' in send
    assert send.index('showWelcome(false)') < send.index("bubble('user'")
    # 打开历史会话 -> 隐藏
    op = h[h.index('function openSession(sid)'):h.index('function openSession(sid)') + 400]
    assert 'showWelcome(false);' in op
    # 点「新会话」、删除当前会话 -> 显示
    nb = h[h.index("$('#newbtn').onclick"):h.index("$('#newbtn').onclick") + 500]
    assert 'showWelcome(true);' in nb
    assert 'showWelcome(true);setStatus(\'新会话：可在下方指定工作目录\')' in h


def test_showWelcome_really_runs_in_node():
    """用 Node 真跑抽出来的函数，确认 dataset 切换而不是只查字符串。"""
    h = _html()
    src = h[h.index('function showWelcome(on)'):h.index('\n', h.index('function showWelcome(on)'))]
    js = r"""
const src = %s;
const body = {dataset:{}};
const f = new Function('document', src + '; return showWelcome;')({body});
f(true);  if(body.dataset.welcome!=='1') throw new Error('on failed');
f(false); if(body.dataset.welcome!=='0') throw new Error('off failed');
f(true);  if(body.dataset.welcome!=='1') throw new Error('re-on failed');
console.log('WELCOME_TOGGLE_OK');
""" % json.dumps(src, ensure_ascii=False)
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert "WELCOME_TOGGLE_OK" in out.stdout


def test_index_route_serves_welcome_markup():
    from app import app
    import httpx

    async def impl():
        tr = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=tr, base_url="http://test") as c:
            r = await c.get("/")
            assert r.status_code == 200
            assert 'id="welcome"' in r.text and "欢迎使用个人AI助手" in r.text
    asyncio.run(impl())


def test_version_unchanged():
    import harness
    assert harness.__version__ == "0.5.14"
    assert "v0.5.14 · © 2026" in _html()
