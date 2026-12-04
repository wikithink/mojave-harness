"""同版本补充：五项界面修复（解析卡宽度 / 附件 toggle / MathJax 方括号 / 移动端提示 / 标题字数）。"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
VERSION = "0.6.5"


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _node(js: str, timeout: int = 90):
    return subprocess.run(["node", "-e", js], capture_output=True, text=True,
                          timeout=timeout, cwd=str(ROOT / "tests"))


# ---------------------------------------------------------------- 1. 解析卡与气泡同宽

def test_vlm_card_has_same_width_as_message_bubble():
    h = _html()
    assert ".msg{width:100%;max-width:100%" in h                  # 普通气泡基准
    assert ".vlmcard{width:100%;max-width:100%;box-sizing:border-box;margin:6px 0 12px" in h
    assert "margin:6px 0 12px auto" not in h                     # 不再右对齐缩窄
    assert "max-width:min(780px,88%)" not in h
    # 仍是默认折叠、挂在「我」的输入下方
    assert "target.insertAdjacentElement('afterend',d)" in h


# ---------------------------------------------------------------- 2. 附件列表随时双向操作

def test_file_peek_is_bidirectional_toggle_and_count_inside():
    h = _html()
    assert "html[data-theme=\"light\"] .filepeek .fpnum{color:#40506a}" in h   # 白天深灰
    assert ".filepeek .fpnum{position:static" in h                             # 数量在图标内部
    assert "position:absolute;top:-5px" not in h
    assert "body[data-files-collapsed=\"1\"] .filepeek{display:flex}" not in h  # 图标常显
    assert "收起附件列表" in h and "展开附件列表" in h
    assert 'class="sfhide"' in h and "e.stopPropagation();clearTimeout(fileTimer);setFilesCollapsed(true)" in h

    st = h.index('let filesEpoch=0;')
    en = h.index('async function delUpload(', st)
    src = h[st:en].replace('10000', '20')     # 10s 压成 20ms 便于断言自动收起
    js = r"""
let SID='s1';
const created=[];
const body={dataset:{},appendChild(n){}};
const $=function(sel){
  if(sel==='#sessionFiles')return created.find(x=>x.id==='sessionFiles')||null;
  if(sel==='#filePeek')return created.find(x=>x.id==='filePeek')||null;
  return null;
};
const document={body:body,documentElement:body,createElement:function(){
  const o={className:'',id:'',title:'',textContent:'',innerHTML:'',children:[],_q:{},
    setAttribute(){},classList:{toggle(){}},
    appendChild(n){(this.children||(this.children=[])).push(n);},
    querySelector(sel){return this._q[sel]||(this._q[sel]={textContent:'',innerHTML:'',onclick:null});},
    insertBefore(n){this.children.unshift(n);}};
  created.push(o);return o;
}};
const window={matchMedia(){return {matches:false};},addEventListener(){}};
const thread={insertBefore(){},appendChild(){}};
function esc(s){return String(s);}
function toast(){}
function delUpload(){}
function fetch(u){return Promise.resolve({json:()=>Promise.resolve(
  String(u).indexOf('/artifacts/')>=0?{files:[]}:{files:[{path:'uploads/a.png',size:10}]})});}
""" + src + r"""
const A=(x,m)=>{if(!x)throw new Error(m)};
(async function(){
  await renderSessionFiles();
  const peek=$('#filePeek'), box=$('#sessionFiles');
  A(peek && box,'应创建面板与图标');
  A(peek.querySelector('.fpnum').textContent==='1','数量应显示在图标内部');
  A(document.body.dataset.filesCollapsed==='0','初始应展开');
  A(peek.title==='收起附件列表','展开态图标应提示收起');
  await new Promise(r=>setTimeout(r,70));
  A(document.body.dataset.filesCollapsed==='1','静止 10s 后自动收起');
  A(peek.title==='展开附件列表','收起态图标应提示展开');
  peek.onclick();
  A(document.body.dataset.filesCollapsed==='0','点图标展开');
  peek.onclick();
  A(document.body.dataset.filesCollapsed==='1','再点图标立即收起，不必等 10s');
  peek.onclick();
  A(document.body.dataset.filesCollapsed==='0','第三次点击又展开');
  const sfh=created.find(x=>x.className==='sfh');
  A(sfh && sfh.querySelector('.sfhide').onclick,'面板标题应有收起按钮');
  sfh.querySelector('.sfhide').onclick({stopPropagation(){}});
  A(document.body.dataset.filesCollapsed==='1','点面板收起按钮立即收起');
  console.log('PEEK_TOGGLE_OK');
})().catch(e=>{console.error(e);process.exit(1);});
"""
    r = _node(js, 30)
    assert r.returncode == 0, r.stderr[-900:]
    assert "PEEK_TOGGLE_OK" in r.stdout


# ---------------------------------------------------------------- 3. MathJax 方括号根因

def test_mathjax_delimiters_evaluate_to_literal_backslashes():
    h = _html()
    m = re.search(r'inlineMath:(\[\[.*?\]\]),displayMath:(\[\[.*?\]\])', h)
    assert m, "找不到定界符配置"
    js = "const a=" + m.group(1) + ",b=" + m.group(2) + \
         ";console.log(JSON.stringify({inline:a,display:b}));"
    r = _node(js, 30)
    assert r.returncode == 0, r.stderr
    v = json.loads(r.stdout.strip().splitlines()[-1])
    assert v["inline"] == [["$", "$"], ["\\(", "\\)"]], v
    assert v["display"] == [["$$", "$$"], ["\\[", "\\]"]], v
    # 源码里必须是双反斜杠，单反斜杠会被 JS 吞掉
    assert r"['\\(','\\)']" in h and r"['\\[','\\]']" in h


def test_bracket_text_is_not_typeset_as_display_math_in_jsdom():
    """jsdom 真跑本地 MathJax：方括号/圆括号普通文字不得变成居中公式，并做旧写法对照。"""
    probe = subprocess.run(["node", "-e", "require('jsdom')"], capture_output=True)
    if probe.returncode:
        pytest.skip("本机无 jsdom，跳过真渲染（定界符求值已单独断言）")
    js = r"""
