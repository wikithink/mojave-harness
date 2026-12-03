"""v0.5.1 第六轮实机反馈：技能文件夹化与 zip 导入 / 标题禁思考 / 布局与附件位置。"""
from __future__ import annotations

import asyncio
import io
import stat
import uuid
import zipfile
from pathlib import Path

import httpx

from harness import llm, library


def zbytes(entries: dict[str, str], *, symlinks: tuple[str, ...] = ()) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
        for name in symlinks:
            zi = zipfile.ZipInfo(name)
            zi.create_system = 3
            zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(zi, "/etc/passwd")
    return buf.getvalue()


def uniq(prefix="t"):
    return prefix + uuid.uuid4().hex[:8]


def cleanup(name: str):
    library.delete_item("skills", name)


# ---------------------------------------------------------------- 技能文件夹 + zip 导入

def test_skills_are_folders_with_skill_md():
    items = library.list_items("skills")
    assert items and all(not x["name"].endswith(".md") for x in items)
    assert all("files" in x for x in items)
    d = library.root("skills") / "PPT生成"
    assert d.is_dir() and (d / "SKILL.md").is_file()
    assert "技能：PPT 生成" in library.get_item("skills", "PPT生成")
    assert "PPT生成" in library.system_context()
    name = uniq("目录技能")
    try:
        assert library.put_item("skills", name, "# hi")["name"] == name
        assert (library.root("skills") / name / "SKILL.md").read_text(encoding="utf-8") == "# hi"
        assert library.get_item("skills", name) == "# hi"
    finally:
        cleanup(name)


def test_legacy_top_level_md_migrates():
    """v0.5.0 用户已有 skills/*.md，升级后自动变成 skills/<name>/SKILL.md。"""
    name = uniq("旧格式")
    legacy = library.root("skills") / (name + ".md")
    legacy.write_text("# 旧内容", encoding="utf-8")
    try:
        moved = library.migrate_legacy_skills()
        assert name in moved
        assert not legacy.exists()
        assert (library.root("skills") / name / "SKILL.md").read_text(encoding="utf-8") == "# 旧内容"
        assert any(x["name"] == name for x in library.list_items("skills"))
    finally:
        cleanup(name)
        legacy.unlink(missing_ok=True)


def test_import_zip_keeps_folder_structure():
    data = zbytes({
        "multi-search-engine/SKILL.md": "# 多引擎搜索\n\n聚合 9 个搜索引擎。",
        "multi-search-engine/scripts/search.py": "print('ok')\n",
        "multi-search-engine/assets/style.css": "body{}\n",
        "multi-search-engine/README.md": "参考说明",
    })
    name = uniq("导入")
    try:
        j = library.import_zip("skills", data, name)
        assert j["ok"] and j["name"] == name and j["files"] == 4
        d = library.root("skills") / name
        assert (d / "SKILL.md").read_text(encoding="utf-8").startswith("# 多引擎搜索")
        # 顶层公共目录被剥掉，子目录结构原样保留
        assert (d / "scripts" / "search.py").is_file()
        assert (d / "assets" / "style.css").is_file()
        assert (d / "README.md").is_file()
        assert not (d / "multi-search-engine").exists()
        it = next(x for x in library.list_items("skills") if x["name"] == name)
        assert it["files"] == 3 and "多引擎搜索" in it["excerpt"]
    finally:
        cleanup(name)


def test_import_zip_lowercase_skill_md_and_readme_fallback():
    n1, n2 = uniq("小写"), uniq("兜底")
    try:
        j = library.import_zip("skills", zbytes({"pkg/skill.md": "# 小写也认"}), n1)
        assert j["ok"] and (library.root("skills") / n1 / "SKILL.md").is_file()
        j2 = library.import_zip("skills", zbytes({"pkg/README.md": "# 只有 README"}), n2)
        assert j2["ok"] and (library.root("skills") / n2 / "SKILL.md").read_text(
            encoding="utf-8") == "# 只有 README"
    finally:
        cleanup(n1); cleanup(n2)


def test_import_zip_rejects_unsafe_packages():
    cases = [
        ("zip-slip", {"../evil.md": "x"}, ()),
        ("symlink", {"SKILL.md": "# ok"}, ("link",)),
        ("no-main", {"a.txt": "x"}, ()),
        ("not-zip", None, ()),
    ]
    for label, entries, links in cases:
        try:
            if label == "not-zip":
                library.import_zip("skills", b"not a zip", uniq())
            else:
                library.import_zip("skills", zbytes(entries, symlinks=links), uniq())
            raise AssertionError("应拒绝: " + label)
        except ValueError:
            pass
    # 同名目录必须拒绝，绝不覆盖已有内容
    name = uniq("同名")
    try:
        library.import_zip("skills", zbytes({"p/SKILL.md": "# 第一版"}), name)
        try:
            library.import_zip("skills", zbytes({"p/SKILL.md": "# 第二版"}), name)
            raise AssertionError("同名导入应拒绝")
        except ValueError:
            pass
        assert (library.root("skills") / name / "SKILL.md").read_text(encoding="utf-8") == "# 第一版"
    finally:
        cleanup(name)


