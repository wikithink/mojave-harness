"""v0.6.5 同版本修订（八）：手机 Chrome 上记忆 / 技能编辑框必须占满整宽。

真因：基础 `.libwrap{align-items:flex-start}` 在改成 `flex-direction:column` 后，
交叉轴（水平）不再拉伸，编辑区收缩到 input/textarea 的固有宽度（约 190px），
而 `.liblist` 有显式 width:100%，于是「输入框只有名称列表一半宽」。
Mojave 分支此前连移动端的上下排列规则都漏了，仍是 230px 列表 + flex:1 编辑区硬挤。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault("HARNESS_TEST_MODE", "1")

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "index.html").read_text(encoding="utf-8")


def _media_blocks(width: int = 760) -> list[str]:
    """取出所有 @media(max-width:Npx){...} 块，按花括号配对，避开压缩在一行的规则。"""
    out = []
    for m in re.finditer(r"@media\s*\(\s*max-width\s*:\s*(\d+)px\s*\)\s*\{", HTML):
        if int(m.group(1)) != width:
            continue
        depth, i = 1, m.end()
        while i < len(HTML) and depth:
            if HTML[i] == "{":
                depth += 1
            elif HTML[i] == "}":
                depth -= 1
            i += 1
        out.append(HTML[m.start():i])
    assert out, "找不到 @media(max-width:%dpx) 块" % width
    return out


def _mobile_block() -> str:
    hits = [b for b in _media_blocks(760) if "libwrap" in b]
    assert hits, "760px 断点里必须有记忆 / 技能布局规则"
    return "\n".join(hits)


def test_base_inputs_are_full_width():
    """基础规则：input / textarea 显式 100% + border-box，不依赖父级 stretch。"""
    assert re.search(
        r"\.libedit input\[type=text\]\{[^}]*width:100%;box-sizing:border-box", HTML
    ), "标题输入框应显式占满并 border-box"
    assert re.search(
        r"\.libedit textarea\{[^}]*width:100%;max-width:100%;box-sizing:border-box", HTML
    ), "内容输入框应显式占满并 border-box"
    # PC 左右布局的基础规则不能被改掉
    assert ".libwrap{display:flex;gap:14px;align-items:flex-start}" in HTML


def test_mobile_libwrap_stretches_both_columns():
    """移动端断点内必须覆盖 align-items:flex-start，否则编辑区按内容收缩。"""
    b = _mobile_block()
    assert ".libwrap{flex-direction:column;align-items:stretch;gap:10px}" in b, (
        "column 布局下 align-items 必须是 stretch"
    )
    assert ".liblist{width:100%}" in b
    assert ".libedit{width:100%;min-width:0}" in b
    assert "height:240px;font-size:13px" in b
    assert ".libedit .row{gap:6px}" in b
    assert ".libedit .skillpd,.libedit .skillrefpre{max-width:100%;box-sizing:border-box}" in b


def test_mobile_rules_do_not_leak_to_pc():
    """移动端规则只在断点内；PC 基础规则保持 flex-start / 左右两栏。"""
    base = HTML[: HTML.index("@media")]
    assert "align-items:stretch;gap:10px" not in base
    assert ".libedit{width:100%;min-width:0}" not in base
    assert ".libwrap{display:flex;gap:14px;align-items:flex-start}" in base


def test_render_library_dom_shape_unchanged():
    """编辑框仍是 .libedit 的直接子元素，没有引入新包裹层或内联宽度。"""
    i = HTML.index("async function renderLibrary(")
    seg = HTML[i:i + 3500]
    assert '<div class="libedit ${isSkill?' in seg
    assert '<input type="text" id="libName"' in seg
    assert '<textarea id="libText"' in seg
    assert "width:100%" not in seg, "宽度交给 CSS，不要写进 inline style"
