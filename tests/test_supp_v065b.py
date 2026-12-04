"""v0.6.5 同版本补充：office append / 真实 MySQL 协议链路 / 状态型事件保留 /
产出扫描可配置 / jsdom 真跑前端交互。

版本号仍是 0.6.5（两分支同版），不改 schema、不加路由。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import uuid
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
BRANCH = "mojave-harness"
VER = "0.6.5"


@pytest.fixture(autouse=True)
def _test_mode(monkeypatch):
    monkeypatch.setenv("HARNESS_TEST_MODE", "1")     # CentOS websec 本地直连跳过登录


def new_sid():
    return "a" + uuid.uuid4().hex[:10]


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=__import__("app").app),
                             base_url="http://test", timeout=20.0)


# ---------------------------------------------------------------- 1. office append

def test_office_append_all_formats(tmp_path, monkeypatch):
    from harness import tools
    monkeypatch.setattr(tools, "safe", lambda p, **kw: tmp_path / str(p))

    # 先生成，再追加，再回读
    tools.run_tool("office", {"action": "write", "path": "d.docx",
        "spec": {"title": "报告", "blocks": [{"type": "paragraph", "text": "第一段"}]}}, {})
    a = tools.run_tool("office", {"action": "append", "path": "d.docx",
        "spec": {"blocks": [{"type": "heading", "text": "第二章", "level": 2},
                            {"type": "bullet", "text": "追加要点"},
                            {"type": "table", "rows": [["甲", "乙"], [1, 2]]}]}}, {})
    assert "已追加 DOCX" in a.text, a.text
    body = tools.run_tool("office", {"action": "read", "path": "d.docx"}, {}).text
    assert "第一段" in body and "第二章" in body and "追加要点" in body and "甲" in body

    tools.run_tool("office", {"action": "write", "path": "s.pptx",
        "spec": {"title": "汇报", "slides": [{"title": "第一页", "bullets": ["A"]}]}}, {})
    a = tools.run_tool("office", {"action": "append", "path": "s.pptx",
        "spec": {"slides": [{"title": "第三页", "bullets": ["C"]}]}}, {})
    assert "已追加 PPTX" in a.text and "新增 1 页" in a.text, a.text
    assert "第三页" in tools.run_tool("office", {"action": "read", "path": "s.pptx"}, {}).text

    tools.run_tool("office", {"action": "write", "path": "x.xlsx",
        "spec": {"sheets": [{"name": "数据", "rows": [["名称", "值"], ["苹果", 3]]}]}}, {})
    a = tools.run_tool("office", {"action": "append", "path": "x.xlsx",
        "spec": {"sheets": [{"name": "数据", "rows": [["梨", 5]]},
                            {"name": "附录", "rows": [["备注", "ok"]]}]}}, {})
    assert "已追加 XLSX" in a.text and "新增 2 行" in a.text, a.text
    out = tools.run_tool("office", {"action": "read", "path": "x.xlsx"}, {}).text
    assert "梨" in out and "附录" in out and "苹果" in out


def test_office_append_missing_file_errors(tmp_path, monkeypatch):
    from harness import tools
    monkeypatch.setattr(tools, "safe", lambda p, **kw: tmp_path / str(p))
    r = tools.run_tool("office", {"action": "append", "path": "nope.docx",
                                  "spec": {"blocks": [{"type": "paragraph", "text": "x"}]}}, {})
    assert "[错误]" in r.text and "append 需要已存在" in r.text
    assert not (tmp_path / "nope.docx").exists()      # 不静默新建


def test_office_append_guard_and_schema():
    from harness import agent, security, tools
    spec = next(t["function"] for t in tools.TOOLS if t["function"]["name"] == "office")
    assert "append" in spec["parameters"]["properties"]["action"]["enum"]
    assert "append" in spec["description"]
    assert security.guard("office", {"action": "append", "path": "a.docx"}).level == "auto"
    assert security.guard("office", {"action": "read", "path": "a.docx"}).level == "auto"
    assert "append" in security.tool_policy("office")
    assert "append" in agent.SYSTEM


# ---------------------------------------------------------------- 2. 真实 MySQL 协议链路

@pytest.fixture
def mysql_server(monkeypatch):
    from harness import config
    from tests.mysql_fake import FakeMySQL
    srv = FakeMySQL()
    rt = dict(config.RUNTIME)
    rt.update({"MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": srv.port,
               "MYSQL_DB": "testdb", "MYSQL_USER": "appuser",
               "MYSQL_PASSWORD": "SuperSecret#999", "MYSQL_TIMEOUT": 5,
               "MYSQL_MAX_ROWS": 10})
    monkeypatch.setattr(config, "RUNTIME", rt)
    yield srv
    srv.close()


def test_mysql_real_protocol_query_tables_describe(mysql_server):
    from harness import mysql_tool
    q = mysql_tool.run("query", "SELECT 1 FROM t")
    assert "[MySQL 只读结果]" in q and "共返回 2 行" in q and "\n1\n2\n" in q
    assert "SELECT 1 FROM t" in mysql_server.queries
    assert "SET NAMES utf8mb4" in mysql_server.queries     # pymysql 真发了初始化语句
    mysql_tool.run("tables")
    assert "SHOW TABLES" in mysql_server.queries
    mysql_tool.run("describe", table="users")
    assert "DESCRIBE `users`" in mysql_server.queries


def test_mysql_real_protocol_execute_commits(mysql_server):
    from harness import mysql_tool
    w = mysql_tool.run("execute", "DELETE FROM t WHERE id=1")
    assert "写入完成" in w and "影响 2 行" in w
    assert "DELETE FROM t WHERE id=1" in mysql_server.queries
    assert "COMMIT" in mysql_server.queries
    # 只读动作不产生 COMMIT
    before = list(mysql_server.queries)
    mysql_tool.run("query", "SELECT 2")
    assert not any(x == "COMMIT" for x in mysql_server.queries[len(before):])


def test_mysql_query_action_never_sends_write_sql(mysql_server):
    """工具层二次把关：即使守卫被绕过，query 动作里的写 SQL 也发不到服务端。"""
    from harness import mysql_tool
    before = len(mysql_server.queries)
    with pytest.raises(ValueError):
        mysql_tool.run("query", "DELETE FROM t")
    with pytest.raises(ValueError):
        mysql_tool.run("query", "SELECT 1; DROP TABLE t")
    assert len(mysql_server.queries) == before


def test_mysql_error_never_leaks_password(mysql_server, monkeypatch):
    from harness import config, mysql_tool
    config.set_cfg("MYSQL_PORT", 1)                     # 没有服务在听
    with pytest.raises(Exception) as e:
        mysql_tool.run("query", "SELECT 1")
    assert "SuperSecret#999" not in str(e.value)
    assert "appuser" not in str(e.value)


# ---------------------------------------------------------------- 3. 状态型事件不被清理

def test_cleanup_events_keeps_artifacts_and_uploads(monkeypatch):
    from harness import config, db
    db.db_init()                                     # 独立跑本文件时 app 可能还没导入
    monkeypatch.setattr(config, "RUNTIME", {**config.RUNTIME, "EVENT_RETENTION_DAYS": 1})
    sid = new_sid()
    old = 1.0                                          # 1970，肯定过期
    with db.DB_LOCK, db._db:
        rows = [("stream_delta", "过程事件"), ("file_uploaded", "附件"),
                ("file_deleted", "附件"), ("artifact", "产出")]
        for i, (kind, note) in enumerate(rows, 1):
            db._db.execute("INSERT INTO events(sid,seq,kind,payload,ts) VALUES(?,?,?,?,?)",
                           (sid, i, kind, json.dumps({"path": note}), old))
    db._cleanup_events()
    with db.DB_LOCK:
        kinds = [r[0] for r in db._db.execute(
            "SELECT kind FROM events WHERE sid=? ORDER BY seq", (sid,)).fetchall()]
    assert "stream_delta" not in kinds                  # 过程事件照常清
    assert kinds == ["file_uploaded", "file_deleted", "artifact"], kinds


# ---------------------------------------------------------------- 4. 产出扫描可配置

def test_artifact_scan_config_is_applied(tmp_path, monkeypatch):
    from harness import config, db
    monkeypatch.setattr(config, "ROOT", tmp_path)
    (tmp_path / "registered.docx").write_text("a", encoding="utf-8")
    (tmp_path / "deep").mkdir()
    (tmp_path / "deep" / "scanned.txt").write_text("b", encoding="utf-8")
    sid = new_sid()
    db.append_event(sid, "artifact",
                    {"path": "registered.docx", "size": 1, "kind": "generated", "ts": 2.0})

    async def collect():
        async with client() as c:
            return (await c.get("/artifacts/" + sid)).json()["files"]

    rt = dict(config.RUNTIME)
    monkeypatch.setattr(config, "RUNTIME", rt)
    rt["ARTIFACT_SCAN_DEPTH"] = 3
    files = asyncio.run(collect())
    assert {x["path"] for x in files} == {"registered.docx", "deep/scanned.txt"}
    assert next(x for x in files if x["path"] == "registered.docx")["source"] == "registered"

    rt["ARTIFACT_SCAN_DEPTH"] = 0                      # 关扫描，只剩登记过的
    files = asyncio.run(collect())
    assert [x["path"] for x in files] == ["registered.docx"]

    rt["ARTIFACT_SCAN_DEPTH"] = 3
    rt["ARTIFACT_MAX_FILES"] = 1
    assert len(asyncio.run(collect())) == 1

    rt["ARTIFACT_MAX_MB"] = 0                         # 下限钳到 1MB，不应报错
    assert asyncio.run(collect())


def test_artifact_config_exposed_in_settings():
    async def impl():
        async with client() as c:
            cfg = (await c.get("/config")).json()
            for k in ("ARTIFACT_SCAN_DEPTH", "ARTIFACT_MAX_FILES", "ARTIFACT_MAX_MB"):
                assert k in cfg and cfg[k]["editable"] is True
            r = await c.post("/config", json={"changes": {"ARTIFACT_SCAN_DEPTH": 0}})
            assert r.status_code == 200, r.text        # 0 有语义，不能拒掉
    asyncio.run(impl())

    h = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "'产出文件':['ARTIFACT_SCAN_DEPTH'" in h
    assert "ARTIFACT_MAX_FILES:'产出清单最多列多少项'" in h


# ---------------------------------------------------------------- 5. jsdom 真跑前端

def _js(branch: str) -> str:
    html = (ROOT / "index.html").read_text(encoding="utf-8")

    def between(a: str, b: str) -> str:
        i = html.index(a)
        return html[i:html.index(b, i)]

    show = between("async function showTools(){", "async function showRules(){")
    render = between("async function renderSessionFiles(){", "async function delUpload(")
    tools = [{"name": n, "description": "说明 " + n,
              "guard": "只读 · auto" if n != "mysql" else "execute 写库需审批 approve",
              "params": [{"name": "action", "required": True, "desc": "动作"}],
              "available": True, "deps": "内置"}
             for n in ("bash", "read_file", "write_file", "edit_file", "glob_files",
                       "grep_files", "web_search", "job", "git_snapshot", "git_log",
                       "git_rollback", "vision", "office", "mysql", "skill")]
    payload = {
        "tools": tools,
        "mysql": {"available": True, "configured": True, "pymysql": True},
        "office": {"docx": True, "pptx": True, "openpyxl": True},
    }
    arts = {"files": [
        {"path": "out/report.docx", "size": 2048, "mtime": 2,
         "source": "registered", "url": "/harness/files/out/report.docx?sid=s1"},
        {"path": "sub/a.txt", "size": 12, "mtime": 1,
         "source": "scanned", "url": "/harness/files/sub/a.txt?sid=s1"}]}
    ups = {"files": [{"path": "uploads/a.png", "size": 10,
                      "url": "/harness/files/uploads/a.png?sid=s1"}]}

    helpers = r"""
