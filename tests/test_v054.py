"""v0.5.4 第九轮实机反馈：审批卡放回折叠盒，顺序、配色、按钮、操作记录全部保留。"""
from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

import httpx

from harness import db


def _html() -> str:
    return (Path(__file__).resolve().parent.parent / "index.html").read_text(encoding="utf-8")


def test_approval_card_order_and_appearance_contract():
    html = _html()
    # 1) 审批卡与工具 / 观察走同一个 card()，同在 .stepsbody 内，天然按 SSE 到达顺序排列
    assert "const n=card(forced?'⚠ 强制批准" in html
    assert "case 'tool_call':" in html and "case 'observation':" in html
    # 2) 「本轮过程」折叠条上的徽标，是收起后仍能看到审批状态的唯一线索，必须保留
    assert '<span class="apbadge" style="display:none"></span>' in html
    assert "⚠ ${a.length} 项审批" in html
    # 3) 外框颜色：forced 红卡 / warn 黄卡，历史恢复同样按 risk 判定
    assert ".card.forced{border-color:#7a3030" in html
    assert ".card.warn{border-color:#6a5326" in html
    assert "['system_write','outside_write','sudo','hidden_exec'].includes" in html
    # 4) 不再出现「盒外独立卡片」的旧注释与实现
    assert "审批卡：折叠盒之外" not in html
    assert "盒外独立卡片" not in html
    assert "改为盒外独立卡片" not in html


def test_history_approvals_are_grouped_by_round():
    html = _html()
    # 按 ts 排序 + 三个 flush 时机，保证多轮会话里审批卡归到各自轮次，不堆在末尾
    assert ".sort((x,y)=>(Number(x.ts)||0)-(Number(y.ts)||0))" in html
    assert "const approvals=(j.approvals||[]).slice()" in html
    assert "flushApprovals((m.ts||0)+2);       // 审批发生在工具调用之前" in html
    assert "flushApprovals(m.ts||0);closeProc();" in html
    assert "flushApprovals(Infinity);" in html
    # 历史卡也保留按钮（disabled）与状态文字，视觉与实时卡一致
    assert "<button class=\"ghost\" data-d=\"deny\"${dis}>拒绝</button>" in html
    assert "PROC_APPROVALS.push({id:rid,status:st,forced});renderApprovalBadge();" in html


def test_approval_payload_still_carries_all_ui_fields():
    """后端事件 / 审批表字段没被删：按钮、倒计时、配色、状态都靠这些字段渲染。"""
    import app as A

    sid = "ap54-" + uuid.uuid4().hex[:8]
    aid = uuid.uuid4().hex[:12]
    args = {"command": "cp test.md ../demo2/test.md", "timeout": 90}
    db.ensure_session(sid)
    db.record_approval(aid, sid, "bash", args, "写入工作区之外的路径",
                       risk="outside_write", run_id="run-x")
    db.finish_approval(aid, "approved", scope="once")

    async def impl():
        tr = httpx.ASGITransport(app=A.app)
        async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
            j = (await c.get("/history/" + sid)).json()
            a = j["approvals"][0]
            for k in ("id", "tool", "args", "reason", "status", "ts", "scope", "risk", "run_id"):
                assert k in a, k
            assert a["risk"] == "outside_write" and a["scope"] == "once"
            assert a["status"] == "approved"
    try:
        asyncio.run(impl())
    finally:
        db.delete_session(sid)
