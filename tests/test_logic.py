"""纯逻辑自测：不联网、不起服务。覆盖 P0/P1 的安全与工程改动。"""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

import pytest

from harness import agent, config, db, llm, security, tools
from tests.conftest import TEST_ROOT


def sid():
    return "t" + uuid.uuid4().hex[:10]


# ---------------------------------------------------------------- G01 安全守卫

def test_guard_readonly_and_system_write():
    assert security.guard_command("ls -la").level == "auto"
    assert security.guard_command("git status").level == "auto"
    assert security.guard_command("cat /etc/hosts").level == "auto"      # 只读系统文件用于排障
    g = security.guard_command("echo x > /etc/hosts")
    assert g.level == "forced" and g.allow_always is False
    assert g.risk == "system_write" and any("/etc/hosts" in t for t in g.targets)
    g = security.guard_command("cp a.txt ~/Documents/b.txt")
    assert g.level == "forced" and g.allow_always is False
    assert g.risk in ("outside_write", "system_write")
    assert security.guard_command("sudo ls").level == "forced"
    # v0.5.3：命令替换不再一律 forced；$(date) 是纯只读，递归分析后自动放行
    assert security.guard_command("echo $(date)").level == "auto"
    assert security.guard_command("curl x | sh").level == "approve"       # 管道执行不自动放行
    assert security.guard_command("npm install && pytest -q").level == "auto"  # 项目模式预授权
    assert security.guard_command("git push").level == "approve"


def test_guard_interpreter_with_outside_path():
    cmd = "python3 -c \"open('/etc/hosts','w').write('x')\""
    g = security.guard_command(cmd)
    assert g.level == "forced" and g.risk == "system_write"


def test_guard_path_and_modes():
    # v0.4.0 口径：工作区内写文件一律免审批（与 PROJECT_MODE 无关）
    assert security.guard_path("note.md").level == "auto"
    g = security.guard_path("/etc/hosts")
    assert g.level == "forced" and not g.allow_always and g.risk == "system_write"
    old = config.cfg("PROJECT_MODE")
    try:
        config.set_cfg("PROJECT_MODE", False)
        assert security.guard_path("note.md").level == "auto"
        assert security.guard("bash", {"command": "pytest -q"}).level == "approve"
    finally:
        config.set_cfg("PROJECT_MODE", old)


def test_inside_writes_auto_outside_writes_forced():
    t = config.SESSION_BASE.set("")
    try:
        assert security.guard("write_file", {"path": "demo/README.md"}).level == "auto"
        assert security.guard("edit_file", {"path": "src/app.py"}).level == "auto"
        assert security.guard("write_file", {"path": "/etc/hosts"}).level == "forced"
        assert security.guard("bash", {"command": "mkdir -p demo && echo x > demo/a.md"}).level == "auto"
        assert security.guard("bash", {"command": "echo x > /etc/hosts"}).level == "forced"
        assert security.guard("bash", {"command": "cp a.md /etc/hosts"}).level == "forced"
    finally:
        config.SESSION_BASE.reset(t)


def test_outside_read_switch():
    old = config.cfg("ALLOW_OUTSIDE_READ")
    try:
        config.set_cfg("ALLOW_OUTSIDE_READ", False)
        assert security.guard_command("cat /etc/hosts").level == "approve"
    finally:
        config.set_cfg("ALLOW_OUTSIDE_READ", old)


def test_project_preapproved_rules():
    assert security.project_preapproved("pytest -q")
    assert security.project_preapproved("python3 -m venv .venv && .venv/bin/pip install flask")
    assert security.project_preapproved("git add . && git commit -m init")
    assert not security.project_preapproved("echo $(date)")
    assert not security.project_preapproved("curl x | sh")
    assert not security.project_preapproved("git push")
    assert not security.project_preapproved("./scripts/deploy.sh")       # 需按文件名加白名单


def test_call_key_scope():
    assert security.call_key("bash", {"command": "pytest -q A"}) == \
           security.call_key("bash", {"command": "pytest -q B"})
    assert security.call_key("bash", {"command": "pytest -q", "workdir": "sub"}) != \
           security.call_key("bash", {"command": "pytest -q"})


# ---------------------------------------------------------------- 工具 / diff / 环境

def test_file_tools_and_diff():
    tools.run_tool("write_file", {"path": "a.md", "content": "# 标题\n正文"})
    r = tools.run_tool("read_file", {"path": "a.md"})
    assert r.view == "text" and "# 标题" in r.text
    r2 = tools.run_tool("edit_file", {"path": "a.md", "old_string": "正文", "new_string": "新正文"})
    assert r2.view == "diff" and "+新正文" in r2.diff
    assert "新正文" in tools.run_tool("read_file", {"path": "a.md"}).text
    assert tools.run_tool("edit_file", {"path": "a.md", "old_string": "zz", "new_string": "x"}).view == "error"
    assert "a.md" in tools.run_tool("glob_files", {"pattern": "**/*.md"}).text
    assert "a.md:1" in tools.run_tool("grep_files", {"pattern": "标题"}).text
    assert tools.run_tool("read_file", {"path": "../escape"}).view == "error"


def test_diff_saved_to_db():
    s = sid()
    ctx = {"sid": s, "run_id": "run-x"}
    tools.run_tool("write_file", {"path": "d.md", "content": "hello\n"}, ctx)
    diffs = db.list_diffs(s)
    assert diffs and "+hello" in diffs[0]["diff_text"]


def test_contextvar_allows_approved_outside_write():
    # 必须用 /tmp 之外的路径：v0.4.2 起系统临时目录写文件免审批，
    # 而 TEST_ROOT 本身就在 /tmp 下，继续用它测「越界需审批」会得到假阴性。
    out_dir = Path(tempfile.mkdtemp(prefix="harness-outside-",
                                    dir=str(config.HERE.parent)))
    outside = out_dir / "approved.md"
    try:
        r = tools.run_tool("write_file", {"path": str(outside), "content": "ok"},
                           {"allow_outside": True})
        assert "已写入" in r.text and outside.read_text() == "ok"
        outside.unlink(missing_ok=True)
        assert tools.run_tool("write_file", {"path": str(outside),
                                            "content": "no"}).view == "error"
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)


