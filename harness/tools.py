"""工具注册表与执行层：bash、文件读写与 diff、本地搜索、联网搜索、后台任务、git 快照。"""
from __future__ import annotations

import difflib
import html
import json
import os
import re
import signal
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from . import config, db, net, office, mysql_tool, security, skill_tool, vlm

IGNORE_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", ".idea",
    "dist", "build", ".mypy_cache", ".pytest_cache", ".DS_Store",
    ".harness_snapshots", "logs", "backups",
}
TAG_RE = re.compile(r"<[^>]+>")

# 活跃后台任务（进程句柄只在内存；落库的是审计记录）
JOBS: dict[str, dict] = {}


@dataclass
class ToolResult:
    text: str
    view: str = "terminal"          # terminal | text | diff | search | files | error
    diff: str | None = None
    meta: dict = field(default_factory=dict)


# ---------------------------------------------------------------- 工具 schema

TOOLS = [
    {"type": "function", "function": {
        "name": "bash",
        "description": "执行 shell 命令，可调用本机 PATH 里的任意命令行工具与脚本。每次是新 shell，"
                       "cd 不跨调用保留；用 workdir 指定子目录。写工作区之外的路径一律需要用户强制批准。",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string", "description": "要执行的命令"},
                        "workdir": {"type": "string", "description": "相对当前会话工作目录的子目录"
                                               "（见运行时上下文里的「会话工作目录」），默认 '.'；目录必须已存在"},
            "timeout": {"type": "integer", "description": "超时秒数，默认 120，最大 300"},
        }, "required": ["command"]},
    }},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "读取工作区内文本文件（也支持 .md 文档）。超大文件会截断。",
        "parameters": {"type": "object", "properties": {
                        "path": {"type": "string", "description": "相对当前会话工作目录的路径"},
        }, "required": ["path"]},
    }},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "完整写入/覆盖一个文件。适合写 .md 文档、源码、配置。父目录自动创建；"
                       "普通模式需批准，写工作区外需强制批准。",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"},
        }, "required": ["path", "content"]},
    }},
    {"type": "function", "function": {
        "name": "edit_file",
        "description": "对文件做精确字符串替换。old_string 必须在文件中恰好出现一次。",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "old_string": {"type": "string"},
            "new_string": {"type": "string"},
        }, "required": ["path", "old_string", "new_string"]},
    }},
    {"type": "function", "function": {
        "name": "glob_files",
        "description": "按 glob 模式列出工作区内文件，如 '**/*.py'。只读。",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string"}, "limit": {"type": "integer"},
        }, "required": ["pattern"]},
    }},
    {"type": "function", "function": {
        "name": "grep_files",
        "description": "在工作区内按正则搜索文本，返回 路径:行号:内容。只读。",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string", "description": "正则表达式"},
            "path": {"type": "string", "description": "起始相对目录，默认 '.'"},
            "glob": {"type": "string", "description": "文件匹配，默认 '**/*'"},
            "limit": {"type": "integer", "description": "最多返回匹配行数，默认 60"},
        }, "required": ["pattern"]},
    }},
    {"type": "function", "function": {
        "name": "web_search",
        "description": "联网搜索网页（只读）。后端可配置为 DuckDuckGo / SearXNG / Tavily / 博查 / 自建。",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"}, "limit": {"type": "integer"},
        }, "required": ["query"]},
    }},
    {"type": "function", "function": {
        "name": "job",
        "description": "后台任务：长时间命令（npm install、dev server、全量测试）用 start 启动，"
                       "再用 output 轮询状态与增量日志，kill 终止。",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["start", "output", "kill", "status", "list"],
                       "description": "操作类型"},
            "command": {"type": "string", "description": "start 时的命令"},
            "workdir": {"type": "string", "description": "start 时的工作目录"},
            "job_id": {"type": "string", "description": "output/kill/status 时的任务 ID"},
            "wait_ms": {"type": "integer", "description": "output 时最多等待毫秒数，默认 0"},
            "offset": {"type": "integer", "description": "output 时从日志第几个字节开始读，默认 0"},
        }, "required": ["action"]},
    }},
    {"type": "function", "function": {
        "name": "git_snapshot",
        "description": "把当前工作区状态提交成一个可回滚的 git 快照（会先自动 git init）。",
        "parameters": {"type": "object", "properties": {
            "label": {"type": "string", "description": "快照说明"},
        }, "required": []},
    }},
    {"type": "function", "function": {
        "name": "git_log",
        "description": "列出最近的 git 快照，便于选择回滚目标。只读。",
        "parameters": {"type": "object", "properties": {
            "limit": {"type": "integer"},
        }, "required": []},
    }},
    {"type": "function", "function": {
        "name": "git_rollback",
        "description": "把工作区内被跟踪的文件恢复到某个快照（不会删除新增文件）。此操作需强制批准。",
        "parameters": {"type": "object", "properties": {
            "ref": {"type": "string", "description": "commit hash 或 git log 里的编号"},
        }, "required": ["ref"]},
    }},
    {"type": "function", "function": {
        "name": "office",
        "description": "读写 Office 文件：.docx / .pptx / .xlsx。read=抽取文字与表格，"
                       "inspect=看结构摘要，write=按 spec(JSON) 生成新文件，"
                       "append=往已有文件追加内容（文件不存在会报错，不会静默新建）。"
                       "生成的文件会出现在页面右侧「生成文件」清单里，可直接下载。"
                       "处理用户上传的 docx/pptx/xlsx 时第一步就调用本工具，不要用 bash 现写 Python 脚本。",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["read", "inspect", "write", "append"],
                       "description": "read / inspect 只读无需审批；write / append 写工作区内文件"},
            "path": {"type": "string", "description": "相对当前会话工作目录的路径，扩展名决定格式，如 report.docx"},
            "limit": {"type": "integer", "description": "read 时最多返回多少段/行，默认 400"},
            "spec": {"type": "string",
                     "description":
                       "write/append 的 JSON 字符串（不是对象）。通用可写 font 与 theme{primary,accent,zebra}（6 位 hex）。"
                       "docx: {title,subtitle,author,header,footer,cover,"
                       "page{width_mm,height_mm,margins_mm{top,bottom,left,right}},"
                       "styles[{name,base,font,size_pt,bold,color}],blocks:[…]}；"
                       "block.type 支持 heading/paragraph/bullet/numbered/table/quote/code/callout/section/"
                       "divider/pagebreak/toc/image，paragraph 可用 runs[{text,bold,italic,color,size,font}] "
                       "与 align/indent/style，image 用 {path,width_mm}。"
                       "pptx: {title,subtitle,footer,closing,agenda,slide_size:'16:9'|'4:3',slides:[…]}；"
                       "每页可写 title/subtitle/bullets(字符串或{text,size,bold,color,level})/notes/layout/background/"
                       "tables[{rows,left,top,width,height}]/shapes[{type,fill,text,left,top,width,height}]/"
                       "images[{path,left,top,width}]/charts[{type,title,categories,series,left,top,width,height}]/"
                       "slide_number/footer；坐标单位是英寸，图片 path 为工作区内相对路径。"
                       "xlsx: {sheets:[{name,rows,freeze,column_widths,merges,autofilter,"
                       "cells[{ref,value,bold,color,fill,align,wrap,border}],charts[{type,title,range,anchor}],"
                       "conditional_formats[{range,operator,value,fill}]}]}。"
                       "不写的字段一律走默认主题；完整示例见 docs/office-spec.md。"},
        }, "required": ["action", "path"]},
    }},
    {"type": "function", "function": {
        "name": "mysql",
        "description": "读写配置好的 MySQL 数据库。query / tables / describe 只读、无需审批；"
                       "execute 执行 INSERT/UPDATE/DELETE/DDL，会弹审批卡由人工批准。"
                       "连接地址、端口、默认库在设置页；用户名与密码只从启动环境变量读。",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["query", "execute", "tables", "describe"]},
            "sql": {"type": "string", "description": "单条 SQL；query 只接受 SELECT/SHOW/DESCRIBE/EXPLAIN/WITH"},
            "table": {"type": "string", "description": "describe 时的表名"},
            "limit": {"type": "integer", "description": "query 最多返回行数，默认 MYSQL_MAX_ROWS"},
        }, "required": ["action"]},
    }},
    {"type": "function", "function": {
        "name": "skill",
        "description": "技能三级渐进披露（只读）。list=Level 0 索引；view=Level 1 读某个技能的 SKILL.md 全文；"
                       "view 加 path=Level 2 读 references/*.md 参考文档。"
                       "只在任务确实需要某个用户自定义技能的流程约定时才加载；"
                       "Office 文件读写请直接用 office 工具，不需要先读技能，技能本身不执行任何脚本。",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["list", "view"]},
            "name": {"type": "string", "description": "技能文件夹名，如 周报生成"},
            "path": {"type": "string", "description": "Level 2 的相对路径，如 references/word.md"},
        }, "required": []},
    }},
    {"type": "function", "function": {
        "name": "vision",
        "description": "识别图片 / PDF 并返回文字与结构。图片自动压缩到最长边 1920；PDF 自动逐页判文本层、"
                       "文本页直出、扫描页渲染后识别。支持 png/jpg/webp/gif/bmp/tif/pdf。结果会缓存，"
                       "同一文件第二次调用毫秒级返回。"
                       "用户上传了附件并让你描述/解析/看看/提取时，第一步就调用本工具，"
                       "不要先用 bash 去 ls / file / sips / find / sqlite / identify 探查，也不要自己拼 base64 请求接口。",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "相对当前会话工作目录的附件路径，如 uploads/1796307760-4+1视图.png"},
            "mode": {"type": "string", "enum": ["describe", "transcribe", "auto"],
                     "description": "describe=说清图里是什么（默认）；transcribe=逐字转写；auto=按扩展名猜"},
            "pages": {"type": "string", "description": "仅 PDF：页码范围，如 '1-20'，默认 1..VLM_PDF_MAX_PAGES"},
            "force": {"type": "boolean", "description": "忽略缓存重新识别，默认 false"},
        }, "required": ["path"]},
    }},
]

