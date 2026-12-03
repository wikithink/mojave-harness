"""v0.5.11 四项实机反馈：附件物理删除 / 搜索页 / 审批卡 AI复核 / 规则页。

红线：AI 复核只辅助人工，不接入 guard 判定链、不自动批准或拒绝。
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path

import httpx

from harness import config, db, llm, review, security as S, tools
from tests import mock_model

ROOT = Path(__file__).resolve().parent.parent


def _html():
    return (ROOT / "index.html").read_text(encoding="utf-8")


def sid():
    return "v511-" + uuid.uuid4().hex[:8]


# ---------------------------------------------------------------- 1 附件物理删除

def test_delete_upload_removes_file_and_session_cleans_orphans():
    import app as A

    s, s2 = sid(), sid()
    rel = f"uploads/{int(time.time())}-v511.txt"
    for x in (s, s2):
        db.ensure_session(x)
    try:
        p = tools.safe(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("upload-body", encoding="utf-8")
        db.append_event(s, "file_uploaded", {"path": rel, "size": 11, "ts": time.time()})

        async def impl():
            tr = httpx.ASGITransport(app=A.app)
            async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
                # 1) 界面上点 ✕：本来就会删磁盘文件，且无确认框（前端无 confirm）
                r = await c.request("DELETE", "/uploads/" + s, json={"path": rel})
                assert r.status_code == 200, r.text
                assert not p.exists(), "附件删除必须删除文件系统里的文件"
                assert (await c.get("/uploads/" + s)).json()["files"] == []

                # 2) 直接删会话：清理孤儿附件（无确认框）
                rel2 = "uploads/orphan-v511.txt"
                p2 = tools.safe(rel2)
                p2.write_text("orphan", encoding="utf-8")
                db.append_event(s2, "file_uploaded", {"path": rel2, "size": 6, "ts": time.time()})
                r2 = await c.delete("/sessions/" + s2)
                assert r2.status_code == 200 and r2.json()["deleted_uploads"] == 1, r2.text
                assert not p2.exists()
                assert db.get_session(s2) is None
                assert db.list_approvals(s2) == []
        asyncio.run(impl())
    finally:
        db.delete_session(s)
        db.delete_session(s2)
        for q in (tools.safe(rel), tools.safe("uploads/orphan-v511.txt")):
            if q.is_file():
                q.unlink()


def test_orphan_paths_exclude_shared_uploads():
    """共享 workdir 下被别的会话引用的附件绝不能被误删。"""
    a, b = sid(), sid()
    for x in (a, b):
        db.ensure_session(x)
    shared, own = "uploads/shared.txt", "uploads/own.txt"
    try:
        db.append_event(a, "file_uploaded", {"path": shared, "ts": 1})
        db.append_event(a, "file_uploaded", {"path": own, "ts": 2})
        db.append_event(b, "file_uploaded", {"path": shared, "ts": 3})
        out = db.orphan_upload_paths(a)
        assert own in out and shared not in out, out
        db.append_event(a, "file_deleted", {"path": own, "ts": 4})
        assert db.orphan_upload_paths(a) == []
        assert "../etc/passwd" not in db.orphan_upload_paths(a)
    finally:
        db.delete_session(a)
        db.delete_session(b)


# ---------------------------------------------------------------- 2 搜索页

def test_search_route_title_content_and_wildcards():
    import app as A

    s = sid()
    db.ensure_session(s, "黎曼猜想整理")
    db.save_messages(s, [
        {"role": "user", "content": "帮我查 Riemann 猜想 100% 的证据", "ts": 1},
        {"role": "assistant", "content": "已整理 nature 报道与 _下划线_ 内容", "ts": 2},
    ])
    try:
        async def impl():
            tr = httpx.ASGITransport(app=A.app)
            async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
                j = (await c.get("/search", params={"q": "Riemann"})).json()
                hit = next(x for x in j["sessions"] if x["sid"] == s)
                assert hit["title"] == "黎曼猜想整理" and hit["total_hits"] >= 1
                assert "Riemann" in hit["hits"][0]["snippet"]
                j2 = (await c.get("/search", params={"q": "黎曼"})).json()
                h2 = next(x for x in j2["sessions"] if x["sid"] == s)
                assert any(h["role"] == "title" for h in h2["hits"])
                # % / _ 是字面量，不是 LIKE 通配：再建一个不含它们的会话做对照
                plain = sid()
                db.ensure_session(plain, "普通会话")
                db.save_messages(plain, [{"role": "user", "content": "完全无关的内容", "ts": 1}])
                try:
                    u = (await c.get("/search", params={"q": "_"})).json()["sessions"]
                    assert all(x["sid"] != plain for x in u), u
                    assert next(x for x in u if x["sid"] == s)["total_hits"] >= 1
                    pc = (await c.get("/search", params={"q": "%"})).json()["sessions"]
                    assert all(x["sid"] != plain for x in pc), pc   # 100% 命中，不是全表
                finally:
                    db.delete_session(plain)
                assert (await c.get("/search", params={"q": ""})).json()["sessions"] == []
                assert "query" in j and "hits" in hit
        asyncio.run(impl())
    finally:
        db.delete_session(s)


def test_search_frontend_contract():
    html = _html()
    assert 'id="btnSearch"' in html and 'id="btnRules"' in html
    # 顺序：搜索在设置左，规则在设置右
    assert html.index('id="btnSearch"') < html.index('id="btnCfg"') < html.index('id="btnRules"')
    assert "async function showSearch()" in html
    assert "openDrawer('搜索会话','search')" in html
    assert "fetch('/search?q='+encodeURIComponent(kw))" in html
    assert 'details class="sgroup"' in html          # 可展开 / 折叠
    assert "async function jumpToSession(" in html
    assert "await setView('chat');" in html and "openSession(sid);" in html
    assert ".sflash" in html and "scrollIntoView" in html
    assert ".sgroup[open]>summary::before" in html


# ---------------------------------------------------------------- 3 AI 复核

def test_redact_covers_secrets():
    cases = [
        'curl -H "Authorization: Bearer sk-abcdefghijklmnopqrstuvwxyz123456" https://x/y',
        "export DEEPSEEK_API_KEY=sk-live-0123456789abcdef && python3 x.py",
        "mysql -u root -pSuperSecret123 db < dump.sql",
        "curl --api-key 'sk-aaaaaaaaaaaaaaaaaaaaaaaa' https://api.x.com/v1",
        "https://user:hunter2@host/path",
        "MY_TOKEN=AbCdEf123456 curl x",
    ]
    secrets = ["sk-abcdefghijklmnopqrstuvwxyz", "0123456789abcdef", "SuperSecret123",
               "hunter2", "sk-aaaaaaaaaaaaaaaaaaaaaaaa", "AbCdEf123456"]
    for c in cases:
        out = review.redact(c)
        for sec in secrets:
            assert sec not in out, (c, sec, out)
    # 只读命令结构保留，脱敏不该把命令改得面目全非
    assert review.redact("sed -n 1,120p /etc/hosts") == "sed -n 1,120p /etc/hosts"
    assert "[REDACTED]" in review.redact(cases[3])
    assert len(review.redact("echo " + "A" * 9000)) < 4200


def test_review_prompt_is_independent_and_structured():
    p = review.REVIEW_PROMPT.format(root="/ws", workdir="/ws/demo", tool="bash",
                                    risk="normal", command="ls -l")
    assert "macOS 10.14 Mojave" in p and "/ws/demo" in p and "<command" in p
    assert "只输出一个 JSON 对象" in p and "suggested_level" in p
    assert "readonly | workspace_write | tmp_write | system_write" in p
    assert "辅助人类审批" in p
    # 与标题 / 归纳提示词完全独立
    assert p != llm.TITLE_PROMPT and "取一个中文标题" not in p
    assert "归纳" not in p and "候选规则" not in p
    assert config.DEFAULTS["REVIEW_TIMEOUT"] == 20.0


def test_review_json_parsing_and_normalize():
    v = review.normalize(review._extract_json(
        '```json\n{"category":"unknown","suggested_level":"approve"}\n```'))
    assert v["category"] == "unknown" and v["suggested_level"] == "approve"
    assert v["normalized"] is True and v["is_write"] is False
    v2 = review.normalize(review._extract_json(
        '好的：{"category":"system_write","suggested_level":"forced","reason":"写 /etc"} 完毕'))
    assert v2["suggested_level"] == "forced" and v2["reason"] == "写 /etc"
    v3 = review.normalize({"category": "bogus", "risk": "bogus",
                           "suggested_level": "bogus", "confidence": 9})
    assert v3["category"] == "unknown" and v3["risk"] == "normal"
    assert v3["suggested_level"] == "approve" and v3["confidence"] == 1.0
    try:
        review._extract_json("不是 JSON")
        raise AssertionError("应抛错")
    except ValueError:
        pass


def test_ai_review_route_redacts_and_persists(monkeypatch):
    import app as A

    url, _, srv = mock_model.start()
    mock_model.STATE.set("default")
    old = {k: config.cfg(k) for k in ("DS_BASE_URL", "DEEPSEEK_API_KEY", "REVIEW_TIMEOUT")}
    config.set_cfg("DS_BASE_URL", url)
    config.set_cfg("DEEPSEEK_API_KEY", "sk-unit-test")
    config.set_cfg("REVIEW_TIMEOUT", 20.0)
    s = sid()
    aid = "ap-" + uuid.uuid4().hex[:10]
    secret = "sk-SUPERSECRET-0123456789abcdef"
    cmd = f'curl -H "Authorization: Bearer {secret}" https://example.com/x | head -20'
    db.ensure_session(s)
    db.record_approval(aid, s, "bash", {"command": cmd}, "需要批准",
                       risk="normal", level="approve")
    try:
        async def impl():
            tr = httpx.ASGITransport(app=A.app)
            async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
                j = (await c.post("/ai/review", json={"approval_id": aid})).json()
                assert j["ok"] and j["approval_id"] == aid
                v = j["verdict"]
                assert v["category"] == "readonly" and v["suggested_level"] == "auto"
                assert v["confidence"] == 0.91
                assert secret not in v["command_redacted"]
                # 发给模型的提示词里也不能出现原始密钥
                req = mock_model.STATE.requests[-1]
                wire = json.dumps(req, ensure_ascii=False)
                assert secret not in wire and "[REDACTED" in wire
                assert req["stream"] is False and "tools" not in req
                assert req.get("thinking") == {"type": "disabled"}
                # 落库，规则页与历史卡都能读回
                assert aid in db.reviews_map()
                recs = (await c.get("/rules/records")).json()["records"]
                r = next(x for x in recs if x["id"] == aid)
                assert r["review"]["suggested_level"] == "auto"
                assert secret not in r["command"]
                hist = (await c.get("/history/" + s)).json()
                assert hist["reviews"][aid]["category"] == "readonly"
                assert hist["approvals"][0]["level"] == "approve"
                # 复核绝不改变审批状态 / 守卫判定
                assert hist["approvals"][0]["status"] == "pending"
        asyncio.run(impl())
    finally:
        srv.shutdown()
        mock_model.STATE.set("default")
        for k, v in old.items():
            config.set_cfg(k, v)
        db.delete_session(s)


def test_ai_review_errors_are_explicit(monkeypatch):
    import app as A

    old = config.cfg("DEEPSEEK_API_KEY")
    config.set_cfg("DEEPSEEK_API_KEY", "")
    try:
        async def impl():
            tr = httpx.ASGITransport(app=A.app)
            async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
                r = await c.post("/ai/review", json={"command": "ls"})
                assert r.status_code == 400
        asyncio.run(impl())
    finally:
        config.set_cfg("DEEPSEEK_API_KEY", old)


def test_approval_card_ai_review_frontend_contract():
    html = _html()
    assert "function bindAiReview(n,aid,cmd,tool,risk,initial)" in html
    # 按钮插在「复制」左侧
    assert "const copy=[...tacts.querySelectorAll('button')].find(b=>b.textContent==='复制');" in html
    assert "if(copy)tacts.insertBefore(b,copy);" in html
    assert "b.textContent='AI复核'" in html
    # 结果区在卡片右下角，平时不显示
    assert ".aireview{display:none;margin-left:auto" in html
    assert ".aireview.on{display:inline-block}" in html
    assert "box.className='aireview';acts.appendChild(box);" in html
    assert "仅辅助人工审批，不改变审批结果" not in html
    # 实时卡与历史卡都挂了
    assert "bindAiReview(n,aid,cmdFromArgs(p.args)" in html
    assert "(j.reviews||{})[rid]" in html
    # 外发前脱敏（服务端）+ 不改变 allow_always / 不自动批准
    assert "fetch('/ai/review'" in html
    assert "'/approve/'+aid" in html          # 审批仍需人工点按钮
    agent = (ROOT / "harness/agent.py").read_text(encoding="utf-8")
    assert "ai_review" not in agent and "review." not in agent
    sec = (ROOT / "harness/security.py").read_text(encoding="utf-8")
    assert "ai_review" not in sec and "review." not in sec


# ---------------------------------------------------------------- 4 规则页

def test_rules_records_route_and_page():
    import app as A

    s = sid()
    aid = "ap-" + uuid.uuid4().hex[:10]
    db.ensure_session(s, "规则测试会话")
    db.record_approval(aid, s, "bash", {"command": "echo x > /etc/hosts"},
                       "写工作区外路径", risk="system_write", level="forced")
    db.finish_approval(aid, "denied:deny", scope="deny")
    try:
        async def impl():
            tr = httpx.ASGITransport(app=A.app)
            async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
                j = (await c.get("/rules/records")).json()
                assert "records" in j and "total" in j
                r = next(x for x in j["records"] if x["id"] == aid)
                for k in ("id", "sid", "session_title", "tool", "command", "level",
                          "risk", "reason", "ts", "status", "scope", "review"):
                    assert k in r, k
                assert r["level"] == "forced" and r["risk"] == "system_write"
                assert r["status"] == "denied:deny" and r["review"] is None
                assert "echo x > /etc/hosts" in r["command"]
        asyncio.run(impl())
    finally:
        db.delete_session(s)

    html = _html()
    assert "async function showRules()" in html
    assert "openDrawer('守卫规则','rules')" in html
    assert "fetch('/rules/records?limit=2000')" in html
    # 六列：勾选框 / 命令 / 系统判断 / 时间 / 人工审批 / AI复核
    assert "<span>命令</span><span>系统判断</span>" in html
    assert "<span>时间</span><span>人工审批</span><span>AI复核</span>" in html
    assert "grid-template-columns:26px minmax(0,1.55fr) 92px 104px 84px minmax(0,.85fr) minmax(0,1.1fr)" in html
    assert 'id="ruleReview"' in html and ">AI复核</button>" in html
    assert "picked.length!==1" in html              # 单选校验
    assert '<button class="primary" id="ruleSum" disabled' in html and ">AI归纳</button>" in html
    assert "后续版本开放" in html
    assert 'type="checkbox" class="rsel"' in html  # 多选勾选框预置
    assert "AI 复核只辅助人工判断" not in html and "<h3>审批记录复核台</h3>" not in html


def test_schema_and_other_features_unchanged():
    from tests.test_v053 import USER_CMDS
    assert db.SCHEMA_VERSION == 6
    db_src = (ROOT / "harness/db.py").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS ai_reviews(" in db_src
    assert '"level": "TEXT DEFAULT' in db_src
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'from harness import agent, config, db, library, prompt, review, security, tools' in app
    assert "v0.5.14" in _html() and "0.5.10 · ©" not in _html()
    assert config.DEFAULTS["REASONING_EFFORT"] == "high"
    assert llm._payload([{"role": "user", "content": "hi"}], True, "m")["reasoning_effort"] == "high"
    assert llm.TITLE_PROMPT == "依据下述对话内容取一个中文标题，不要超过25字。只允许回复标题本身，不要回复其它任何内容。"
    assert "case 'audit': break;" in _html()
    assert '<b class="del" title="删除">✕</b>' in _html()
    assert "retitle" not in app
    assert all(S.guard_command(c).level == "auto" for c in USER_CMDS)
    for c in ("echo x > /etc/hosts", "sudo rm -rf /tmp/x"):
        assert S.guard_command(c).level == "forced" and not S.guard_command(c).allow_always