var $ = s => document.querySelector(s);
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function escAttr(x){return esc(x).replace(/"/g,'&quot;');}
var SID='s1', filesEpoch=0, fileTimer=null;
var thread=$('#thread');
function toast(){}
function delUpload(){}
function syncFilePeek(){const b=$('#filePeek');if(!b)return;
  const c=document.body.dataset.filesCollapsed==='1';
  b.title=c?'展开附件列表':'收起附件列表';b.setAttribute('aria-label',b.title);
  b.classList.toggle('opened',!c);}
function setFilesCollapsed(on){document.body.dataset.filesCollapsed=on?'1':'0';syncFilePeek();}
function ensureFilePeek(n){let b=$('#filePeek');
  if(!b){b=document.createElement('div');b.id='filePeek';b.className='filepeek';
    b.innerHTML='📎<span class="fpnum"></span>';document.body.appendChild(b);}
  b.querySelector('.fpnum').textContent=String(n||0);syncFilePeek();return b;}
function armFileCollapse(box){clearTimeout(fileTimer);setFilesCollapsed(false);
  fileTimer=setTimeout(()=>setFilesCollapsed(true),10000);
  box.onmouseenter=()=>clearTimeout(fileTimer);
  box.onmouseleave=()=>armFileCollapse(box);
  box.onclick=()=>armFileCollapse(box);}
function openDrawer(title,wide){$('#drawerTitle').textContent=title;
  if(wide)$('#overlay').dataset.wide=wide;else delete $('#overlay').dataset.wide;
  $('#overlay').classList.add('on');}
"""
    head_iife = ""
    if branch.startswith("centos"):
        i = html.index("/* 前端无感的关键")
        head_iife = html[i:html.index("})();", i) + 5]

    return r"""
const {JSDOM}=require('jsdom');
const TOOLS=__TOOLS__, ARTS=__ARTS__, UPS=__UPS__;
const HELPERS=__HELPERS__, SHOW=__SHOW__, RENDER=__RENDER__, HEAD=__HEAD__;
const A=(x,m)=>{if(!x)throw new Error(m)};
(async()=>{
  const dom=new JSDOM(`<!doctype html><html><body data-files-collapsed="0">
    <div id="overlay"><div class="drawer"><h2 id="drawerTitle"></h2><div id="drawerBody"></div></div></div>
    <div id="thread"></div></body></html>`,{runScripts:'outside-only',url:'http://localhost/'});
  const w=dom.window;
  w.eval(HELPERS); w.eval(SHOW); w.eval(RENDER);
  const seen=[];
  w.fetch=async function(u){
    seen.push(String(u));
    const s=String(u);
    const j=s.indexOf('/tools')>=0?TOOLS:(s.indexOf('/artifacts')>=0?ARTS:UPS);
    return {status:200,json:async()=>j};
  };
  await w.eval('showTools()');
  const body=w.document.querySelector('#drawerBody');
  A(body.querySelectorAll('.tlr').length===15,'工具页应渲染 15 行，实际 '+body.querySelectorAll('.tlr').length);
  const txt=body.textContent;
  A(txt.indexOf('mysql')>=0 && txt.indexOf('office')>=0,'应列出 mysql / office');
  A(txt.indexOf('execute 写库需审批')>=0,'应显示守卫分级');
  A(w.document.querySelector('#drawerTitle').textContent==='工具','抽屉标题');
  A(w.document.querySelector('#overlay').dataset.wide==='rules','抽屉宽度同规则页');
  A(seen.some(x=>x.indexOf('/tools')>=0),'应请求 /tools');

  await w.eval('renderSessionFiles()');
  const box=w.document.querySelector('#sessionFiles');
  A(box,'应创建附件面板');
  A(box.querySelectorAll('.sfitem a.dl').length===2,'应有 2 个生成文件下载链接');
  A(box.textContent.indexOf('生成文件 · 2')>=0,'应显示生成文件段');
  const hrefs=[...box.querySelectorAll('.sfitem a.dl')].map(a=>a.getAttribute('href'));
  A(hrefs.every(h=>h.startsWith('/harness/files/')),'下载链接应带子路径前缀: '+hrefs.join(','));
  A(box.querySelectorAll('.sfitem a').length===3,'1 个上传 + 2 个产出');
  A(w.document.querySelector('#filePeek .fpnum').textContent==='3','图标数量应为 1+2');
  A(w.document.querySelector('#filePeek').title==='收起附件列表','展开态图标提示');
  A(seen.some(x=>x.indexOf('/artifacts/s1')>=0),'应请求 /artifacts');
  A(seen.some(x=>x.indexOf('/uploads/s1')>=0),'应请求 /uploads');

  // CentOS：head 里的 fetch 前缀包装对新增的 /tools /artifacts 自动生效
  if(HEAD){
    const d2=new JSDOM('<!doctype html><html><body></body></html>',
      {runScripts:'outside-only',url:'http://localhost/harness/'});
    const w2=d2.window, calls=[];
    w2.fetch=function(input,init){calls.push(input);return Promise.resolve({status:200});};
    w2.eval('window.HARNESS_BASE="/harness";');
    w2.eval(HEAD);
    w2.fetch('/tools'); w2.fetch('/artifacts/s1');
    A(calls[0]==='/harness/tools','/tools 应补前缀: '+calls[0]);
    A(calls[1]==='/harness/artifacts/s1','/artifacts 应补前缀: '+calls[1]);
  }
  w.eval('clearTimeout(fileTimer)');
  console.log('JSDOM_UI_OK');
})().catch(e=>{console.error(String(e));process.exit(1)});
""".replace("__TOOLS__", json.dumps(payload, ensure_ascii=False)) \
   .replace("__ARTS__", json.dumps(arts, ensure_ascii=False)) \
   .replace("__UPS__", json.dumps(ups, ensure_ascii=False)) \
   .replace("__HELPERS__", json.dumps(helpers)) \
   .replace("__SHOW__", json.dumps(show)) \
   .replace("__RENDER__", json.dumps(render)) \
   .replace("__HEAD__", json.dumps(head_iife))


def test_frontend_renders_in_jsdom():
    probe = subprocess.run(["node", "-e", "require('jsdom')"], capture_output=True)
    if probe.returncode:
        pytest.skip("本机无 jsdom")
    r = subprocess.run(["node", "-e", _js(BRANCH)], capture_output=True, text=True,
                       timeout=90, cwd=str(ROOT / "tests"))
    assert r.returncode == 0, r.stdout[-900:] + r.stderr[-900:]
    assert "JSDOM_UI_OK" in r.stdout


# ---------------------------------------------------------------- 6. 版本与契约

def test_version_still_unified():
    import harness
    from harness import office, tools
    assert harness.__version__ == VER
    assert (ROOT / "VERSION").read_text(encoding="utf-8").strip() == VER
    a = (ROOT / "app.py").read_text(encoding="utf-8")
    assert f'version="{VER}"' in a and f'"version": "{VER}"' in a
    assert len(tools.TOOLS) == 15
    assert "append" in office.ACTIONS
    assert "artifact" in (ROOT / "harness/db.py").read_text(encoding="utf-8")