TOOL_NAMES = {t["function"]["name"] for t in TOOLS}


# ---------------------------------------------------------------- 公共辅助

def safe(p: str, *, allow_outside: bool | None = None) -> Path:
    ok = config.ALLOW_OUTSIDE.get() if allow_outside is None else allow_outside
    q = _expand(p)
    if q.is_relative_to(config.session_base()):
        return q
    if config.is_temp_write(q):
        return q                      # /tmp 等系统临时目录，写这里不需要审批
    if ok:
        return q                      # 已经过 forced 审批
    raise PermissionError(f"路径越出当前会话工作目录：{p}（写工作区外文件需用户强制批准）")


def _expand(p: str) -> Path:
    return config.expand_path(p)


def clip(s: str) -> str:
    """长输出头尾都留。

    之前只留 s[:n]，pytest / 编译 / npm 的报错摘要都在末尾，模型看不到
    「FAILED ...」「Traceback ...」，只能反复重跑同一条命令。现在按
    CLIP_TAIL_RATIO 把额度分给尾部，中间用一行标记说明省略了内容。
    返回串长度恰好不超过 MAX_OBS_CHARS。
    """
    n = int(config.cfg("MAX_OBS_CHARS"))
    total = len(s)
    if total <= n:
        return s
    marker = (f"\n…[输出已截断，共 {total} 字符；上面是头部，下面是尾部，"
              "中间部分已省略。报错与结论通常在尾部，调大 MAX_OBS_CHARS 可看全文]\n")
    if len(marker) >= n:                 # 额度被设得极小：退回只给头部
        return s[:max(0, n - 12)] + "\n…[输出已截断]"
    budget = n - len(marker)
    ratio = float(config.cfg("CLIP_TAIL_RATIO"))
    ratio = min(max(ratio, 0.1), 0.7)
    head = int(budget * (1 - ratio))
    tail = budget - head
    return s[:head] + marker + s[-tail:]


