"""v0.6.5 同版本补充（12-02 15:00 反馈）：六条实机需求回归。

1 重复气泡：answer/answer_full 状态机幂等性 + 服务端 seq=0 补发防护；
2 移动端「（点「发送」提交）」冗余提示去掉；
3 #log 底 padding 20px → 10px；
4 normal 级普通审批超时默认「允许一次」，forced 仍超时拒绝；
5 ```mermaid 纯内网本地渲染（静态文件 + 白名单路由 + 降级 + 主题重渲）；
6 应用版本号不变。
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from harness import agent, db

ROOT = Path(__file__).resolve().parent.parent
VER = "0.6.5"
PREV = "0.5.13"


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _app() -> str:
    return (ROOT / "app.py").read_text(encoding="utf-8")


def _agent() -> str:
    return (ROOT / "harness/agent.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 6. 版本号不变

def test_version_unchanged():
    import harness
    assert harness.__version__ == VER
    assert f'version="{VER}"' in _app()
    assert f"v{VER} · © 2026" in _html()
    assert f"## v{VER}" in (ROOT / "docs/release.md").read_text(encoding="utf-8")
    assert db.SCHEMA_VERSION == 7          # v0.6.5 / v0.6.4 起因为 vlm_cache 表升到 7


# ---------------------------------------------------------------- 1. 重复气泡

def test_answer_state_machine_is_idempotent():
    h = _html()
    # answer_full 的 else 分支必须登记 answerEl；终态之后残留 delta 一律忽略
    assert "if(!answerEl)answerEl=bubble('assistant',p.text,CUR_TS);" in h
    assert "answerFullSeen=true;" in h
    assert "if(answerFullSeen)break;" in h
    assert "if(p.text&&cur.endsWith(p.text))break;" in h
    assert "if(p.__seq&&p.__seq<=lastSeq)return;" in h
    assert "answerEl=null;thoughtEl=null;answerFullSeen=false;" in h
    # 服务端：运行已结束时队列里的 seq=0（delta/thought）绝不再补发
    a = _agent()
    assert "if not seq:" in a and "continue" in a
    idx = a.index("if not seq:")
    assert "answer_full" in a[idx - 500:idx], "seq=0 防护应在补发终态的分支里"


def test_node_answer_render_never_creates_two_bubbles():
    """Node 真跑：把 answer / answer_full 两支抽出来，复现诊断文档里的时序。"""
    h = _html()
    cases = h[h.index("    case 'answer':"):h.index("    case 'answer_full':")] + \
            h[h.index("    case 'answer_full':"):h.index("    case 'thought':")]
    js = r"""
let bubbles=[], answerEl=null, answerFullSeen=false, lastSeq=0, CUR_TS=0;
function resetAnswer(){answerEl=null;answerFullSeen=false;}
function bubble(role,text,ts){
  resetAnswer();
  const body={raw:text||'',_raf:0};
  const b={role,body,querySelector:()=>body};
  bubbles.push(b);answerEl=b;return b;
}
function setBody(n,t){n.raw=t;}
function scroll(){}
function flushStreamIdle(){}
function render(kind,p){
  if(p.__seq&&p.__seq<=lastSeq)return;
  lastSeq=Math.max(lastSeq,p.__seq||0);
  switch(kind){
""" + cases + r"""
  }
}
const A=(x,m)=>{if(!x)throw new Error(m)};
// 场景 A：先 answer_full（补发），再残留 delta —— 不能出现第二个气泡
render('answer_full',{text:'同一段回答',__seq:10});
render('answer',{text:'同一段回答',__seq:11});
A(bubbles.length===1,'场景A 气泡数 '+bubbles.length);
A(bubbles[0].body.raw==='同一段回答','场景A 文本');
// 场景 B：正常流式 delta 累加后 answer_full 覆盖，再重放同一 delta
bubbles=[];answerEl=null;answerFullSeen=false;lastSeq=0;
render('answer',{text:'你好'});
render('answer',{text:'世界'});
render('answer_full',{text:'你好世界'});
render('answer',{text:'世界'});
A(bubbles.length===1,'场景B 气泡数 '+bubbles.length);
A(bubbles[0].body.raw==='你好世界','场景B 文本 '+bubbles[0].body.raw);
// 场景 C：入库事件 seq 回退直接丢弃
bubbles=[];answerEl=null;answerFullSeen=false;lastSeq=20;
render('answer_full',{text:'旧事件',__seq:15});
A(bubbles.length===0,'场景C 应丢弃');
console.log('ANSWER_IDEMPOTENT_OK');
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert "ANSWER_IDEMPOTENT_OK" in r.stdout


