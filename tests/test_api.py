"""HTTP 路由测试：用 ASGITransport 直连 FastAPI，不占用端口。"""
from __future__ import annotations

import asyncio
import io
import uuid

import httpx

from harness import config, db
from app import app


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                             base_url="http://test", timeout=20.0)


def sid():
    return "a" + uuid.uuid4().hex[:10]


def test_health_and_config():
    async def impl():
        async with client() as c:
            j = (await c.get("/health")).json()
            assert j["version"] == "0.5.14" and j["tools"] == 11
            assert j["schema_version"] == db.SCHEMA_VERSION
            cfg = (await c.get("/config")).json()
            assert "DEEPSEEK_API_KEY" not in cfg and "has_api_key" in cfg
            assert cfg["PROJECT_MODE"]["editable"] is False

            r = await c.post("/config", json={"changes": {"CTX_BUDGET": 9000}})
            assert r.status_code == 200 and r.json()["applied"]["CTX_BUDGET"] == 9000
            assert config.cfg("CTX_BUDGET") == 9000
            # 启动限定项不可放宽
            r = await c.post("/config", json={"changes": {"PROJECT_MODE": True}})
            assert r.status_code == 400 and "PROJECT_MODE" in r.json()["errors"]
            # 非法枚举
            r = await c.post("/config", json={"changes": {"COMPACT_MODE": "weird"}})
            assert r.status_code == 400
            # 密钥只进内存
            r = await c.post("/config/secret", json={"api_key": "sk-test-route"})
            assert r.json()["has_api_key"] is True
            assert db.get_config("DEEPSEEK_API_KEY") is None
            # 还原为当前默认值（不要写死旧值）
            await c.post("/config", json={"changes": {"CTX_BUDGET": config.DEFAULTS["CTX_BUDGET"]}})
            await c.post("/config/secret", json={"api_key": "test-key-not-real"})
    asyncio.run(impl())


def test_sessions_history_events():
    async def impl():
        async with client() as c:
            s = (await c.post("/sessions")).json()["sid"]
            assert any(x["sid"] == s for x in (await c.get("/sessions")).json()["sessions"])
            h = (await c.get("/history/" + s)).json()
            assert h["messages"] == [] and "usage" in h
            db.append_event(s, "note", {"x": 1})
            ev = (await c.get("/events/" + s, params={"since": 0})).json()["events"]
            assert ev and ev[-1]["kind"] == "note"
            st = (await c.get("/status/" + s)).json()
            assert st["running"] is False
            dj = (await c.delete("/sessions/" + s)).json()
            assert dj["ok"] is True and dj.get("deleted_uploads") == 0
            assert not any(x["sid"] == s for x in (await c.get("/sessions")).json()["sessions"])
    asyncio.run(impl())


def test_upload_download_export_md():
    async def impl():
        async with client() as c:
            s = (await c.post("/sessions")).json()["sid"]
            r = await c.post("/upload/" + s,
                             files={"file": ("素材.txt", io.BytesIO("你好素材".encode()), "text/plain")})
            assert r.status_code == 200, r.text
            path = r.json()["path"]
            assert path.startswith("uploads/")
            dl = await c.get("/files/" + path)
            assert dl.status_code == 200 and "素材" in dl.content.decode()
            assert "attachment" in dl.headers.get("content-disposition", "")

            db.save_messages(s, [
                {"role": "user", "content": "写个 md 文档"},
                {"role": "assistant", "content": "# 标题\n\n正文", "tool_calls": [
                    {"id": "c1", "type": "function",
                     "function": {"name": "write_file", "arguments": '{"path":"a.md"}'}}]},
                {"role": "tool", "tool_call_id": "c1", "content": "已写入"},
            ])
            md = await c.get("/export/" + s)
            assert md.status_code == 200 and "text/markdown" in md.headers["content-type"]
            assert "## 用户" in md.text and "## Agent" in md.text and "# 标题" in md.text
            assert "调用 `write_file`" in md.text

            assert (await c.get("/files/../../etc/passwd")).status_code in (403, 404)
            await c.delete("/sessions/" + s)
    asyncio.run(impl())