def ignored(p: Path) -> bool:
    try:
        return any(part in IGNORE_DIRS for part in p.relative_to(config.ROOT).parts)
    except ValueError:
        return False


def _killpg(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _popen(cmd: str, cwd: Path, ctx: dict | None = None) -> subprocess.Popen:
    prefix = security.sandbox_prefix()
    argv = prefix + [config.SHELL_BIN, "-c", cmd]
    p = subprocess.Popen(
        argv, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
        env=_build_env(), start_new_session=True,
    )
    if ctx and ctx.get("on_pgid"):
        ctx["on_pgid"](p.pid)
    return p


def _build_env() -> dict[str, str]:
    deny = {
        "DEEPSEEK_API_KEY", "DS_MODEL", "DS_BASE_URL", "HARNESS_DB", "AGENT_ROOT",
        "AGENT_PATH", "PROJECT_MODE", "PREAUTH_CMDS", "PREAUTH_GIT_SUBCMDS",
        "SEARCH_API_KEY", "EXTRA_PROTECTED_PATHS", "SANDBOX_MODE",
        "VLM_API_KEY", "MYSQL_USER", "MYSQL_PASSWORD", "HARNESS_PASSWORD",
    }
    env = {k: v for k, v in os.environ.items() if k not in deny}
    injected = os.getenv("AGENT_PATH")
    base = "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    env["PATH"] = f"{injected}:{base}" if injected else f"{env.get('PATH', '')}:{base}"
    return env


# ---------------------------------------------------------------- bash

def run_bash(args: dict, ctx: dict | None = None) -> ToolResult:
    ctx = ctx or {}
    cmd = str(args.get("command", ""))
    default = int(config.cfg("BASH_DEFAULT_TIMEOUT"))
    cap = int(config.cfg("BASH_MAX_TIMEOUT"))
    timeout = min(max(int(args.get("timeout", default)), 1), cap)
    try:
        cwd = safe(args.get("workdir", "."))
    except PermissionError as e:
        return ToolResult(f"[错误] {e}", "error")
    if not cwd.is_dir():
        return ToolResult(f"[错误] workdir 不存在或不是目录：{args.get('workdir', '.')}；"
                          "请先用 mkdir -p 建目录，再带 workdir 执行后续命令", "error")
    cancel = ctx.get("cancel_event")
    try:
        p = _popen(cmd, cwd, ctx)
    except (OSError, ValueError) as e:
        return ToolResult(f"[错误] 无法启动命令：{e}", "error")

    buf: list[str] = []
    lock = threading.Lock()

    def reader():
        for line in iter(p.stdout.readline, ""):
            with lock:
                buf.append(line)

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    deadline = time.time() + timeout
    state = "done"
    while p.poll() is None:
        if cancel is not None and cancel.is_set():
            _killpg(p.pid)
            state = "cancelled"
            break
        if time.time() > deadline:
            _killpg(p.pid)
            state = "timeout"
            break
        time.sleep(0.1)
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        _killpg(p.pid)
        p.wait()
    t.join(timeout=2)
    with lock:
        out = "".join(buf)
    _base = config.session_base()
    head = f"$ {cmd}\n[workdir: {cwd.relative_to(_base) if cwd.is_relative_to(_base) else cwd}]\n"
    if state == "cancelled":
        return ToolResult("[任务已取消，进程组已终止]", "error")
    if state == "timeout":
        return ToolResult(f"[命令超时，{timeout}s 后已终止进程组]\n" + clip(head + "(exit timeout)\n"), "error")
    return ToolResult(clip(head + f"(exit {p.returncode})\n" + out), "terminal",
                      meta={"exit_code": p.returncode})


# ---------------------------------------------------------------- 文件工具

def _read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def make_diff(path: str, before: str | None, after: str) -> str:
    a = (before or "").splitlines(keepends=True)
    b = after.splitlines(keepends=True)
    if before is None:
        label_a, label_b = "/dev/null", f"b/{path}"
    else:
        label_a, label_b = f"a/{path}", f"b/{path}"
    lines = list(difflib.unified_diff(a, b, fromfile=label_a, tofile=label_b))
    return "".join(lines) if lines else "(无变化)"


def run_read(args: dict, ctx=None) -> ToolResult:
    p = safe(args.get("path", ""))
    if not p.is_file():
        return ToolResult(f"[错误] 不是文件：{args.get('path')}", "error")
    if p.stat().st_size > 512 * 1024:
        return ToolResult("[错误] 文件超过 512KB，请用 grep_files 或 bash head/tail 缩小范围", "error")
    return ToolResult(clip(_read_text(p)), "text", meta={"path": str(args.get("path"))})


def run_write(args: dict, ctx=None) -> ToolResult:
    p = safe(args.get("path", ""))
    content = str(args.get("content", ""))
    before = _read_text(p) if p.is_file() else None
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    d = make_diff(str(args.get("path")), before, content)
    rel = str(args.get("path"))
    if ctx and ctx.get("run_id"):
        db.save_diff(ctx.get("sid", ""), ctx["run_id"], rel, d)
    _register_artifact(ctx, rel, p)
    return ToolResult(f"已写入 {rel}（{len(content)} 字符）", "diff", diff=d,
                      meta={"path": rel})


def run_edit(args: dict, ctx=None) -> ToolResult:
    p = safe(args.get("path", ""))
    if not p.is_file():
        return ToolResult(f"[错误] 不是文件：{args.get('path')}", "error")
    before = _read_text(p)
    old, new = str(args.get("old_string", "")), str(args.get("new_string", ""))
    n = before.count(old)
    if n != 1:
        return ToolResult(f"[错误] old_string 出现 {n} 次，要求恰好 1 次；先用 grep_files 确认上下文", "error")
    after = before.replace(old, new, 1)
    p.write_text(after, encoding="utf-8")
    rel = str(args.get("path"))
    d = make_diff(rel, before, after)
    if ctx and ctx.get("run_id"):
        db.save_diff(ctx.get("sid", ""), ctx["run_id"], rel, d)
    return ToolResult(f"已修改 {rel}", "diff", diff=d, meta={"path": rel})


def run_glob(args: dict, ctx=None) -> ToolResult:
    pattern = str(args.get("pattern", "**/*"))
    limit = min(max(int(args.get("limit", 200)), 1), 500)
    try:
        paths = list(config.session_base().glob(pattern))
    except (ValueError, NotImplementedError) as e:
        return ToolResult(f"[错误] 非法 pattern：{e}", "error")
    _base = config.session_base()
    found = [str(p.relative_to(_base)) for p in paths
             if p.is_file() and not ignored(p)][:limit]
    return ToolResult(clip("\n".join(found) if found else "[无匹配文件]"), "files",
                      meta={"count": len(found)})


def run_grep(args: dict, ctx=None) -> ToolResult:
    try:
        rx = re.compile(str(args.get("pattern", "")))
    except re.error as e:
        return ToolResult(f"[错误] 正则非法：{e}", "error")
    base = safe(args.get("path", "."))
    if not base.is_dir():
        return ToolResult(f"[错误] 不是目录：{args.get('path')}", "error")
    pattern = str(args.get("glob", "**/*"))
    limit = min(max(int(args.get("limit", 60)), 1), 300)
    hits: list[str] = []
    try:
        for p in base.glob(pattern):
            if not p.is_file() or ignored(p) or p.stat().st_size > 2 * 1024 * 1024:
                continue
            data = p.read_bytes()
            if b"\x00" in data[:4096]:
                continue
            for i, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{p.relative_to(config.session_base())}:{i}: {line[:400]}")
                    if len(hits) >= limit:
                        break
            if len(hits) >= limit:
                break
    except (ValueError, NotImplementedError) as e:
        return ToolResult(f"[错误] 非法 glob：{e}", "error")
    return ToolResult(clip("\n".join(hits) if hits else "[无匹配]"), "search",
                      meta={"hits": len(hits)})


# ---------------------------------------------------------------- 联网搜索（可配后端）

SEARCH_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_14_6) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/12.1 Safari/605.1.15")


