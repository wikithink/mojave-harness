"""白天主题下「选择工作目录 → 新建文件夹」区域不再是黑底。

真因：`.wdnew` 把背景写死成 `#131a24`，light 覆盖段只给了 `.wdpath`，
漏了 `.wdnew`。改成 `--wdsoft` 变量，dark / light 各给一份值。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_workdir_dialog_new_folder_row_follows_theme():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    # 变量两套值都存在
    assert "--wdsoft:#131a24" in html            # 夜晚
    assert "--wdsoft:#f2f5f9" in html            # 白天
    assert "--wdsoft:#f2f5f9;" in html           # 在 light 色板块里
    # 路径行与新建行都走变量，不再硬编码深色
    assert "background:var(--wdsoft)" in html
    assert ".wdpath{" in html and ".wdnew{" in html
    assert ".wdnew{display:flex;align-items:center;gap:8px;padding:8px 14px;" \
           "border-top:1px solid var(--line);background:#131a24}" not in html
    assert ".wdpath{font-size:10px;color:var(--dim);padding:8px 14px;" \
           "border-bottom:1px solid var(--line);word-break:break-all;" \
           "background:#131a24}" not in html
    # 原来只覆盖 wdpath 的那条已删（否则变量化后是死规则）
    assert 'html[data-theme="light"] .wdpath{background:#f2f5f9}' not in html
    # 输入框在白天明确白底
    assert 'html[data-theme="light"] .wdnew input,' in html
    assert "background:#f7f9fc;color:var(--fg)" in html


def test_version_stays_0512():
    import harness
    assert harness.__version__ == "0.5.14"
    assert "v0.5.14 · © 2026" in (ROOT / "index.html").read_text(encoding="utf-8")
