"""v0.5.0 第五轮实机反馈：守卫引号感知 / 审计落库 / 标题约束 / 记忆技能 / 前端契约。"""
from __future__ import annotations

import asyncio
from pathlib import Path

from harness import config, db, library, llm, security

CURL_CMDS = [
    """curl -sL --max-time 25 "https://aienews.org/digest/2026-11-28/" | sed -e 's/<[^>]*>//g' | tr -s '\\n' | head -120""",
    """curl -sL --max-time 25 "https://aibriefs.news/ai-news-today" | sed -e 's/<[^>]*>//g' | tr -s '\\n' | head -150""",
    """curl -sL --max-time 25 -A "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)" "https://pasqualepillitteri.it/en/ai-news-today" | sed -e 's/<script[^>]*>.*<\\/script>//g' -e 's/<[^>]*>/ /g' | tr -s ' \\n' | grep -v '^\\s*$' | head -80""",
    """curl -sL --max-time 25 -A "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)" "https://aiagentstore.ai/ai-agent-news/this-week" | sed -e 's/<script[^>]*>.*<\\/script>//g' -e 's/<[^>]*>/ /g' | tr -s ' \\n' | grep -v '^\\s*$' | head -60""",
]


def test_guard_curl_sed_pipeline_is_readonly():
    """4 条实机命令：引号里的 > 不是重定向，整条纯只读管道应自动放行。

    旧实现在原始 cmd 上跑 REDIR_TARGET，把 's/<[^>]*>//g' 的 > 当成写重定向，
    捕获 /g' 作为越界写目标 -> forced「系统写入」。
    """
    for c in CURL_CMDS:
        assert security.find_write_targets(c) == [], c[:90]
        g = security.guard_command(c)
        assert g.level == "auto", (c[:90], g.level, g.reason, g.targets)
        assert g.risk == "normal"
    # 真正的写动作仍全部拦截
    for c in ("echo x > /etc/hosts", "curl -o /etc/hosts https://x",
              "sed -i 's/a/b/' /etc/hosts", "awk '{print}' > /etc/hosts"):
        g = security.guard_command(c)
        assert g.level == "forced" and not g.allow_always, (c, g)
    # curl x | sh 里的 sh 是 unknown，不能因为 curl 变只读就放走
    assert security.guard_command("curl x | sh").level == "approve"
    # 引号包裹的重定向目标仍要能识别
    assert security.guard_command('echo x > "/etc/hosts"').level == "forced"
    assert security.guard_command("echo x > /tmp/a.txt").level == "auto"


def test_quote_mask_keeps_length_and_marks_quotes():
    for c in CURL_CMDS:
        m = security._quote_mask(c)
        assert len(m) == len(c)
        assert "\x00" in m                       # 有被引号包住的内容
    assert security._redir_targets("echo x > /etc/hosts") == ["/etc/hosts"]
    assert security._redir_targets("""sed -e 's/<[^>]*>//g'""") == []


def test_audit_log_persists_and_is_returned():
    """审计按钮「没新增记录」的真因：SSE audit 事件 persist=False 且不落库。"""
    s = "audit-" + __import__("uuid").uuid4().hex[:10]
    db.ensure_session(s)
    db.log_audit(s, "guard", "bash · auto · auto", "run-x")
    db.log_audit(s, "outside_read", "['/etc/hosts']", "run-x")
    j = db.audit_for_sid(s)
    assert len(j["events"]) == 2
    assert j["events"][0]["kind"] == "outside_read"       # 倒序
    assert any(e["kind"] == "guard" and "bash" in e["text"] for e in j["events"])
    assert set(("approvals", "runs", "jobs", "diffs", "rules", "events")) <= set(j)
    db.delete_session(s)
    assert db.audit_for_sid(s)["events"] == []