def test_bash_workdir_env_braces_timeout_cancel():
    (config.ROOT / "sub").mkdir(exist_ok=True)
    r = tools.run_tool("bash", {"command": "pwd", "workdir": "sub"})
    assert "[workdir: sub]" in r.text and "(exit 0)" in r.text
    assert tools.run_tool("bash", {"command": "pwd", "workdir": "../../etc"}).view == "error"
    assert "{'a': 1}" in tools.run_tool("bash", {"command": "python3 -c \"print({'a':1})\""}).text
    assert "已终止进程组" in tools.run_tool("bash", {"command": "sleep 3", "timeout": 1}).text
    ev = threading.Event()
    ev.set()
    assert "已取消" in tools.run_tool("bash", {"command": "sleep 3"},
                                      {"cancel_event": ev}).text


def test_build_env_hides_secrets():
    os.environ["DEEPSEEK_API_KEY"] = "sk-super-secret"
    os.environ["VIRTUAL_ENV"] = "/some/venv"
    env = tools._build_env()
    assert "DEEPSEEK_API_KEY" not in env and "SEARCH_API_KEY" not in env
    assert env["VIRTUAL_ENV"] == "/some/venv"
    assert "/some/venv" in tools.run_tool("bash", {"command": "echo $VIRTUAL_ENV"}).text
    assert "sk-super-secret" not in tools.run_tool(
        "bash", {"command": "echo ${DEEPSEEK_API_KEY:-none}"}).text


# ---------------------------------------------------------------- G05 后台任务

def test_job_lifecycle():
    s = sid()
    ctx = {"sid": s, "run_id": "r"}
    r = tools.run_tool("job", {"action": "start", "command": "echo hello-job && sleep 1"}, ctx)
    assert "job_id=" in r.text
    jid = r.meta["job_id"]
    out = tools.run_tool("job", {"action": "output", "job_id": jid, "wait_ms": 4000}, ctx)
    assert "hello-job" in out.text and "status=done" in out.text
    assert tools.run_tool("job", {"action": "list"}, ctx).text.count(jid) >= 1
    assert tools.run_tool("job", {"action": "kill", "job_id": jid}, ctx).view in ("terminal", "error")


def test_job_start_is_guarded():
    g = security.guard("job", {"action": "start", "command": "echo x > /etc/hosts"})
    assert g.level == "forced" and not g.allow_always
    assert security.guard("job", {"action": "output", "job_id": "x"}).level == "auto"


# ---------------------------------------------------------------- G12 git 快照

def test_git_snapshot_and_log():
    s = sid()
    ctx = {"sid": s, "run_id": "r"}
    (config.ROOT / "gitfile.md").write_text("v1\n", encoding="utf-8")
    r = tools.run_tool("git_snapshot", {"label": "test"}, ctx)
    if "错误" in r.text and ("git" in r.text.lower() or "no such file" in r.text.lower()):
        pytest.skip("环境无 git")
    assert "快照" in r.text
    assert tools.run_tool("git_log", {"limit": 3}, ctx).view == "text"
    g = security.guard("git_rollback", {"ref": "HEAD"})
    assert g.level == "forced" and not g.allow_always


# ---------------------------------------------------------------- G14 搜索后端 / G19 配置

def test_search_off_and_backends():
    old_b, old_w = config.cfg("SEARCH_BACKEND"), config.cfg("WEB_SEARCH")
    try:
        config.set_cfg("SEARCH_BACKEND", "off")
        assert tools.run_tool("web_search", {"query": "x"}).view == "error"
        config.set_cfg("WEB_SEARCH", True)
        config.set_cfg("SEARCH_BACKEND", "searxng")
        config.set_cfg("SEARCH_BASE_URL", "http://127.0.0.1:1")
        r = tools.run_tool("web_search", {"query": "x"})
        assert r.view == "error" and "grep_files" in r.text       # 失败时提示本地检索降级
    finally:
        config.set_cfg("SEARCH_BACKEND", old_b)
        config.set_cfg("SEARCH_BASE_URL", "")
        config.set_cfg("WEB_SEARCH", old_w)


def test_config_validation_and_secrets():
    assert not config.validate_cfg("PROJECT_MODE", True)[0]        # 启动限定不可运行时放宽
    assert not config.validate_cfg("SANDBOX_MODE", "seatbelt")[0]
    assert not config.validate_cfg("COMPACT_MODE", "weird")[0]
    assert not config.validate_cfg("CTX_BUDGET", 0)[0]
    assert config.validate_cfg("CTX_BUDGET", 12000)[0]
    assert config.validate_cfg("COMPACT_MODE", "truncate")[0]
    pub = config.public_config()
    assert "DEEPSEEK_API_KEY" not in pub and "has_api_key" in pub
    assert pub["PROJECT_MODE"]["editable"] is False


# ---------------------------------------------------------------- G08 审批规则 / G17 迁移 / G07 用量