# ---------------------------------------------------------------- 2 / 3. 界面收尾

def test_mobile_hint_removed_and_log_padding():
    h = _html()
    assert "点「发送」提交" not in h
    assert "padding:16px 18px 10px" in h
    assert "padding:16px 18px 20px" not in h
    mobile = h[h.index("@media(max-width:760px)"):]
    # 两分支横向 padding 略有差异，但底 padding 一律降到 10px
    m = re.search(r"#log\{padding:([^}]*?)\}", mobile)
    assert m and m.group(1).strip().endswith("10px"), m.group(1) if m else "无 #log 移动端规则"
    assert "16px" not in m.group(1) and "20px" not in m.group(1)


# ---------------------------------------------------------------- 4. 超时守卫

def test_timeout_default_only_relaxes_normal_approvals():
    class G:
        def __init__(self, level, risk, allow_always):
            self.level, self.risk, self.allow_always = level, risk, allow_always

    assert agent._timeout_action(G("approve", "normal", True)) == "allow_once"
    for level, risk, aa in [
        ("forced", "system_write", False),
        ("forced", "outside_write", False),
        ("approve", "outside_read", True),
        ("approve", "hidden_exec", True),
        ("approve", "normal", False),
        ("unknown", "normal", True),
    ]:
        assert agent._timeout_action(G(level, risk, aa)) == "deny", (level, risk, aa)
    a = _agent()
    assert 'decision = "once" if timeout_action == "allow_once" else "timeout"' in a
    assert 'status = "approved:timeout_once"' in a
    assert '"timeout_action": timeout_action' in a
    assert "p.timeout_action==='allow_once'?'超时自动允许一次':'超时自动拒绝'" in _html()


# ---------------------------------------------------------------- 5. Mermaid 纯内网

def test_mermaid_local_asset_and_route():
    p = ROOT / "static" / "mermaid.min.js"
    assert p.is_file() and p.stat().st_size > 1_500_000
    assert b"mermaid" in p.read_bytes()[:200].lower()
    assert (ROOT / "static" / "MERMAID-LICENSE.txt").is_file()
    a = _app()
    assert '@app.get("/static/{name}"' in a
    assert '"mermaid.min.js": "application/javascript"' in a
    assert "if name not in _STATIC_ASSETS" in a
    assert 'config.HERE / "static" / name' in a
    assert 'Cache-Control": "public, max-age=86400' in a
    arc = (ROOT / "docs/architecture.md").read_text(encoding="utf-8")
    assert "`/static/{name}`" in arc


def test_mermaid_frontend_no_cdn_and_has_fallback():
    h = _html()
    assert '<script defer src="static/mermaid.min.js"></script>' in h
    assert "https://cdn" not in h and "jsdelivr" not in h and "unpkg" not in h
    assert "mermaid-block" in h and "data-src=" in h
    assert "function mermaidFallback(" in h and "window.renderMermaid=" in h
    assert "securityLevel:'strict'" in h
    assert "host.textContent=src" in h
    assert "window.addEventListener('load'" in h
    assert "if(window.renderMermaid)window.renderMermaid(true);" in h
    assert "window.renderMermaidIn" in h   # 渲染入口仍在（解析卡改为展开时定向渲染）
    assert "if(closed&&lang.toLowerCase()==='mermaid')" in h
    # 11.17.2 同版本补充：SVG 保留自然尺寸，由 mmFit() 按块宽等比缩放居中
    assert ".md .mermaid-block svg{max-width:none!important" in h
    assert "function mmFit(" in h and "function mmFitLater(" in h
    assert "#mmZoom" in h and 'data-z="fit"' in h       # 全屏缩放
    assert "function mmRenderIn(" in h and "window.renderMermaidIn=" in h
    assert "flowchart:{useMaxWidth:false}" in h
