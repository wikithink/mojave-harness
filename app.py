#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mojave-harness v0.6.5 —— 启动：python3.12 app.py

纯 Python 3.12 / macOS 10.14 Mojave / 个人本机自用。
P0 + P1 全部落地：强制审批与可选 Seatbelt、取消、运行状态与断线续传、
后台任务、并行只读、真实用量、审批规则持久化、diff、上传下载、结构化卡片、
git 快照、运行时配置、搜索后端可配、审计 UI、测试套件、备份与迁移、幂等限流、
压缩策略可配、长输出折叠。
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import sys
import time
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from harness import agent, config, db, library, prompt, review, security, tools, vlm, office, mysql_tool  # noqa: E402
from starlette.concurrency import run_in_threadpool

# ---------------------------------------------------------------- 初始化

db.db_init()
db.load_saved_config()

logger = logging.getLogger("harness")
logger.setLevel(logging.INFO)
_fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
_sh = logging.StreamHandler()
_sh.setFormatter(_fmt)
logger.addHandler(_sh)
try:
    _fh = RotatingFileHandler(str(config.LOG_DIR / "harness.log"),
                              maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8")
    _fh.setFormatter(_fmt)
    logger.addHandler(_fh)
except OSError:
    pass

# 子路径部署（CentOS）会把内部绝对路径补上 /harness 前缀；Mojave 没有 paths 模块，原样返回。
try:
    from harness import paths as _paths  # noqa: E402
except ImportError:
    _paths = None


def _public_url(p: str) -> str:
    return _paths.url(p) if _paths else p


def _file_url(rel: str, sid: str) -> str:
    from urllib.parse import quote
    return _public_url("/files/" + quote(rel, safe="/") + "?sid=" + quote(sid, safe=""))

app = FastAPI(title="mojave-harness", version="0.6.5")
SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


def _sse(body):
    return StreamingResponse(body, media_type="text/event-stream", headers=SSE_HEADERS)


class ChatBody(BaseModel):
    message: str


class NewSessionBody(BaseModel):
    workdir: str = ""


class WorkdirBody(BaseModel):
    path: str = ""


class ApproveBody(BaseModel):
    decision: str


class TitleBody(BaseModel):
    title: str


class DeleteUploadBody(BaseModel):
    path: str


class ConfigBody(BaseModel):
    changes: dict


class LibraryBody(BaseModel):
    name: str
    content: str = ""
    url: str | None = None


class SecretBody(BaseModel):
    api_key: str | None = None
    search_api_key: str | None = None
    vlm_api_key: str | None = None


# ---------------------------------------------------------------- 静态页 / 会话

@app.get("/")
def index():
    return FileResponse(str(config.HERE / "index.html"))


# Mojave 自带的 Safari 不渲染 SVG favicon，必须同时提供 ICO / PNG 兜底。
_ICON_FILES = {
    "favicon.svg": "image/svg+xml",
    "favicon.ico": "image/x-icon",
    "favicon-32.png": "image/png",
    "apple-touch-icon.png": "image/png",
}


@app.get("/favicon.svg", include_in_schema=False)
@app.get("/favicon.ico", include_in_schema=False)
@app.get("/favicon-32.png", include_in_schema=False)
@app.get("/apple-touch-icon.png", include_in_schema=False)
def site_icon(request: Request):
    name = Path(request.url.path).name
    p = config.HERE / name
    if name not in _ICON_FILES or not p.is_file():
        return Response(status_code=404)
    return FileResponse(str(p), media_type=_ICON_FILES[name],
                        headers={"Cache-Control": "public, max-age=86400"})

# Mermaid 运行时：纯内网本地文件，不打任何 CDN。白名单单文件，避免把整个 static/ 暴露出去。
# 子路径部署时 BasePathMiddleware 已剥掉前缀，所以这里仍写 /static/。
_STATIC_ASSETS = {"mermaid.min.js": "application/javascript",
                   "mathjax-3.2.2-tex-svg.js": "application/javascript"}


@app.get("/static/{name}", include_in_schema=False)
def static_asset(name: str):
    if name not in _STATIC_ASSETS:
        return Response(status_code=404)
    p = config.HERE / "static" / name
    if not p.is_file():
        return Response(status_code=404)
    return FileResponse(str(p), media_type=_STATIC_ASSETS[name],
                        headers={"Cache-Control": "public, max-age=86400"})



@app.get("/workdirs")
def workdirs():
    """供前端「选择工作目录」补全用：只列工作区内的子目录，天然不会越界。"""
    out: list[str] = []
    try:
        for p in sorted(config.ROOT.rglob("*")):
            if not p.is_dir():
                continue
            rel = p.relative_to(config.ROOT)
            if not rel.parts or len(rel.parts) > 2:
                continue
            if any(part.startswith(".") or part in tools.IGNORE_DIRS for part in rel.parts):
                continue
            out.append(rel.as_posix())
            if len(out) >= 200:
                break
    except OSError:
        pass
    return {"root": str(config.ROOT), "dirs": out}


@app.post("/workdirs")
def create_workdir(body: WorkdirBody):
    """「选择工作目录」弹窗里新建文件夹：复用 _normalize_workdir 保证只落在工作区内。

    前端把「当前选中的目录」拼进 path，因此这里支持 a/b/c 这类嵌套创建；
    拒绝绝对路径、.. 、隐藏目录与超长路径。返回规范化后的相对路径供前端选中。
    """
    raw = (body.path or "").strip()
    if not raw:
        raise HTTPException(400, "请填文件夹名")
    parts = Path(raw.replace("\\", "/")).parts
    if any(part.startswith(".") for part in parts):
        raise HTTPException(400, "不允许创建隐藏目录或以 . 开头的名称")
    rel = _normalize_workdir(raw)          # 内含 resolve / is_relative_to / mkdir
    return {"ok": True, "path": rel}


@app.get("/health")
def health():
    return {
        "version": "0.6.5", "root": str(config.ROOT), "shell": config.SHELL_BIN,
        "db": str(config.DB_PATH), "memory_db": db._MEMORY_MODE,
        "project_mode": bool(config.cfg("PROJECT_MODE")),
        "sandbox": security.seatbelt_ready(),
        "model": config.cfg("DS_MODEL"), "has_api_key": bool(config.cfg("DEEPSEEK_API_KEY")),
        "tools": len(tools.TOOLS), "schema_version": db.SCHEMA_VERSION,
    }


def _normalize_workdir(raw: str) -> str:
    """会话工作目录必须是工作区 ROOT 的子目录；空 = 用 ROOT 本身。"""
    raw = (raw or "").strip().replace("\\", "/")
    if not raw or raw in (".", "./", "/"):
        return ""
    if raw.startswith("/") or raw.startswith("~") or "$" in raw:
        raise HTTPException(400, "工作目录必须是工作区内的相对子目录，不能是绝对路径或含变量")
    p = (config.ROOT / raw).resolve()
    if p == config.ROOT or not p.is_relative_to(config.ROOT):
        raise HTTPException(400, "工作目录必须是工作区目录的子目录（不能越出工作区）")
    if any(part in ("", ".", "..") for part in Path(raw).parts):
        raise HTTPException(400, "工作目录路径不合法（含 .. 或空段）")
    if len(raw) > 200:
        raise HTTPException(400, "工作目录路径过长")
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise HTTPException(400, f"无法创建工作目录：{e}")
    return p.relative_to(config.ROOT).as_posix()


@app.get("/sessions")
def get_sessions():
    return {"sessions": db.list_sessions()}


@app.post("/sessions")
def new_session(body: NewSessionBody | None = None):
    workdir = _normalize_workdir((body.workdir if body else "") or "")
    sid = uuid.uuid4().hex[:10]
    db.ensure_session(sid, "新会话", workdir)
    return {"sid": sid, "workdir": workdir}


@app.delete("/sessions/{sid}")
def remove_session(sid: str):
    """删除会话：数据库 10 张表 + 该会话残留的孤儿附件（无确认框）。

    附件删除（DELETE /uploads）本来就已 p.unlink()；这里补的是「直接删会话」
    时留下的孤儿文件。orphan_upload_paths() 已排除被其它会话引用的路径。
    """
    removed = 0
    sess = db.get_session(sid)
    for rel in db.orphan_upload_paths(sid):
        if not sess:
            break
        tok = config.SESSION_BASE.set(str(sess.get("workdir") or ""))
        try:
            path = tools.safe(rel)
            up_dir = (config.session_base() / "uploads").resolve()
            if not path.is_relative_to(up_dir):
                continue
            if path.is_file():
                path.unlink()
                removed += 1
        except (OSError, PermissionError) as e:
            logger.warning("孤儿附件清理失败 sid=%s path=%s: %s", sid, rel, e)
        finally:
            config.SESSION_BASE.reset(tok)
    db.delete_session(sid)
    return {"ok": True, "deleted_uploads": removed}


@app.post("/sessions/{sid}/title")
def rename_session(sid: str, body: TitleBody):
    title = body.title.strip()
    if not title:
        raise HTTPException(400, "标题不能为空")
    db.ensure_session(sid)
    db.set_title(sid, title, manual=True)      # 长度安全断在 set_title 内，不再 [:60] 生切
    return {"ok": True, "title": title}


@app.get("/history/{sid}")
def history(sid: str):
    sess = db.get_session(sid) or {}
    approvals = db.list_approvals(sid)
    ids = {str(a["id"]) for a in approvals}
    reviews = {k: v for k, v in db.reviews_map().items() if k in ids}
    # 注入消息只给前端加内部标记（db.to_api 的白名单会剥掉，不会发给模型）；
    # archives 是压缩时归档的早期对话，供页面默认折叠展示。
    msgs = prompt.mark_inject(db.load_messages(sid))
    return {"messages": msgs, "last_event": db.last_event(sid),
            "usage": db.usage_totals(sid), "approvals": approvals, "reviews": reviews,
             "archives": db.archives_for_sid(sid),
            "vision_results": db.vision_results_for_sid(sid),
            "workdir": sess.get("workdir") or "", "title": sess.get("title") or "新会话",
            "created_at": sess.get("created_at") or 0}


@app.get("/events/{sid}")
def events(sid: str, since: int = 0):
    return {"events": db.events_since(sid, since)}


# ---------------------------------------------------------------- 主对话流

@app.post("/chat/{sid}")
async def chat(sid: str, body: ChatBody, request: Request):
    text = body.message.strip()
    if not text:
        raise HTTPException(400, "空消息")
    if not config.cfg("DEEPSEEK_API_KEY"):
        raise HTTPException(400, "服务端未设置 DEEPSEEK_API_KEY（可在设置页填入）")

    idem = request.headers.get("Idempotency-Key", "").strip()
    if idem and (sid, idem) in agent.IDEMPOTENCY:
        run = agent.RUNS.get(agent.IDEMPOTENCY[(sid, idem)])
        if run:
            logger.info("幂等命中 sid=%s run=%s", sid, run.run_id)
            return _sse(agent.sse_stream(run, run.start_seq))

    active = db.active_run_for_sid(sid)
    if active and active["status"] in ("queued", "running"):
        return JSONResponse(
            status_code=409,
            content={"run_id": active["run_id"], "status": active["status"],
                     "message": "该会话仍有一轮在运行：可订阅现有流或先停止，不要重复提交"},
        )

    run = agent.new_run(sid, text, idem)
    run.task = asyncio.create_task(agent.run_agent(run, text))
    logger.info("run start sid=%s run=%s len=%d", sid, run.run_id, len(text))
    # 必须传 start_seq：传 0 会把该会话历史所有事件重放一遍，前端把旧消息重复追加，
    # 表现为「刚提交的输入跑到上面中间」；刷新走 /history 按消息表顺序才正常。
    return _sse(agent.sse_stream(run, run.start_seq))


@app.get("/stream/{run_id}")
async def stream(run_id: str, since: int = 0):
    run = agent.RUNS.get(run_id)
    if not run:
        raise HTTPException(404, "该运行不存在（服务重启后内存运行表会清空，请用 /history 恢复会话）")
    return _sse(agent.sse_stream(run, since))


@app.get("/status/{sid}")
def status(sid: str):
    rid = agent.RUNS_BY_SID.get(sid)
    run = agent.RUNS.get(rid) if rid else None
    if run:
        return {"running": run.status in ("queued", "running"), "run_id": run.run_id,
                "status": run.status, "steps": run.steps,
                "in_tokens": run.in_tokens, "out_tokens": run.out_tokens,
                "cost": round(run.cost, 6)}
    recent = db.runs_for_sid(sid, 1)
    r = recent[0] if recent else None
    return {"running": False, "run_id": r["run_id"] if r else None,
            "status": r["status"] if r else "idle", "steps": r["steps"] if r else 0,
            "usage": db.usage_totals(sid)}


@app.get("/runs/{run_id}")
def run_detail(run_id: str):
    r = db.get_run(run_id)
    if not r:
        raise HTTPException(404, "无此运行")
    return r


@app.post("/runs/{run_id}/cancel")
async def cancel(run_id: str):
    ok = agent.cancel_run(run_id)
    if not ok:
        raise HTTPException(404, "该运行已结束或不存在")
    logger.info("cancel requested run=%s", run_id)
    return {"ok": True, "run_id": run_id}


@app.post("/approve/{aid}")
async def approve(aid: str, body: ApproveBody):
    ok, err = agent.resolve_decision(aid, body.decision)
    if not ok:
        raise HTTPException(400 if "必须是" in err or "禁止" in err else 404, err)
    return {"ok": True, "decision": body.decision}


# ---------------------------------------------------------------- v0.5.12 搜索 / AI复核 / 规则台

class ReviewBody(BaseModel):
    approval_id: str = ""
    command: str = ""
    tool: str = ""
    workdir: str = ""
    risk: str = ""


@app.get("/search")
def search(q: str = "", limit: int = 50):
    """本地全文检索：会话标题 + 消息内容。只查 SQLite，不联网、不调模型。"""
    lim = max(1, min(int(limit), 100))
    return {"query": q, "sessions": db.search(q, limit_sessions=lim)}


@app.post("/ai/review")
async def ai_review(body: ReviewBody):
    """辅助人工审批：命令先脱敏，再交给同 key/model 的模型做结构化复核。

    结果只落 ai_reviews 供展示，**绝不改变审批结果与守卫判定**。
    """
    if not config.cfg("DEEPSEEK_API_KEY"):
        raise HTTPException(400, "服务端未设置 DEEPSEEK_API_KEY（可在设置页填入）")
    aid = (body.approval_id or "").strip()
    cmd, tool, risk = body.command, body.tool, body.risk
    wd = (body.workdir or "").strip()
    if aid:
        rec = db.get_approval(aid)
        if not rec:
            raise HTTPException(404, "审批记录不存在")
        try:
            args = json.loads(rec.get("args") or "{}")
        except (json.JSONDecodeError, TypeError):
            args = {}
        cmd = cmd or str(args.get("command") or json.dumps(args, ensure_ascii=False))
        tool = tool or str(rec.get("tool") or "")
        risk = risk or str(rec.get("risk") or "")
        if not wd:
            sess = db.get_session(rec.get("sid") or "")
            wd = str((sess or {}).get("workdir") or "")
    if not str(cmd).strip():
        raise HTTPException(400, "没有待复核的命令")
    root = str(config.ROOT)
    try:
        wd_abs = str(config.expand_path(wd or ""))
    except Exception:
        wd_abs = root
    verdict, err = await review.review_command(cmd, tool, risk, wd_abs or root, root)
    if err:
        logger.warning("AI 复核失败 aid=%s：%s", aid or "-", err)
        raise HTTPException(502, err)
    if aid:
        db.save_review(aid, verdict.get("command_redacted", ""), verdict)
    return {"ok": True, "approval_id": aid, "verdict": verdict}


@app.get("/rules/records")
def rules_records(limit: int = 200):
    """规则页：跨会话审批记录 + 系统判断 + 人工审批 + 已存的 AI 复核结论。"""
    lim = max(1, min(int(limit), 2000))
    reviews = db.reviews_map()
    out = []
    for r in db.list_approval_records(lim):
        try:
            args = json.loads(r.get("args") or "{}")
        except (json.JSONDecodeError, TypeError):
            args = {}
        cmd = args.get("command") or json.dumps(args, ensure_ascii=False)
        level = str(r.get("level") or "")
        if not level:
            level = ("forced" if str(r.get("risk") or "") in
                     ("system_write", "outside_write", "sudo", "hidden_exec") else "approve")
        out.append({
            "id": r["id"], "sid": r["sid"],
            "session_title": r.get("session_title") or "新会话",
            "tool": r["tool"], "command": review.redact(cmd),
            "level": level, "risk": r.get("risk") or "normal",
            "reason": r.get("reason") or "", "ts": r.get("ts") or 0,
            "status": r.get("status") or "", "scope": r.get("scope") or "",
            "review": reviews.get(r["id"]),
            # 复核理由单独给一个顶层字段，规则页「复核理由」列直接用
            "review_reason": str((reviews.get(r["id"]) or {}).get("reason") or ""),
        })
    return {"records": out, "total": len(out)}


# ---------------------------------------------------------------- 配置

@app.get("/config")
def get_config():
    return config.public_config()


@app.post("/config")
def set_config(body: ConfigBody):
    applied, errors = {}, {}
    for k, v in body.changes.items():
        if k in config.SECRET_KEYS:
            errors[k] = "密钥请用 /config/secret 单独设置"
            continue
        ok, err = config.validate_cfg(k, v)
        if not ok:
            errors[k] = err
            continue
        if isinstance(config.DEFAULTS[k], bool) or k in config.BOOL_KEYS:
            value = bool(v)
        elif k in config.FLOAT_KEYS:
            value = float(v)
        elif isinstance(config.DEFAULTS[k], int) or k in config.INT_KEYS:
            value = int(v)
        else:
            value = str(v)
        config.set_cfg(k, value)
        db.set_config(k, str(value))
        applied[k] = value
    if errors:
        return JSONResponse(status_code=400, content={"applied": applied, "errors": errors})
    return {"ok": True, "applied": applied}


@app.post("/config/secret")
def set_secret(body: SecretBody):
    if body.api_key is not None:
        config.set_cfg("DEEPSEEK_API_KEY", body.api_key.strip())
    if body.search_api_key is not None:
        config.set_cfg("SEARCH_API_KEY", body.search_api_key.strip())
    if body.vlm_api_key is not None:
        config.set_cfg("VLM_API_KEY", body.vlm_api_key.strip())
    return {"ok": True, "has_api_key": bool(config.cfg("DEEPSEEK_API_KEY")),
            "has_search_key": bool(config.cfg("SEARCH_API_KEY")),
            "has_vlm_key": bool(config.cfg("VLM_API_KEY")),
            "vlm_ready": bool(vlm.enabled())}


# ---------------------------------------------------------------- 文件 / 导出

# 只允许「文档类」附件：Office / PDF / 图片 / 网页 / Markdown / 数据文本。
# 可执行文件、脚本、压缩包、二进制垃圾一律拒收（前端 accept 只是提示，这里才是硬过滤）。
UPLOAD_ALLOWED_EXTS = frozenset({
    # Office / 文档
    "doc", "docx", "xls", "xlsx", "xlsm", "ppt", "pptx", "pps", "ppsx",
    "odt", "ods", "odp", "rtf", "vsd", "vsdx", "pdf", "csv", "tsv",
    # Markdown / 文本 / 数据 / 网页
    "md", "markdown", "txt", "text", "log", "json", "jsonl", "xml",
    "html", "htm", "xhtml", "yaml", "yml", "toml", "ini", "cfg", "conf",
    "tex", "rst", "epub", "mobi", "svg",
    # 图片
    "png", "jpg", "jpeg", "gif", "bmp", "webp", "tif", "tiff", "heic", "heif", "ico",
})


@app.get("/upload-policy")
def upload_policy():
    return {"exts": sorted(UPLOAD_ALLOWED_EXTS),
            "accept": ",".join("." + e for e in sorted(UPLOAD_ALLOWED_EXTS)),
            "vlm_ready": bool(vlm.enabled()), "vlm_auto": False}


class VlmParseBody(BaseModel):
    path: str
    mode: str = "auto"
    pages: str | None = None
    force: bool = False


def _is_transient_filename(name: str) -> bool:
    """临时文件不进附件 / 产出清单：Office 半成品、下载残片、编辑器锁文件等。"""
    low = str(name or "").lower()
    return (not low or low.startswith(("_tmp_", "~$", ".~lock.", "."))
            or low.endswith((".tmp", ".part", ".crdownload", ".swp", ".partial")))


def _artifact_file_info(base: Path, rel: str):
    """登记事件也要过物理文件校验：不存在、0B、越界、临时名一律不显示。"""
    rel = str(rel or "").strip().replace("\\", "/")
    if not rel or rel.startswith("/") or rel.startswith("uploads/"):
        return None
    parts = Path(rel).parts
    if ".." in parts or "" in parts or _is_transient_filename(Path(rel).name):
        return None
    try:
        p = (base / rel).resolve()
        if not p.is_relative_to(base) or not p.is_file():
            return None
        st = p.stat()
        if st.st_size <= 0:
            return None
        return p, st
    except OSError:
        return None


def _upload_entries(sid: str) -> list[dict]:
    """从事件流重建「当前仍存在」的上传附件；删除事件抵消上传事件。

    额外做一次物理校验：手工删掉的旧文件不再留在列表里，临时 / 0B 文件也不显示。
    """
    added: dict[str, int] = {}
    removed: set[str] = set()
    for e in db.events_since(sid, 0):
        payload = e.get("payload") or {}
        path = payload.get("path")
        if not path:
            continue
        if e["kind"] == "file_uploaded":
            added[path] = int(payload.get("size") or 0)
            removed.discard(path)
        elif e["kind"] == "file_deleted":
            removed.add(path)
            added.pop(path, None)
    sess = db.get_session(sid) or {}
    tok = config.SESSION_BASE.set(str(sess.get("workdir") or ""))
    try:
        base = config.session_base().resolve()
        rows = []
        for raw in added:
            if raw in removed:
                continue
            rel = str(raw or "").strip().replace("\\", "/")
            if (not rel.startswith("uploads/") or rel.count("/") != 1
                    or ".." in rel or not rel.split("/", 1)[1]
                    or _is_transient_filename(Path(rel).name)):
                continue
            try:
                p = (base / rel).resolve()
                if not p.is_relative_to(base) or not p.is_file():
                    continue
                st = p.stat()
                if st.st_size <= 0:
                    continue
                rows.append({"path": rel, "size": st.st_size})
            except OSError:
                continue
        return rows
    finally:
        config.SESSION_BASE.reset(tok)

# ---------------------------------------------------------------- 工具清单 / 产出文件

@app.get("/tools")
def tool_list():
    """「工具」页数据源：每个工具的说明、参数、守卫分级与依赖状态。"""
    out = []
    for t in tools.TOOLS:
        f = t["function"]
        p = f.get("parameters") or {}
        props = p.get("properties") or {}
        req = set(p.get("required") or [])
        out.append({
            "name": f["name"], "description": f.get("description", ""),
            "params": [{"name": k, "type": (v.get("type") or ""),
                        "required": k in req, "desc": v.get("description", "")}
                       for k, v in props.items()],
            "guard": security.tool_policy(f["name"]),
        })
    od, ms = office.deps(), mysql_tool.status()
    for x in out:
        if x["name"] == "office":
            x["available"] = all(od.values())
            x["deps"] = ", ".join(k for k, v in od.items() if not v) or "python-docx / python-pptx / openpyxl 齐全"
        elif x["name"] == "mysql":
            x["available"] = ms["available"]
            x["deps"] = ("pymysql 已装" if ms["available"] else "缺 pymysql") + \
                        (" · 凭据已配置" if ms["configured"] else " · 未配置 MYSQL_USER / MYSQL_PASSWORD")
        else:
            x["available"] = True
            x["deps"] = "内置"
    return {"tools": out, "office": od, "mysql": ms}


@app.get("/artifacts/{sid}")
def list_artifacts(sid: str, limit: int = 60):
    """本会话可下载的产出文件：工具登记过的 + 扫描工作目录兜底（bash 生成的文件）。

    只列会话工作目录内、当前真实存在且非 0B 的文件；登记事件只是候选，
    旧事件里残留的临时文件 / 已被删掉的文件不会显示。下载链接由服务端生成，
    CentOS 子路径部署会自动带 /harness 前缀。
    """
    sess = db.get_session(sid) or {}
    tok = config.SESSION_BASE.set(str(sess.get("workdir") or ""))
    try:
        base = config.session_base().resolve()
        registered: dict[str, dict] = {}
        for e in db.events_since(sid, 0):
            pl = e.get("payload") or {}
            rel = pl.get("path")
            if e["kind"] == "artifact" and rel:
                registered[str(rel).strip().replace("\\", "/")] = pl
        skip = set(tools.IGNORE_DIRS) | {"uploads", ".harness_snapshots"}
        scan_depth = max(0, min(int(config.cfg("ARTIFACT_SCAN_DEPTH") or 0), 6))
        max_mb = max(1, min(int(config.cfg("ARTIFACT_MAX_MB") or 200), 2048))
        max_files = max(1, min(int(config.cfg("ARTIFACT_MAX_FILES") or 60), 500))
        max_bytes = max_mb * 1024 * 1024
        found: dict[str, dict] = {}

        for rel, pl in registered.items():
            parts = Path(rel).parts
            if any(x in skip for x in parts[:-1]):
                continue
            info = _artifact_file_info(base, rel)
            if not info:
                continue
            _, st = info
            if st.st_size > max_bytes:
                continue
            found[rel] = {"path": rel, "size": st.st_size,
                          "mtime": float(pl.get("ts") or st.st_mtime), "source": "registered"}

        candidates: list[Path] = []
        if base.is_dir() and scan_depth:
            for n in range(1, scan_depth + 1):
                try:
                    candidates.extend(base.glob("/".join(["*"] * n)))
                except OSError:
                    pass
        for p in candidates:
            if not p.is_file() or p.name.startswith("."):
                continue
            parts = p.relative_to(base).parts
            if any(x in skip for x in parts[:-1]):
                continue
            rel = p.relative_to(base).as_posix()
            if rel.startswith("uploads/"):
                continue
            info = _artifact_file_info(base, rel)
            if not info:
                continue
            _, st = info
            if st.st_size > max_bytes:
                continue
            it = found.get(rel)
            if it:
                it.update({"size": st.st_size, "mtime": max(it["mtime"], st.st_mtime),
                           "source": "registered" if rel in registered else "scanned"})
            else:
                found[rel] = {"path": rel, "size": st.st_size,
                              "mtime": st.st_mtime, "source": "scanned"}
        rows = sorted(found.values(), key=lambda x: x["mtime"], reverse=True)[:min(max(1, limit), max_files)]
        for r in rows:
            r["url"] = _file_url(r["path"], sid)
        return {"files": rows}
    finally:
        config.SESSION_BASE.reset(tok)


@app.get("/uploads/{sid}")
def list_uploads(sid: str):
    return {"files": [dict(e, url=_file_url(e["path"], sid))
                      for e in _upload_entries(sid)]}


@app.delete("/uploads/{sid}")
def delete_upload(sid: str, body: DeleteUploadBody):
    rel = (body.path or "").strip().replace("\\", "/")
    # 只允许删自己上传的文件，绝不能拿这个接口删工作区里的任意文件
    if (not rel.startswith("uploads/") or rel.count("/") != 1
            or ".." in rel or not rel.split("/", 1)[1]):
        raise HTTPException(400, "只能删除本会话上传的附件")
    sess = db.get_session(sid)
    if not sess:
        raise HTTPException(404, "会话不存在")
    tok = config.SESSION_BASE.set(str(sess.get("workdir") or ""))
    try:
        p = tools.safe(rel)
        up_dir = (config.session_base() / "uploads").resolve()
        if not p.is_relative_to(up_dir):
            raise HTTPException(400, "非法路径")
        existed = p.is_file()
        if existed:
            p.unlink()
    except PermissionError as e:
        raise HTTPException(403, str(e))
    finally:
        config.SESSION_BASE.reset(tok)
    db.append_event(sid, "file_deleted", {"path": rel, "ts": time.time()})
    logger.info("upload deleted sid=%s path=%s existed=%s", sid, rel, existed)
    return {"ok": True, "path": rel, "existed": existed}


@app.post("/upload/{sid}")
async def upload(sid: str, background_tasks: BackgroundTasks,
                 file: UploadFile = File(...)):
    name = Path(file.filename or "upload.bin").name
    if not name or name in (".", ".."):
        raise HTTPException(400, "非法文件名")
    ext = name.rsplit(".", 1)[1].lower() if "." in name else ""
    if ext not in UPLOAD_ALLOWED_EXTS:
        raise HTTPException(400, f"不支持的文件类型：{('.' + ext) if ext else '无扩展名'}；"
                            "仅允许上传 Office / PDF / 图片 / HTML / Markdown / JSON / TXT / XML 等文档")
    rel = f"uploads/{int(time.time())}-{name}"
    sess = db.get_session(sid) or {}
    tok = config.SESSION_BASE.set(str(sess.get("workdir") or ""))
    try:
        dst = tools.safe(rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        data = await file.read()
        dst.write_bytes(data)
    finally:
        config.SESSION_BASE.reset(tok)
    db.append_event(sid, "file_uploaded", {"path": rel, "size": len(data), "ts": time.time()})
    logger.info("upload sid=%s path=%s bytes=%d", sid, rel, len(data))
    # 上传只落盘：不做任何自动解析。等用户提交指令后，由 Agent 调用 vision 工具，
    # 并把用户本轮指令作为 VLM 提示词（见 tools.run_vision / vlm.vision）。
    out = {"ok": True, "path": rel, "size": len(data)}
    return out


# ---------------------------------------------------------------- 多模态 VLM 解析

def _attach_vlm_text(sid: str, name: str, text: str, meta: dict | None = None) -> None:
    """把解析结果作为一条 user 消息写回会话：模型下一轮能看到，刷新页面也能看到。

    用 VLM_MARK 前缀让前端换标题；不新增 SSE 事件类型、不改 prompt.py。
    长度按 MAX_OBS_CHARS 掐头去尾，避免一张图的识别结果把上下文撑爆。
    """
    meta = meta or {}
    def _clock(sec):
        try:
            return time.strftime("%H:%M:%S", time.localtime(float(sec)))
        except (TypeError, ValueError, OSError):
            return ""

    bits = [f"模型 {meta.get('model') or config.cfg('VLM_MODEL')}"]
    if meta.get("side"):
        bits.append(f"{meta['side']}px")
    if meta.get("kind") == "pdf":
        bits.append(f"{meta.get('pages')}/{meta.get('total')} 页")
    if meta.get("started_at"):
        bits.append(f"开始 {_clock(meta['started_at'])}")
    if meta.get("finished_at"):
        bits.append(f"完成 {_clock(meta['finished_at'])}")
    if meta.get("ms") is not None:
        bits.append(f"{meta['ms'] / 1000:.1f}s")
    if meta.get("cached"):
        bits.append("缓存命中")
    bits.append(f"prompt {meta.get('prompt_version') or vlm.prompt_version()}")
    head = " · ".join(str(x) for x in bits)
    note = "> 机器识别结果，引用原文/数字前请与附件核对；带「存疑」的条目不要当事实使用。"
    cap = int(config.cfg("MAX_OBS_CHARS"))
    body = text if len(text) <= cap else (
        text[:int(cap * 0.6)] + "\n…[解析结果过长，中段省略]…\n" + text[-int(cap * 0.4):])
    msgs = db.load_messages(sid)
    msgs.append({"role": "user", "ts": time.time(),
                 "content": f"{vlm.VLM_MARK} {name}\n{head}\n{note}\n\n{body}"})
    db.save_messages(sid, msgs)


async def _vlm_bg_parse(sid: str, rel: str, name: str, data: bytes) -> None:
    """已停用：上传不再自动解析。保留仅供旧会话数据兼容，新链路不调用。"""
    state, brief = "ok", ""
    t0 = time.time()
    timing = {}
    try:
        text, meta = await asyncio.to_thread(vlm.parse_full, name, data)
        t1 = time.time()
        meta = dict(meta or {})
        meta.setdefault("ms", int((t1 - t0) * 1000))
        meta["started_at"], meta["finished_at"] = t0, t1
        timing = {k: meta[k] for k in ("started_at", "finished_at", "ms")}
        _attach_vlm_text(sid, name, text, meta)
        brief = text[:4000]
    except Exception as e:                         # noqa: BLE001
        state, brief = "error", str(e)
        logger.warning("vlm parse failed sid=%s path=%s err=%s", sid, rel, e)
        _attach_vlm_failure(sid, name, str(e))
    finally:
        db.append_event(sid, "vlm_done",
                        {"path": rel, "state": state, "text": brief,
                         "ts": time.time(), **timing})


def _attach_vlm_failure(sid: str, name: str, err: str) -> None:
    """解析失败也要让模型知道「附件存在但没读成」，否则它只能瞎猜或去 bash 探查。"""
    msgs = db.load_messages(sid)
    msgs.append({"role": "user", "ts": time.time(), "content": (
        f"{vlm.VLM_FAIL_MARK} {name}\n"
        f"原因：{err}\n"
        "处理建议：调用 vision(path) 重试一次；仍失败就向用户说明是网关/超时问题，请其点「重新解析」。"
    )})
    db.save_messages(sid, msgs)


@app.get("/vlm/result/{sid}")
def vlm_result(sid: str, path: str = ""):
    """前端轮询自动解析结果。只读事件流，不碰磁盘；不新增 SSE 事件类型。"""
    wanted = (path or "").strip()
    for e in reversed(db.events_since(sid, 0)):
        payload = e.get("payload") or {}
        if str(payload.get("path") or "") != wanted:
            continue
        if e["kind"] == "vlm_done":
            return {"state": payload.get("state") or "ok",
                    "text": str(payload.get("text") or ""),
                    "started_at": payload.get("started_at"),
                    "finished_at": payload.get("finished_at"),
                    "ms": payload.get("ms")}
        if e["kind"] == "vlm_pending":
            return {"state": "pending"}
        if e["kind"] == "file_deleted":
            return {"state": "deleted"}
    return {"state": "none"}


def _vlm_read_upload(sid: str, rel: str) -> tuple[str, bytes]:
    """只允许读本会话 uploads/ 下的文件，和 DELETE /uploads 同一套路径校验。"""
    rel = (rel or "").strip().replace("\\", "/")
    if (not rel.startswith("uploads/") or rel.count("/") != 1
            or ".." in rel or not rel.split("/", 1)[1]):
        raise HTTPException(400, "只能解析本会话上传的附件")
    sess = db.get_session(sid) or {}
    tok = config.SESSION_BASE.set(str(sess.get("workdir") or ""))
    try:
        p = tools.safe(rel)
        up_dir = (config.session_base() / "uploads").resolve()
        if not p.is_relative_to(up_dir) or not p.is_file():
            raise HTTPException(404, "附件不存在")
        return p.name, p.read_bytes()
    except PermissionError as e:
        raise HTTPException(403, str(e))
    finally:
        config.SESSION_BASE.reset(tok)


@app.post("/vlm/parse/{sid}")
async def vlm_parse_upload(sid: str, body: VlmParseBody):
    """手动重新解析（VLM 刚配好 / 自动解析失败时用），结果同样写回会话。"""
    if not vlm.enabled():
        raise HTTPException(400, "未配置 VLM：请设置 VLM_API_KEY 环境变量及 VLM_BASE_URL / VLM_MODEL")
    name, data = _vlm_read_upload(sid, body.path)
    if not vlm.supported(name):
        raise HTTPException(400, f"该文件类型不支持 VLM 解析：{name}")
    t0 = time.time()
    try:
        text, meta = await run_in_threadpool(
            vlm.parse_full, name, data,
            mode=body.mode, pages=body.pages, force=body.force)
    except Exception as e:                         # noqa: BLE001
        raise HTTPException(502, f"VLM 解析失败：{e}")
    t1 = time.time()
    meta = dict(meta or {})
    meta.setdefault("ms", int((t1 - t0) * 1000))
    meta["started_at"] = t0
    meta["finished_at"] = t1
    _attach_vlm_text(sid, name, text, meta)
    return {"ok": True, "path": body.path, "text": text, "meta": meta}


@app.get("/files/{path:path}")
def download(path: str, sid: str = ""):
    sess = db.get_session(sid) if sid else None
    tok = config.SESSION_BASE.set(str((sess or {}).get("workdir") or ""))
    try:
        p = tools.safe(path)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    finally:
        config.SESSION_BASE.reset(tok)
    if not p.is_file():
        raise HTTPException(404, "文件不存在")
    # filename 交给 starlette 做 RFC 5987 编码；手写 header 遇中文文件名会触发 latin-1 编码错误
    return FileResponse(str(p), filename=p.name)


@app.get("/export/{sid}")
def export_md(sid: str):
    msgs = db.load_messages(sid)
    lines = [f"# 会话 {sid}", "", f"导出时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
             f"工作区：`{config.ROOT}`", "", "---", ""]
    for m in msgs:
        role = m["role"]
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(m.get("ts") or 0)) \
            if m.get("ts") else ""
        if role == "system":
            if m.get("compacted"):
                lines += ["## 上下文摘要", "", m.get("content") or "", ""]
            continue
        if role == "user":
            lines += [f"## 用户{f' · {stamp}' if stamp else ''}", "", m.get("content") or "", ""]
        elif role == "assistant":
            if m.get("content"):
                lines += [f"## Agent{f' · {stamp}' if stamp else ''}", "", m["content"], ""]
            for t in m.get("tool_calls") or []:
                f = t.get("function", {})
                lines += [f"### 调用 `{f.get('name','')}`", "", "```json",
                          f.get("arguments", ""), "```", ""]
        elif role == "tool":
            lines += ["<details><summary>工具返回</summary>", "", "```text",
                      (m.get("content") or "")[:8000], "```", "", "</details>", ""]
    text = "\n".join(lines) + "\n"
    fname = f"harness-{sid}.md"
    return Response(text, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# ---------------------------------------------------------------- 审计 / 用量 / 任务


# ---------------------------------------------------------------- 记忆 / 技能（纯 Markdown 文件库）

@app.get("/library/{kind}")
def library_list(kind: str):
    library.check_kind(kind)
    return {"kind": kind, "items": library.list_items(kind),
            "root": str(library.root(kind))}


@app.get("/library/{kind}/{name}")
def library_get(kind: str, name: str, file: str = ""):
    """file 查询参数用于技能 Level 2：按需读 references/*.md，不新增路由。"""
    try:
        content = library.read_extra(kind, name, file) if file else library.get_item(kind, name)
        return {"name": name, "content": content, "file": file}
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(400 if isinstance(e, ValueError) else 404, str(e))


@app.post("/library/{kind}")
def library_put(kind: str, body: LibraryBody):
    try:
        return library.put_item(kind, body.name, body.content)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/library/skills/import-zip")
async def library_import_zip(file: UploadFile = File(...), name: str = Form("")):
    """从本机选择 zip 包导入技能文件夹（含 SKILL.md 及脚本 / 样式 / 参考文档）。"""
    try:
        data = await file.read()
        return library.import_zip("skills", data, name)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/library/{kind}/import")
def library_import(kind: str, body: LibraryBody):
    """从 URL 拉取 Markdown，或直接粘贴内容，存成一个技能 / 记忆文件。"""
    try:
        return library.import_item(kind, body.name, body.url or "", body.content)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/library/{kind}/{name}")
def library_delete(kind: str, name: str):
    try:
        return library.delete_item(kind, name)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/audit/{sid}")
def audit(sid: str):
    return db.audit_for_sid(sid)


@app.delete("/rules/{sid}")
def clear_rules(sid: str):
    for r in db.list_rules(sid):
        db.delete_rule(sid, r["rule_key"])
    return {"ok": True}


@app.get("/usage")
def usage(sid: str | None = None):
    return db.usage_totals(sid)


@app.get("/jobs/{sid}")
def jobs(sid: str):
    return {"jobs": db.list_jobs(sid)}


@app.get("/diffs/{sid}")
def diffs(sid: str):
    return {"diffs": db.list_diffs(sid)}


if __name__ == "__main__":
    import uvicorn
    mode = "项目开发模式" if config.cfg("PROJECT_MODE") else "普通模式"
    sb = " + Seatbelt" if security.seatbelt_ready() else ""
    print(f"mojave-harness v0.6.5\n工作区: {config.ROOT}\nShell:  {config.SHELL_BIN}\n"
          f"数据库: {config.DB_PATH}\n模式:   {mode}{sb}\n"
          f"工具:   {len(tools.TOOLS)} 个\n模型:   {config.cfg('DS_MODEL')}\n"
          f"打开:   http://127.0.0.1:{int(config.cfg('PORT'))}")
    if not config.cfg("DEEPSEEK_API_KEY"):
        print("⚠️  未设置 DEEPSEEK_API_KEY：可在网页「设置」里填入，或启动时用环境变量")
    uvicorn.run(app, host="127.0.0.1", port=int(config.cfg("PORT")),
                loop="asyncio", http="h11", log_level="warning")