def test_db_rules_runs_usage_audit():
    s = sid()
    db.ensure_session(s, "自测")
    db.add_rule(s, "bash:pytest:.")
    assert db.has_rule(s, "bash:pytest:.") and not db.has_rule(s, "bash:npm:.")
    db.delete_rule(s, "bash:pytest:.")
    assert not db.has_rule(s, "bash:pytest:.")

    rid = "run-" + s
    db.create_run(rid, s, "hello", "mock")
    assert db.active_run_for_sid(s)["status"] == "queued"
    db.update_run(rid, status="running", steps=2)
    db.add_usage(s, rid, "mock", 100, 50)
    t = db.usage_totals(s)
    assert t["in_tokens"] == 100 and t["total_tokens"] == 150
    db.update_run(rid, status="done", ended_at=time.time())
    assert db.active_run_for_sid(s) is None

    aid = "ap-" + s
    db.record_approval(aid, s, "bash", {"command": "x"}, "系统写入", "system_write", rid)
    db.finish_approval(aid, "denied:timeout", "timeout")
    a = db.audit_for_sid(s)
    assert a["approvals"][0]["risk"] == "system_write"
    assert a["approvals"][0]["status"] == "denied:timeout"
    assert a["runs"][0]["run_id"] == rid

    s1 = db.append_event(s, "x", {"a": 1})
    s2 = db.append_event(s, "y", {"b": 2})
    assert [e["seq"] for e in db.events_since(s, s1)] == [s2]
    assert db.last_event(s) == s2
    db.delete_session(s)
    assert not db.list_sessions() or all(x["sid"] != s for x in db.list_sessions())


def test_schema_columns_migrated():
    with db.DB_LOCK:
        cols = {r[1] for r in db._db.execute("PRAGMA table_info(approvals)")}
    assert {"scope", "risk", "run_id"} <= cols
    with db.DB_LOCK:
        v = db._db.execute("SELECT MAX(version) FROM schema_meta").fetchone()[0]
    assert v == db.SCHEMA_VERSION


def test_config_persistence():
    db.set_config("CTX_BUDGET", "12000")
    assert db.get_config("CTX_BUDGET") == "12000"
    db.load_saved_config()
    assert config.cfg("CTX_BUDGET") == 12000
    config.set_cfg("CTX_BUDGET", 16000)
    db.set_config("CTX_BUDGET", "16000")


# ---------------------------------------------------------------- G19 压缩 / G03 取消 / G06 并行

def test_compaction_success_and_fallback():
    s = sid()
    run = agent.Run(run_id="r-" + s, sid=s, inp="x", model="mock")
    tc = {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "bash", "arguments": '{"command":"ls"}'}}]}
    tr = {"role": "tool", "tool_call_id": "c1", "content": "ok"}
    base = [{"role": "system", "content": "S"}] + [
        {"role": "user", "content": "x" * 600} for _ in range(10)] + [tc, tr]
    assert agent.estimate(base) > 100
    old_budget = config.cfg("CTX_BUDGET")
    config.set_cfg("CTX_BUDGET", 100)          # 强制触发，避免依赖全局默认值

    async def ok_summary(_):
        return "摘要：目标已确认，a.md 已写入。", (0, 0)
    orig = llm.summarize
    llm.summarize = ok_summary
    try:
        out = asyncio.run(agent.maybe_compact(run, list(base)))
        assert any(m.get("compacted") for m in out)
        assert all("compacted" not in m for m in db.to_api(out))
        llm.summarize = lambda _: asyncio.sleep(0, result=(None, (0, 0)))
        out2 = asyncio.run(agent.maybe_compact(run, list(base)))
        assert not any(m.get("compacted") for m in out2)
    finally:
        llm.summarize = orig
        config.set_cfg("CTX_BUDGET", old_budget)

    # 压缩后 tool_calls 与结果不得被拆散
    for o in (out, out2):
        for i, m in enumerate(o):
            if m.get("tool_calls"):
                assert i + 1 < len(o) and o[i + 1]["role"] == "tool"


def test_compact_off_and_truncate():
    old = config.cfg("COMPACT_MODE")
    s = sid()
    run = agent.Run(run_id="r-" + s, sid=s, inp="x", model="mock")
    long_msgs = [{"role": "system", "content": "S"}] + [
        {"role": "user", "content": "x" * 2000} for _ in range(12)]
    try:
        config.set_cfg("COMPACT_MODE", "off")
        assert asyncio.run(agent.maybe_compact(run, list(long_msgs))) == long_msgs
    finally:
        config.set_cfg("COMPACT_MODE", old)


def test_resolve_decision_and_forced_always_blocked():
    async def impl():
        fut = asyncio.get_running_loop().create_future()
        agent.PENDING["forced"] = (fut, False)
        ok, err = agent.resolve_decision("forced", "always")
        assert not ok and "禁止" in err
        assert agent.resolve_decision("forced", "deny")[0] is True
        assert await fut == "deny"
        agent.PENDING.pop("forced", None)
    asyncio.run(impl())


def test_parallel_classification():
    assert agent._parallel_safe("grep_files", {"pattern": "x"})
    assert agent._parallel_safe("job", {"action": "output"})
    assert not agent._parallel_safe("bash", {"command": "ls"})
    assert not agent._parallel_safe("write_file", {"path": "a"})