def _clean(s: str) -> str:
    return html.unescape(TAG_RE.sub("", s or "")).strip()


def _lines(titles: list[str], snips: list[str], urls: list[str], limit: int) -> list[str]:
    out = []
    for i, t in enumerate(titles[:limit]):
        sn = _clean(snips[i]) if i < len(snips) else ""
        u = (urls[i].strip() if i < len(urls) else "")
        out.append(f"{i+1}. {_clean(t)}" + (f"\n   {u}" if u else "")
                   + (f"\n   {sn}" if sn else ""))
    return out


def parse_search_html(src: str, flavor: str, limit: int) -> list[str]:
    """纯函数，便于离线测试：解析 ddg-html / ddg-lite / bing 的搜索结果页。"""
    if flavor == "ddg-html":
        titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', src, re.S)
        snips = re.findall(r'class="result__snippet"[^>]*>(.*?)</(?:a|div)>', src, re.S)
        urls = re.findall(r'class="result__a"[^>]*href="([^"]+)"', src)
        return _lines(titles, snips, urls, limit)
    if flavor == "ddg-lite":
        titles = re.findall(r'class="result-link"[^>]*>(.*?)</a>', src, re.S)
        snips = re.findall(r'class="result-snippet"[^>]*>(.*?)</td>', src, re.S)
        urls = re.findall(r'class="result-link"[^>]*href="([^"]+)"', src)
        return _lines(titles, snips, urls, limit)
    if flavor == "bing":
        blocks = re.findall(r'<li class="b_algo".*?</li>', src, re.S)
        titles, snips, urls = [], [], []
        for b in blocks:
            t = re.search(r"<h2[^>]*>\s*<a[^>]*>(.*?)</a>", b, re.S)
            p = re.search(r"<p[^>]*>(.*?)</p>", b, re.S)
            u = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"', b, re.S)
            titles.append(t.group(1) if t else "")
            snips.append(p.group(1) if p else "")
            urls.append(u.group(1) if u else "")
        return _lines([t for t in titles if t], snips, urls, limit)
    return []


