"""v0.6.5 同版本修订：五条实机反馈（VLM 按钮 / 产出实时刷新 / Office 排版 / 技能渐进披露）。"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
VER = "0.6.5"


@pytest.fixture(autouse=True)
def _test_mode(monkeypatch):
    monkeypatch.setenv("HARNESS_TEST_MODE", "1")


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=__import__("app").app),
                             base_url="http://test", timeout=20.0)


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 1. VLM 手动解析按钮

def test_vlm_manual_button_is_back_for_images_and_pdf_only():
    h = _html()
    assert 'class="sfvlm" title="VLM 解析"' in h
    assert "reparseVlm(f.path)" in h
    assert r"/\.(png|jpe?g|webp|gif|bmp|tiff?|pdf)$/i.test" in h
    assert "v.dataset.busy" in h                       # 防重复点击
    assert "function reparseVlm(" in h and "/vlm/parse/" in h
    # Node 真跑 renderSessionFiles：PDF 有按钮、txt 没有
    st = h.index("async function renderSessionFiles(){")
    en = h.index("async function delUpload(", st)
    src = h[st:en]
    js = r"""
let SID='s1', filesEpoch=0, fileTimer=null;
function setFilesCollapsed(){} function armFileCollapse(){} function ensureFilePeek(){}
function syncFilePeek(){} function clearTimeout(){}
const created=[];
const body={dataset:{},appendChild(){}};
const $=s=>s==='#sessionFiles'?created.find(x=>x.id==='sessionFiles')||null
  :s==='#filePeek'?created.find(x=>x.id==='filePeek')||null:null;
const document={body:body,createElement:function(){
  const o={className:'',id:'',title:'',textContent:'',innerHTML:'',children:[],dataset:{},
    setAttribute(){},classList:{toggle(){}},
    appendChild(n){(this.children||(this.children=[])).push(n);},
    querySelector(sel){
      if(sel==='.sfvlm'||sel==='.sfhide'||sel==='b:last-child'||sel==='.fpnum'){
        return this._q[sel]||(this._q[sel]={textContent:'',innerHTML:'',onclick:null,dataset:{}});
      }
      return {textContent:'',innerHTML:'',onclick:null,dataset:{}};
    },_q:{},
    insertBefore(n){this.children.unshift(n);}};
  created.push(o);return o;
}};
const window={matchMedia(){return {matches:false};},addEventListener(){}};
const thread={insertBefore(){},appendChild(){}};
function esc(s){return String(s);}
function toast(){}
function delUpload(){}
async function reparseVlm(){}
function fetch(u){return Promise.resolve({json:()=>Promise.resolve(
  String(u).indexOf('/artifacts/')>=0?{files:[]}:
  {files:[{path:'uploads/scan.pdf',url:'/files/uploads/scan.pdf?sid=s1'},
          {path:'uploads/note.txt',url:'/files/uploads/note.txt?sid=s1'}]})});}
""" + src + r"""
const A=(x,m)=>{if(!x)throw new Error(m)};
(async()=>{
  await renderSessionFiles();
  const box=$('#sessionFiles');
  A(box,'应创建面板');
  const rows=box.children.filter(x=>x.className==='sfitem');
  A(rows.length===2,'应有 2 个附件行');
  A(rows[0].innerHTML.indexOf('sfvlm')>=0,'PDF 必须有 VLM 解析按钮');
  A(rows[1].innerHTML.indexOf('sfvlm')<0,'TXT 不应有 VLM 解析按钮');
  A(rows[0].querySelector('.sfvlm').onclick,'按钮必须绑定 reparseVlm');
  A(rows[0].querySelector('b:last-child').onclick,'删除按钮仍要可用');
  console.log('VLM_BUTTON_OK');
})().catch(e=>{console.error(e);process.exit(1);});
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True,
                       timeout=30, cwd=str(ROOT / "tests"))
    assert r.returncode == 0, r.stderr[-900:]
    assert "VLM_BUTTON_OK" in r.stdout


# ---------------------------------------------------------------- 2. 产出实时刷新

def test_artifact_stream_refreshes_file_panel_without_reload():
    h = _html()
    # v0.6.5 修订（七）：窄屏附件是会话流内块，产出事件不再打断用户手动收起的状态；
    # PC 右下浮层仍自动展开。两端都无条件刷新面板，语义「无需刷新页面」不变。
    assert "case 'artifact': if(!(typeof filesInFlow==='function'&&filesInFlow()))setFilesCollapsed(false);renderSessionFiles();break;" in h
    assert "function filesInFlow(){" in h and "(max-width:1200px)" in h
    assert "refreshSessions();renderSessionFiles();   // 轮次结束兜底" in h
    ag = (ROOT / "harness/agent.py").read_text(encoding="utf-8")
    assert 'await emit(run, "artifact", {' in ag
    assert '"artifact": True' in (ROOT / "harness/tools.py").read_text(encoding="utf-8")
    # 前端 artifact 事件必须排在 file_uploaded 之前（两者都刷新面板）
    assert h.index("case 'artifact'") < h.index("case 'file_uploaded'")