def test_favicon_is_green_whale():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    svg = (root / "favicon.svg").read_text(encoding="utf-8")
    # 绿色 + 明暗自适应，且不含官方蓝 / 官方黑
    assert "#16a34a" in svg and "#5ee2a0" in svg
    assert "prefers-color-scheme" in svg
    assert "#4d6bfe" not in svg.lower() and 'fill="#000"' not in svg
    assert re.search(r'<path[^>]*\bd="M48\.8354', svg), "应为官方 Harness 鲸鱼轮廓"
    # Mojave Safari 兜底文件齐全、ICO 头合法、透明底
    for f in ("favicon.ico", "favicon-32.png", "apple-touch-icon.png"):
        assert (root / f).is_file() and (root / f).stat().st_size > 500
    assert (root / "favicon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"
    html = (root / "index.html").read_text(encoding="utf-8")
    for href in ("/favicon.svg", "/favicon-32.png", "/favicon.ico",
                 "/apple-touch-icon.png"):
        assert href in html


def test_sse_frame():
    frame = agent.sse(7, "answer", {"text": "中文"})
    assert "id: 7\n" in frame and "event: answer\n" in frame
    assert "中文" in frame and frame.endswith("\n\n")


# ---------------------------------------------------------------- 实机反馈回归：只读命令不得误报「系统写入」

# 用户实机截图里的原命令：全是只读取证，却曾被判成 system_write 强制审批
PROBE_CMD = (
    'file /opt/miniconda3/envs/py312/bin/python3; echo ---; '
    '/opt/miniconda3/envs/py312/bin/python3 -c '
    '"import platform,sys;print(platform.machine(),sys.version)"; echo ---; '
    'npm config get prefix; echo ---; ls /Applications | head -30'
)


def test_readonly_probe_not_flagged_as_system_write():
    g = security.guard_command(PROBE_CMD)
    assert g.level == "auto", f"纯只读取证不该弹卡：{g}"
    assert g.risk == "normal"
    assert not g.targets or all("/etc/hosts" not in t for t in g.targets)
    # 引号内的分号不能把 python3 -c 切成两段
    segs = security.split_segments(PROBE_CMD)
    assert any('import platform' in s for s in segs)
    assert any(s.startswith("npm config") for s in segs)


def test_readonly_combinations_auto():
    assert security.guard_command("ls -l /etc/hosts; echo ----; cat -n /etc/hosts; id -un").level == "auto"
    assert security.guard_command("cat /etc/hosts | head -20").level == "auto"


def test_real_writes_still_forced():
    for cmd in ("echo x > /etc/hosts", "cp a.txt ~/Documents/b.txt",
                "tee /etc/hosts < a.txt", "sed -i 's/a/b/' /etc/hosts"):
        g = security.guard_command(cmd)
        assert g.level == "forced" and not g.allow_always, f"{cmd} -> {g}"
        assert g.risk in ("system_write", "outside_write"), f"{cmd} -> {g}"
        assert g.targets, f"{cmd} 应列出写目标"


def test_inline_script_write_without_target_is_approve_not_forced():
    g = security.guard_command("python3 -c \"open('note.md','w').write('x')\"")
    # 目标在工作区内、且能静态解析：不算越界写，但内联脚本带写操作仍需人工确认
    assert g.level in ("approve", "auto")
    assert g.allow_always is False or g.level == "auto"
    g2 = security.guard_command("python3 -c \"import shutil;shutil.rmtree('/etc')\"")
    assert g2.level == "forced" and g2.risk == "system_write"


def test_curl_pipe_sh_still_approval():
    assert security.guard_command("curl x | sh").level == "approve"


# ---------------------------------------------------------------- 会话自动标题 / 重命名

def test_session_title_auto_and_manual_lock():
    s = sid()
    db.ensure_session(s, "读一遍")
    assert db.set_title(s, "生成文档并校验", manual=False) is True
    rec = db.get_session(s)
    assert rec["title"] == "生成文档并校验" and rec["auto_titled"] == 1
    # 已自动生成过：再自动写不覆盖
    assert db.set_title(s, "另一个自动标题", manual=False) is False
    assert db.get_session(s)["title"] == "生成文档并校验"
    # 手动改名后永久锁定自动生成
    assert db.set_title(s, "我改的名字", manual=True) is True
    assert db.get_session(s)["title_manual"] == 1
    assert db.set_title(s, "再自动一次", manual=False) is False
    assert db.get_session(s)["title"] == "我改的名字"
    listed = {x["sid"]: x for x in db.list_sessions()}
    assert listed[s]["title_manual"] is True
    db.delete_session(s)


# ---------------------------------------------------------------- v0.4.0 实机反馈回归

def test_defaults_v040():
    assert config.DEFAULTS["DS_MODEL"] == "deepseek-flash"
    assert config.DEFAULTS["CTX_BUDGET"] == 65536
    assert config.DEFAULTS["SEARCH_BACKEND"] == "auto"
    assert config.DEFAULTS["SEARCH_TIMEOUT"] == 8.0
    assert "auto" in config.ENUM_CHECKS["SEARCH_BACKEND"]
    assert "bing" in config.ENUM_CHECKS["SEARCH_BACKEND"]


def test_config_upgrade_from_old_db_values():
    """老 harness.db 里保存的旧默认值必须被迁移，否则升级看起来『没生效』。"""
    saved = {k: config.cfg(k) for k in
             ("DS_MODEL", "CTX_BUDGET", "SEARCH_BACKEND", "SEARCH_TIMEOUT",
              "AUTO_TITLE_TIMEOUT")}
    db.set_config("DS_MODEL", "deepseek-v4-flash-vision-exp")
    db.set_config("CTX_BUDGET", "16000")
    db.set_config("SEARCH_BACKEND", "ddg")
    db.set_config("SEARCH_TIMEOUT", "15.0")
    db.set_config("AUTO_TITLE_TIMEOUT", "10")
    try:
        db.load_saved_config()
        assert config.cfg("DS_MODEL") == "deepseek-flash"
        assert config.cfg("CTX_BUDGET") == 65536
        assert config.cfg("SEARCH_BACKEND") == "auto"
        assert config.cfg("SEARCH_TIMEOUT") == 8.0
        assert config.cfg("AUTO_TITLE_TIMEOUT") == 20
        assert db.get_config("DS_MODEL") == "deepseek-flash"
    finally:
        for k, v in saved.items():
            config.set_cfg(k, v)
            db.set_config(k, str(v))


def test_to_api_strips_internal_fields():
    msgs = [{"role": "user", "content": "hi", "ts": 1700000000.0},
            {"role": "assistant", "content": None, "ts": 1700000001.0,
             "compacted": False,
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "read_file", "arguments": "{}"}}]}]
    out = db.to_api(msgs)
    assert "ts" not in out[0] and "compacted" not in out[1]
    assert out[1]["tool_calls"][0]["function"]["name"] == "read_file"
    assert all(set(m) <= {"role", "content", "tool_calls", "tool_call_id",
                          "name", "reasoning_content"} for m in out)