const fs=require('fs'), {JSDOM}=require('jsdom');
const html=fs.readFileSync(__dirname+'/../index.html','utf8');
const i=html.indexOf('window.MathJax=');
const good=html.slice(i, html.indexOf('</script>', i));
const bad=good.replace("['\\\\(','\\\\)']","['\\(','\\)']")
              .replace("['\\\\[','\\\\]']","['\\[','\\]']");
const TEXT=[
  '[PDF 20/58 页] 模型 qwen3-vl-8b · 识别完成',
  '[逐字] 这是识别出来的原文',
  '权重取值范围 [-10,10] 与 [0,1]',
  '基线取 (AdamW) 的默认值，支持 (A/B) 测试',
  '[存疑] 第 3 页图表标注不清',
  '$E=mc^2$ 行内，$$P=\\sum_{i=1}^{n} w_i s_i$$ 独占一行',
  '\\(a^2+b^2\\) 与 \\[E=mc^2\\] 也应正常'
].join('\n');
async function run(cfg){
  const dom=new JSDOM('<!doctype html><html><body></body></html>',
    {runScripts:'outside-only',pretendToBeVisual:true});
  const w=dom.window;
  w.eval(cfg);
  w.eval(fs.readFileSync(__dirname+'/../static/mathjax-3.2.2-tex-svg.js','utf8'));
  const M=w.MathJax; await M.startup.promise;
  const div=w.document.createElement('div');div.textContent=TEXT;
  w.document.body.appendChild(div);
  await M.typesetPromise([div]);
  return {all:div.querySelectorAll('mjx-container').length,
          disp:div.querySelectorAll('mjx-container[display="true"]').length,
          txt:div.textContent||''};
}
(async()=>{
  const g=await run(good), b=await run(bad);
  console.log(JSON.stringify({g:{all:g.all,disp:g.disp,zhuzi:g.txt.indexOf('[逐字]')>=0,
      pdf:g.txt.indexOf('[PDF 20/58 页]')>=0,adamw:g.txt.indexOf('(AdamW)')>=0,
      range:g.txt.indexOf('[-10,10]')>=0},b:{all:b.all,disp:b.disp}}));
})().catch(e=>{console.log('ERR',String(e));process.exit(1)});
"""
    r = _node(js, 120)
    assert r.returncode == 0, r.stderr[-900:]
    line = [x for x in r.stdout.splitlines() if x.startswith("{")][-1]
    v = json.loads(line)
    assert v["g"]["all"] == 4, v          # 只有 4 个真公式
    assert v["g"]["disp"] == 2, v         # $$ 与 \[ 两个行间
    assert all([v["g"]["zhuzi"], v["g"]["pdf"], v["g"]["adamw"], v["g"]["range"]]), v
    assert v["b"]["all"] > v["g"]["all"], "旧写法应把方括号当公式，否则对照无效"


# ---------------------------------------------------------------- 4. 移动端 placeholder

def test_mobile_placeholder_drops_shift_enter_hint():
    h = _html()
    a = h.index('function syncInputPlaceholder(){')
    b = h.index('if(window.addEventListener)window.addEventListener', a)
    src = h[a:b] + "\nwindow.addEventListener('resize',syncInputPlaceholder);"
    js = r"""
let mob=false;
const ta={placeholder:'给 Agent 派个活…（Shift+Enter 发送，Enter 换行）'};
const $=()=>ta;
const window={matchMedia(){return {matches:mob};},addEventListener(){}};
""" + src + r"""
mob=true;syncInputPlaceholder();
if(ta.placeholder.indexOf('Shift+Enter')>=0)throw new Error('移动端仍带快捷键提示');
if(ta.placeholder!=='给 Agent 派个活…')throw new Error('移动端文案不对: '+ta.placeholder);
mob=false;syncInputPlaceholder();
if(ta.placeholder.indexOf('Shift+Enter')<0)throw new Error('PC 端说明被误删');
console.log('PLACEHOLDER_OK');
"""
    r = _node(js, 30)
    assert r.returncode == 0, r.stderr[-800:]
    assert "PLACEHOLDER_OK" in r.stdout


# ---------------------------------------------------------------- 5. 标题截断字数

def test_title_truncation_is_20_and_hover_buttons_stay_fixed():
    h = _html()
    assert "a.length>20?a.slice(0,20)" in h and "a.length>15" not in h
    assert ".sitem span{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}" in h
    assert ".sitem .ren" in h and ".sitem .exp" in h and ".sitem .del" in h
    assert "flex-shrink:0" in h                       # 3 个 hover 按钮不被长标题挤走
    a = h.index('function truncateTitle(t){')
    b = h.index('function pad(', a)
    js = h[a:b] + r"""
if(truncateTitle('一'.repeat(15))!=='一'.repeat(15))throw new Error('15 字不该截断');
if(truncateTitle('一'.repeat(25))!=='一'.repeat(20)+'…')throw new Error('应截到 20 字');
console.log('TITLE_OK');
"""
    r = _node(js, 30)
    assert r.returncode == 0, r.stderr[-800:]
    assert "TITLE_OK" in r.stdout


def test_version_unchanged():
    from harness import __version__
    assert __version__ == VERSION
    assert VERSION in (ROOT / "harness" / "__init__.py").read_text(encoding="utf-8")