# ---------------------------------------------------------------- 3. DOCX 平台字体与主题

def test_docx_cjk_font_is_platform_specific_and_theme_applied(tmp_path, monkeypatch):
    from harness import office
    monkeypatch.setattr(office.sys, "platform", "darwin")
    assert office.cjk_font() == "PingFang SC"
    monkeypatch.setattr(office.sys, "platform", "linux")
    assert office.cjk_font() == "Microsoft YaHei"

    spec = {"title": "季度报告", "subtitle": "2026 Q4", "author": "项目组",
            "blocks": [{"type": "heading", "text": "一、结论", "level": 1},
                       {"type": "paragraph", "text": "营收同比增长 12%。"},
                       {"type": "bullet", "items": ["要点一", "要点二"]},
                       {"type": "table", "header": ["项目", "数值"],
                        "rows": [["营收", 42], ["利润", 8]]},
                       {"type": "quote", "text": "以附件为准。"}]}
    p = tmp_path / "r.docx"
    msg = office.write(p, "docx", spec)
    assert "已生成 DOCX" in msg and "Microsoft YaHei" in msg
    assert "一、结论" in office.read(p, "docx") and "营收" in office.read(p, "docx")
    with zipfile.ZipFile(p) as z:
        styles = z.read("word/styles.xml").decode("utf-8")
        doc = z.read("word/document.xml").decode("utf-8")
        footers = "".join(z.read(n).decode("utf-8") for n in z.namelist()
                          if n.startswith("word/footer") and n.endswith(".xml"))
    assert 'w:eastAsia="Microsoft YaHei"' in styles       # Normal + Heading 样式
    assert doc.count('w:eastAsia="Microsoft YaHei"') >= 5  # 正文 / 标题 / 表格单元格
    assert "1F3A5F" in doc and "F4F6F9" in doc            # 表头主色 + 斑马纹
    assert "PAGE" in footers and "NUMPAGES" in footers     # 页脚页码域
    # 显式覆盖字体
    p2 = tmp_path / "song.docx"
    office.write(p2, "docx", {"font": "宋体", "title": "测试",
                               "blocks": [{"type": "paragraph", "text": "正文"}]})
    with zipfile.ZipFile(p2) as z:
        assert 'w:eastAsia="宋体"' in z.read("word/styles.xml").decode("utf-8")


# ---------------------------------------------------------------- 4. PPTX 主题版式

