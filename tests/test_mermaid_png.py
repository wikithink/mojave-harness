"""v0.6.5 同版本修订（七）：Mermaid 图导出 PNG + 窄屏附件面板流内化。

覆盖：静态契约、jsdom 真跑 SVG 自包含化 / 角标注入 / 点击委托、
Node 真跑窄屏附件面板的位置与随时双向收起。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

os.environ.setdefault("HARNESS_TEST_MODE", "1")

ROOT = Path(__file__).resolve().parent.parent
NODE_CWD = str(ROOT / "tests")


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _node(js: str, timeout: int = 45):
    return subprocess.run(["node", "-e", js], capture_output=True,
                          text=True, timeout=timeout, cwd=NODE_CWD)


def _fn(h: str, name: str) -> str:
    m = re.search(r"function " + re.escape(name) + r"\([^)]*\)\{.*?\n\}", h, re.S)
    assert m, "找不到函数 " + name
    return m.group(0)


# ---------------------------------------------------------------- 1. 静态契约

def test_png_export_static_contracts():
    h = _html()
    for s in ('data-z="png" title="下载 PNG"',
              'window.mmDownloadPng=function(svg)', 'function mmSvgString(svg)',
              'function mmEnsureDl(box)', 'MM_PNG_MAX_SIDE=8192', 'MM_PNG_SCALE=2',
              'createElementNS', 'xlink:href', "'#ffffff':'#0f1218'",
              "window.open(u,'_blank')", "data:image/svg+xml;charset=utf-8,",
              "URL.createObjectURL(blob)", "URL.revokeObjectURL(u)",
              "return 'mermaid-'", "+'.png'", "mmFileName()",
              'img.onerror=function()', "if(cv.toBlob)cv.toBlob(done,'image/png')"):
        assert s in h, "缺少：" + s
    # 图块右上角固定角标：不新增标题行、裸图标、不随鼠标移动
    assert '.md .mermaid-block{position:relative' in h
    assert '.md .mermaid-block .mmdl{position:absolute;top:6px;right:8px' in h
    assert '.md .mermaid-block[data-done="1"] .mmdl{display:block}' in h
    assert '@media(hover:none),(max-width:760px){.md .mermaid-block .mmdl{display:none!important}}' in h
    assert "var d=e.target.closest&&e.target.closest('.mmdl');" in h
    assert "if(s9&&window.mmDownloadPng)window.mmDownloadPng(s9);" in h
    # 原有 zoom-in 光标（随鼠标的那个「放大图标」）与全屏委托均未改动
    assert 'cursor:zoom-in' in h
    assert "if(!b||!b.closest('.md')||!b.querySelector('svg'))return;" in h
    assert 'data-z="fit"' in h and 'data-z="close"' in h
    # 未引入后端路由 / 依赖 / CDN
    assert 'toDataURL' not in h
    assert 'cairosvg' not in h and 'cdn.' not in h


def test_mobile_files_panel_static_contracts():
    h = _html()
    for s in ('function filesInFlow(){', "window.matchMedia('(max-width:1200px)').matches",
              'if(flow&&thread.appendChild)thread.appendChild(box);',
              'body[data-files-collapsed="1"] .sessionfiles .sfitem,',
              "setFilesCollapsed(false);return;      // 收起态再点 = 展开，随时双向",
              "btn.textContent=on?'展开 ▾':'收起 ✕'",
              'return;                 // 流内块：不自动收缩，也保留用户当前的展开 / 收起状态',
              "h.querySelector('.sfhide').textContent='展开 ▾'"):
        assert s in h, "缺少：" + s
    # PC 端原有行为不能丢
    assert 'fileTimer=setTimeout(function(){setFilesCollapsed(true);},10000);' in h
    assert 'e.stopPropagation();clearTimeout(fileTimer);setFilesCollapsed(true);' in h
    assert 'ensureFilePeek(items.length+arts.length)' in h
    assert '.filepeek{display:none!important}' in h


# ---------------------------------------------------------------- 2. jsdom 真跑 SVG 自包含化

def test_svg_string_is_self_contained_and_ascii_filename():
    h = _html()
    code = "\n".join([_fn(h, "mmNatural"), _fn(h, "mmSvgString"), _fn(h, "mmFileName")])
    js = r"""
