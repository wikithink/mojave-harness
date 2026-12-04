"""v0.6.5 同版本补充：Mermaid 11.17.2 / 全屏缩放 / 压缩归档保持渲染（方案 A）。

三条实机反馈：
1 部分图形（architecture-beta / packet-beta 等）旧 11.4.1 不支持，换 11.17.2；
2 图默认撑满居中、点击全屏放大缩小（服务器实况版 index.html 的实现合并进两分支）；
3 被压缩的历史会话仍是渲染状态（Markdown + Mermaid），只是折叠起来 —— 方案 A。
版本号不变。
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from harness import agent, config, db

ROOT = Path(__file__).resolve().parent.parent
VER = "0.6.5"


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _cfg() -> str:
    return (ROOT / "harness/config.py").read_text(encoding="utf-8")


def _agent() -> str:
    return (ROOT / "harness/agent.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 版本 / 运行时

def test_version_unchanged_and_mermaid_11172():
    import harness
    assert harness.__version__ == VER
    assert f'version="{VER}"' in (ROOT / "app.py").read_text(encoding="utf-8")
    assert db.SCHEMA_VERSION == 7
    p = ROOT / "static" / "mermaid.min.js"
    b = p.read_bytes()
    assert len(b) > 3_000_000
    assert b"11.17.2" in b                       # 旧包是 11.4.1
    assert b"11.4.1" not in b
    assert b"architecture-beta" in b and b"packet-beta" in b
    assert b'globalThis["mermaid"]' in b[-400:]  # 挂全局，window.mermaid 可取
    assert (ROOT / "static" / "MERMAID-LICENSE.txt").is_file()


# ---------------------------------------------------------------- 需求 2：撑满居中 + 全屏缩放

def test_mermaid_fit_and_fullscreen_contract():
    h = _html()
    assert ".md .mermaid-block svg{max-width:none!important" in h
    assert "function mmNatural(" in h and "function mmFit(" in h
    assert "function mmFitLater(" in h and "new ResizeObserver" in h
    assert "MM_FIT_MAX=1" in h and "margin:0 auto" in h
    assert "#mmZoom" in h and "#mmZoom .mzstage" in h
    for k in ['data-z="in"', 'data-z="out"', 'data-z="reset"',
              'data-z="fit"', 'data-z="close"']:
        assert k in h, k
    assert "滚轮缩放" in h and "e.key==='Escape'" in h
    assert "c.removeAttribute('style')" in h          # 克隆体去掉行内缩放
    assert "nid=oid+'-zoom'" in h                     # 避免克隆 SVG 的 id 串样式
    assert "flowchart:{useMaxWidth:false}" in h
    assert "host.textContent=src" in h and "securityLevel:'strict'" in h


# ---------------------------------------------------------------- 方案 A：配置

def test_archive_fidelity_config():
    c = _cfg()
    for k, v in [("ARCHIVE_MAX_CHARS", "32000"),
                 ("ARCHIVE_HARD_MAX_CHARS", "120000"),
                 ("ARCHIVE_REASONING_CHARS", "1200")]:
        assert f'"{k}": {v}' in c, k
        assert f'"{k}"' in c[c.index("INT_KEYS"):c.index("FLOAT_KEYS")], k
    # 0=不保留思考过程，必须允许 0 通过校验（方案原文漏了这一处）
    assert '"ARCHIVE_REASONING_CHARS"' in c[c.index("NON_NEGATIVE_INT_KEYS"):]
    for k in ("ARCHIVE_MAX_CHARS", "ARCHIVE_HARD_MAX_CHARS"):
        assert config.cfg(k) == (32000 if k == "ARCHIVE_MAX_CHARS" else 120000)
    assert config.cfg("ARCHIVE_REASONING_CHARS") == 1200
    assert "ARCHIVE_MAX_CHARS" in config.public_config()
    h = _html()
    assert "'ARCHIVE_MAX_CHARS','ARCHIVE_HARD_MAX_CHARS','ARCHIVE_REASONING_CHARS'" in h
    assert "ARCHIVE_MAX_CHARS:'归档单条正文上限（字）'" in h


def test_archive_config_zero_reasoning_allowed():
    """0 = 不保留思考过程：设置 0 不能被校验拒掉。"""
    old = config.cfg("ARCHIVE_REASONING_CHARS")
    try:
        config.set_cfg("ARCHIVE_REASONING_CHARS", 0)
        assert config.cfg("ARCHIVE_REASONING_CHARS") == 0
    finally:
        config.set_cfg("ARCHIVE_REASONING_CHARS", old)


# ---------------------------------------------------------------- 方案 A：后端保真

def test_agent_archive_fidelity_contract():
    a = _agent()
    assert 'cap = max(2000, int(config.cfg("ARCHIVE_MAX_CHARS")))' in a
    assert 'limit = hard if "```mermaid" in c else cap' in a
    assert 'out["reasoning_content"] = str(rc)[:rcap]' in a
    assert '"arguments": str((t.get("function") or {}).get("arguments") or "")[:400]' in a
    assert "db.append_event(sid, \"archive\", payload)" in a
    assert "save_messages" not in a[a.index("def _archive_middle"):a.index("async def maybe_compact")]


# ---------------------------------------------------------------- 方案 A：前端契约

def test_archive_card_contract():
    h = _html()
    assert "function archWho(" in h and "function buildArchiveItem(" in h
    assert "function buildArchiveCard(" in h
    assert "fmtArchiveMsg" not in h
    assert "b.className='body'+(role==='assistant'?' md':'')" in h
    assert "b.innerHTML=markdown(String(m.content||''))" in h
    assert "ARCH_RENDER_MAX=8" in h
    assert "d.addEventListener('toggle'" in h
    assert "window.renderMermaidIn(box,ARCH_RENDER_MAX)" in h
    assert "details.archcard .architem .body.md" in h
    assert "html[data-theme=\"light\"] details.archcard .archsum" in h
    # 定向渲染拆分
    assert "function mmInitTheme(" in h and "function mmRenderIn(" in h
    assert "window.renderMermaidIn=mmRenderIn" in h
    assert "b.closest('details:not([open])')" in h
    assert "mmRenderIn(document)" in h
    assert "if(mmInitTheme(mm)){" in h                  # 主题切换清空队列后重取一批
    assert "_mmQueue.length=0;_mmBusy=false;" in h
    assert "function mmRenderOne(" in h and "_mmBusy" in h   # 串行队列防并发污染
    assert "MM_TIMEOUT=5000" in h and "MM_ASPECT_LIMIT=3.5" in h


# ---------------------------------------------------------------- Node 真跑

def test_node_markdown_mermaid_and_archive_card():
    """真跑 markdown() + buildArchiveCard()：归档里的图是 .mermaid-block，折叠时不渲染。"""
    h = _html()
    def grab(pat):
        m = re.search(pat, h, re.S)
        assert m, pat
        return m.group(0)
    esc = grab(r"function esc\(s\)\{[^\n]*\}")
    inl = grab(r"function inlineMd\(s\)\{.*?\n\}")
    md = grab(r"function markdown\(src\)\{.*?\n\}")
    who = grab(r"function archWho\(m\)\{.*?\n\}")
    item = grab(r"function buildArchiveItem\(m\)\{.*?\n\}")
    card = grab(r"function buildArchiveCard\(a\)\{.*?\n\}")
    limit_const = grab(r"const ARCH_RENDER_MAX=\d+;")
    js = r"""