def _search_once(kind: str, query: str, limit: int, timeout: float,
                 opts: dict | None = None) -> list[str]:
    with httpx.Client(timeout=timeout, follow_redirects=True,
                      headers={"User-Agent": SEARCH_UA,
                               "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"},
                      **(opts or {})) as c:
        if kind == "ddg-lite":
            r = c.post("https://lite.duckduckgo.com/lite/", data={"q": query})
        elif kind == "bing":
            r = c.get("https://www.bing.com/search",
                      params={"q": query, "setlang": "zh-hans", "count": limit})
        else:  # ddg-html
            r = c.get("https://html.duckduckgo.com/html/", params={"q": query})
        r.raise_for_status()
        return parse_search_html(r.text, kind, limit)


def _auto_search(query: str, limit: int, timeout: float) -> tuple[list[str], list[str]]:
    """先按原来的顺序直连试一遍，整轮都拿不到结果才用代理把整轮再跑一遍。

    不是「每个后端都双试」：那样最坏 6 次请求、耗时翻倍。整轮换路最坏
    2× SEARCH_TIMEOUT，且 ddg 不通时 bing 直连成功就完全不碰代理。
    """
    per = max(2.0, min(timeout / 3.0, 6.0))
    tried, errs = [], []
    for opts in net.option_plan():
        if opts:
            errs.append("直连全部失败，改用代理重试一轮")
            tried.append("via-proxy")
        for kind in ("ddg-lite", "bing", "ddg-html"):
            tried.append(kind)
            try:
                out = _search_once(kind, query, limit, per, opts)
                if out:
                    return out, tried
                errs.append(f"{kind}: 无结果（可能反爬）")
            except Exception as e:
                errs.append(f"{kind}: {type(e).__name__}")
    return [], errs


def _json_backend(kind: str, query: str, limit: int,
                  opts: dict | None = None) -> list[str]:
    base = str(config.cfg("SEARCH_BASE_URL")).rstrip("/")
    key = str(config.cfg("SEARCH_API_KEY"))
    timeout = float(config.cfg("SEARCH_TIMEOUT"))
    with httpx.Client(timeout=timeout, **(opts or {})) as c:
        if kind == "searxng":
            r = c.get(f"{base}/search", params={"q": query, "format": "json"})
            r.raise_for_status()
            items = r.json().get("results", [])
            return [f"{i+1}. {x.get('title','')}\n   {x.get('content','')}\n   {x.get('url','')}"
                    for i, x in enumerate(items[:limit])]
        if kind == "tavily":
            r = c.post(f"{base}/search", json={"api_key": key, "query": query,
                                               "max_results": limit})
            r.raise_for_status()
            items = r.json().get("results", [])
            return [f"{i+1}. {x.get('title','')}\n   {x.get('content','')}\n   {x.get('url','')}"
                    for i, x in enumerate(items[:limit])]
        if kind == "bocha":
            r = c.post(f"{base}/v1/web-search", headers={"Authorization": f"Bearer {key}"},
                       json={"query": query, "count": limit})
            r.raise_for_status()
            items = r.json().get("webPages", {}).get("value", [])
            return [f"{i+1}. {x.get('name','')}\n   {x.get('snippet','')}\n   {x.get('url','')}"
                    for i, x in enumerate(items[:limit])]
        # custom：URL 模板里可用 {q} 占位；响应按 {"results":[{"title","content","url"}]} 解析
        url = base.replace("{q}", query)
        r = c.get(url, params={} if "{q}" in base else {"q": query})
        r.raise_for_status()
        items = r.json().get("results", [])
        return [f"{i+1}. {x.get('title','')}\n   {x.get('content', x.get('snippet',''))}"
                f"\n   {x.get('url','')}" for i, x in enumerate(items[:limit])]
    return []


