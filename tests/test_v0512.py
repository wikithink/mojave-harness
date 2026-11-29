"""v0.5.12 实机界面反馈 11 条：搜索页 / 规则页 / 审批卡。

1 搜索页：宽度 ×1.2、去提示文字、去「全文检索」标题
2 规则页：宽度 ×1.35、尽量不横滚、去标题、去提示、按钮改名、去「共 N 条」、
          分页 100 条/页、新增「复核理由」列
3 审批卡：去「禁止「始终允许」」文字、AI 复核结论只在按钮行显示一行摘要
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path

import httpx

from harness import config, db, llm, review, security as S
from tests import mock_model

ROOT = Path(__file__).resolve().parent.parent


def _html():
    return (ROOT / "index.html").read_text(encoding="utf-8")


def sid():
    return "v512-" + uuid.uuid4().hex[:8]


# ---------------------------------------------------------------- 1 搜索页

def test_search_page_width_and_no_hint_no_title():
    html = _html()
    # (1) 560 × 1.2 = 672；只对搜索页生效，其它抽屉仍是 560
    assert '.overlay[data-wide="search"] .drawer{width:min(672px,94vw)}' in html
    assert 'width:min(560px,94vw)' in html
    assert "openDrawer('搜索会话','search')" in html
    assert "if(wide)$('#overlay').dataset.wide=wide" in html
    assert "delete $('#overlay').dataset.wide" in html          # 关闭时复位
    # (2) 提示文字整段删除
    assert "只查本机 SQLite" not in html
    assert "不联网、不调用模型。点击命中片段可跳回会话内容" not in html
    # (3) 页面内小标题删除（抽屉标题「搜索会话」保留）
    assert "<h3>全文检索</h3>" not in html
    assert "openDrawer('搜索会话'" in html
    # 搜索能力本身没丢
    assert "fetch('/search?q='+encodeURIComponent(kw))" in html
    assert 'details class="sgroup"' in html
    assert "async function jumpToSession(" in html


# ---------------------------------------------------------------- 2 规则页

def test_rules_page_width_no_scroll_no_hint_no_title():
    html = _html()
    # (1) 560 × 1.35 = 756（1.2~1.4 区间）；表格不再靠 min-width 硬撑
    assert '.overlay[data-wide="rules"] .drawer{width:min(756px,94vw)}' in html
    assert "openDrawer('守卫规则','rules')" in html
    assert ".rscroll{overflow-y:auto;overflow-x:hidden" in html
    assert ".rectable{min-width:0;width:100%" in html
    assert "min-width:680px" not in html
    # (2)(3) 标题与提示文字删除
    assert "<h3>审批记录复核台</h3>" not in html
    assert "AI 复核只辅助人工判断" not in html
    assert "命令在服务端脱敏后外发" not in html
    assert "「AI归纳」预置，后续版本开放" not in html
    # (4) 按钮改名，去掉「共 N 条」
    assert '<button class="primary" id="ruleReview">AI复核</button>' in html
    assert '<button class="primary" id="ruleSum" disabled' in html and ">AI归纳</button>" in html
    assert "AI复核（单选）" not in html and "AI归纳（多选）" not in html
    assert "共 ${rows.length} 条" not in html
    assert "b.textContent='AI复核'" in html                     # 完成后恢复标签


def test_rules_table_seven_columns_and_pagination():
    html = _html()
    # 七列表头（新增「复核理由」）
    assert ("<span>时间</span><span>人工审批</span><span>AI复核</span>"
            "<span>复核理由</span>") in html
    assert "grid-template-columns:26px minmax(0,1.55fr) 92px 104px 84px " \
           "minmax(0,.85fr) minmax(0,1.1fr)" in html
    assert "r.review_reason" in html                            # 列取接口字段
    # 分页：100 条/页 + 切片 + 上/下一页
    assert "const RULE_PAGE_SIZE=100;" in html
    assert "let RULE_PAGE=1;" in html
    assert "rows.slice((RULE_PAGE-1)*RULE_PAGE_SIZE,RULE_PAGE*RULE_PAGE_SIZE)" in html
    assert "Math.ceil(rows.length/RULE_PAGE_SIZE)" in html
    assert 'id="rulePrev"' in html and 'id="ruleNext"' in html
    assert "RULE_PAGE--;showRules();" in html and "RULE_PAGE++;showRules();" in html
    assert "第 ${RULE_PAGE} / ${pages} 页" in html
    assert "fetch('/rules/records?limit=2000')" in html
    # 全选只作用于本页
    assert 'id="ruleAll" title="全选本页"' in html
    # 归纳仍预置不可用、复核仍单选
    assert "picked.length!==1" in html
    assert 'class="primary" id="ruleSum" disabled' in html


def test_rules_records_returns_review_reason_and_accepts_2000():
    import app as A

    s = sid()
    aid = "ap-" + uuid.uuid4().hex[:10]
    db.ensure_session(s, "复核理由会话")
    db.record_approval(aid, s, "bash", {"command": "cat /etc/hosts"},
                       "只读取证", risk="normal", level="auto")
    db.save_review(aid, "cat /etc/hosts", {
        "category": "readonly", "is_write": False, "write_targets": [],
        "risk": "normal", "suggested_level": "auto",
        "reason": "纯只读命令，无写目标", "confidence": 0.95})
    try:
        async def impl():
            tr = httpx.ASGITransport(app=A.app)
            async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
                r = await c.get("/rules/records", params={"limit": 2000})
                assert r.status_code == 200
                j = r.json()
                rec = next(x for x in j["records"] if x["id"] == aid)
                # 顶层「复核理由」字段，且与原 review.reason 一致
                assert rec["review_reason"] == "纯只读命令，无写目标"
                assert rec["review"]["reason"] == rec["review_reason"]
                assert rec["level"] == "auto"
                assert "cat /etc/hosts" in rec["command"]
                # 2000 不再被 clamp 到 500（此处用总条数间接确认接口正常）
                assert j["total"] >= 1
                assert (await c.get("/rules/records", params={"limit": 1})).json()["total"] == 1
        asyncio.run(impl())
    finally:
        db.delete_session(s)


def test_pagination_slices_150_records(monkeypatch):
    """前端分页：造 150 条，验证每页 100 / 第 2 页 50 的切片逻辑（纯 JS 表达式等价）。"""
    rows = [{"id": str(i)} for i in range(150)]
    size, page = 100, 1
    p1 = rows[(page - 1) * size:page * size]
    page = 2
    p2 = rows[(page - 1) * size:page * size]
    pages = max(1, (len(rows) + size - 1) // size)
    assert len(p1) == 100 and len(p2) == 50 and pages == 2
    assert p1[0]["id"] == "0" and p2[0]["id"] == "100"
    html = _html()
    assert "rows.slice((RULE_PAGE-1)*RULE_PAGE_SIZE,RULE_PAGE*RULE_PAGE_SIZE)" in html


# ---------------------------------------------------------------- 3 审批卡

def test_no_forced_chip_text_in_both_cards():
    html = _html()
    # 实时卡：原来 append 的 chip 整段删除
    assert "s.textContent='禁止「始终允许」'" not in html
    assert 'className=\'chip red\';s.textContent' not in html
    # 历史卡：条件渲染的 chip 删除
    assert "(forced?'<span class=\"chip red\">禁止「始终允许」</span>':'')" not in html
    # 功能不变：forced 时本来就不渲染「始终允许」按钮
    assert "(p.allow_always?`<button data-d=\"always\">本会话始终允许</button>`:'')" in html
    assert "(forced?'':`<button data-d=\"always\"${dis}>本会话始终允许</button>`)" in html
    # 守卫层仍禁止 forced 的 always
    assert not S.guard_command("echo x > /etc/hosts").allow_always


def test_render_review_is_exactly_one_line_in_acts():
    html = _html()
    # 结果 span 挂到审批按钮行，靠右，只一行
    assert "const acts=n.querySelector('.acts')||tacts;" in html
    assert "const box=document.createElement('span');box.className='aireview';acts.appendChild(box);" in html
    assert ".approval-card .acts{flex-wrap:nowrap}" in html
    assert ".aireview{display:none;margin-left:auto" in html
    assert ".aireview.on{display:inline-block}" in html
    assert "white-space:nowrap;overflow:hidden;text-overflow:ellipsis" in html
    # 加载中 / 失败也都只一行
    assert "box.textContent='复核中…'" in html
    assert "复核失败：'+String(err||'无结果')" in html
    # 旧的多行内容全删
    for dead in ("<div class=\"vhead\">", "<div class=\"vline\">", "写目标：",
                 "命令已脱敏 · 仅辅助人工审批", "AI复核 · 建议"):
        assert dead not in html, dead


def test_render_review_js_exact_output():
    """真跑 renderReview：一行摘要 + 三色分类（安全绿 / 危险红 / 不确定橙 / 失败红）。"""
    import subprocess

    src = _html()
    i = src.index("function renderReview(")
    j = src.index("async function aiReview(", i)
    fn = src[i:j]
    script = r"""
