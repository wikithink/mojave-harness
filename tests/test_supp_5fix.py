"""同版本补充：五条实机反馈（boldsymbol 红字 / 附件自动收缩 / 解析卡 / 指令驱动解析 / 新会话隔离）。"""
from __future__ import annotations

import asyncio
import io
import subprocess
from pathlib import Path

import httpx
import pytest

from app import app
from harness import config, db, tools, vlm

ROOT = Path(__file__).resolve().parent.parent


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                             base_url="http://test", timeout=20.0)


# ---------------------------------------------------------------- 1. \boldsymbol 红字

def test_boldsymbol_config_has_no_extension_dependency():
    h = _html()
    assert "packages:{'[-]':['autoload']}" in h          # 离线单文件不再请求扩展分块
    assert "packages:{'[+]':['boldsymbol']}" not in h    # 登记它只会触发 404，宏仍未定义
    for macro in ("boldsymbol:", "bm:", "pmb:", "mathbfit:"):
        assert macro in h, macro
    assert "noundefined:{color:'',background:'',size:''}" in h
    # SYSTEM 与种子都改成「优先 \mathbf」，不再声称加载了 boldsymbol 包
    from harness import agent, library
    assert "映射到 `\\mathbf`" in agent.SYSTEM
    assert "映射" in library.DEFAULT_MEMORY["agent.md"]
    assert "base / ams / newcommand / boldsymbol" not in library.DEFAULT_MEMORY["agent.md"]


def test_boldsymbol_renders_without_merror_in_jsdom():
    """jsdom 真跑本地 MathJax：四个易报红命令都必须输出正常 SVG。"""
    probe = subprocess.run(["node", "-e", "require('jsdom')"], capture_output=True)
    if probe.returncode:
        pytest.skip("本机无 jsdom，跳过真渲染（静态配置已单独断言）")
    js = r"""
const fs=require('fs'), {JSDOM}=require('jsdom');
const html=fs.readFileSync(__dirname+'/../index.html','utf8');
const i=html.indexOf('window.MathJax=');
const cfg=html.slice(i, html.indexOf('</script>', i));
const dom=new JSDOM('<!doctype html><html><body></body></html>',
  {runScripts:'outside-only',pretendToBeVisual:true});
const w=dom.window;
w.eval(cfg);
w.eval(fs.readFileSync(__dirname+'/../static/mathjax-3.2.2-tex-svg.js','utf8'));
(async()=>{
  const M=w.MathJax; await M.startup.promise;
  const cases=['$\\boldsymbol{\\sigma}$','$\\bm{v}$','$\\pmb{\\beta}$','$\\mathbfit{F}$',
               '$\\mathbf{x}$','$$\\boldsymbol{\\nabla}\\cdot\\mathbfit{E}$$'];
  for(const tex of cases){
    const node=await M.tex2svgPromise(tex,{display:tex.startsWith('$$')});
    const s=node.innerHTML||'';
    if(!/<svg/.test(s) || /merror|data-mjx-error|color="red"|Undefined control/i.test(s)){
      console.log('BAD',tex); process.exit(1);
    }
  }
  console.log('MATHJAX_ALL_OK');
})().catch(e=>{console.log(String(e));process.exit(1)});
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=90,
                       cwd=str(ROOT / "tests"))
    assert r.returncode == 0, r.stderr[-800:]
    assert "MATHJAX_ALL_OK" in r.stdout


# ---------------------------------------------------------------- 2. 附件面板 10s 自动收缩

def test_attachment_panel_autocollapses_and_peek_restores():
    h = _html()
    st = h.index('let filesEpoch=0;')
    fn = h.index('async function renderSessionFiles(){', st)
    en = h.index('\n}\n', fn) + 2
    src = h[st:en].replace('10000', '20')     # 测试里把 10s 压成 20ms
    js = r"""
let SID='s1', epochCalls=0;
const body={dataset:{},children:[],appendChild(n){this.children.push(n);}};
const created=[];
const made={get files(){return created.find(x=>x.id==='sessionFiles')||null;},
            get peek(){return created.find(x=>x.id==='filePeek')||null;}};