def run_web_search(args: dict, ctx=None) -> ToolResult:
    backend = str(config.cfg("SEARCH_BACKEND"))
    if not config.cfg("WEB_SEARCH") or backend == "off":
        return ToolResult("[错误] 联网搜索未启用（设置里把 SEARCH_BACKEND 改成 auto/bing/searxng/tavily/bocha）", "error")
    query = str(args.get("query", "")).strip()
    limit = min(max(int(args.get("limit", 5)), 1), 10)
    if not query:
        return ToolResult("[错误] 空查询", "error")
    timeout = float(config.cfg("SEARCH_TIMEOUT") or 8.0)
    hint = ("；可先用 grep_files 在工作区内检索，或设置 SEARCH_BACKEND=tavily/bocha 并填 API Key"
            if config.cfg("SEARCH_FALLBACK_LOCAL") else "")
    try:
        if backend == "auto":
            out, detail = _auto_search(query, limit, timeout)
            if not out:
                return ToolResult("[错误] 联网搜索全部失败（国内 ddg 常不可达）："
                                  + "; ".join(detail) + "。" + hint
                                  + "\n可在设置里把 SEARCH_TIMEOUT 调大，或换用需要 key 的后端。", "error")
            used = "auto"
        elif backend in ("ddg", "bing"):
            kinds = ("ddg-lite", "ddg-html") if backend == "ddg" else ("bing",)
            out, errs = [], []
            for opts in net.option_plan():
                if opts:
                    errs.append("直连失败，改用代理重试")
                for k in kinds:
                    try:
                        out = _search_once(k, query, limit, timeout, opts)
                        if out:
                            break
                    except Exception as e:
                        errs.append(f"{k}: {type(e).__name__}")
                if out:
                    break
            if not out:
                return ToolResult(f"[错误] 联网搜索（{backend}）失败：{'; '.join(errs) or '无结果'}{hint}", "error")
            used = backend
        else:
            out, last = [], None
            for opts in net.option_plan():
                try:
                    out = _json_backend(backend, query, limit, opts)
                    if out:
                        break
                except Exception as e:                 # noqa: BLE001
                    last = e
            if not out and last is not None:
                raise last
            used = backend
    except Exception as e:
        return ToolResult(f"[错误] 联网搜索（{backend}）失败：{type(e).__name__}: {e}{hint}", "error")
    return ToolResult(clip("\n".join(out) if out else "[无结果]"), "search",
                      meta={"backend": used})


# ---------------------------------------------------------------- 后台任务

def _pump(job_id: str, p: subprocess.Popen, log: Path) -> None:
    maxbytes = int(config.cfg("JOB_MAX_LOG_BYTES"))
    try:
        with log.open("a", encoding="utf-8", errors="replace") as f:
            for line in iter(p.stdout.readline, ""):
                if log.stat().st_size > maxbytes:
                    f.write("\n…[后台日志已达上限，进程继续运行但不再记录]\n")
                    break
                f.write(line)
                f.flush()
            for line in iter(p.stdout.readline, ""):
                pass
    except (OSError, ValueError):
        pass
    try:
        p.wait()
    except Exception:
        pass
    db.update_job(job_id, status="done" if p.returncode == 0 else "failed",
                  exit_code=p.returncode, ended_at=time.time())
    JOBS.get(job_id, {})["status"] = "done" if p.returncode == 0 else "failed"


def run_job(args: dict, ctx=None) -> ToolResult:
    ctx = ctx or {}
    action = str(args.get("action", "output"))
    sid = ctx.get("sid", "")
    if action == "list":
        rows = db.list_jobs(sid)
        return ToolResult("\n".join(f"{r['job_id']}  {r['status']}  {r['command'][:60]}"
                                    for r in rows) or "[无后台任务]", "text")
    if action == "status":
        r = db.get_job(str(args.get("job_id", "")))
        return ToolResult(json.dumps(r, ensure_ascii=False, default=str) if r else "[错误] 无此任务", "text")
    if action == "kill":
        jid = str(args.get("job_id", ""))
        j = JOBS.get(jid)
        if not j:
            return ToolResult(f"[错误] 任务 {jid} 不在本进程中（可能服务已重启）", "error")
        _killpg(j["pid"])
        db.update_job(jid, status="killed", ended_at=time.time())
        j["status"] = "killed"
        return ToolResult(f"已终止任务 {jid}", "terminal")
    if action == "output":
        jid = str(args.get("job_id", ""))
        r = db.get_job(jid)
        if not r:
            return ToolResult(f"[错误] 无此任务 {jid}", "error")
        wait = min(max(int(args.get("wait_ms", 0)), 0), 30_000) / 1000
        deadline = time.time() + wait
        while wait > 0 and time.time() < deadline:
            cur = db.get_job(jid)
            if cur and cur["status"] not in ("running",):
                break
            time.sleep(0.2)
        cur = db.get_job(jid) or r
        log = Path(cur["log_path"] or "")
        offset = min(max(int(args.get("offset", 0)), 0), log.stat().st_size if log.exists() else 0)
        text = ""
        if log.exists():
            with log.open("rb") as f:
                f.seek(offset)
                text = f.read().decode("utf-8", "replace")
        return ToolResult(clip(f"[job {jid}] status={cur['status']} exit={cur['exit_code']} "
                               f"offset={offset}\n{text or '(暂无新输出)'}"),
                          "terminal", meta={"job_id": jid, "status": cur["status"],
                                            "offset": offset + len(text.encode("utf-8", "replace"))})
    if action == "start":
        running = sum(1 for j in JOBS.values() if j.get("status") == "running")
        if running >= int(config.cfg("JOB_MAX")):
            return ToolResult(f"[错误] 后台任务已达上限 {config.cfg('JOB_MAX')}", "error")
        cmd = str(args.get("command", "")).strip()
        if not cmd:
            return ToolResult("[错误] 空命令", "error")
        try:
            cwd = safe(args.get("workdir", "."))
        except PermissionError as e:
            return ToolResult(f"[错误] {e}", "error")
        if not cwd.is_dir():
            return ToolResult(f"[错误] workdir 不存在：{args.get('workdir')}", "error")
        jid = uuid.uuid4().hex[:10]
        log = config.JOB_LOG_DIR / f"{jid}.log"
        log.touch()
        try:
            p = _popen(cmd, cwd, ctx)
        except OSError as e:
            return ToolResult(f"[错误] 无法启动后台任务：{e}", "error")
        JOBS[jid] = {"pid": p.pid, "status": "running", "log": log, "proc": p}
        db.save_job(jid, sid, cmd, str(args.get("workdir", ".")), str(log))
        db.update_job(jid, pid=p.pid)
        threading.Thread(target=_pump, args=(jid, p, log), daemon=True).start()
        return ToolResult(f"后台任务已启动：job_id={jid}\n用 job(action='output', job_id='{jid}', "
                          "wait_ms=5000) 轮询增量日志；超时不会自动停，需 job(action='kill')。",
                          "terminal", meta={"job_id": jid})
    return ToolResult(f"[错误] 未知 action：{action}", "error")