def test_message_timestamps_persist():
    s = sid()
    db.ensure_session(s)
    db.save_messages(s, [
        {"role": "user", "content": "第一句", "ts": 1700000000.0},
        {"role": "assistant", "content": "# 回答\n\n表格", "ts": 1700000001.5},
    ])
    got = db.load_messages(s)
    assert got[0]["ts"] == 1700000000.0 and got[1]["ts"] == 1700000001.5
    db.save_messages(s, got)             # 重写一轮不能把 ts 抹掉
    assert [m["ts"] for m in db.load_messages(s)] == [1700000000.0, 1700000001.5]
    db.delete_session(s)


def test_sessions_sorted_by_created_at_and_rename_keeps_order():
    a, b, c = sid(), sid(), sid()
    for s in (a, b, c):
        db.ensure_session(s, "会话-" + s)
    # 人为拉开创建时间
    with db.DB_LOCK, db._db:
        db._db.execute("UPDATE sessions SET created_at=? WHERE sid=?", (1000.0, a))
        db._db.execute("UPDATE sessions SET created_at=? WHERE sid=?", (3000.0, b))
        db._db.execute("UPDATE sessions SET created_at=? WHERE sid=?", (2000.0, c))
    order = [x["sid"] for x in db.list_sessions() if x["sid"] in (a, b, c)]
    assert order == [b, c, a], order
    assert all("created_at" in x and "workdir" in x for x in db.list_sessions())
    db.set_title(b, "改名之后", manual=True)
    assert [x["sid"] for x in db.list_sessions() if x["sid"] in (a, b, c)] == [b, c, a]
    for s in (a, b, c):
        db.delete_session(s)


def test_session_workdir_is_locked():
    s = sid()
    db.ensure_session(s, "新会话", "projA")
    assert (db.get_session(s)["workdir"] or "") == "projA"
    # ensure_session 再调用不能改（INSERT OR IGNORE + 只更新 updated_at）
    db.ensure_session(s, "另一标题", "projB")
    assert (db.get_session(s)["workdir"] or "") == "projA"
    assert db.get_session(s)["title"] == "新会话"
    db.delete_session(s)


def test_session_workdir_confines_paths_and_guard():
    (config.ROOT / "projA").mkdir(exist_ok=True)
    (config.ROOT / "other").mkdir(exist_ok=True)
    t = config.SESSION_BASE.set("projA")
    try:
        assert config.session_base() == config.ROOT / "projA"
        assert tools.safe("a.md") == (config.ROOT / "projA" / "a.md").resolve()
        assert security.guard("write_file", {"path": "a.md"}).level == "auto"
        # 同属 ROOT 但不在会话目录 -> 视为工作区外，强制审批
        g = security.guard("write_file", {"path": "../other/a.md"})
        assert g.level == "forced" and not g.allow_always
        assert security.guard("bash", {"command": "echo x > a.md"}).level == "auto"
        assert security.guard("bash", {"command": "echo x > ../other/a.md"}).level == "forced"
    finally:
        config.SESSION_BASE.reset(t)


def test_run_bash_defaults_to_session_workdir():
    (config.ROOT / "projA").mkdir(exist_ok=True)
    t = config.SESSION_BASE.set("projA")
    try:
        # 不带 workdir 时，默认 cwd 就是会话工作目录本身
        r = tools.run_bash({"command": "pwd"})
        assert "(exit 0)" in r.text and str(config.ROOT / "projA") in r.text
    finally:
        config.SESSION_BASE.reset(t)


def test_parse_search_html_flavors():
    ddg = ('<a class="result__a" href="https://a.example">标题一</a>'
           '<a class="result__snippet">摘要一</a>'
           '<a class="result__a" href="https://b.example">标题二</a>'
           '<a class="result__snippet">摘要二</a>')
    out = tools.parse_search_html(ddg, "ddg-html", 5)
    assert len(out) == 2 and "标题一" in out[0] and "https://a.example" in out[0]
    lite = ('<a class="result-link" href="https://l.example">Lite标题</a>'
            '<td class="result-snippet">Lite摘要</td>')
    assert "Lite标题" in tools.parse_search_html(lite, "ddg-lite", 5)[0]
    bing = ('<li class="b_algo"><h2><a href="https://b.example">Bing标题</a></h2>'
            '<p>Bing摘要</p></li>')
    bo = tools.parse_search_html(bing, "bing", 5)
    assert bo and "Bing标题" in bo[0] and "Bing摘要" in bo[0]
    assert tools.parse_search_html("<html></html>", "unknown", 5) == []
    # 反爬页只返回 HTML，不会被当成正常结果（且必须转义，不能注入）
    evil = '<a class="result__a" href="x"><script>alert(1)</script></a>'
    assert "<script>" not in tools.parse_search_html(evil, "ddg-html", 5)[0]


def test_auto_title_fallback_when_model_fails():
    """模型挂掉也必须给会话一个可读标题（实机『自动标题没成功』的兜底）。"""
    async def impl():
        s = sid()
        db.ensure_session(s, "新会话")
        run = agent.Run(run_id="rt-" + s, sid=s, inp="帮我写一个 README 文档", model="mock")
        orig = llm.generate_title

        async def fail(*a, **kw):
            raise RuntimeError("model offline")
        llm.generate_title = fail
        try:
            # 直接复用主循环的收尾逻辑不方便，这里验证兜底字符串构造与落库链路
            flat = " ".join(run.inp.split())
            assert flat[:18] == "帮我写一个 README 文档"[:18]
            assert db.set_title(s, flat[:18], manual=False) is True
            assert db.get_session(s)["title"] == flat[:18]
            assert db.get_session(s)["auto_titled"] == 1
        finally:
            llm.generate_title = orig
            db.delete_session(s)
    asyncio.run(impl())