def test_import_zip_route_multipart():
    import app as A

    async def impl():
        tr = httpx.ASGITransport(app=A.app)
        async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
            name = uniq("路由导入")
            files = {"file": ("skill.zip", zbytes({"p/SKILL.md": "# route", "p/run.py": "x"}),
                              "application/zip")}
            r = await c.post("/library/skills/import-zip", files=files,
                             data={"name": name})
            assert r.status_code == 200, r.text
            assert r.json()["name"] == name
            g = await c.get("/library/skills/" + name)
            assert g.status_code == 200 and g.json()["content"] == "# route"
            bad = await c.post("/library/skills/import-zip",
                               files={"file": ("x.zip", b"bad", "application/zip")})
            assert bad.status_code == 400
            cleanup(name)
    asyncio.run(impl())


# ---------------------------------------------------------------- 标题：显式禁用思考

def test_title_payload_disables_thinking():
    calls = []

    class Resp:
        status_code = 200
        async def aread(self): return b""
        def json(self):
            return {"choices": [{"message": {"content": "排查本机 DNS 配置"}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 5}}

    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, headers=None, json=None):
            calls.append(json); return Resp()

    orig = llm.httpx.AsyncClient
    llm.httpx.AsyncClient = Client
    try:
        t, u, err = asyncio.run(llm.generate_title("问题", "回答"))
        assert err == "" and t == "排查本机 DNS 配置" and u == (12, 5)
        assert calls[0]["thinking"] == {"type": "disabled"}
        assert "reasoning_effort" not in calls[0]
        assert calls[0]["stream"] is False and "tools" not in calls[0]
    finally:
        llm.httpx.AsyncClient = orig


def test_title_falls_back_when_endpoint_rejects_thinking_param():
    calls = []

    class Resp:
        def __init__(self, code, body=b"", data=None):
            self.status_code, self._body, self._data = code, body, data
        async def aread(self): return self._body
        def json(self): return self._data or {}

    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, headers=None, json=None):
            calls.append(json)
            if len(calls) == 1:
                return Resp(400, b'{"error":"thinking param is not supported"}')
            return Resp(200, data={"choices": [{"message": {"content": "兼容端点标题"}}],
                                  "usage": {}})

    orig = llm.httpx.AsyncClient
    llm.httpx.AsyncClient = Client
    try:
        t, u, err = asyncio.run(llm.generate_title("问题", "回答"))
        assert err == "" and t == "兼容端点标题"
        assert len(calls) == 2
        assert calls[0]["thinking"] == {"type": "disabled"}
        assert "thinking" not in calls[1]      # 去掉该参数重试一次
    finally:
        llm.httpx.AsyncClient = orig


# ---------------------------------------------------------------- 前端契约

def test_frontend_v051_static_contract():
    html = (Path(__file__).resolve().parent.parent / "index.html").read_text(encoding="utf-8")
    # 1) 工作目录行 + 输入框与 #log 同一个 flex 列，footer 不再 fixed
    assert ".chatcol{flex:1" in html and "footer{position:static" in html
    assert '<div class="chatcol">' in html and "footer><div class=\"fbox\">" in html
    assert "#log{flex:1;min-height:0;overflow:auto;padding:16px 18px 10px" in html  # v0.5.14/0.6.2 同版本补充：底 padding 20→10px
    assert "position:fixed;bottom:0;left:247px" not in html
    assert "function fitOverlays(" in html and "--footer-h" in html
    # 3) 附件清单右下浮层，窄屏回落
    assert "right:18px;bottom:calc(var(--footer-h" in html
    assert "@media(max-width:1200px)" in html
    assert "body[data-view=\"panel\"] .sessionfiles{display:none}" in html
    # 4) 记忆：去掉导入控件、30 行文本区
    assert ".libedit.mem textarea{height:576px}" in html
    assert "libUrl" not in html and "libPaste" not in html and "libImportName" not in html
    assert "id=\"libImportBtn\">⇩ 导入</button>" in html
    assert "isSkill?'<button class=\"tiny\" id=\"libImportBtn\">" in html or "libImportBtn" in html
    # 5) 技能：文件夹 / SKILL.md / zip 导入 / 27 行
    assert ".libedit.skill textarea{height:518px}" in html
    assert 'accept=".zip,.ZIP"' in html and "/library/skills/import-zip" in html
    assert "📁 ${esc(x.name)}" in html and "SKILL.md" in html
    assert "${isSkill?'文件夹':'文件'} · ${items.length}" in html
    assert 'id="asfoot"' in html and "mojave-harness · v" in html and "0.5.0 · ©" not in html