# ---------------------------------------------------------------- git 快照

def _git(*argv: str, timeout: int = 30) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", *argv], cwd=str(config.session_base()), capture_output=True,
                           text=True, timeout=timeout, env=_build_env())
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def run_git_snapshot(args: dict, ctx=None) -> ToolResult:
    code, out = _git("rev-parse", "--is-inside-work-tree")
    if code != 0:
        _git("init")
    label = str(args.get("label", "snapshot")).replace('"', "'")[:80]
    _git("add", "-A")
    code, out = _git("commit", "-m", f"harness snapshot: {label}")
    if code != 0 and "nothing to commit" not in out.lower() and "no changes" not in out.lower():
        return ToolResult(f"[错误] 提交快照失败：{out}", "error")
    code2, h = _git("rev-parse", "short", "HEAD")
    return ToolResult(f"快照已创建：{h.strip() if code2 == 0 else out[:200]}", "terminal",
                      meta={"ref": h.strip() if code2 == 0 else ""})


def run_git_log(args: dict, ctx=None) -> ToolResult:
    limit = min(max(int(args.get("limit", 10)), 1), 30)
    code, out = _git("log", f"-{limit}", "--pretty=format:%h  %ad  %s", "--date=short")
    return ToolResult(out or "[无提交记录]", "text")


def run_git_rollback(args: dict, ctx=None) -> ToolResult:
    ref = str(args.get("ref", "")).strip()
    if not ref or not re.fullmatch(r"[A-Za-z0-9._~^/-]+", ref):
        return ToolResult("[错误] ref 非法", "error")
    code, stat = _git("diff", "--stat", ref, "--", ".")
    code2, out = _git("checkout", ref, "--", ".")
    if code2 != 0:
        return ToolResult(f"[错误] 回滚失败：{out}", "error")
    return ToolResult(f"已把被跟踪文件恢复到 {ref}（新增文件保留）。\n变更预览：\n{stat}",
                      "diff", diff=stat or "(无差异)")



def _is_transient_artifact(name: str) -> bool:
    low = str(name or "").lower()
    return (not low or low.startswith(("_tmp_", "~$", ".~lock.", "."))
            or low.endswith((".tmp", ".part", ".crdownload", ".swp", ".partial")))


def _register_artifact(ctx: dict | None, rel: str, p: Path) -> None:
    """把新生成的文件登记进 events，供 /artifacts 列出下载快链。

    不推 SSE、不改表结构：events 本来就是按 sid 存的，合并脚本也天然带上。
    bash 生成的文件没有事件，/artifacts 会再扫描一次工作目录兜底。
    这里顺手挡掉不存在 / 0B / 临时半成品，避免以后再出现幽灵附件。
    """
    sid = str((ctx or {}).get("sid") or "")
    rel = str(rel or "").strip().replace("\\", "/")
    if not sid or not rel or ".." in Path(rel).parts or _is_transient_artifact(p.name):
        return
    try:
        if not p.is_file():
            return
        st = p.stat()
        if st.st_size <= 0:
            return
        db.append_event(sid, "artifact",
                        {"path": rel, "size": st.st_size,
                         "kind": "generated", "ts": time.time()})
    except Exception:                                       # noqa: BLE001
        pass


def _office_asset(rel: str) -> Path:
    """spec 内引用的图片只允许落在会话工作目录内，即使开了 ALLOW_OUTSIDE 也不放行。"""
    p = safe(rel)
    if not p.is_relative_to(config.session_base()):
        raise PermissionError(f"Office 引用文件必须在会话工作目录内：{rel}")
    return p