const $=function(sel){
  if(sel==='#sessionFiles')return made.files;
  if(sel==='#filePeek')return made.peek;
  return null;
};
const document={body:body,documentElement:body,createElement:function(){
  const o={className:'',id:'',textContent:'',innerHTML:'',children:[],title:'',
    setAttribute:function(){},classList:{toggle:function(){}},
    appendChild:function(n){(this.children||(this.children=[])).push(n);},
    querySelector:function(){return {onclick:null,textContent:'',innerHTML:''};},
    insertBefore:function(n){this.children.unshift(n);}};
  created.push(o);return o;
}};
const window={matchMedia:function(){return {matches:false};}};
const thread={insertBefore:function(n){},appendChild:function(n){}};
function esc(s){return String(s);}
function toast(){}
function delUpload(){}
function fetch(){return Promise.resolve({json:()=>Promise.resolve({files:[{path:'uploads/a.png',size:10}]})});}
""" + src + r"""
const A=(x,m)=>{if(!x)throw new Error(m)};
(async function(){
  await renderSessionFiles();
  A(made.files && made.peek,'应创建面板和小图标');
  A(document.body.dataset.filesCollapsed==='0','初始应展开');
  await new Promise(r=>setTimeout(r,70));
  A(document.body.dataset.filesCollapsed==='1','静止 10s(测试 20ms) 后应收起');
  made.peek.onclick();
  A(document.body.dataset.filesCollapsed==='0','点击小图标应恢复展开');
  console.log('AUTO_COLLAPSE_OK');
})().catch(e=>{console.error(e);process.exit(1);});
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-800:]
    assert "AUTO_COLLAPSE_OK" in r.stdout
    # 移动端不收缩
    assert "(max-width:760px)" in h and ".filepeek{display:none!important}" in h


# ---------------------------------------------------------------- 3. 解析卡：折叠 / 挂到输入下 / 截断提示