def test_audit_rules_usage():
    async def impl():
        async with client() as c:
            s = sid()
            db.ensure_session(s)
            db.add_rule(s, "bash:pytest:.")
            db.record_approval("aid-" + s, s, "bash", {"command": "echo x > /etc/hosts"},
                               "系统写入", "system_write", "r1")
            j = (await c.get("/audit/" + s)).json()
            assert j["rules"] and j["approvals"][0]["risk"] == "system_write"
            assert "diffs" in j and "jobs" in j and "runs" in j
            assert (await c.delete("/rules/" + s)).json() == {"ok": True}
            assert not (await c.get("/audit/" + s)).json()["rules"]
            assert "total_tokens" in (await c.get("/usage", params={"sid": s})).json()
            assert "jobs" in (await c.get("/jobs/" + s)).json()
            assert "diffs" in (await c.get("/diffs/" + s)).json()
    asyncio.run(impl())


def test_favicon_routes():
    async def impl():
        async with client() as c:
            for path, ctype in (("/favicon.svg", "image/svg+xml"),
                                ("/favicon.ico", "image/x-icon"),
                                ("/favicon-32.png", "image/png"),
                                ("/apple-touch-icon.png", "image/png")):
                r = await c.get(path)
                assert r.status_code == 200, f"{path} -> {r.status_code}"
                assert ctype in r.headers["content-type"]
                assert r.content and "max-age" in r.headers.get("cache-control", "")
            r = await c.get("/")
            assert r.status_code == 200 and 'rel="icon"' in r.text
    asyncio.run(impl())


def test_rename_session_locks_auto_title():
    async def impl():
        async with client() as c:
            s = (await c.post("/sessions")).json()["sid"]
            r = await c.post("/sessions/" + s + "/title", json={"title": "我的项目"})
            assert r.status_code == 200 and r.json()["title"] == "我的项目"
            lst = (await c.get("/sessions")).json()["sessions"]
            rec = next(x for x in lst if x["sid"] == s)
            assert rec["title"] == "我的项目" and rec["title_manual"] is True
            # 手动改名后自动标题不再覆盖
            assert db.set_title(s, "自动生成的", manual=False) is False
            assert db.get_session(s)["title"] == "我的项目"
            assert (await c.post("/sessions/" + s + "/title",
                                 json={"title": "   "})).status_code == 400
            await c.delete("/sessions/" + s)
    asyncio.run(impl())


def test_session_workdir_create_validate_and_lock():
    async def impl():
        async with client() as c:
            # 合法子目录
            r = await c.post("/sessions", json={"workdir": "projA/sub"})
            assert r.status_code == 200, r.text
            s = r.json()["sid"]
            assert r.json()["workdir"] == "projA/sub"
            assert (config.ROOT / "projA" / "sub").is_dir()
            h = (await c.get("/history/" + s)).json()
            assert h["workdir"] == "projA/sub"
            lst = (await c.get("/sessions")).json()["sessions"]
            assert next(x for x in lst if x["sid"] == s)["workdir"] == "projA/sub"
            # 越界 / 绝对路径 / .. 一律拒绝
            for bad in ("/etc", "../escape", "~/Documents", "a/../../b", "$HOME/x"):
                rr = await c.post("/sessions", json={"workdir": bad})
                assert rr.status_code == 400, (bad, rr.text)
            # 中途没有可改工作目录的接口
            assert (await c.post("/sessions/" + s + "/workdir",
                                 json={"workdir": "other"})).status_code == 404
            await c.delete("/sessions/" + s)
            # 默认不指定 = 工作区根
            r2 = await c.post("/sessions", json={})
            assert r2.status_code == 200 and r2.json()["workdir"] == ""
            await c.delete("/sessions/" + r2.json()["sid"])
    asyncio.run(impl())


