"""夜晚模式滚动条不再刺眼 / footer 右缘不再被页面级滚动条切成黑带。

真因两条：
1. `body{height:100vh}` 但 html/body 没关掉溢出，浏览器在最右侧又生成一条
   贯穿全高的系统滚动条，footer 深色背景铺到它左边，于是滚动条下方那段
   变成割裂的黑带；白天模式同样不协调。应用本来就该自己管理滚动。
2. 没设 `color-scheme`，Chromium/WebKit 默认给亮色原生滚动条，夜晚主题下
   `#sessions` 和页面滚动条都是白底。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _lum(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def test_no_page_level_scrollbar():
    h = _html()
    assert "html,body{height:100%;overflow:hidden}" in h
    assert "body{margin:0;" in h                     # 原 body 规则保留，靠后面的 height 覆盖
    # 会话 / 侧栏 / 管理页仍然各自可滚
    assert "#log{flex:1;min-height:0;overflow:auto" in h
    assert "#sessions{overflow-y:auto;overflow-x:hidden;flex:1" in h
    assert "#panelView{display:none;flex:1;min-width:0;overflow:auto" in h


def test_scrollbar_colors_follow_theme():
    h = _html()
    dark = re.search(r":root\{(.*?)\}", h, re.S).group(1)
    light = re.search(r'html\[data-theme="light"\]\{(.*?)\}', h, re.S).group(1)
    assert "color-scheme:dark" in dark
    assert "color-scheme:light" in light
    for key in ("--sb-track", "--sb-thumb", "--sb-thumb-hover"):
        assert key in dark and key in light, key
    d_track = re.search(r"--sb-track:(#[0-9a-f]{6})", dark).group(1)
    l_track = re.search(r"--sb-track:(#[0-9a-f]{6})", light).group(1)
    d_thumb = re.search(r"--sb-thumb:(#[0-9a-f]{6})", dark).group(1)
    l_thumb = re.search(r"--sb-thumb:(#[0-9a-f]{6})", light).group(1)
    # 夜晚：深轨道 + 中灰滑块；白天：浅轨道 + 稍深滑块。两者对比方向不能反。
    assert _lum(d_track) < 0.2, d_track
    assert _lum(l_track) > 0.85, l_track
    assert _lum(d_thumb) > _lum(d_track)            # 夜晚滑块要看得见
    assert _lum(l_thumb) < _lum(l_track)            # 白天滑块要看得见
    assert _lum(l_track) - _lum(d_track) > 0.6


def test_scrollbar_rules_cover_both_engines():
    h = _html()
    # 标准属性（新版 Chromium / Firefox）
    assert "*{scrollbar-width:thin;scrollbar-color:var(--sb-thumb) var(--sb-track)}" in h
    # WebKit 伪元素（Mojave 上较老的 Safari / Chrome）
    for k in ("*::-webkit-scrollbar{width:10px;height:10px}",
              "*::-webkit-scrollbar-track{background:var(--sb-track)}",
              "*::-webkit-scrollbar-thumb{background:var(--sb-thumb)",
              "*::-webkit-scrollbar-thumb:hover{background:var(--sb-thumb-hover)}",
              "*::-webkit-scrollbar-corner{background:var(--sb-track)}"):
        assert k in h, k
    # 不能写死深色，否则白天模式又刺眼
    assert "background:#12161e" not in h
    assert "background:#3b4759" not in h.split("*::-webkit-scrollbar-thumb")[0]


def test_footer_and_theme_switch_not_regressed():
    h = _html()
    assert "footer{position:static;flex-shrink:0;padding:10px 14px 14px;background:var(--bg)}" in h
    assert ".chatcol{flex:1;min-width:0;display:flex;flex-direction:column;min-height:0;position:relative}" in h
    assert "body[data-view=\"panel\"] .welcome{display:none}" in h
    assert "function showWelcome(on)" in h
    assert "document.documentElement.dataset.theme" in h


def test_version_unchanged():
    import harness
    assert harness.__version__ == "0.5.12"
    assert "v0.5.12 · © 2026" in _html()