def test_vlm_card_is_collapsed_full_width_and_warns_on_truncation():
    h = _html()
    assert "🔎 附件解析 · " in h
    assert "解析已完成，但内容被截断" in h
    assert "width:100%;max-width:100%;box-sizing:border-box;margin:6px 0 12px" in h
    assert "margin:6px 0 12px auto" not in h   # 与 .msg 同宽，不再右对齐缩窄
    a = h.index('function attachVlmCard(text,opt){')
    b = h.index('function vlmResultCard(', a)
    src = h[a:b]
    js = r"""
const target={parentNode:{},after:null,
  insertAdjacentElement(pos,n){this.after=n;return n;}};
const LAST_USER_EL=target, RENDER_TARGET=null, thread={appendChild(){}};
const esc=s=>String(s);
const markdown=s=>'<p>'+String(s)+'</p>';
const document={createElement:function(){return {className:'',innerHTML:'',open:false,
  addEventListener(){},querySelector(){return {innerHTML:''};}};}};
const window={};
""" + src + r"""
const A=(x,m)=>{if(!x)throw new Error(m)};
const card=attachVlmCard('x'.repeat(4000),{path:'uploads/a.png',last:target,truncated:false});
A(card.className.indexOf('vlmcard')>=0,'应是 vlmcard');
A(!card.open,'默认必须折叠');
A(target.after===card,'应挂在用户输入气泡的下方');
A(card.innerHTML.indexOf('解析已完成，但内容被截断')>=0,'长内容必须提示截断');
A(card.innerHTML.indexOf('已完成')>=0,'标题应写已完成');
const fail=attachVlmCard('502',{path:'uploads/b.png',last:target,fail:true});
A(fail.className.indexOf('vlmfail')>=0,'失败卡应有失败样式');
console.log('VLM_CARD_OK');
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-800:]
    assert "VLM_CARD_OK" in r.stdout


# ---------------------------------------------------------------- 4. 指令驱动解析

def test_vision_prompt_comes_from_user_instruction(tmp_path, monkeypatch):
    f = tmp_path / "a.png"
    f.write_bytes(b"\x89PNG\r\n\x1a\n")
    monkeypatch.setattr(tools, "safe", lambda p: f)
    got = {}
    def fake_vision(path, **kw):
        got.update(kw)
        return ("识别正文", {"kind": "image"})
    monkeypatch.setattr(tools.vlm, "vision", fake_vision)
    r = tools.run_tool("vision", {"path": "uploads/a.png"},
                       {"workdir": "", "user_text": "描述一下这个图片"})
    assert "识别正文" in r.text
    assert "描述一下这个图片" in (got.get("prompt") or "")
    assert "[输出要求]" in got["prompt"]


def test_upload_no_auto_parse_and_history_has_vision_results(monkeypatch):
    calls = []
    monkeypatch.setattr(vlm, "parse_full",
                        lambda *a, **k: (calls.append(1), ("x", {}))[1])
    async def impl():
        async with _client() as c:
            sid = (await c.post("/sessions")).json()["sid"]
            up = await c.post("/upload/" + sid,
                              files={"file": ("a.png", io.BytesIO(b"x"), "image/png")})
            assert up.status_code == 200, up.text
            j = up.json()
            assert "vlm" not in j and "vlm_error" not in j
            assert calls == [], "上传阶段不能调用 VLM"
            evs = (await c.get("/events/" + sid)).json()["events"]
            assert not any(e["kind"].startswith("vlm_") for e in evs)
            msgs = (await c.get("/history/" + sid)).json()["messages"]
            assert not any("[VLM 附件解析]" in m["content"] for m in msgs)
            db.append_event(sid, "vision_result", {"path": j["path"], "text": "识别正文",
                                                    "user_ts": 123.0, "truncated": True})
            h = (await c.get("/history/" + sid)).json()
            assert h["vision_results"] and h["vision_results"][0]["text"] == "识别正文"
            assert h["vision_results"][0]["truncated"] is True
    asyncio.run(impl())


def test_agent_context_lists_uploads_and_keeps_user_text():
    a = (ROOT / "harness/agent.py").read_text(encoding="utf-8")
    assert "[本会话附件]" in a and "db.session_uploads" in a
    assert "run.user_text = text" in a and "run.user_ts = time.time()" in a
    assert '"user_text": getattr(run, "user_text", "")' in a
    assert '"vision_result"' in a
    d = (ROOT / "harness/db.py").read_text(encoding="utf-8")
    assert "def session_uploads(" in d and "def vision_results_for_sid(" in d


def test_settings_have_no_dead_auto_parse_switch():
    h = _html()
    assert "'VLM_AUTO'" not in h and "上传图片/PDF 自动解析" not in h
    c = (ROOT / "harness/config.py").read_text(encoding="utf-8")
    assert '"VLM_AUTO": False' in c


# ---------------------------------------------------------------- 5. 新会话隔离旧轮

def test_new_session_isolates_previous_stream():
    h = _html()
    assert "if(STREAM_OWNER && STREAM_OWNER!==SID)return;" in h
    assert "if(ownerSid&&ownerSid!==SID)return;" in h
    assert "if(ownerSid!==SID)return false;" in h
    nb = h[h.index("$('#newbtn').onclick"):h.index("$('#newbtn').onclick") + 1100]
    assert "streamAbort.abort()" in nb and "STREAM_OWNER=null" in nb
    assert "thread.innerHTML=''" in nb and "LAST_USER_EL=null" in nb
    assert "showWelcome(true);" in nb
    # Node 真跑守卫：旧轮事件不得进入新会话
    js = r"""
let SID='s2', STREAM_OWNER='s1', lastSeq=0, seen=0;
function render(kind,p){
  if(STREAM_OWNER && STREAM_OWNER!==SID)return;
  if(p.__seq&&p.__seq<=lastSeq)return;
  seen++;
}
render('delta',{__seq:1});
if(seen!==0)throw new Error('旧轮事件不应渲染');
STREAM_OWNER='s2';
render('delta',{__seq:1});
if(seen!==1)throw new Error('本轮事件应渲染');
console.log('STREAM_GUARD_OK');
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert "STREAM_GUARD_OK" in r.stdout


def test_vision_tool_is_auto_approved_by_guard():
    """vision 与 read_file 同级：只读、safe() 校验路径，不该每次弹审批卡。"""
    from harness import security
    g = security.guard("vision", {"path": "uploads/a.png", "mode": "auto"})
    assert g.level == "auto" and g.risk == "normal", g
