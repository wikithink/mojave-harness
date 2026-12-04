"""v0.6.5：双分支同版 · Office / MySQL 工具 · 工具页 · 产出下载 · 部署脚本。"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import uuid
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
BRANCH = "mojave-harness"
VER = "0.6.5"


@pytest.fixture(autouse=True)
def _test_mode(monkeypatch):
    # CentOS 分支的 WebSecurityMiddleware 在本地测试直连时跳过登录；生产严禁设置
    monkeypatch.setenv("HARNESS_TEST_MODE", "1")


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=__import__("app").app),
                             base_url="http://test", timeout=20.0)


def new_sid():
    return "a" + uuid.uuid4().hex[:10]


# ---------------------------------------------------------------- 1. Office 工具真跑

def test_office_roundtrip_docx_pptx_xlsx(tmp_path, monkeypatch):
    from harness import tools
    monkeypatch.setattr(tools, "safe", lambda p, **kw: tmp_path / str(p))

    docx_spec = {"title": "季度报告", "blocks": [
        {"type": "heading", "text": "第一章", "level": 1},
        {"type": "paragraph", "text": "Hello 世界"},
        {"type": "bullet", "text": "要点一"},
        {"type": "table", "rows": [["项目", "值"], ["营收", 42]]},
    ]}
    r = tools.run_tool("office", {"action": "write", "path": "report.docx",
                                  "spec": json.dumps(docx_spec, ensure_ascii=False)}, {})
    assert "已生成 DOCX" in r.text, r.text
    assert (tmp_path / "report.docx").is_file()
    r2 = tools.run_tool("office", {"action": "read", "path": "report.docx"}, {})
    assert "[DOCX]" in r2.text and "Hello 世界" in r2.text and "营收" in r2.text, r2.text
    r3 = tools.run_tool("office", {"action": "inspect", "path": "report.docx"}, {})
    assert "段落" in r3.text and "表格" in r3.text

    ppt_spec = {"title": "汇报", "slides": [
        {"title": "第一页", "bullets": ["A", "B"], "notes": "备注"},
        {"title": "第二页", "bullets": ["C"]},
    ]}
    r = tools.run_tool("office", {"action": "write", "path": "slides.pptx",
                                  "spec": ppt_spec}, {})
    assert "已生成 PPTX" in r.text, r.text
    assert (tmp_path / "slides.pptx").is_file()
    assert "第一页" in tools.run_tool("office", {"action": "read", "path": "slides.pptx"}, {}).text

    xls_spec = {"sheets": [{"name": "数据", "rows": [["名称", "数量"], ["苹果", 3], ["梨", 5]]}]}
    r = tools.run_tool("office", {"action": "write", "path": "data.xlsx",
                                  "spec": xls_spec}, {})
    assert "已生成 XLSX" in r.text, r.text
    assert (tmp_path / "data.xlsx").is_file()
    out = tools.run_tool("office", {"action": "read", "path": "data.xlsx"}, {}).text
    assert "苹果" in out and "数量" in out

    # 坏 spec 与不支持的扩展名都要明确报错，不能抛异常出去
    bad = tools.run_tool("office", {"action": "write", "path": "x.docx", "spec": "{oops"}, {})
    assert "[错误]" in bad.text and "JSON" in bad.text
    bad2 = tools.run_tool("office", {"action": "read", "path": "a.txt"}, {})
    assert "[错误]" in bad2.text and "只支持" in bad2.text


def test_office_write_registers_artifact(tmp_path, monkeypatch):
    from harness import db, tools
    monkeypatch.setattr(tools, "safe", lambda p, **kw: tmp_path / str(p))
    sid = new_sid()
    ctx = {"sid": sid, "run_id": "r1"}
    tools.run_tool("office", {"action": "write", "path": "out.docx",
                              "spec": {"title": "t", "blocks": [{"type": "paragraph", "text": "x"}]}}, ctx)
    kinds = [e["kind"] for e in db.events_since(sid, 0)]
    assert "artifact" in kinds


# ---------------------------------------------------------------- 2. MySQL 分级与 SQL 校验

def test_mysql_guard_levels():
    from harness import security
    assert security.guard("mysql", {"action": "query", "sql": "SELECT 1"}).level == "auto"
    assert security.guard("mysql", {"action": "tables"}).level == "auto"
    assert security.guard("mysql", {"action": "describe", "table": "t"}).level == "auto"
    g = security.guard("mysql", {"action": "execute", "sql": "DELETE FROM t"})
    assert g.level == "approve" and "人工批准" in g.reason
    assert "approve" in security.tool_policy("mysql")
    assert security.call_key("mysql", {"action": "execute"}) == "mysql:execute"


def test_mysql_sql_classify_blocks_injection():
    from harness import mysql_tool
    assert mysql_tool.classify("SELECT * FROM t WHERE a=1") == "read"
    assert mysql_tool.classify("SHOW TABLES") == "read"
    assert mysql_tool.classify("WITH x AS (SELECT 1) SELECT * FROM x") == "read"
    assert mysql_tool.classify("SELECT note FROM t WHERE note='update'") == "read"  # 字面量不误判
    assert mysql_tool.classify("DELETE FROM t") == "write"
    assert mysql_tool.classify("CREATE TABLE t (id INT)") == "write"
    for bad in ("SELECT 1; DROP TABLE t",
                "SELECT * FROM t INTO OUTFILE '/tmp/x'",
                "SELECT 1 /* comment */; SELECT 2",
                "UPDATE t SET a=1",  # 只读动作里夹写 SQL 由 run() 拦截，这里只测 classify
                ):
        if bad.startswith("UPDATE"):
            assert mysql_tool.classify(bad) == "write"
            continue
        with pytest.raises(ValueError):
            mysql_tool.classify(bad)
    with pytest.raises(ValueError):
        mysql_tool.run("query", "DELETE FROM t")     # query 动作不允许写 SQL
    with pytest.raises(ValueError):
        mysql_tool.run("execute", "SELECT 1")       # execute 动作不允许读 SQL


def test_mysql_run_with_mock_connection(monkeypatch):
    from harness import mysql_tool

    class Cur:
        description = [("v",)]
        rowcount = 2
        lastrowid = 0

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql):
            self.sql = sql

        def fetchmany(self, n):
            return [(1,), (2,)]

    class Conn:
        def __init__(self):
            self.committed = False

        def cursor(self):
            return Cur()

        def commit(self):
            self.committed = True

        def rollback(self):
            pass

        def close(self):
            pass

    conn = Conn()
    monkeypatch.setattr(mysql_tool, "_connect", lambda: conn)
    assert "只读结果" in mysql_tool.run("query", "SELECT 1")
    assert "写入完成" in mysql_tool.run("execute", "DELETE FROM t")
    assert conn.committed


def test_mysql_credentials_never_leak():
    from harness import config, tools
    assert {"MYSQL_USER", "MYSQL_PASSWORD"} <= set(config.SECRET_KEYS)
    pub = config.public_config()
    assert "MYSQL_PASSWORD" not in pub and "MYSQL_USER" not in pub
    assert "has_mysql_user" in pub and "has_mysql_password" in pub
    src = (ROOT / "harness/tools.py").read_text(encoding="utf-8")
    assert '"MYSQL_PASSWORD"' in src and '"VLM_API_KEY"' in src      # 已进 _build_env 的黑名单
    h = (ROOT / "index.html").read_text(encoding="utf-8")
    assert 'cfgCache.MYSQL_PASSWORD' not in h        # 前端不读密钥值，只显示环境变量名
    assert 'id="secMysql"' not in h                  # 不提供密钥输入框


# ---------------------------------------------------------------- 3. /tools 与 /artifacts

def test_tools_endpoint_and_config_group():
    async def impl():
        async with client() as c:
            j = (await c.get("/tools")).json()
            assert len(j["tools"]) == 15
            names = {t["name"] for t in j["tools"]}
            assert {"office", "mysql"} <= names
            by = {t["name"]: t for t in j["tools"]}
            assert "execute" in by["mysql"]["guard"] and "auto" in by["mysql"]["guard"]
            assert any(p["name"] == "spec" for p in by["office"]["params"])
            assert isinstance(j["office"], dict) and "pymysql" in j["mysql"]["deps"]
            cfg = (await c.get("/config")).json()
            for k in ("MYSQL_HOST", "MYSQL_PORT", "MYSQL_DB", "MYSQL_TIMEOUT", "MYSQL_MAX_ROWS"):
                assert k in cfg, k
            assert "MYSQL_USER" not in cfg and "MYSQL_PASSWORD" not in cfg

    asyncio.run(impl())


def test_artifacts_endpoint_lists_generated_files(tmp_path, monkeypatch):
    from harness import config
    monkeypatch.setattr(config, "ROOT", tmp_path)
    (tmp_path / "report.docx").write_text("hello", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / "pic.png").write_bytes(b"\x89PNG")
    (tmp_path / ".hidden").write_text("secret", encoding="utf-8")

    sid = new_sid()

    async def impl():
        async with client() as c:
            r = await c.post("/sessions", json={"workdir": ""})
            assert r.status_code == 200
            s = r.json()["sid"]
            j = (await c.get("/artifacts/" + s)).json()
            paths = {x["path"] for x in j["files"]}
            assert "report.docx" in paths and "sub/a.txt" in paths
            assert not any(p.startswith("uploads/") for p in paths)
            assert ".hidden" not in paths
            for x in j["files"]:
                assert x["url"].startswith("/files/") and "sid=" in x["url"]
            up = (await c.get("/uploads/" + s)).json()
            assert up["files"] == []
            return s

    got = asyncio.run(impl())
    assert got


def test_uploads_endpoint_returns_download_url(tmp_path, monkeypatch):
    from harness import config, db
    monkeypatch.setattr(config, "ROOT", tmp_path)
    sid = new_sid()
    p = tmp_path / "uploads" / "a.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\x89PNG")
    db.append_event(sid, "file_uploaded", {"path": "uploads/a.png", "size": 4, "ts": 1})

    async def impl():
        async with client() as c:
            j = (await c.get("/uploads/" + sid)).json()
            assert j["files"][0]["url"].startswith("/files/uploads/a.png")
    asyncio.run(impl())


# ---------------------------------------------------------------- 4. 前端契约

def test_frontend_tool_button_and_artifact_section():
    h = (ROOT / "index.html").read_text(encoding="utf-8")
    assert h.index('id="btnRules"') < h.index('id="btnTools"')
    assert "function showTools(" in h and "fetch('/tools')" in h
    assert "openDrawer('工具','rules')" in h
    assert "'数据库':['MYSQL_HOST'" in h and "MYSQL_MAX_ROWS:'只读查询最多返回行数'" in h
    assert "MySQL 用户名 / 密码" in h
    assert "fetch('/artifacts/'+SID)" in h and "生成文件 · " in h
    assert 'class="dl"' in h and ".sessionfiles .sfh2" in h
    assert v065_marker(h)


def v065_marker(h: str) -> bool:
    return "v0.6.5 · © 2026" in h


def test_system_prompt_has_office_and_mysql():
    from harness import agent
    assert "【Office 与产出文件】" in agent.SYSTEM
    assert "【MySQL】" in agent.SYSTEM
    assert "office(action='write')" in agent.SYSTEM
    assert "mysql(action='execute')" in agent.SYSTEM


# ---------------------------------------------------------------- 5. 版本、依赖、部署脚本

def test_version_is_unified_across_branches():
    import harness
    assert (ROOT / "VERSION").read_text(encoding="utf-8").strip() == VER
    assert harness.__version__ == VER
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert f'version="{VER}"' in app and f'"version": "{VER}"' in app
    assert f"v{VER} · © 2026" in (ROOT / "index.html").read_text(encoding="utf-8")
    r = subprocess.run(["python3", "scripts/check_version.py"], cwd=str(ROOT),
                       capture_output=True, text=True)
    assert r.returncode == 0 and "[OK] 版本号一致" in r.stdout, r.stdout + r.stderr
    other = {"mojave-harness": "centos-harness", "centos-harness": "mojave-harness"}[BRANCH]
    sib = ROOT.parent / other / "VERSION"
    if sib.is_file():
        assert sib.read_text(encoding="utf-8").strip() == VER


def test_requirements_and_start_script():
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for pkg in ("python-docx", "python-pptx", "openpyxl", "PyMySQL"):
        assert pkg in req, pkg
    sh = ROOT / "deploy" / "start.sh"
    assert sh.is_file() and "app.py" in sh.read_text(encoding="utf-8")
    r = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