def test_pptx_theme_deck_not_plain_bullets(tmp_path):
    from harness import office
    from pptx.util import Inches
    spec = {"title": "季度汇报", "subtitle": "经营分析会", "footer": "内部资料",
            "slides": [
                {"title": "结论", "bullets": ["营收增长 12%", "利润率提升 2pt"],
                 "notes": "强调口径"},
                {"title": "风险", "bullets": ["汇率波动", "交付延期"]},
                {"layout": "section", "title": "第二部分 · 展望"},
                {"title": "数据", "charts": [{"type": "bar", "title": "营收",
                                             "categories": ["Q1", "Q2"],
                                             "series": {"2026": [1, 2]}}]},
            ], "closing": "谢谢"}
    p = tmp_path / "deck.pptx"
    msg = office.write(p, "pptx", spec)
    assert "16:9" in msg and "Microsoft YaHei" in msg
    from pptx import Presentation
    prs = Presentation(str(p))
    assert prs.slide_width == Inches(13.333) and len(prs.slides) >= 6
    text = office.read(p, "pptx")
    assert "季度汇报" in text and "目录" in text and "谢谢" in text
    assert "结论" in text and "营收增长 12%" in text
    with zipfile.ZipFile(p) as z:
        names = z.namelist()
        slides = "".join(z.read(n).decode("utf-8") for n in names
                         if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
        notes = "".join(z.read(n).decode("utf-8") for n in names
                        if n.startswith("ppt/notesSlides/notesSlide") and n.endswith(".xml"))
        charts = [n for n in names if n.startswith("ppt/charts/chart")]
    assert 'typeface="Microsoft YaHei"' in slides          # a:ea 中文字体
    assert "1F3A5F" in slides and "2F8F83" in slides       # 主色 / 强调色
    assert "强调口径" in notes                              # 演讲者备注
    assert charts, "图表页必须真的嵌入 chart part"
    assert "卡片" not in slides                             # 不靠纯文本占位冒充


def test_pptx_old_spec_still_works(tmp_path):
    from harness import office
    p = tmp_path / "old.pptx"
    spec = {"title": "汇报", "slides": [{"title": "第一页", "bullets": ["A", "B"],
                                       "notes": "备注"}, {"title": "第二页", "bullets": ["C"]}]}
    assert "已生成 PPTX" in office.write(p, "pptx", spec)
    assert "第一页" in office.read(p, "pptx")


# ---------------------------------------------------------------- 5. XLSX 表头样式

def test_xlsx_header_freeze_and_theme(tmp_path):
    from harness import office
    import openpyxl
    p = tmp_path / "d.xlsx"
    office.write(p, "xlsx", {"sheets": [{"name": "明细", "rows": [
        ["项目", "数量", "金额"], ["A", 3, 120], ["B", 5, 250]]}]})
    wb = openpyxl.load_workbook(p)
    ws = wb.active
    assert ws.freeze_panes == "A2"
    assert ws["A1"].font.bold and ws["A1"].font.name == "Microsoft YaHei"
    assert "1F3A5F" in str(ws["A1"].fill.fgColor.rgb)
    assert ws.column_dimensions["A"].width >= 10
    assert "A" in office.read(p, "xlsx")


# ---------------------------------------------------------------- 6. 技能与 Office 能力内聚

def test_skill_tool_three_levels_and_path_guard():
    from harness import skill_tool, tools, security, agent
    names = [t["function"]["name"] for t in tools.TOOLS]
    assert "skill" in names and len(names) == 15
    assert security.guard("skill", {"action": "view", "name": "周报生成"}).level == "auto"
    assert "只读" in security.tool_policy("skill")
    assert "skill" in agent.PARALLEL_SAFE
    assert "【技能：三级渐进披露】" in agent.SYSTEM
    assert "skill(action='view', name='...')" in agent.SYSTEM
    # v0.6.5 修订二：Office 不再需要先读技能
    assert "skill(action='view', name='microsoft-office')" not in agent.SYSTEM
    L0 = skill_tool.run("list")
    assert "Level 0" in L0
    with pytest.raises(FileNotFoundError):
        skill_tool.run("view", "不存在的技能")
    with pytest.raises(ValueError):
        skill_tool.run("view", "不存在的技能", "../../etc/passwd")
    r = tools.run_tool("skill", {"action": "view", "name": "不存在",
                                 "path": "../../etc/passwd"}, {})
    assert "[错误]" in r.text


def test_no_bundled_office_skill_seed(tmp_path, monkeypatch):
    """内置 microsoft-office 技能包已撤销：种子只剩 5 个用户流程类技能。"""
    from harness import config, library
    monkeypatch.setattr(config, "HERE", tmp_path)
    library.ensure_defaults()
    names = [x["name"] for x in library.list_items("skills")]
    assert len(names) == 5 and "microsoft-office" not in names
    assert not hasattr(library, "ensure_office_skill")
    assert not (tmp_path / "skills" / ".office_seeded").exists()


def test_library_level2_endpoint_and_traversal(tmp_path, monkeypatch):
    from harness import config
    monkeypatch.setattr(config, "HERE", tmp_path)
    d = tmp_path / "skills" / "我的技能"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("# 我的技能\n", encoding="utf-8")
    (d / "references").mkdir()
    (d / "references" / "a.md").write_text("细节 A", encoding="utf-8")

    async def impl():
        async with client() as c:
            j = (await c.get("/library/skills")).json()
            it = next(x for x in j["items"] if x["name"] == "我的技能")
            assert "references/a.md" in it["file_list"]
            r = await c.get("/library/skills/我的技能?file=references/a.md")
            assert r.status_code == 200 and "细节 A" in r.json()["content"]
            bad = await c.get("/library/skills/我的技能?file=../../etc/passwd")
            assert bad.status_code in (400, 404)
            t = (await c.get("/tools")).json()
            assert len(t["tools"]) == 15
            assert any(x["name"] == "skill" for x in t["tools"])
    asyncio.run(impl())


def test_frontend_skill_page_shows_progressive_disclosure():
    h = _html()
    assert "渐进披露三级：L0" in h
    assert "class=\"skillpd\"" in h and "skillref" in h
    assert "?file='+encodeURIComponent(b.dataset.f)" in h
    assert "file_list" in h
    assert "libUse" not in h and "用这个" not in h      # 手动带入按钮已移除


# ---------------------------------------------------------------- 7. 版本 / 包完整性

def test_version_and_deps_unchanged():
    import harness
    assert harness.__version__ == VER and (ROOT / "VERSION").read_text().strip() == VER
    for f in ("harness/office.py", "harness/office_ext.py", "harness/skill_tool.py",
              "docs/office-spec.md", "docs/third-party-notices.md", "deploy/start.sh"):
        assert (ROOT / f).is_file(), f
