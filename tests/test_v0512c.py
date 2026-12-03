"""v0.5.12 同版本补充（架构文档接口清单；当时应用版本号不变，v0.5.13 起已提升）：

1 `docs/architecture.md` 新增「后端接口清单」：与 app.py 的全部路由一一对应，
  新增接口漏写文档会直接测红。
2 当时版本号保持 0.5.12（v0.5.13 起已提升）。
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
    # 边界取下一个 ## / ### 标题，而不是写死某条分隔线：
    # 这样 1.1 后面可以自由插入别的章节，清单契约不会被排版顺序绑住。
    nxt = re.search(r"^#{2,3} ", arc[i + 5:], re.M)
    j = i + 5 + nxt.start() if nxt else len(arc)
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
    assert len(code) == 44, len(code)  # 新增 /static/{name}
    assert len(doc) == 44, len(doc)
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
    """v0.5.12 同版本补充包留下的契约。v0.5.13 起应用版本已提升，
    断言同步到当前版本，但保留「不提前跳到下一版」的结构性检查。"""
    import re as _re
    assert harness.__version__ == "0.5.14"
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'version="0.5.14"' in app
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "v0.5.14 · © 2026" in html
    assert "0.5.14" in app and "0.5.14" in html  # 版本已提升至 0.5.14
    # 版本已正式到 0.5.14，文档里出现它是正常的；这里保留「不提前跳到下一版」的检查
    for f in ("README.md", "docs/architecture.md", "docs/user-guide.md", "docs/release.md"):
        assert "0.5.15" not in (ROOT / f).read_text(encoding="utf-8"), f
    assert _re.search(r'j\["version"\] == "0\.5\.14"',
                      (ROOT / "tests/test_api.py").read_text(encoding="utf-8"))