function mkBox(){return {classList:{_s:new Set(),
  add(...x){x.forEach(y=>this._s.add(y))},
  remove(...x){x.forEach(y=>this._s.delete(y))},
  toggle(x,v){v?this._s.add(x):this._s.delete(x)},
  has(x){return this._s.has(x)}},textContent:''};}
""" + fn + r"""
const out={};
function run(name,v,err){const b=mkBox();renderReview(b,v,err);
  out[name]={text:b.textContent,cls:[...b.classList._s].sort()};}
run('safe',{suggested_level:'auto',category:'readonly',risk:'normal',is_write:false,
            confidence:0.95},null);
run('danger',{suggested_level:'forced',category:'system_write',risk:'system_write',
              is_write:true,confidence:0.99},null);
run('unsure',{suggested_level:'approve',category:'unknown',risk:'normal',
              is_write:false,confidence:0.80},null);
run('lowconf',{suggested_level:'auto',category:'readonly',risk:'normal',
               is_write:false,confidence:0.50},null);
run('bad',null,'接口 502');
console.log(JSON.stringify(out));
"""
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout.strip())
    assert d["safe"]["text"] == "auto · readonly · 风险 normal · 写入 否 · 置信度 0.95", d
    assert "safe" in d["safe"]["cls"] and "on" in d["safe"]["cls"]
    assert "\n" not in d["safe"]["text"] and "命令" not in d["safe"]["text"]
    assert "danger" in d["danger"]["cls"] and "safe" not in d["danger"]["cls"]
    assert "unsure" in d["unsure"]["cls"] and "unsure" in d["lowconf"]["cls"]
    assert d["bad"]["text"] == "复核失败：接口 502" and "err" in d["bad"]["cls"]


# ---------------------------------------------------------------- 回归

def test_other_features_unchanged():
    from tests.test_v053 import USER_CMDS
    html = _html()
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert db.SCHEMA_VERSION == 6
    assert "v0.5.12" in html and "0.5.11 · ©" not in html
    assert config.DEFAULTS["REASONING_EFFORT"] == "high"
    assert llm._payload([{"role": "user", "content": "hi"}], True, "m")["reasoning_effort"] == "high"
    assert llm.TITLE_PROMPT == "依据下述对话内容取一个中文标题，不要超过25字。只允许回复标题本身，不要回复其它任何内容。"
    assert "case 'audit': break;" in html
    assert '<b class="del" title="删除">✕</b>' in html
    assert "retitle" not in app
    assert "AI 复核" in html and "@app.post(\"/ai/review\")" in app
    assert "def redact(" in (ROOT / "harness/review.py").read_text(encoding="utf-8")
    assert all(S.guard_command(c).level == "auto" for c in USER_CMDS)
    for c in ("echo x > /etc/hosts", "sudo rm -rf /tmp/x"):
        assert S.guard_command(c).level == "forced" and not S.guard_command(c).allow_always
