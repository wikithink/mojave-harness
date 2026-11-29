"""用户输入的标题用「我」，不是「你」。

两处：会话气泡 `.who`，以及搜索页命中片段的角色标签。都是指代用户自己发出的内容，
用第二人称读起来像在跟别人说话。
"""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def test_user_labels_use_wo_not_ni():
    h = _html()
    assert "const who=role==='user'?'我':'Agent', t=fmtTime(ts);" in h
    assert "h.role==='user'?'我':h.role==='assistant'?'Agent':'过程'" in h
    # 前端再无把用户输入标成「你」的地方
    assert "?'你'" not in h
    assert ">你<" not in h


def test_agent_label_unchanged():
    h = _html()
    assert "'Agent'" in h
    assert "h.role==='assistant'?'Agent'" in h
    assert "const who=role==='user'?'我':'Agent'" in h


def test_who_expression_really_evaluates():
    """Node 真跑抽出来的表达式，确认两种角色返回值而不是只查字符串。"""
    h = _html()
    line = next(l for l in h.splitlines() if "const who=role==='user'" in l)
    src = line.strip().replace(", t=fmtTime(ts);", ";")
    js = r"""
const fmtTime = () => '';
const run = role => { %s return who; };
if (run('user') !== '我') throw new Error('user label: ' + run('user'));
if (run('assistant') !== 'Agent') throw new Error('assistant label: ' + run('assistant'));
console.log('LABELS_OK');
""" % src
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert "LABELS_OK" in out.stdout


def test_export_md_not_affected():
    """后端导出 Markdown 本来就没用「你」，这轮纯前端文案，别误改。"""
    from pathlib import Path as P
    for f in ["app.py"] + [str(p) for p in (ROOT / "harness").glob("*.py")]:
        t = P(f).read_text(encoding="utf-8")
        assert "'你'" not in t and '"你"' not in t, f


def test_version_unchanged():
    import harness
    assert harness.__version__ == "0.5.12"
    assert "v0.5.12 · © 2026" in _html()