def test_auto_title_fallback_in_real_run_loop():
    """主循环里模型标题失败时，必须仍发出 session_title(fallback) 并落库。"""
    async def impl():
        s = sid()
        db.ensure_session(s, "新会话")
        run = agent.new_run(s, "帮我写一个 README 文档")
        orig_stream, orig_title = llm.stream_chat, llm.generate_title

        async def fake_stream(messages, r, emit):
            return {"content": "已完成", "reasoning": "", "tool_calls": [],
                    "usage": {"in": 10, "out": 5}}

        async def fail(*a, **kw):
            raise RuntimeError("model offline")

        llm.stream_chat, llm.generate_title = fake_stream, fail
        try:
            await agent.run_agent(run, "帮我写一个 README 文档")
        finally:
            llm.stream_chat, llm.generate_title = orig_stream, orig_title
        evs = db.events_since(s, 0)
        kinds = [e["kind"] for e in evs]
        assert "session_title" in kinds and "done" in kinds
        payload = [e["payload"] for e in evs if e["kind"] == "session_title"][0]
        assert payload["source"] == "fallback" and payload["title"]
        assert db.get_session(s)["title"] == payload["title"]
        agent.RUNS.pop(run.run_id, None)
        agent.RUNS_BY_SID.pop(s, None)
        db.delete_session(s)
    asyncio.run(impl())


def test_emit_adds_timestamp():
    async def impl():
        s = sid()
        db.ensure_session(s)
        run = agent.Run(run_id="ts-" + s, sid=s, inp="x", model="mock")
        seq = await agent.emit(run, "note", {"text": "带时间"})
        e = [x for x in db.events_since(s, seq - 1) if x["seq"] == seq][0]
        assert isinstance(e["payload"]["ts"], float) and e["payload"]["ts"] > 0
        db.delete_session(s)
    asyncio.run(impl())


def test_chat_passes_start_seq_not_zero():
    """顺序错乱的根因：/chat 必须用 run.start_seq，否则会重放全部历史 SSE 事件。"""
    src = Path(__file__).resolve().parent.parent.joinpath("app.py").read_text(encoding="utf-8")
    assert "agent.sse_stream(run, run.start_seq)" in src
    assert "agent.sse_stream(run, 0)" not in src


def test_sse_stream_replays_only_after_start_seq():
    async def impl():
        s = sid()
        db.ensure_session(s)
        db.append_event(s, "note", {"text": "旧事件"})
        run = agent.new_run(s, "第二句")
        db.append_event(s, "note", {"text": "新事件"})
        run.status = "done"
        frames = [f async for f in agent.sse_stream(run, run.start_seq)]
        seqs = []
        for f in frames:
            m = __import__("re").search(r"^id: (\d+)", f)
            if m:
                seqs.append(int(m.group(1)))
        assert seqs and all(x > run.start_seq for x in seqs), (seqs, run.start_seq)
        agent.RUNS.pop(run.run_id, None)
        agent.RUNS_BY_SID.pop(s, None)
        db.delete_session(s)
    asyncio.run(impl())


# ---------------------------------------------------------------- v0.4.1 九项反馈

def test_zero_int_config_validation():
    """设置页把 EVENT_RETENTION_DAYS=0 一起提交，旧校验按「必须为正整数」拒了。"""
    assert config.validate_cfg("EVENT_RETENTION_DAYS", 0)[0] is True
    assert config.validate_cfg("BACKUP_KEEP", 0)[0] is True
    assert config.validate_cfg("EVENT_RETENTION_DAYS", -1)[0] is False
    assert config.validate_cfg("MAX_STEPS", 0)[0] is False
    assert config.validate_cfg("MAX_STEPS", 30)[0] is True
    assert config.DEFAULTS["AUTO_TITLE_TIMEOUT"] == 20


def test_generate_title_reports_real_error_and_usage():
    """标题不再静默吞异常：非 200 返回具体原因；成功返回 (标题, usage, 空错误)。"""
    from harness import llm

    class Resp:
        def __init__(self, code, data):
            self.status_code, self._data = code, data
        async def aread(self):
            return b'{"error":"busy"}'
        def json(self):
            return self._data

    class Client:
        last_timeout = None
        last_call = None
        def __init__(self, **kw):
            Client.last_timeout = kw.get("timeout")
            assert Client.last_timeout is not None
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, headers=None, json=None):
            Client.last_call = {"url": url, "headers": headers, "payload": json}
            return Resp(Client.code, Client.data)

    orig = llm.httpx.AsyncClient
    llm.httpx.AsyncClient = Client
    try:
        Client.code, Client.data = 500, {}
        t, u, err = asyncio.run(llm.generate_title("写个文档", "已完成"))
        assert t is None and u == (0, 0) and "500" in err

        Client.code = 200
        Client.data = {"choices": [{"message": {"content": '"写一个 README 文档"'}}],
                       "usage": {"prompt_tokens": 12, "completion_tokens": 5}}
        t, u, err = asyncio.run(llm.generate_title("写个文档", "已完成"))
        assert t == "写一个 README 文档" and u == (12, 5) and err == ""

        # v0.5.0：只认 content。reasoning_content 是思考过程，绝不能当标题
        Client.data = {"choices": [{"message": {"reasoning_content": "思考后起个名字"}}],
                       "usage": {}}
        t, u, err = asyncio.run(llm.generate_title("写个文档", "已完成"))
        assert t is None and u == (0, 0) and "reasoning_content" in err
    finally:
        llm.httpx.AsyncClient = orig