def test_upload_download_scoped_to_session_workdir():
    async def impl():
        async with client() as c:
            s = (await c.post("/sessions", json={"workdir": "scoped"})).json()["sid"]
            r = await c.post("/upload/" + s,
                             files={"file": ("x.txt", io.BytesIO("内容".encode()), "text/plain")})
            assert r.status_code == 200, r.text
            path = r.json()["path"]
            assert (config.ROOT / "scoped" / path).is_file()
            dl = await c.get("/files/" + path, params={"sid": s})
            assert dl.status_code == 200 and "内容" in dl.content.decode()
            # 不带 sid 时按 ROOT 解析，找不到属于 scoped 的文件
            assert (await c.get("/files/" + path)).status_code == 404
            await c.delete("/sessions/" + s)
    asyncio.run(impl())


def test_workdirs_lists_only_inside_root():
    async def impl():
        async with client() as c:
            (config.ROOT / "pickme" / "sub").mkdir(parents=True, exist_ok=True)
            (config.ROOT / ".hidden").mkdir(exist_ok=True)
            j = (await c.get("/workdirs")).json()
            assert j["root"] == str(config.ROOT)
            assert "pickme" in j["dirs"] and "pickme/sub" in j["dirs"]
            assert ".hidden" not in j["dirs"]
            assert all(not d.startswith("/") and ".." not in d for d in j["dirs"])
            assert len(j["dirs"]) <= 200
    asyncio.run(impl())


def test_error_paths_and_idempotency_header():
    async def impl():
        async with client() as c:
            s = (await c.post("/sessions")).json()["sid"]
            assert (await c.post("/approve/nope", json={"decision": "once"})).status_code == 404
            assert (await c.post("/runs/nope/cancel")).status_code == 404
            assert (await c.get("/stream/nope")).status_code == 404
            assert (await c.get("/runs/nope")).status_code == 404
            assert (await c.post("/chat/" + s, json={"message": "   "})).status_code == 400
            old = config.cfg("DEEPSEEK_API_KEY")
            try:
                config.set_cfg("DEEPSEEK_API_KEY", "")
                r = await c.post("/chat/" + s, json={"message": "hi"})
                assert r.status_code == 400 and "DEEPSEEK_API_KEY" in r.text
            finally:
                config.set_cfg("DEEPSEEK_API_KEY", old)
            await c.delete("/sessions/" + s)
    asyncio.run(impl())


def test_upload_policy_and_extension_filter():
    async def impl():
        async with client() as c:
            pol = (await c.get("/upload-policy")).json()
            for e in ("md", "docx", "xlsx", "pdf", "png", "html", "json", "txt", "xml"):
                assert e in pol["exts"] and ("." + e) in pol["accept"]
            assert ".exe" not in pol["accept"] and ".sh" not in pol["accept"]
            s = (await c.post("/sessions", json={})).json()["sid"]
            ok = await c.post("/upload/" + s,
                              files={"file": ("notes.md", io.BytesIO(b"# hi"), "text/markdown")})
            assert ok.status_code == 200, ok.text
            for bad in ("evil.exe", "run.sh", "archive.zip", "payload.py", "noext"):
                r = await c.post("/upload/" + s,
                                 files={"file": (bad, io.BytesIO(b"x"), "application/octet-stream")})
                assert r.status_code == 400, (bad, r.text)
            await c.delete("/sessions/" + s)
    asyncio.run(impl())


def test_upload_list_and_delete():
    async def impl():
        async with client() as c:
            s = (await c.post("/sessions", json={"workdir": "att"})).json()["sid"]
            r = await c.post("/upload/" + s,
                             files={"file": ("a.txt", io.BytesIO("内容".encode()), "text/plain")})
            assert r.status_code == 200, r.text
            path = r.json()["path"]
            lst = (await c.get("/uploads/" + s)).json()["files"]
            assert any(x["path"] == path for x in lst)
            assert (config.ROOT / "att" / path).is_file()
            # 删除接口不能拿来删工作区里的任意文件
            assert (await c.request("DELETE", "/uploads/" + s,
                                    json={"path": "../evil.txt"})).status_code == 400
            d = await c.request("DELETE", "/uploads/" + s, json={"path": path})
            assert d.status_code == 200 and d.json()["existed"] is True, d.text
            assert not (config.ROOT / "att" / path).exists()
            assert not any(x["path"] == path
                           for x in (await c.get("/uploads/" + s)).json()["files"])
            await c.delete("/sessions/" + s)
    asyncio.run(impl())