class N{
  constructor(tag){this.tagName=tag;this.children=[];this.className='';this._html='';this._text='';
    this.dataset={};this.attrs={};this.open=false;this.listeners={};}
  appendChild(n){this.children.push(n);n.parentNode=this;return n;}
  set innerHTML(v){this._html=String(v);this.children=[];}
  get innerHTML(){return this._html;}
  set textContent(v){this._text=String(v);}
  get textContent(){return this._text;}
  setAttribute(k,v){this.attrs[k]=String(v);}
  getAttribute(k){return this.attrs[k]||null;}
  removeAttribute(k){delete this.attrs[k];}
  querySelector(sel){
    const cls=sel.replace(/^\./,'');
    const walk=n=>{for(const c of n.children){if(String(c.className).split(' ').includes(cls))return c;
      const r=walk(c);if(r)return r;}return null;};
    return walk(this)||new N('span');
  }
  addEventListener(ev,fn){this.listeners[ev]=fn;}
}
const document={createElement:t=>new N(t),documentElement:{dataset:{theme:'dark'}}};
const window={};
const mathMd=s=>inlineMd(esc(s));            // 本用例只验证 mermaid 容器与归档分块
const requestAnimationFrame=fn=>fn();       // toggle 的双层 rAF 同步执行
window.renderMermaidIn=function(root,max){window.__calls=(window.__calls||0)+1;window.__lastMax=max;};
let pad=n=>String(n).padStart(2,'0');
function fmtTime(t){return t?'2026-12-02 15:00:00':'';}
""" + limit_const + "\n" + esc + "\n" + inl + "\n" + md + "\n" + who + "\n" + item + "\n" + card + r"""
const A=(x,m)=>{if(!x)throw new Error(m)};
// ① markdown：闭合的 ```mermaid 生成容器，未闭合仍是普通代码块
const src='看图\n```mermaid\nflowchart TB\n  A-->B\n```\n结束';
const out=markdown(src);
A(out.includes('class="mermaid-block"'),'mermaid 容器');
A(out.includes('data-src="flowchart TB'),'data-src 原文');
A(markdown('```mermaid\nflowchart TB').includes('<pre><code'),'未闭合不提前渲染');
// ② 归档卡：按角色分块，assistant 走 Markdown
const a={mode:'summary',dropped:4,ts:1,summary:'这是摘要',messages:[
  {role:'user',content:'我真正问的问题',ts:1},
  {role:'assistant',content:src,ts:2,tool_calls:[{name:'bash',arguments:'{"command":"ls"}'}]},
  {role:'tool',content:'x'.repeat(20),ts:3},
  {role:'assistant',content:'```mermaid\nsequenceDiagram\nA->>B: hi\n```',ts:4}]};
