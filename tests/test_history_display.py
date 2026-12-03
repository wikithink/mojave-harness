"""v0.5.14：注入消息 SYSTEM 折叠卡 / 压缩归档恢复 / 工作目录行隐藏 / 登录页轮廓。

用户实机反馈四条：
1 登录页白天夜晚按钮只留图标（仅 CentOS 分支）；
2 工作目录锁定后整行隐藏，PC 与移动端一致；
3 首条注入的系统提示词不该显示为「我」，改成大写 SYSTEM 且默认折叠；
4 压缩后会话记录缺一段——真因是 db.save_messages 全量覆盖把 middle 物理删了，
  本版把 middle 归档进 events 表，/history 返回，前端默认折叠展示。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from harness import agent, db, prompt

ROOT = Path(__file__).resolve().parent.parent
OLD = "0.5.13"
NEW = "0.5.14"


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _app() -> str:
    return (ROOT / "app.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 版本号

def test_version_bumped():
    import harness
    assert harness.__version__ == NEW
    assert f'version="{NEW}"' in _app()
    assert f"v{NEW} · © 2026" in _html()
    assert (ROOT / "README.md").read_text(encoding="utf-8").splitlines()[0].find(NEW) > 0
    assert "## v0.5.14" in (ROOT / "docs/release.md").read_text(encoding="utf-8")
    # 运行时四个关键文件不能有旧号残留（历史发布记录里的旧号不算）
    for rel in ("harness/__init__.py", "app.py", "index.html"):
        assert OLD not in (ROOT / rel).read_text(encoding="utf-8"), rel




# ---------------------------------------------------------------- 2. 工作目录行

def test_wdbar_hidden_when_locked():
    h = _html()
    assert "bar.style.display=locked?'none':'flex'" in h
    assert "requestAnimationFrame(fitOverlays)" in h
    # 必须仍由 setWdUi 统一驱动，新建会话 / 打开历史 / ensureSession 都走它
    seg = h[h.index("function setWdUi(rel,locked){"):h.index("function wdValue()")]
    assert "document.querySelector('.wdbar')" in seg
    assert "locked" in seg
    assert "setWdUi('',false)" in h            # 新会话恢复显示
    assert "setWdUi(j.workdir||'',true)" in h  # ensureSession / 打开历史锁定后隐藏


# ---------------------------------------------------------------- 3. SYSTEM 折叠卡

def test_mark_inject_classifies_all_injected_messages():
    msgs = [
        {"role": "system", "content": agent.SYSTEM, "ts": 1.0},
        {"role": "user", "content": prompt.CTX_MARK + "\n- 模型：x", "ts": 2.0},
        {"role": "user", "content": "我真正问的问题", "ts": 3.0},
        {"role": "assistant", "content": "回答", "ts": 4.0},
        {"role": "system", "content": "## 上下文摘要", "compacted": True, "ts": 5.0},
        {"role": "user", "content": prompt.SYS_UPDATE_MARK + "\n新偏好", "ts": 6.0},
    ]
    out = prompt.mark_inject([dict(m) for m in msgs])
    assert [m.get("inject") for m in out] == [
        "system", "context", None, None, "summary", "context"]
    # 不改内容、不改 role
    assert [m["role"] for m in out] == [m["role"] for m in msgs]
    assert out[2]["content"] == "我真正问的问题"


def test_to_api_strips_inject_field():
    """内部标记绝不能发给模型接口。"""
    msgs = prompt.mark_inject([
        {"role": "system", "content": "S"},
        {"role": "user", "content": prompt.CTX_MARK + "\nfacts"},
    ])
    api = db.to_api(msgs)
    assert all("inject" not in m for m in api)
    assert api == [{"role": "system", "content": "S"},
                   {"role": "user", "content": prompt.CTX_MARK + "\nfacts"}]


def test_system_card_is_uppercase_and_collapsed_by_default():
    h = _html()
    assert 'class="lbl">SYSTEM<' in h
    assert "d.className='syscard'" in h
    # 构造卡片时不设置 open：默认折叠
    seg = h[h.index("function buildSystemCard(injects){"):h.index("function buildArchiveCard(a){")]
    assert "d.open=true" not in seg and ".open=true" not in seg
    assert "d.setAttribute('open'" not in seg
    assert "injectLabel(m)" in seg
    assert "details.syscard" in h and "details.archcard" in h
    assert "html[data-theme=\"light\"] details.syscard" in h   # 白天主题同步


def test_system_card_after_first_real_user_message():
    h = _html()
    assert "const firstUser=real.findIndex(m=>m.role==='user')" in h
    assert "if(idx===firstUser" in h
    assert "mount(buildSystemCard(injects))" in h
    # 注入消息不再走 bubble('user')，也不会被当成普通 system 丢弃
    assert "if(m.inject){injects.push(m);return false;}" in h
    assert "if(m.role==='system'){if(m.compacted)card('上下文摘要'" not in h


def test_history_route_returns_inject_and_archives():
    a = _app()
    assert "msgs = prompt.mark_inject(db.load_messages(sid))" in a
    assert '"archives": db.archives_for_sid(sid)' in a
    assert "prompt" in a.split("from harness import")[1].splitlines()[0]


def test_node_pure_functions():
    """抽出前端纯函数用 Node 真跑，确认标签与归档文本不是空壳。"""
    h = _html()
    f1 = re.search(r"function injectLabel\(m\)\{.*?\n\}", h, re.S).group(0)
    f2 = re.search(r"function archWho\(m\)\{.*?\n\}", h, re.S).group(0)
    js = f1 + "\n" + f2 + r"""