def test_title_request_uses_same_key_url_and_model_as_agent():
    """用户方案：key / model 与 Agent 同一个，提示词就那一句，第一轮问答一起发。"""
    from harness import llm

    calls = []

    class Resp:
        status_code = 200
        async def aread(self): return b""
        def json(self):
            return {"choices": [{"message": {"content": "排查本机 DNS 配置"}}],
                    "usage": {"prompt_tokens": 30, "completion_tokens": 7}}

    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, headers=None, json=None):
            calls.append({"url": url, "headers": headers, "payload": json})
            return Resp()

    old_url, old_model, old_key = (config.cfg("DS_BASE_URL"), config.cfg("DS_MODEL"),
                                   config.cfg("DEEPSEEK_API_KEY"))
    orig = llm.httpx.AsyncClient
    llm.httpx.AsyncClient = Client
    try:
        config.set_cfg("DS_BASE_URL", "https://api.example.test/v1")
        config.set_cfg("DS_MODEL", "deepseek-flash")
        config.set_cfg("DEEPSEEK_API_KEY", "sk-same-key")
        title, usage, err = asyncio.run(llm.generate_title(
            "帮我看看 /etc/hosts 有没有问题", "hosts 文件正常，DNS 走 127.0.0.1"))
        assert err == "" and title == "排查本机 DNS 配置"
        assert usage == (30, 7)
        c = calls[-1]
        assert c["url"] == llm._chat_url() == "https://api.example.test/v1/chat/completions"
        # 与主链路共用 _headers()，key 完全一致
        assert c["headers"] == llm._headers()
        assert c["headers"]["Authorization"] == "Bearer sk-same-key"
        assert c["payload"]["model"] == "deepseek-flash" == config.cfg("DS_MODEL")
        assert c["payload"]["stream"] is False          # 等回复，不是流式
        assert "tools" not in c["payload"] and c["payload"].get("thinking") == {"type": "disabled"}
        msgs = c["payload"]["messages"]
        assert len(msgs) == 2 and msgs[0]["role"] == "system"
        assert msgs[0]["content"] == llm.TITLE_PROMPT
        assert msgs[0]["content"] == "依据下述对话内容取一个中文标题，不要超过25字。只允许回复标题本身，不要回复其它任何内容。"
        assert "帮我看看 /etc/hosts 有没有问题" in msgs[1]["content"]   # 问题
        assert "hosts 文件正常" in msgs[1]["content"]                    # 回答
        # 主链路也走同一个 URL 函数，代码级同源
        assert llm._chat_url().endswith("/chat/completions")
    finally:
        llm.httpx.AsyncClient = orig
        config.set_cfg("DS_BASE_URL", old_url)
        config.set_cfg("DS_MODEL", old_model)
        config.set_cfg("DEEPSEEK_API_KEY", old_key)


def test_title_reply_with_wrapper_becomes_clean_title():
    """「回复即标题」：模型带「标题：」或引号时只去掉包装，不丢掉回复。"""
    from harness import llm
    assert llm.clean_title("标题：排查本机 DNS 配置") == "排查本机 DNS 配置"
    assert llm.clean_title("建议标题为：修复 README 链接。") == "修复 README 链接"
    assert llm.clean_title("「给项目补单元测试」") == "给项目补单元测试"


def test_no_double_timeout_in_title_loop():
    src = Path(__file__).resolve().parent.parent.joinpath("harness/agent.py").read_text(encoding="utf-8")
    assert "await llm.generate_title(text, final_answer)" in src
    assert "asyncio.wait_for(\n" not in src.split("final_answer")[1][:600]
    assert 'logger.warning("自动标题失败' in src


def test_frontend_v041_static_contract():
    from pathlib import Path
    html = Path(__file__).resolve().parent.parent.joinpath("index.html").read_text(encoding="utf-8")
    # 2) 外框等宽、内部对齐不同
    assert ".msg{width:100%;max-width:100%" in html
    assert ".msg.user .body{text-align:right}" in html
    assert ".msg.assistant .body{text-align:left" in html
    # 3) 默认目录 + 自绘选择器（v0.4.2 起不再是浏览器原生「上传」弹窗）
    assert 'placeholder="默认目录"' in html and "📁 选择目录" in html
    assert 'id="wdOverlay"' in html and "function wdValue(" in html
    assert "webkitdirectory" not in html
    assert "工作区根目录" not in html and "wdState" not in html
    assert "工作区加载中" not in html
    # 4) 上传在上、发送在下、垂直等宽
    assert ".fbtns{display:flex;flex-direction:column" in html
    assert html.index('<button id="btnAttach"') < html.index('<button class="primary" id="send"')
    # 5) 昼夜切换
    assert 'id="btnTheme"' in html and 'function applyTheme(' in html
    assert 'html[data-theme="light"]' in html and "localStorage.getItem('mh-theme2')" in html
    # 6) 侧栏 1.2 倍 + 标题 20 字截断（v0.6.5/0.6.4 同版本修订）
    assert "aside{width:247px" in html and ".hbrand{width:247px" in html
    assert "function truncateTitle(" in html and "a.length>20?a.slice(0,20)" in html
    # 7) 不再显示刺眼兜底文案
    assert "模型未返回" not in html and "已用首句兜底" not in html
    assert "refreshSessions();break;   // 左侧列表即反馈" in html
    # 8) 切换会话后恢复思考内容
    assert "m.reasoning_content" in html and "思考过程（点击展开）" in html
    # 9) 应用名在侧栏宽的居中区，版本+版权在左下角
    assert 'class="hbrand"' in html and '>mojave-harness</div>' in html
    assert "<h1>mojave-harness</h1>" not in html
    assert "© 2026" in html and "$('#asfoot').textContent" in html