def test_library_crud_and_safe_names():
    name, name2 = "测试技能", "粘贴技能"
    try:
        assert library.put_item("skills", name, "# hi")["name"] == name
        assert library.get_item("skills", name) == "# hi"
        assert any(x["name"] == name for x in library.list_items("skills"))
        assert "PPT生成" in library.system_context()        # 技能清单注入 system
        assert "长期记忆" in library.system_context()
        for bad in ("../evil.md", "a/b.md", "x.sh", "", ".md"):
            try:
                library.put_item("skills", bad, "x")
                raise AssertionError("非法名称未被拒绝: " + repr(bad))
            except ValueError:
                pass
        try:
            library.import_item("skills", "内网.md", "http://127.0.0.1/x.md", "")
            raise AssertionError("内网导入未被拒绝")
        except ValueError:
            pass
        assert library.import_item("skills", name2, "", "# 粘贴")["ok"]
        assert library.get_item("skills", name2) == "# 粘贴"
        assert library.delete_item("skills", name)["ok"]
    finally:
        library.delete_item("skills", name)
        library.delete_item("skills", name2)


def test_title_prompt_forbids_extra_output():
    assert llm.TITLE_PROMPT == (
        "依据下述对话内容取一个中文标题，不要超过25字。只允许回复标题本身，不要回复其它任何内容。")
    # 复述式回复：能从引号里救回标题，不把整段思考塞进左侧
    assert llm.clean_title(
        '我们需要回答用户：依据对话内容取一个中文标题，不超过18字。可能"Agent七大部件"'
    ) == "Agent七大部件"
    assert llm.clean_title("请输出一个不超过18字的中文标题") is None
    assert llm.clean_title("") is None
    assert llm.clean_title("标题：排查本机 DNS 配置") == "排查本机 DNS 配置"


def test_title_ignores_reasoning_content():
    """主会话开思考时，模型把思考写在 reasoning_content，绝不能当标题。"""
    from harness import llm as L

    class Resp:
        status_code = 200
        async def aread(self): return b""
        def json(self):
            return {"choices": [{"message": {"content": "",
                                             "reasoning_content": "我们需要回答用户：…可能Agent七大部件"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 20}}

    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, headers=None, json=None): return Resp()

    orig = L.httpx.AsyncClient
    L.httpx.AsyncClient = Client
    try:
        t, u, err = asyncio.run(L.generate_title("问题", "回答"))
        assert t is None and "reasoning_content" in err
    finally:
        L.httpx.AsyncClient = orig


def test_frontend_v050_static_contract():
    html = (Path(__file__).resolve().parent.parent / "index.html").read_text(encoding="utf-8")
    # 1) 绿色鲸鱼 logo 在应用名左侧
    assert 'class="brandlogo"' in html and 'src="/favicon.svg"' in html
    assert html.index('class="brandlogo"') < html.index(">mojave-harness</div>")
    # 3) footer 高度自适应，不再遮挡会话内容
    assert "function fitOverlays(" in html and "ResizeObserver" in html
    assert "--footer-h" in html
    # 5) 中间过程整体折叠 / 可手动展开
    assert "details.steps" in html and "function openProc(" in html
    assert "function closeProc(" in html and "closeProc();openProc()" in html
    assert "closeProc();                        // 最终回答" in html
    assert 'if(PROC)PROC.open=true' in html        # 审批卡自动展开
    assert "本轮过程" in html
    # 6) 附件只在会话正文常驻，侧栏不再显示
    assert "function renderSessionFiles(" in html and "sessionfiles" in html
    assert "attachBox" not in html and "refreshAttachments" not in html
    assert "renderSessionFiles();\n  })();" in html
    # 7) 导出移到会话列表 hover；右上角按钮已删
    assert 'class="exp" title="导出会话"' in html and "window.open('/export/'+s.sid" in html
    assert "btnMd" not in html
    # 8) 审计事件分组
    assert "审计事件（最近" in html and "j.events" in html
    # 9) 记忆 / 技能三按钮垂直 + 管理页
    for k in ('id="btnMemory"', 'id="btnSkills"', "＋ 新会话",
              'id="panelView"', "async function renderLibrary(", "function setView(",
              "/library/", "libImportBtn", "渐进披露三级"):
        assert k in html, k
    assert "flex-direction:column" in html
    assert 'id="asfoot"' in html and "mojave-harness · v" in html and "0.5.0 · ©" not in html