const assert=(x,m)=>{if(!x)throw new Error(m)};
assert(injectLabel({inject:'system'})==='系统提示词','system label');
assert(injectLabel({inject:'context'})==='运行时上下文 / 指令更新','context label');
assert(injectLabel({inject:'summary'})==='上下文摘要','summary label');
assert(archWho({role:'user'})==='我','user');
assert(archWho({role:'assistant'})==='Agent','assistant');
assert(archWho({role:'tool'})==='工具结果','tool');
assert(archWho({role:'system'})==='系统','system');
console.log('NODE_OK');
"""
    r = subprocess.run([sys.executable, "-c", "pass"], capture_output=True)
    n = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    if n.returncode == 127:
        pytest.skip("沙盒无 node")
    assert n.returncode == 0, n.stderr
    assert "NODE_OK" in n.stdout


# ---------------------------------------------------------------- 4. 压缩归档

def test_archives_for_sid_roundtrip(monkeypatch):
    """归档写进 events 表后能被取回，且顺序稳定。"""
    calls = []
    real = db.append_event

    def fake(sid, kind, payload):
        calls.append((sid, kind, payload))
        return real(sid, kind, payload)

    monkeypatch.setattr(db, "append_event", fake)
    sid = "archive-test-sid"
    agent._archive_middle(sid, [
        {"role": "user", "content": "早期问题", "ts": 1.0},
        {"role": "assistant", "content": "早期回答", "ts": 2.0,
         "tool_calls": [{"function": {"name": "bash"}}]},
        {"role": "tool", "content": "x" * 35000, "ts": 3.0},
    ], "summary", "这是摘要")
    assert len(calls) == 1 and calls[0][1] == "archive"
    p = calls[0][2]
    assert p["mode"] == "summary" and p["dropped"] == 3
    assert p["summary"] == "这是摘要"
    assert p["messages"][0]["content"] == "早期问题"
    assert p["messages"][1]["tool_calls"] == [{"name": "bash", "arguments": ""}]
    assert len(p["messages"][2]["content"]) <= 32001      # 新上限 ARCHIVE_MAX_CHARS
    assert "归档仅供回看" in p["messages"][2]["content"]   # 35000 字仍然被 head/tail 截断

    got = db.archives_for_sid(sid)
    assert got and got[0]["dropped"] == 3 and got[0]["mode"] == "summary"
    assert got[0]["messages"][2]["content"].startswith("x")
    assert "seq" in got[0] and "ts" in got[0]
    # 清理，别把测试事件留给别的用例
    with db.DB_LOCK, db._db:
        db._db.execute("DELETE FROM events WHERE sid=? AND kind='archive'", (sid,))


def test_compact_writes_archive_in_both_modes():
    a = (ROOT / "harness/agent.py").read_text(encoding="utf-8")
    assert "def _archive_middle(" in a
    assert '_archive_middle(run.sid, middle, "summary", summary)' in a
    assert '_archive_middle(run.sid, middle, "truncate")' in a
    # 归档必须发生在 save_messages 覆盖写之前，否则 middle 已丢
    i_sum = a.index('_archive_middle(run.sid, middle, "summary", summary)')
    i_save = a.index("db.save_messages(run.sid, new_msgs)", i_sum)
    assert i_sum < i_save
    # 只写库、不推 SSE
    assert "db.append_event(sid, \"archive\", payload)" in a
    assert 'await emit(run, "archive"' not in a


def test_archive_event_is_silent_in_frontend():
    h = _html()
    assert "case 'archive': break;" in h
    assert "buildArchiveCard(a)" in h
    seg = h[h.index("function buildArchiveCard(a){"):h.index("function openSession(sid){")]
    assert "d.className='archcard'" in seg
    assert "已压缩的早期对话" in seg
    assert "buildArchiveItem(m)" in seg                  # 按角色分块，不再是一个大 <pre>
    assert "markdown(String(m.content||''))" in h       # assistant 走 Markdown（在 buildArchiveItem 里）
    assert "renderMermaidIn" in seg                     # 展开时才渲染图
    assert "addEventListener('toggle'" in seg
    assert "ARCH_RENDER_MAX" in h
    assert "details:not([open])" in h                    # 折叠卡不提前渲染


def test_no_schema_change():
    """本轮刻意不加表、不升 SCHEMA_VERSION。"""
    assert db.SCHEMA_VERSION == 6
    d = (ROOT / "harness/db.py").read_text(encoding="utf-8")
    assert "archives_for_sid" in d
    assert "CREATE TABLE" in d and "archives(" not in d


# ---------------------------------------------------------------- 归档保真（方案 A）

def test_archive_keeps_mermaid_whole():
    """含 mermaid 的消息归档时整条保留，否则图永远画不出来。"""
    sid = "archive-mermaid-sid"
    body = "看图：\n```mermaid\nflowchart TB\n  A-->B\n```\n" + "x" * 40000
    agent._archive_middle(sid, [{"role": "assistant", "content": body, "ts": 1.0}],
                          "summary", "s")
    c = db.archives_for_sid(sid)[0]["messages"][0]["content"]
    assert "```mermaid" in c and "flowchart TB" in c
    assert len(c) > 32000                      # 没有按普通上限截断
    assert "归档仅供回看" not in c
    with db.DB_LOCK, db._db:
        db._db.execute("DELETE FROM events WHERE sid=? AND kind='archive'", (sid,))


def test_archive_card_renders_markdown_and_lazy_mermaid():
    h = _html()
    # 归档渲染区从 archWho 开始：buildArchiveItem（Markdown） + buildArchiveCard（折叠/懒渲染）
    seg = h[h.index("function archWho(m){"):h.index("function openSession(sid){")]
    assert "d.className='archcard'" in seg
    assert "markdown(" in seg
    assert "renderMermaidIn" in seg
    assert "addEventListener('toggle'" in seg
    assert "ARCH_RENDER_MAX" in h
    assert "details:not([open])" in h


def test_archive_reasoning_and_tool_args_kept():
    sid = "archive-fidelity-sid"
    agent._archive_middle(sid, [{"role": "assistant", "content": "ok", "ts": 1.0,
        "reasoning_content": "r" * 5000,
        "tool_calls": [{"function": {"name": "bash", "arguments": '{"command":"ls"}'}}]}],
        "summary", "s")
    m = db.archives_for_sid(sid)[0]["messages"][0]
    assert m["reasoning_content"] == "r" * 1200
    assert m["tool_calls"][0]["arguments"] == '{"command":"ls"}'
    with db.DB_LOCK, db._db:
        db._db.execute("DELETE FROM events WHERE sid=? AND kind='archive'", (sid,))
