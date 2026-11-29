"""v0.5.12 同版本补充（架构文档接口清单，应用版本号不变）：

1 `docs/architecture.md` 新增「后端接口清单」：与 app.py 的全部路由一一对应，
  新增接口漏写文档会直接测红。
2 版本号保持 0.5.12。
"""
from __future__ import annotations

import re
from pathlib import Path

import harness

ROOT = Path(__file__).resolve().parent.parent


def _app_routes() -> set[tuple[str, str]]:
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    return {(m.group(1).upper(), m.group(2)) for m in
            re.finditer(r'@app\.(get|post|delete|put|patch)\("([^"]+)"', src)}


def _doc_routes() -> set[tuple[str, str]]:
    arc = (ROOT / "docs/architecture.md").read_text(encoding="utf-8")
    i = arc.index("### 1.1 后端接口清单")
    j = arc.index("\n---\n\n## 2. 技术架构", i)
    sec = arc[i:j]
    return {(m.group(1).upper(), m.group(2)) for m in
            re.finditer(r'^\| `([A-Z]+)` \| `([^`]+)` \| `(\w+)` \|', sec, re.M)}


def test_architecture_has_full_route_list():
    arc = (ROOT / "docs/architecture.md").read_text(encoding="utf-8")
    assert "### 1.1 后端接口清单（43 个）" in arc
    # 九个分组标题都在
    for g in ("页面与静态资源", "会话与历史", "聊天 · 流式 · 运行控制", "工作目录",
              "审批 · 搜索 · AI 复核", "配置", "文件与附件", "记忆与技能", "审计与运维"):
        assert f"#### {g}" in arc, g
    assert "| 方法 | 路径 | 处理函数 | 说明 |" in arc
    assert "含完整后端接口清单" in arc


def test_every_app_route_is_documented():
    """核心契约：源码里每一个路由都必须出现在架构文档的清单里。"""
    code, doc = _app_routes(), _doc_routes()
    assert len(code) == 43, len(code)
    assert len(doc) == 43, len(doc)
    missing = sorted(code - doc)
    extra = sorted(doc - code)
    assert not missing, f"未在 architecture.md 登记的路由：{missing}"
    assert not extra, f"文档里多余的路由：{extra}"
    assert code == doc


def test_key_routes_have_handlers_and_notes():
    arc = (ROOT / "docs/architecture.md").read_text(encoding="utf-8")
    for path, handler in (("/chat/{sid}", "chat"), ("/stream/{run_id}", "stream"),
                          ("/ai/review", "ai_review"), ("/rules/records", "rules_records"),
                          ("/search", "search"), ("/approve/{aid}", "approve"),
                          ("/library/skills/import-zip", "library_import_zip"),
                          ("/files/{path:path}", "download"),
                          ("/favicon.svg", "site_icon")):
        assert f"`{path}` | `{handler}`" in arc, (path, handler)
    # 四个 favicon 是堆叠装饰器共用一个处理函数，说明里要点明
    assert "四个" in arc and "site_icon" in arc
    assert "Safari" in arc
    # 安全约定不能省
    assert "AI 复核结果**只辅助人工**" in arc
    assert "tools.safe()" in arc and "db_safe" in arc


def test_version_stays_0512():
    import re as _re
    assert harness.__version__ == "0.5.12"
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'version="0.5.12"' in app
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "v0.5.12 · © 2026" in html
    assert "0.5.13" not in app and "0.5.13" not in html
    for f in ("README.md", "docs/architecture.md", "docs/user-guide.md", "docs/release.md"):
        assert "0.5.13" not in (ROOT / f).read_text(encoding="utf-8"), f
    assert _re.search(r'j\["version"\] == "0\.5\.12"',
                      (ROOT / "tests/test_api.py").read_text(encoding="utf-8"))
