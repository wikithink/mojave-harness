"""v0.5.9：「审计 · outside_read」这类小字是无用信息，会话流里直接去掉。

v0.5.8 曾把它们合并成一行塞进折叠盒；用户明确「既然是无用信息，为什么还要显示？
请直接去掉」。本版：会话流一个字都不渲染，SSE 不再推 audit 事件，
但 audit_log（右上角「审计」抽屉）的完整记录一条不少 —— 那是安全审计，不是装饰文字。
"""
from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import httpx

from harness import config, db, llm, security as S

ROOT = Path(__file__).resolve().parent.parent


def test_session_stream_renders_no_audit_text():
    """前端静态契约：会话流里不存在任何审计提示渲染路径。"""
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    # 1) audit 事件静默忽略（保留 case 仅为兼容旧会话 events 表里的残留事件）
    assert "case 'audit': break;" in html
    assert "case 'audit': el(" not in html
    assert "case 'audit': auditHint" not in html
    # 2) v0.5.8 的合并显示 / 历史重建整条链路全部删除
    for dead in ("auditHint", "audithint", "flushAuditHints", "audit_hints", "审计 ·"):
        assert dead not in html, f"残留 {dead}"
    assert "详情见右上角「审计」" not in html
    # 3) 折叠盒与审批卡归位逻辑未受影响
    assert "function procTarget(){return PROC?PROC.querySelector('.stepsbody'):null;}" in html
    assert "const flushApprovals=upto=>{" in html
    assert "flushApprovals(m.ts||0);closeProc();" in html
    assert "flushApprovals((m.ts||0)+2);" in html
    assert "flushApprovals(Infinity);" in html
    assert "closeProc();                        // 最终回答" in html
    assert "v0.5.9" in html and "0.5.8 · ©" not in html


def test_backend_stops_emitting_audit_events():
    """后端不再推 audit SSE；信息直接落 audit_log 供审计抽屉查看。"""
    agent = (ROOT / "harness/agent.py").read_text(encoding="utf-8")
    assert 'emit(run, "audit"' not in agent
    assert 'if kind == "audit"' not in agent
    # 两个落库点都还在，且直接写库（不再绕 emit）
    assert 'db.log_audit(run.sid, "outside_read"' in agent
    assert 'db.log_audit(run.sid, "git_snapshot", snap.text, run.run_id)' in agent
    assert 'db.log_audit(run.sid, "guard"' in agent
    # 聚合函数与 /history 字段都删了
    db_src = (ROOT / "harness/db.py").read_text(encoding="utf-8")
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "def audit_hints(" not in db_src
    assert "audit_hints" not in app
    assert "def log_audit(" in db_src
    assert "这些信息不进入会话流" in db_src


def test_audit_drawer_keeps_full_records():
    """会话流不显示 ≠ 审计数据丢失：抽屉里 outside_read / git_snapshot / guard 全在。"""
    import app as A

    sid = "ad-" + uuid.uuid4().hex[:8]
    db.ensure_session(sid)
    try:
        db.log_audit(sid, "outside_read", json.dumps(["/etc/hosts", "/etc/resolv.conf"]), "run-a")
        db.log_audit(sid, "git_snapshot", "快照 abc123", "run-a")
        db.log_audit(sid, "guard", "bash · auto · auto", "run-a")

        async def impl():
            tr = httpx.ASGITransport(app=A.app)
            async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
                j = (await c.get("/audit/" + sid)).json()
                kinds = [x["kind"] for x in j["events"]]
                assert "outside_read" in kinds and "git_snapshot" in kinds and "guard" in kinds
                rec = next(x for x in j["events"] if x["kind"] == "outside_read")
                assert "/etc/hosts" in rec["text"] and rec["run_id"] == "run-a"
                # /history 不再带 audit_hints，但既有字段一个不少
                h = (await c.get("/history/" + sid)).json()
                assert "audit_hints" not in h
                for k in ("messages", "last_event", "usage", "approvals", "workdir", "title"):
                    assert k in h, k
        asyncio.run(impl())
    finally:
        db.delete_session(sid)


def test_no_audit_event_in_real_sse_stream():
    """真实 uvicorn + mock 模型跑完整一轮：SSE 里没有 audit 事件，但审计库表有记录。"""
    from tests import mock_model
    from tests.test_e2e_mock import iter_events, live_server

    url, _, srv = mock_model.start()
    mock_model.STATE.set("default")
    try:
        with live_server(url) as (base, root):
            async def impl():
                async with httpx.AsyncClient(base_url=base, timeout=30) as c:
                    s = "a" + uuid.uuid4().hex[:10]
                    kinds = []
                    async with c.stream("POST", "/chat/" + s,
                                        json={"message": "写个 md 文档"}) as res:
                        assert res.status_code == 200
                        async for _seq, k, _p in iter_events(res):
                            kinds.append(k)
                    assert "audit" not in kinds, f"SSE 仍在推 audit 事件：{kinds}"
                    for k in ("meta", "answer", "tool_call", "observation", "done"):
                        assert k in kinds, f"缺少 {k}：{kinds}"
                    au = (await c.get("/audit/" + s)).json()
                    assert any(x["kind"] == "guard" for x in au["events"]), \
                        "守卫判定仍须落库，审计抽屉才有新增记录"
            asyncio.run(impl())
    finally:
        srv.shutdown()
        mock_model.STATE.set("default")


def test_other_features_unchanged():
    from tests.test_v053 import USER_CMDS
    assert config.DEFAULTS["REASONING_EFFORT"] == "high"
    p = llm._payload([{"role": "user", "content": "hi"}], True, "m")
    assert p["reasoning_effort"] == "high" and "thinking" not in p
    assert llm.TITLE_PROMPT == "依据下述对话内容取一个中文标题，不要超过25字。只允许回复标题本身，不要回复其它任何内容。"
    long = "排查 Mojave 上 Chrome 浏览器 CPU 占用偏高的完整过程与最终处理结论记录"
    assert llm.clean_title(long) == long
    assert "retitle" not in (ROOT / "app.py").read_text(encoding="utf-8")
    assert "↻" not in (ROOT / "index.html").read_text(encoding="utf-8")
    assert all(S.guard_command(c).level == "auto" for c in USER_CMDS)
    for c in ("echo x > /etc/hosts", "sudo rm -rf /tmp/x"):
        assert S.guard_command(c).level == "forced" and not S.guard_command(c).allow_always
