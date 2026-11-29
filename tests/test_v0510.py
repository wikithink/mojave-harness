"""v0.5.10：会话列表的删除按钮改成 hover 才出现，与重命名 / 导出会话一致。

真因：`<b title="删除">✕</b>` 没有 class，而 `.sitem b` 基础样式里没有 opacity，
所以它一直可见；ren / exp 各自有 `opacity:0` + `.sitem:hover .xx{opacity:1}`。
修法就是给它同样的 class 与三条 CSS，其余不动。
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from harness import config, db, llm, security as S

ROOT = Path(__file__).resolve().parent.parent


def _html():
    return (ROOT / "index.html").read_text(encoding="utf-8")


def test_delete_button_has_del_class():
    html = _html()
    assert '<b class="ren" title="重命名">✎</b><b class="exp" title="导出会话">⇩</b>' \
           '<b class="del" title="删除">✕</b>' in html
    # 会话列表里恰好 3 个 hover 图标，索引仍各司其职
    assert "d.querySelectorAll('b')[0].onclick" in html       # 重命名
    assert "d.querySelectorAll('b')[1].onclick=e=>{e.stopPropagation();window.open('/export/'" in html
    assert "d.querySelectorAll('b')[2].onclick=async e=>" in html
    assert "d.querySelectorAll('b')[3]" not in html
    assert "/sessions/'+s.sid,{method:'DELETE'}" in html


def test_del_css_is_hover_only():
    html = _html()
    assert ".sitem .del{font-size:11px;opacity:0;flex-shrink:0}" in html
    assert ".sitem:hover .del{opacity:1}" in html
    assert ".sitem .del:hover{color:var(--err)}" in html
    # 与 ren / exp 同一套机制：默认隐藏、悬浮显示
    assert ".sitem .ren{font-size:10px;color:#6c7888;opacity:0;flex-shrink:0}" in html
    assert ".sitem .exp{font-size:11px;opacity:0;flex-shrink:0}" in html
    assert ".sitem:hover .ren{opacity:1}" in html and ".sitem:hover .exp{opacity:1}" in html
    # 基础 .sitem b 不能带 opacity（否则三个图标全常显）
    assert "opacity" not in re.search(r"\.sitem b\{([^}]*)\}", html).group(1)


def test_del_rules_scoped_to_sitem_only():
    """`.del` 规则必须以 .sitem 开头，不能误伤附件清单 / 技能库里的 ✕。"""
    html = _html()
    rules = [m.group(0) for m in re.finditer(r"[^{}]*\.del[^{}]*\{[^{}]*\}", html)]
    assert len(rules) >= 3, rules
    assert all(r.strip().startswith(".sitem") for r in rules), rules
    # 其它列表的删除按钮保持原样（不隐藏）—— 它们不在会话列表里
    assert '<b title="删除附件">✕</b>' in html
    assert '<b title="删除">✕</b>' in html          # 技能库 .libitem
    assert ".sfitem b" not in "".join(rules) and ".libitem b" not in "".join(rules)


def test_light_theme_and_version():
    html = _html()
    # 浅色主题 `.sitem b` 覆盖所有 b 的颜色；`.sitem .del:hover` 特异性更高，仍变红
    assert "html[data-theme=\"light\"] .sitem b," in html
    assert 'id="asfoot"' in html and "mojave-harness · v" in html and "0.5.9 · ©" not in html


def test_other_features_unchanged():
    from tests.test_v053 import USER_CMDS
    assert config.DEFAULTS["REASONING_EFFORT"] == "high"
    p = llm._payload([{"role": "user", "content": "hi"}], True, "m")
    assert p["reasoning_effort"] == "high" and "thinking" not in p
    assert llm.TITLE_PROMPT == "依据下述对话内容取一个中文标题，不要超过25字。只允许回复标题本身，不要回复其它任何内容。"
    long = "排查 Mojave 上 Chrome 浏览器 CPU 占用偏高的完整过程与最终处理结论记录"
    assert llm.clean_title(long) == long
    html = _html()
    assert "case 'audit': break;" in html
    for dead in ("auditHint", "audithint", "flushAuditHints", "audit_hints", "审计 ·"):
        assert dead not in html, dead
    assert "retitle" not in (ROOT / "app.py").read_text(encoding="utf-8")
    assert all(S.guard_command(c).level == "auto" for c in USER_CMDS)
    for c in ("echo x > /etc/hosts", "sudo rm -rf /tmp/x"):
        assert S.guard_command(c).level == "forced" and not S.guard_command(c).allow_always