const c=buildArchiveCard(a);
A(c.className==='archcard','archcard class');
A(c.open===false,'默认折叠');
const box=c.children.find(n=>n.className==='archbody');
A(!!box,'archbody');
const items=box.children.filter(n=>String(n.className).startsWith('architem'));
A(items.length===4,'architem 数量 '+items.length);
A(items[0].className.includes('user')&&items[0].children[1]._text==='我真正问的问题','user 原文');
A(items[1].className.includes('assistant')&&items[1].children[1].className.includes('md'),'assistant md');
A(items[1].children[1]._html.includes('mermaid-block'),'assistant 里是图容器不是纯文本');
A(items[1].children[2].className==='archcalls'&&items[1].children[2]._text.includes('ls'),'tool_calls 参数');
A(items[2].children[1]._text==='x'.repeat(20),'tool 原文直出');
A(box.children.some(n=>n.className==='archsum'&&n._text.includes('上下文摘要')),'摘要独立块');
// ③ toggle：折叠时不渲染，展开才调 renderMermaidIn(box, 8)
A(typeof c.listeners['toggle']==='function','toggle 监听');
c.listeners['toggle']();
A(!window.__calls,'折叠时不应渲染图');
c.open=true;c.listeners['toggle']();
A(window.__calls===1&&window.__lastMax===8,'展开应定向渲染 '+(window.__calls||0));
console.log('ARCHIVE_RENDER_OK');
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert "ARCHIVE_RENDER_OK" in r.stdout


def test_node_mmrenderin_skips_collapsed_cards():
    """真跑 mmRenderIn()：折叠 details 里的图跳过，展开的才入串行队列。"""
    h = _html()
    m = re.search(r"function mmRenderIn\(root,max\)\{.*?\n\}", h, re.S)
    assert m
    js = r"""
function mermaidFallback(b,msg){b.__fallback=(msg||'');}
function mmInitTheme(mm){return false;}
function mmFitLater(box){box.__fit=true;}
var _mmQueue=[],_mmBusy=false,_mmRoot=null,_mmMax=0,drained=0;
function mmDrain(){drained++;}
var mm={run:function(){return Promise.resolve();}};
var window={mermaid:mm};var globalThis={mermaid:mm};
var document={createElement:function(){return {className:'',textContent:''};}};
""" + m.group(0) + r"""
const A=(x,m)=>{if(!x)throw new Error(m)};
function box(id,collapsed){
  return {id:id,attrs:{},closest:function(sel){return (sel==='details:not([open])'&&collapsed)?{}:null;},
    getAttribute:function(k){return this.attrs[k]||null;},
    setAttribute:function(k,v){this.attrs[k]=v;}};
}
var openBox=box('open',false), closedBox=box('closed',true);
var root={querySelectorAll:function(sel){
  A(sel==='.mermaid-block:not([data-done]):not([data-busy])','选择器 '+sel);
  return {forEach:function(fn){[openBox,closedBox].forEach(fn);}};
}};
var n=mmRenderIn(root,8);
A(n===1,'本批只入队 1 张，实际 '+n);
A(_mmQueue.length===1&&_mmQueue[0]===openBox,'队列里是展开卡');
A(_mmMax===8&&_mmRoot===root,'记录分批上下文');
A(!closedBox.attrs['data-done']&&!closedBox.attrs['data-busy'],'折叠卡不能标记');
A(drained===1,'调用了串行队列 mmDrain');
console.log('MMRENDERIN_OK');
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert "MMRENDERIN_OK" in r.stdout