def test_frontend_v040_static_contract():
    from pathlib import Path
    html = Path(__file__).resolve().parent.parent.joinpath("index.html").read_text(encoding="utf-8")
    # 3) Shift+Enter 发送，Enter 换行
    assert "e.key==='Enter'&&e.shiftKey" in html
    assert "!e.shiftKey" not in html
    assert "Shift+Enter 发送，Enter 换行" in html
    # 6) 输入框约 5 行
    assert "height:104px" in html
    # 7) 复制按钮在标题行
    assert 'class="tacts"' in html and 'buttons.forEach' in html
    # 9) 三种背景 + 外框等宽 / 内部对齐不同
    assert ".msg{width:100%;max-width:100%" in html and ".msg.user .body{text-align:right}" in html
    # 10) Markdown 渲染
    assert "function markdown(" in html and "<table>" in html and "inlineMd" in html
    # 12) 保存反馈不再被 showConfig 抹掉
    assert "不要在这里重建 drawerBody" in html and "function toast(" in html
    # 14) 会话工作目录
    assert 'id="wdInput"' in html and "已锁定" in html
    # 15) 按天聚合
    assert "daygroup" in html and "dayLabel(" in html
    # 16) footer 右侧留 15px
    assert "footer{position:static" in html and ".chatcol{" in html
    # 17) 导出会话
    assert "导出会话" in html and "导出 MD" not in html
    # 1) 时间戳
    assert "function fmtTime(" in html and "${pad(d.getHours())}" in html


# ---------------------------------------------------------------- v0.4.2 实机反馈回归

def test_temp_write_needs_no_approval():
    """用户口径：/tmp 本来就是临时目录，写这里不该弹卡。"""
    t = config.SESSION_BASE.set("")
    try:
        assert config.is_temp_write(Path("/tmp/harness-scratch.txt"))
        assert config.is_temp_write(Path("/private/tmp/x"))
        assert not config.is_temp_write(Path("/etc/hosts"))
        assert security.guard("write_file", {"path": "/tmp/a.txt"}).level == "auto"
        assert security.guard("bash", {"command": "echo x > /tmp/a.txt"}).level == "auto"
        assert security.guard("bash", {"command": "echo x > /etc/hosts"}).level == "forced"
        # 守卫放行的同时，工具层也必须真能解析到该路径
        assert str(tools.safe("/tmp/a.txt")) == str(Path("/tmp/a.txt").resolve())
    finally:
        config.SESSION_BASE.reset(t)


def test_sed_awk_perl_are_readonly_unless_inplace():
    """实机 bug：sed -n 1,120p <越界文件> 曾被误判为「系统写入」强制审批。"""
    t = config.SESSION_BASE.set("")
    try:
        probe = "sed -n 1,120p /iwork/2026/mojave-harness/harness/tools.py"
        assert security.find_write_targets(probe) == []
        g = security.guard_command(probe)
        assert g.level == "auto", f"纯只读 sed 不该弹卡：{g}"
        assert g.risk == "normal"
        for cmd in ("awk '{print $1}' /etc/hosts",
                    "perl -ne 'print' /etc/hosts",
                    "sed -n 1,5p /etc/hosts | head -3"):
            assert security.guard_command(cmd).level == "auto", cmd
        # 真正带 -i 或用 > 重定向到系统路径，仍然是 forced
        for cmd in ("sed -i 's/a/b/' /etc/hosts",
                    "sed -i.bak 's/a/b/' /etc/hosts",
                    "awk -i inplace '{print}' /etc/hosts",
                    "awk '{print}' > /etc/hosts"):
            g2 = security.guard_command(cmd)
            assert g2.level == "forced" and not g2.allow_always, (cmd, g2)
        # grep -i 是 ignore-case，不能被当成原地编辑
        assert security.guard_command("grep -i error /etc/hosts").level == "auto"
    finally:
        config.SESSION_BASE.reset(t)


def test_title_clean_rejects_instruction_echo():
    from harness import llm
    assert llm.clean_title("我们需要回答中文标题，不超过18字，") is None
    assert llm.clean_title("请输出一个不超过18字的中文标题") is None
    assert llm.clean_title("标题：会话标题生成") is None
    assert llm.clean_title("") is None
    # v0.5.5：不再按 18 码点硬切。实测「Mojave版Chrome高CPU原因排查」被切成
    # 「Mojave版Chrome高CPU原」半截词；长度约束交给 TITLE_PROMPT，代码原样采用。
    long = "在 demo 子目录里创建并核对一份项目说明文档以及安装步骤清单"
    assert llm.clean_title(long) == long
    assert llm.clean_title('"写一个 README 文档"') == "写一个 README 文档"
    assert llm.clean_title("给 README 补安装说明。") == "给 README 补安装说明"


def test_local_title_is_readable():
    from harness import llm
    assert llm.local_title("帮我写一个 README 文档") == "写一个 README 文档"
    # v0.5.5：去掉 18 码点硬切，取第一个分句即可，不再把 "README.md" 砍掉
    assert llm.local_title("请帮我在 demo 目录写一个 README.md，三行内容") == "在 demo 目录写一个 README.md"
    assert llm.local_title("") == "新会话"


def test_frontend_v042_static_contract():
    from pathlib import Path
    html = Path(__file__).resolve().parent.parent.joinpath("index.html").read_text(encoding="utf-8")
    # 1) 应用名居中占满侧栏宽度，token 条 / 状态整体右移
    assert ".hbrand{width:247px" in html and "justify-content:center" in html
    assert 'class="hbrand"' in html and '>mojave-harness</div>' in html
    assert '<div class="hmain">' in html and ".chatcol{" in html
    # 2) 上传白名单 + 附件可删除
    assert "/upload-policy" in html and "ALLOWED_EXTS" in html
    assert "function renderSessionFiles(" in html and "function delUpload(" in html
    assert "function uploadNote(" in html and "/uploads/" in html
    # 3) 自绘目录选择器：默认打开就是工作区路径，确认按钮是「确定」
    assert 'id="wdOverlay"' in html and 'id="btnWdOk">确定<' in html
    assert "工作区：" in html and "默认目录（工作区根）" in html
    assert "webkitdirectory" not in html
    # 4) 审批实时倒计时
    assert "剩余 ${left}s" in html and "APPROVAL_TIMERS" in html
    assert "clearApprovalTimers(" in html
    # 8) 默认白天
    assert "||'light'" in html
    assert "applyTheme(document.documentElement.dataset.theme||'light')" in html