def run_office(args: dict, ctx=None) -> ToolResult:
    """Office 读写。路径一律经 safe()，与 write_file 同一套工作区边界。"""
    action = str(args.get("action") or "read").strip().lower()
    path = str(args.get("path") or "").strip().replace("\\", "/")
    if not path or ".." in path:
        return ToolResult("[错误] path 非法", "error")
    try:
        p = safe(path)
        fmt = office.fmt_of(p)
    except Exception as e:                                  # noqa: BLE001
        return ToolResult(f"[错误] {e}", "error")
    try:
        if action in ("read", "inspect"):
            if not p.is_file():
                return ToolResult(f"[错误] 文件不存在：{path}", "error")
            text = office.read(p, fmt, args.get("limit")) if action == "read" \
                   else office.inspect(p, fmt)
            return ToolResult(text, "text", meta={"path": path, "format": fmt})
        if action in ("write", "append"):
            text = office.write(p, fmt, args.get("spec"), resolve=_office_asset) if action == "write" \
                   else office.append(p, fmt, args.get("spec"), resolve=_office_asset)
            _register_artifact(ctx, path, p)
            return ToolResult(text + "\n[产出] 页面右侧「生成文件」清单可下载：" + path,
                              "text", meta={"path": path, "format": fmt, "artifact": True})
        return ToolResult(f"[错误] 未知 action：{action}", "error")
    except Exception as e:                                  # noqa: BLE001
        return ToolResult(f"[错误] {type(e).__name__}: {e}", "error")


def run_skill(args: dict, ctx=None) -> ToolResult:
    """只读的技能文档加载器：不执行技能包里的任何脚本。"""
    try:
        text = skill_tool.run(str(args.get("action") or "list"),
                              str(args.get("name") or ""),
                              str(args.get("path") or ""))
        return ToolResult(text, "text")
    except Exception as e:                                  # noqa: BLE001
        return ToolResult(f"[错误] {type(e).__name__}: {e}", "error")


def run_mysql(args: dict, ctx=None) -> ToolResult:
    """MySQL 读写。只读分级在 mysql_tool.classify() 里二次把关，不依赖守卫。"""
    try:
        text = mysql_tool.run(str(args.get("action") or ""),
                              str(args.get("sql") or ""),
                              str(args.get("table") or ""),
                              args.get("limit"))
        return ToolResult(text, "text")
    except Exception as e:                                  # noqa: BLE001
        return ToolResult(f"[错误] {type(e).__name__}: {e}", "error")


def run_vision(args: dict, ctx=None) -> ToolResult:
    """附件直达：识别图片 / PDF。路径校验复用 safe()，工作区外直接 PermissionError。"""
    path = str(args.get("path") or "").strip().replace("\\", "/")
    if not path or ".." in path:
        return ToolResult("[错误] path 非法", "error")
    try:
        p = safe(path)
    except Exception as e:                          # noqa: BLE001
        return ToolResult(f"[错误] {e}", "error")
    if not p.is_file():
        return ToolResult(f"[错误] 附件不存在：{path}（路径不明时可用 glob_files('uploads/*') 找一次）", "error")
    t0 = time.monotonic()
    started_at = time.time()
    # 用户本轮指令即 VLM 提示词：上传时什么都不做，等用户说出想干什么再按这个意图识别。
    q = str((ctx or {}).get("user_text") or "").strip()
    q = q[:1500]
    vp = (q + "\n\n[输出要求] 只转写材料里确实存在的内容，禁止依据常识补全；"
          "按顺序给出「转写 / 结构 / 存疑」三部分，直接给内容，不要写任何标题、编号"
          "或方括号标签；看不清写 □，不总结不评价。") if q else None
    try:
        text, meta = vlm.vision(p, mode=str(args.get("mode") or "auto"),
                                pages=args.get("pages"), force=bool(args.get("force")),
                                prompt=vp)
    except Exception as e:                          # noqa: BLE001
        return ToolResult(f"[错误] {e}", "error")
    text = vlm.clean_labels(text)
    ms = int((time.monotonic() - t0) * 1000)
    finished_at = time.time()
    hint = ("（以下是机器识别原文，请基于它回答用户，不要逐字复述：先 1–2 句结论，再按要点/表格组织；"
            "「存疑」项如实标注不确定；超过页数上限时说明已截断；引用数字前与原文核对。）\n\n")
    badge = ""
    if meta.get("cached"):
        badge = "[缓存命中] "
    elif meta.get("kind") == "pdf":
        badge = f"[PDF {meta.get('pages')}/{meta.get('total')} 页] "
    return ToolResult(hint + badge + text, "text",
                      meta={**meta, "ms": ms,
                            "started_at": started_at, "finished_at": finished_at})

RUNNERS = {
    "bash": run_bash, "read_file": run_read, "write_file": run_write,
    "edit_file": run_edit, "glob_files": run_glob, "grep_files": run_grep,
    "web_search": run_web_search, "job": run_job,
    "git_snapshot": run_git_snapshot, "git_log": run_git_log,
    "git_rollback": run_git_rollback, "vision": run_vision,
    "office": run_office, "mysql": run_mysql, "skill": run_skill,
}


def run_tool(name: str, args: dict, ctx: dict | None = None) -> ToolResult:
    ctx = ctx or {}
    t0 = config.SESSION_BASE.set(str(ctx.get("workdir") or config.SESSION_BASE.get() or ""))
    t1 = config.ALLOW_OUTSIDE.set(bool(ctx.get("allow_outside", False)))
    t2 = config.BYPASS_SANDBOX.set(bool(ctx.get("bypass_sandbox", False)))
    try:
        fn = RUNNERS.get(name)
        if fn is None:
            return ToolResult(f"[错误] 未知工具 {name}", "error")
        return fn(args, ctx)
    except Exception as e:
        return ToolResult(f"[错误] {type(e).__name__}: {e}", "error")
    finally:
        config.BYPASS_SANDBOX.reset(t2)
        config.ALLOW_OUTSIDE.reset(t1)
        config.SESSION_BASE.reset(t0)