const {JSDOM}=require('jsdom');
const A=(x,m)=>{if(!x)throw new Error(m)};
const dom=new JSDOM('<!doctype html><html data-theme="light"><body></body></html>',
  {runScripts:'outside-only',url:'http://localhost/'});
const w=dom.window;
w.eval(__CODE__);
const box=w.document.createElement('div');
box.innerHTML='<svg id="g" viewBox="0 0 3026 372" width="823" height="101" style="width:823px">'+
  '<style>#g text{fill:#333}</style>'+
  '<foreignObject x="10" y="20" width="120" height="30"><div style="color:#abc">节点 文字</div></foreignObject>'+
  '<image href="https://evil.example/x.png"></image>'+
  '<image href="data:image/png;base64,AAAA"></image></svg>';
const s=w.mmSvgString(box.querySelector('svg'));
A(typeof s==='string'&&s.length>100,'应返回 SVG 文本');
A(s.indexOf('<text')>=0,'foreignObject 应转成 text');
A(s.indexOf('foreignObject')<0,'不应残留 foreignObject');
A(s.indexOf('evil.example')<0,'外链 image 应被移除');
A(s.indexOf('data:image/png;base64,AAAA')>=0,'data: 内嵌图应保留');
A(/width="3026"/.test(s)&&/height="372"/.test(s),'应按 viewBox 恢复自然尺寸');
A(s.indexOf('width="823"')<0&&s.indexOf('823px')<0,'mmFit 的屏幕尺寸 / 样式应被剥掉');
A(s.indexOf('xmlns="http://www.w3.org/2000/svg"')>=0,'应带 SVG 命名空间');
A(s.indexOf('<style')>=0,'应补字体 / 颜色兜底样式');
A(s.indexOf('节点 文字')>=0,'节点文字不能丢');
const name=w.mmFileName();
A(/^mermaid-\d{8}-\d{6}\.png$/.test(name),'ASCII 文件名，实际 '+name);
console.log('SVG_PNG_OK');
""".replace("__CODE__", json.dumps(code))
    r = _node(js)
    assert r.returncode == 0, r.stdout + r.stderr[-1200:]
    assert "SVG_PNG_OK" in r.stdout


# ---------------------------------------------------------------- 3. jsdom 真跑角标注入与点击委托

def test_badge_injection_and_click_delegate():
    h = _html()
    ensure = _fn(h, "mmEnsureDl")
    i = h.index("// ---------------------------------------------------------------- Mermaid 全屏看图")
    zoom = h[i:h.index("})();", i) + 5]
    js = r"""
const {JSDOM}=require('jsdom');
const A=(x,m)=>{if(!x)throw new Error(m)};
const dom=new JSDOM(`<!doctype html><html><body>
  <div class="md"><div class="mermaid-block" data-done="1">
    <svg viewBox="0 0 100 50"></svg><b class="mmdl" title="下载 PNG">⬇</b></div>
  <div class="mermaid-block" id="b2" data-done="1"><svg viewBox="0 0 10 10"></svg></div></div>
</body></html>`,{runScripts:'outside-only',url:'http://localhost/'});
const w=dom.window;
w.eval(__ENSURE__);
w.eval(__ZOOM__);
// ① 幂等注入：没有角标的图块补一枚，重复调用不叠加
const b2=w.document.querySelector('#b2');
w.mmEnsureDl(b2);w.mmEnsureDl(b2);
A(b2.querySelectorAll('.mmdl').length===1,'角标只应有一枚');
A(b2.querySelector('.mmdl').getAttribute('title')==='下载 PNG','提示文字');
A(b2.querySelector('.mmdl').textContent==='⬇','裸图标，无文字按钮');
// ② 点角标：走下载，不顺手打开全屏
let calls=0,last=null;
w.mmDownloadPng=function(svg){calls++;last=svg;};
w.document.querySelector('.mmdl').dispatchEvent(new w.MouseEvent('click',{bubbles:true}));
A(calls===1,'角标点击应调一次下载，实际 '+calls);
A(last&&String(last.tagName).toLowerCase()==='svg','应拿到源 SVG');
A(!w.document.querySelector('#mmZoom'),'不应顺手打开全屏层');
console.log('BADGE_DELEGATE_OK');
""".replace("__ENSURE__", json.dumps(ensure)).replace("__ZOOM__", json.dumps(zoom))
    r = _node(js)
    assert r.returncode == 0, r.stdout + r.stderr[-1200:]
    assert "BADGE_DELEGATE_OK" in r.stdout


# ---------------------------------------------------------------- 4. Node 真跑窄屏附件面板

def test_narrow_files_panel_is_last_and_toggle_anytime():
    h = _html()
    src = h[h.index("let filesEpoch=0;"):h.index("async function delUpload(")]
    js = r"""
let SID='s1';
const created=[];
const body={dataset:{},appendChild(){}};
const $=function(sel){
  const a=created.filter(x=>sel==='#sessionFiles'?x.id==='sessionFiles':x.id==='filePeek');
  return a.length?a[a.length-1]:null;
};
const _q={};   // 模拟真实 DOM：box / h 查到的 .sfhide 是同一个节点
const document={body:body,documentElement:body,createElement:function(){
  const o={className:'',id:'',title:'',textContent:'',innerHTML:'',children:[],
    setAttribute(){},classList:{toggle(){}},remove(){},
    appendChild(n){(this.children||(this.children=[])).push(n);},
    querySelector(sel){return _q[sel]||(_q[sel]={textContent:'',innerHTML:'',title:'',onclick:null,dataset:{}});},
    insertBefore(n){this.children.unshift(n);}};
  created.push(o);return o;
}};
// 窄屏：matchMedia 命中 1200px 断点
const window={matchMedia(){return {matches:true};},addEventListener(){}};
let appended=0,prepended=0,timers=0;
const thread={appendChild(){appended++;},insertBefore(){prepended++;}};
function setTimeout(){timers++;return 1;}
function clearTimeout(){}
function esc(s){return String(s);}
function toast(){}
function delUpload(){}
function fetch(u){return Promise.resolve({json:()=>Promise.resolve(
  String(u).indexOf('/artifacts/')>=0?{files:[]}:{files:[{path:'uploads/a.png',size:10}]})});}
""" + src + r"""
const A=(x,m)=>{if(!x)throw new Error(m)};
(async function(){
  await renderSessionFiles();
  A(prepended===0&&appended>=1,'窄屏应追加到会话最后面，不能插到最前');
  A(timers===0,'窄屏不应启动 10 秒自动收缩计时器，实际 '+timers);
  A(document.body.dataset.filesCollapsed==='0','默认应展开');
  const sfh=created.find(x=>x.className==='sfh');
  const btn=sfh.querySelector('.sfhide');
  A(sfh.innerHTML.indexOf('收起 ✕')>=0,'展开态按钮初始文案');
  // 随时双向：收起 → 展开 → 收起
  btn.onclick({stopPropagation(){}});
  A(document.body.dataset.filesCollapsed==='1','第一次点击应收起');
  A(btn.textContent==='展开 ▾','收起态按钮应变成展开');
  btn.onclick({stopPropagation(){}});
  A(document.body.dataset.filesCollapsed==='0','第二次点击应展开');
  A(btn.textContent==='收起 ✕','展开态按钮文案应复原');
  btn.onclick({stopPropagation(){}});
  A(document.body.dataset.filesCollapsed==='1','第三次点击又收起');
  // 重渲染（上传 / 产出事件）不打断用户收起状态，按钮文案仍正确
  await renderSessionFiles();
  A(document.body.dataset.filesCollapsed==='1','重渲染后应保持用户收起状态');
  const sfh2=created.filter(x=>x.className==='sfh').slice(-1)[0];
  A(sfh2.querySelector('.sfhide').textContent==='展开 ▾','重建的面板按钮应仍是展开态');
  console.log('NARROW_FILES_OK');
})().catch(e=>{console.error(e);process.exit(1);});
"""
    r = _node(js)
    assert r.returncode == 0, r.stdout + r.stderr[-1200:]
    assert "NARROW_FILES_OK" in r.stdout
