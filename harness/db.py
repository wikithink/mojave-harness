"""SQLite 持久化：schema 版本迁移、启动备份、事件/会话/审批/AI复核/运行/用量/任务/diff/配置。

所有公开操作统一套 db_safe，文件库写入失败时带现有数据回退内存库并重试。
"""
from __future__ import annotations

import functools
import json
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from . import config

SCHEMA_VERSION = 7

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta(version INTEGER);
CREATE TABLE IF NOT EXISTS sessions(
    sid TEXT PRIMARY KEY, title TEXT, created_at REAL, updated_at REAL,
    title_manual INTEGER DEFAULT 0, auto_titled INTEGER DEFAULT 0,
    workdir TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS messages(
    sid TEXT, seq INTEGER, role TEXT, content TEXT, tool_calls TEXT,
    tool_call_id TEXT, name TEXT, reasoning_content TEXT, compacted INTEGER DEFAULT 0,
    ts REAL DEFAULT 0,
    PRIMARY KEY(sid, seq));
CREATE TABLE IF NOT EXISTS events(
    sid TEXT, seq INTEGER, kind TEXT, payload TEXT, ts REAL,
    PRIMARY KEY(sid, seq));
CREATE TABLE IF NOT EXISTS approvals(
    id TEXT PRIMARY KEY, sid TEXT, tool TEXT, args TEXT, reason TEXT,
    status TEXT, ts REAL, scope TEXT DEFAULT '', risk TEXT DEFAULT '',
    run_id TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS approval_rules(
    sid TEXT, rule_key TEXT, scope TEXT, created_at REAL, expires_at REAL,
    PRIMARY KEY(sid, rule_key));
CREATE TABLE IF NOT EXISTS runs(
    run_id TEXT PRIMARY KEY, sid TEXT, status TEXT,
    started_at REAL, ended_at REAL, steps INTEGER DEFAULT 0,
    inp TEXT DEFAULT '', inp_tokens INTEGER DEFAULT 0, out_tokens INTEGER DEFAULT 0,
    total_tokens INTEGER DEFAULT 0, cost REAL DEFAULT 0, model TEXT DEFAULT '',
    idempotency_key TEXT DEFAULT '', last_error TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS usage(
    id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT, run_id TEXT, model TEXT,
    in_tokens INTEGER, out_tokens INTEGER, ts REAL);
CREATE TABLE IF NOT EXISTS jobs(
    job_id TEXT PRIMARY KEY, sid TEXT, command TEXT, workdir TEXT, status TEXT,
    pid INTEGER, started_at REAL, ended_at REAL, exit_code INTEGER, log_path TEXT);
CREATE TABLE IF NOT EXISTS diffs(
    id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT, run_id TEXT, path TEXT,
    diff_text TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS audit_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT, kind TEXT, text TEXT,
    run_id TEXT DEFAULT '', ts REAL);
CREATE INDEX IF NOT EXISTS idx_audit_sid ON audit_log(sid, id DESC);
-- v0.5.11：AI 复核结论按审批 id 落库，规则页与审批卡共用同一份结果。
-- 只是辅助记录，绝不参与 guard 判定。
CREATE TABLE IF NOT EXISTS ai_reviews(
    approval_id TEXT PRIMARY KEY, command_redacted TEXT, verdict TEXT, created_at REAL);
-- v0.5.16 / v0.6.4：VLM 识别结果缓存。key = sha256(规范化字节):model:prompt版本:mode:page
-- 老库开库自动建表（CREATE TABLE IF NOT EXISTS），不搬运任何数据。
CREATE TABLE IF NOT EXISTS vlm_cache(
    key TEXT PRIMARY KEY, text TEXT NOT NULL, kind TEXT, model TEXT,
    ms INTEGER, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_vlm_cache_created ON vlm_cache(created_at);
"""

# 老库补列（幂等）
EXTRA_COLUMNS = {
    "approvals": {"scope": "TEXT DEFAULT ''", "risk": "TEXT DEFAULT ''",
                  "level": "TEXT DEFAULT ''", "run_id": "TEXT DEFAULT ''"},
    "sessions": {"title_manual": "INTEGER DEFAULT 0",
                 "auto_titled": "INTEGER DEFAULT 0",
                 "workdir": "TEXT DEFAULT ''"},
    "messages": {"ts": "REAL DEFAULT 0"},
}

DB_LOCK = threading.RLock()
_MEMORY_MODE = False


def _backup() -> None:
    if not config.DB_PATH.exists():
        return
    try:
        ts = time.strftime("%Y%m%d-%H%M%S")
        dst = config.BACKUP_DIR / f"harness-{ts}.db"
        shutil.copy2(config.DB_PATH, dst)
        keep = int(config.cfg("BACKUP_KEEP"))
        files = sorted(config.BACKUP_DIR.glob("harness-*.db"))
        for f in files[:-keep] if keep > 0 else []:
            f.unlink(missing_ok=True)
    except (OSError, shutil.Error) as e:
        print(f"⚠️  数据库备份跳过：{e}")


_backup()
try:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    _db = sqlite3.connect(str(config.DB_PATH), check_same_thread=False)
except (sqlite3.OperationalError, OSError):
    _db = sqlite3.connect(":memory:", check_same_thread=False)
    _MEMORY_MODE = True
_db.row_factory = sqlite3.Row


def _fallback_to_memory() -> None:
    global _db, _MEMORY_MODE
    if _MEMORY_MODE:
        return
    _MEMORY_MODE = True
    old, snapshot = _db, {}
    try:
        with DB_LOCK:
            tables = [r[0] for r in old.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")]
            for t in tables:
                snapshot[t] = old.execute(f"SELECT * FROM {t}").fetchall()
    except sqlite3.Error:
        snapshot = {}
    try:
        old.close()
    except sqlite3.Error:
        pass
    _db = sqlite3.connect(":memory:", check_same_thread=False)
    _db.row_factory = sqlite3.Row
    with DB_LOCK, _db:
        _db.executescript(SCHEMA)
        for t, rows in snapshot.items():
            if not rows:
                continue
            cols = list(rows[0].keys())
            ph = ",".join("?" for _ in cols)
            try:
                _db.executemany(f"INSERT OR REPLACE INTO {t}({','.join(cols)}) VALUES({ph})",
                                [tuple(r[c] for c in cols) for r in rows])
            except sqlite3.Error:
                pass
    print("⚠️  SQLite 文件写入失败，已带现有数据回退内存库；本次进程内可用，重启后会话会丢失")


def db_safe(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except sqlite3.OperationalError:
            if _MEMORY_MODE:
                raise
            _fallback_to_memory()
            return fn(*a, **kw)
    return wrapper


def db_init() -> None:
    global _db, _MEMORY_MODE
    try:
        with DB_LOCK, _db:
            _db.executescript(SCHEMA)
            for table, cols in EXTRA_COLUMNS.items():
                have = {r[1] for r in _db.execute(f"PRAGMA table_info({table})")}
                for col, ddl in cols.items():
                    if col not in have:
                        _db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
            _db.execute("CREATE TABLE IF NOT EXISTS _probe(x)")
            _db.execute("INSERT INTO _probe VALUES(1)")
            _db.execute("DROP TABLE _probe")
            row = _db.execute("SELECT MAX(version) FROM schema_meta").fetchone()
            ver = row[0] or 0
            if ver < SCHEMA_VERSION:
                _db.execute("DELETE FROM schema_meta")
                _db.execute("INSERT INTO schema_meta(version) VALUES(?)", (SCHEMA_VERSION,))
    except sqlite3.OperationalError as e:
        print(f"⚠️  SQLite 文件不可写（{e}），已回退内存库；重启后会话会丢失")
        _db = sqlite3.connect(":memory:", check_same_thread=False)
        _db.row_factory = sqlite3.Row
        _MEMORY_MODE = True
        with DB_LOCK, _db:
            _db.executescript(SCHEMA)
            _db.execute("INSERT INTO schema_meta(version) VALUES(?)", (SCHEMA_VERSION,))
    # 残留 pending 审批一律按拒绝处理（fail-safe）
    with DB_LOCK, _db:
        _db.execute("UPDATE approvals SET status='denied:restart' WHERE status='pending'")
        _db.execute("UPDATE jobs SET status='lost', ended_at=? WHERE status='running'", (time.time(),))
        _db.execute("UPDATE runs SET status='cancelled', ended_at=?, last_error='服务重启' "
                    "WHERE status IN ('running','queued')", (time.time(),))
    _cleanup_events()


def _cleanup_events() -> None:
    days = int(config.cfg("EVENT_RETENTION_DAYS"))
    if days <= 0:
        return
    # 状态型事件不能清：file_uploaded / file_deleted 是附件清单的唯一数据源，
    # artifact 是「生成文件」登记的产出。删掉它们会让开了保留期的用户
    # 一觉醒来附件列表和下载快链全空。只清流式/审计类的过程事件。
    keep = ("file_uploaded", "file_deleted", "artifact")
    with DB_LOCK, _db:
        _db.execute(
            "DELETE FROM events WHERE ts < ? AND kind NOT IN (?,?,?)",
            (time.time() - days * 86400, *keep))


def load_saved_config() -> None:
    """载入持久化的非敏感运行时配置。"""
    with DB_LOCK:
        rows = _db.execute("SELECT key,value FROM config").fetchall()
    upgraded: dict[str, str] = {}
    for r in rows:
        k, v = r["key"], r["value"]
        if k in config.PERSIST_DENY or k not in config.DEFAULTS:
            continue
        # 老库里存的是「旧默认值」时才迁移；用户主动改过的值一律尊重
        if k in config.DEFAULT_UPGRADES:
            old, new = config.DEFAULT_UPGRADES[k]
            if str(v).strip() == old:
                v = new
                upgraded[k] = new
        if k == "DS_MODEL" and str(v).strip() in config.MODEL_UPGRADES:
            v = config.MODEL_UPGRADES[str(v).strip()]
            upgraded[k] = v
        coerced = config._coerce(k, v)
        ok, _ = config.validate_cfg(k, coerced)
        if ok:
            config.set_cfg(k, coerced)
    for k, v in upgraded.items():
        try:
            set_config(k, v)
        except Exception:
            pass


# ---------------------------------------------------------------- 会话

@db_safe
def ensure_session(sid: str, title: str = "新会话", workdir: str = "") -> None:
    now = time.time()
    with DB_LOCK, _db:
        _db.execute("INSERT OR IGNORE INTO sessions(sid,title,created_at,updated_at,workdir) "
                    "VALUES(?,?,?,?,?)", (sid, title, now, now, workdir or ""))
        _db.execute("UPDATE sessions SET updated_at=? WHERE sid=?", (now, sid))


@db_safe
def list_sessions() -> list[dict]:
    # 按创建时间倒排，最新的在最上面；重命名/发消息不会改变顺序
    with DB_LOCK:
        rows = _db.execute(
            "SELECT sid,title,created_at,updated_at,title_manual,auto_titled,workdir "
            "FROM sessions ORDER BY created_at DESC, rowid DESC").fetchall()
    return [{"sid": r["sid"], "title": r["title"], "created_at": r["created_at"],
             "updated_at": r["updated_at"], "workdir": r["workdir"] or "",
             "title_manual": bool(r["title_manual"]), "auto_titled": bool(r["auto_titled"])}
            for r in rows]


@db_safe
def get_session(sid: str) -> dict | None:
    with DB_LOCK:
        r = _db.execute("SELECT * FROM sessions WHERE sid=?", (sid,)).fetchone()
    return dict(r) if r else None


@db_safe
def set_title(sid: str, title: str, manual: bool = False) -> bool:
    """自动标题只在用户未手动改名、且尚未自动生成过时写入。"""
    title = str(title or "").strip()
    # 最后防线也不生切：超长时在最后一个自然断点断，加省略号
    if len(title) > 60:
        cut = title[:60]
        bp = max(cut.rfind(" "), cut.rfind("，"), cut.rfind("。"), cut.rfind("、"),
                 cut.rfind("/"), cut.rfind("-"))
        title = (cut[:bp].rstrip(".,/-_ ") if bp >= 20 else cut.rstrip(".,/-_ ")) + "…"
    if not title:
        return False
    with DB_LOCK, _db:
        r = _db.execute("SELECT title_manual,auto_titled FROM sessions WHERE sid=?", (sid,)).fetchone()
        if r is None:
            _db.execute("INSERT OR IGNORE INTO sessions(sid,title,created_at,updated_at) "
                        "VALUES(?,?,?,?)", (sid, title, time.time(), time.time()))
        elif not manual and (r["title_manual"] or r["auto_titled"]):
            return False
        if manual:
            _db.execute("UPDATE sessions SET title=?,title_manual=1,auto_titled=1 WHERE sid=?",
                        (title, sid))
        else:
            _db.execute("UPDATE sessions SET title=?,auto_titled=1 WHERE sid=?", (title, sid))
    return True


@db_safe
def delete_session(sid: str) -> None:
    with DB_LOCK, _db:
        # ai_reviews 用 approval_id 关联，删 approvals 之前先删复核结论
        _db.execute("DELETE FROM ai_reviews WHERE approval_id IN "
                    "(SELECT id FROM approvals WHERE sid=?)", (sid,))
        for t in ("sessions", "messages", "events", "approvals", "approval_rules", "audit_log",
                  "runs", "usage", "jobs", "diffs"):
            _db.execute(f"DELETE FROM {t} WHERE sid=?", (sid,))


def row_to_msg(r: sqlite3.Row) -> dict:
    m: dict[str, Any] = {"role": r["role"], "content": r["content"]}
    if r["tool_calls"]:
        m["tool_calls"] = json.loads(r["tool_calls"])
    for k in ("tool_call_id", "name", "reasoning_content"):
        if r[k]:
            m[k] = r[k]
    if r["compacted"]:
        m["compacted"] = True
    m["ts"] = float(r["ts"] or 0)
    return m


@db_safe
def load_messages(sid: str) -> list[dict]:
    with DB_LOCK:
        rows = _db.execute("SELECT * FROM messages WHERE sid=? ORDER BY seq", (sid,)).fetchall()
    return [row_to_msg(r) for r in rows]


@db_safe
def save_messages(sid: str, msgs: list[dict]) -> None:
    with DB_LOCK, _db:
        _db.execute("DELETE FROM messages WHERE sid=?", (sid,))
        for i, m in enumerate(msgs):
            _db.execute(
                "INSERT INTO messages(sid,seq,role,content,tool_calls,tool_call_id,name,"
                "reasoning_content,compacted,ts) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (sid, i, m["role"], m.get("content"),
                 json.dumps(m["tool_calls"], ensure_ascii=False) if m.get("tool_calls") else None,
                 m.get("tool_call_id"), m.get("name"), m.get("reasoning_content"),
                 1 if m.get("compacted") else 0,
                 float(m.get("ts") or time.time())),
            )
        _db.execute("UPDATE sessions SET updated_at=? WHERE sid=?", (time.time(), sid))


_API_KEYS = ("role", "content", "tool_calls", "tool_call_id", "name", "reasoning_content")


def to_api(msgs: list[dict]) -> list[dict]:
    """发给模型时剥掉内部字段（compacted / ts 等），避免接口报未知字段。"""
    return [{k: m[k] for k in _API_KEYS if k in m and m[k] is not None} for m in msgs]


# ---------------------------------------------------------------- 事件

@db_safe
def append_event(sid: str, kind: str, payload: Any) -> int:
    with DB_LOCK, _db:
        seq = _db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE sid=?", (sid,)).fetchone()[0]
        _db.execute("INSERT INTO events(sid,seq,kind,payload,ts) VALUES(?,?,?,?,?)",
                    (sid, seq, kind, json.dumps(payload, ensure_ascii=False), time.time()))
    return seq


@db_safe
def events_since(sid: str, since: int) -> list[dict]:
    with DB_LOCK:
        rows = _db.execute("SELECT seq,kind,payload FROM events WHERE sid=? AND seq>? ORDER BY seq",
                           (sid, since)).fetchall()
    return [{"seq": r["seq"], "kind": r["kind"], "payload": json.loads(r["payload"])} for r in rows]


@db_safe
def last_event(sid: str) -> int:
    with DB_LOCK:
        return _db.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE sid=?", (sid,)).fetchone()[0]


@db_safe
def session_uploads(sid: str) -> list[str]:
    """本会话仍存在的上传附件相对路径（供运行时上下文列出，模型才知道该调哪个 path）。"""
    seen: list[str] = []
    gone: set[str] = set()
    for e in events_since(sid, 0):
        k = e.get("kind")
        path = str((e.get("payload") or {}).get("path") or "")
        if not path:
            continue
        if k == "file_uploaded":
            seen.append(path)
        elif k == "file_deleted":
            gone.add(path)
    return [x for x in seen if x not in gone]


def vision_results_for_sid(sid: str) -> list[dict]:
    """指令驱动解析的结果卡（events.kind='vision_result'），供 /history 挂回用户气泡下。"""
    with DB_LOCK:
        rows = _db.execute("SELECT seq,ts,payload FROM events WHERE sid=? "
                           "AND kind='vision_result' ORDER BY seq", (sid,)).fetchall()
    out: list[dict] = []
    for row in rows:
        try:
            o = json.loads(row["payload"])
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(o, dict):
            o["seq"], o["ts"] = row["seq"], row["ts"]
            out.append(o)
    return out


def archives_for_sid(sid: str) -> list[dict]:
    """压缩时归档的早期消息（events.kind='archive'），供 /history 折叠展示。

    这些事件只入库、不推 SSE；模型上下文仍是压缩后的，页面记录却不缺一段。
    老会话若在本功能之前压缩过，当时没有归档，查不到就是真丢了。
    """
    with DB_LOCK:
        rows = _db.execute("SELECT seq,ts,payload FROM events WHERE sid=? "
                           "AND kind='archive' ORDER BY seq", (sid,)).fetchall()
    out: list[dict] = []
    for r in rows:
        try:
            a = json.loads(r["payload"])
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(a, dict):
            continue
        a["seq"], a["ts"] = r["seq"], r["ts"]
        out.append(a)
    return out


# ---------------------------------------------------------------- 审批

@db_safe
def record_approval(aid: str, sid: str, tool: str, args: dict, reason: str,
                    risk: str = "", run_id: str = "", level: str = "") -> None:
    with DB_LOCK, _db:
        _db.execute("INSERT INTO approvals(id,sid,tool,args,reason,status,ts,scope,risk,run_id,level)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (aid, sid, tool, json.dumps(args, ensure_ascii=False), reason,
                     "pending", time.time(), "", risk, run_id, level))


@db_safe
def list_approvals(sid: str) -> list[dict]:
    """会话历史里重建审批卡用（状态 / 风险 / 时间都在，刷新与切换会话不丢）。"""
    with DB_LOCK:
        return [dict(r) for r in _db.execute(
            "SELECT id,tool,args,reason,status,ts,scope,risk,run_id,level FROM approvals "
            "WHERE sid=? ORDER BY ts ASC", (sid,))]


@db_safe
def finish_approval(aid: str, status: str, scope: str = "") -> None:
    with DB_LOCK, _db:
        _db.execute("UPDATE approvals SET status=?, scope=? WHERE id=?", (status, scope, aid))


@db_safe
def add_rule(sid: str, key: str, scope: str = "session", ttl: int = 86400) -> None:
    now = time.time()
    with DB_LOCK, _db:
        _db.execute("INSERT OR REPLACE INTO approval_rules(sid,rule_key,scope,created_at,expires_at)"
                    " VALUES(?,?,?,?,?)", (sid, key, scope, now, now + ttl))


@db_safe
def has_rule(sid: str, key: str) -> bool:
    with DB_LOCK:
        r = _db.execute("SELECT expires_at FROM approval_rules WHERE sid=? AND rule_key=?",
                        (sid, key)).fetchone()
    if not r:
        return False
    if r["expires_at"] and r["expires_at"] < time.time():
        with DB_LOCK, _db:
            _db.execute("DELETE FROM approval_rules WHERE sid=? AND rule_key=?", (sid, key))
        return False
    return True


@db_safe
def list_rules(sid: str) -> list[dict]:
    with DB_LOCK:
        rows = _db.execute("SELECT * FROM approval_rules WHERE sid=? ORDER BY created_at DESC", (sid,)).fetchall()
    return [dict(r) for r in rows]


@db_safe
def delete_rule(sid: str, key: str) -> None:
    with DB_LOCK, _db:
        _db.execute("DELETE FROM approval_rules WHERE sid=? AND rule_key=?", (sid, key))


# ---------------------------------------------------------------- 运行 / 用量

@db_safe
def create_run(run_id: str, sid: str, inp: str, model: str, idempotency_key: str = "") -> None:
    with DB_LOCK, _db:
        _db.execute("INSERT INTO runs(run_id,sid,status,started_at,inp,model,idempotency_key)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (run_id, sid, "queued", time.time(), inp, model, idempotency_key))
        _db.execute("UPDATE sessions SET updated_at=? WHERE sid=?", (time.time(), sid))


@db_safe
def update_run(run_id: str, **fields) -> None:
    if not fields:
        return
    keys = ",".join(f"{k}=?" for k in fields)
    with DB_LOCK, _db:
        _db.execute(f"UPDATE runs SET {keys} WHERE run_id=?", (*fields.values(), run_id))


@db_safe
def get_run(run_id: str) -> dict | None:
    with DB_LOCK:
        r = _db.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    return dict(r) if r else None


@db_safe
def active_run_for_sid(sid: str) -> dict | None:
    with DB_LOCK:
        r = _db.execute("SELECT * FROM runs WHERE sid=? AND status IN ('queued','running') "
                        "ORDER BY started_at DESC LIMIT 1", (sid,)).fetchone()
    return dict(r) if r else None


@db_safe
def runs_for_sid(sid: str, limit: int = 20) -> list[dict]:
    with DB_LOCK:
        rows = _db.execute("SELECT * FROM runs WHERE sid=? ORDER BY started_at DESC LIMIT ?",
                           (sid, limit)).fetchall()
    return [dict(r) for r in rows]


@db_safe
def add_usage(sid: str, run_id: str, model: str, tin: int, tout: int) -> None:
    if not (tin or tout):
        return
    now = time.time()
    cin = float(config.cfg("PRICE_IN_PER_M"))
    cout = float(config.cfg("PRICE_OUT_PER_M"))
    cost = tin / 1e6 * cin + tout / 1e6 * cout
    with DB_LOCK, _db:
        _db.execute("INSERT INTO usage(sid,run_id,model,in_tokens,out_tokens,ts) VALUES(?,?,?,?,?,?)",
                    (sid, run_id, model, tin, tout, now))
        _db.execute("UPDATE runs SET inp_tokens=inp_tokens+?, out_tokens=out_tokens+?, "
                    "total_tokens=total_tokens+?, cost=cost+? WHERE run_id=?",
                    (tin, tout, tin + tout, cost, run_id))


@db_safe
def usage_totals(sid: str | None = None) -> dict:
    with DB_LOCK:
        if sid:
            r = _db.execute("SELECT COALESCE(SUM(in_tokens),0),COALESCE(SUM(out_tokens),0),"
                            "COALESCE(SUM(in_tokens+out_tokens),0) FROM usage WHERE sid=?", (sid,)).fetchone()
            c = _db.execute("SELECT COALESCE(SUM(cost),0) FROM runs WHERE sid=?", (sid,)).fetchone()
        else:
            r = _db.execute("SELECT COALESCE(SUM(in_tokens),0),COALESCE(SUM(out_tokens),0),"
                            "COALESCE(SUM(in_tokens+out_tokens),0) FROM usage").fetchone()
            c = _db.execute("SELECT COALESCE(SUM(cost),0) FROM runs").fetchone()
    return {"in_tokens": r[0], "out_tokens": r[1], "total_tokens": r[2], "cost": c[0]}


# ---------------------------------------------------------------- 后台任务 / diff / 配置

@db_safe
def save_job(job_id: str, sid: str, command: str, workdir: str, log_path: str) -> None:
    with DB_LOCK, _db:
        _db.execute("INSERT INTO jobs(job_id,sid,command,workdir,status,pid,started_at,log_path)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (job_id, sid, command, workdir, "running", 0, time.time(), log_path))


@db_safe
def update_job(job_id: str, **fields) -> None:
    if not fields:
        return
    keys = ",".join(f"{k}=?" for k in fields)
    with DB_LOCK, _db:
        _db.execute(f"UPDATE jobs SET {keys} WHERE job_id=?", (*fields.values(), job_id))


@db_safe
def get_job(job_id: str) -> dict | None:
    with DB_LOCK:
        r = _db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    return dict(r) if r else None


@db_safe
def list_jobs(sid: str, limit: int = 20) -> list[dict]:
    with DB_LOCK:
        rows = _db.execute("SELECT * FROM jobs WHERE sid=? ORDER BY started_at DESC LIMIT ?",
                           (sid, limit)).fetchall()
    return [dict(r) for r in rows]


@db_safe
def save_diff(sid: str, run_id: str, path: str, diff_text: str) -> None:
    with DB_LOCK, _db:
        _db.execute("INSERT INTO diffs(sid,run_id,path,diff_text,ts) VALUES(?,?,?,?,?)",
                    (sid, run_id, path, diff_text, time.time()))


@db_safe
def list_diffs(sid: str, limit: int = 30) -> list[dict]:
    with DB_LOCK:
        rows = _db.execute("SELECT * FROM diffs WHERE sid=? ORDER BY ts DESC LIMIT ?",
                           (sid, limit)).fetchall()
    return [dict(r) for r in rows]


@db_safe
def set_config(key: str, value: str) -> None:
    if key in config.PERSIST_DENY:
        return
    with DB_LOCK, _db:
        _db.execute("INSERT OR REPLACE INTO config(key,value) VALUES(?,?)", (key, value))


@db_safe
def get_config(key: str) -> str | None:
    with DB_LOCK:
        r = _db.execute("SELECT value FROM config WHERE key=?", (key,)).fetchone()
    return r["value"] if r else None


# ---------------------------------------------------------------- 审计

@db_safe
def log_audit(sid: str, kind: str, text: str, run_id: str = "") -> None:
    """守卫判定 / 越界读取 / 快照等信息落库，供右上角「审计」抽屉查看。

    v0.5.9：这些信息不进入会话流（SSE 不再推 audit 事件）。抽屉读库表，
    所以 auto 放行的轮次也一定有记录 —— 实机「审计按钮没新增记录」的真因。
    """
    with DB_LOCK, _db:
        _db.execute("INSERT INTO audit_log(sid,kind,text,run_id,ts) VALUES(?,?,?,?,?)",
                    (sid, str(kind)[:40], str(text)[:1200], run_id, time.time()))


@db_safe
def audit_for_sid(sid: str) -> dict:
    with DB_LOCK:
        ap = [dict(r) for r in _db.execute(
            "SELECT * FROM approvals WHERE sid=? ORDER BY ts DESC LIMIT 100", (sid,))]
        runs = [dict(r) for r in _db.execute(
            "SELECT * FROM runs WHERE sid=? ORDER BY started_at DESC LIMIT 30", (sid,))]
        jobs = [dict(r) for r in _db.execute(
            "SELECT * FROM jobs WHERE sid=? ORDER BY started_at DESC LIMIT 30", (sid,))]
        diffs = [dict(r) for r in _db.execute(
            "SELECT id,path,ts,length(diff_text) AS chars FROM diffs WHERE sid=? "
            "ORDER BY ts DESC LIMIT 30", (sid,))]
        rules = [dict(r) for r in _db.execute(
            "SELECT * FROM approval_rules WHERE sid=?", (sid,))]
        events = [dict(r) for r in _db.execute(
            "SELECT id,kind,text,run_id,ts FROM audit_log WHERE sid=? "
            "ORDER BY id DESC LIMIT 100", (sid,))]
    return {"approvals": ap, "runs": runs, "jobs": jobs, "diffs": diffs,
            "rules": rules, "events": events}


# ---------------------------------------------------------------- v0.5.11 搜索 / 复核台 / 孤儿附件

def _like(q: str) -> str:
    """LIKE 通配符转义，避免用户输入的 % / _ 变成通配。"""
    esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return "%" + esc + "%"


def _snippet(content: str, q: str, width: int = 100) -> str:
    low, needle = str(content or ""), q.lower()
    i = low.lower().find(needle)
    if i < 0:
        return low[:width * 2]
    a, b = max(0, i - width), min(len(low), i + len(q) + width * 2)
    return ("…" if a else "") + low[a:b] + ("…" if b < len(low) else "")


@db_safe
def search(q: str, limit_sessions: int = 50, limit_hits: int = 8) -> list[dict]:
    """全文检索会话标题 + 消息内容，按会话分组返回命中片段。

    只做本地 SQLite LIKE，不联网、不调模型。q 已由调用方 strip。
    """
    q = str(q or "").strip()
    if not q:
        return []
    pat = _like(q)
    with DB_LOCK:
        sess = _db.execute(
            "SELECT DISTINCT s.sid, s.title, s.created_at, s.updated_at FROM sessions s "
            "LEFT JOIN messages m ON m.sid=s.sid "
            "WHERE s.title LIKE ? ESCAPE '\\' OR m.content LIKE ? ESCAPE '\\' "
            "ORDER BY s.updated_at DESC, s.created_at DESC LIMIT ?",
            (pat, pat, int(limit_sessions))).fetchall()
        out = []
        for sr in sess:
            sid = sr["sid"]
            title_hit = q.lower() in str(sr["title"] or "").lower()
            rows = _db.execute(
                "SELECT seq,role,content,ts FROM messages WHERE sid=? "
                "AND content LIKE ? ESCAPE '\\' ORDER BY seq LIMIT ?",
                (sid, pat, int(limit_hits))).fetchall()
            hits = []
            if title_hit:
                hits.append({"seq": -1, "role": "title", "ts": sr["created_at"],
                             "snippet": _snippet(str(sr["title"] or ""), q)})
            for r in rows:
                hits.append({"seq": r["seq"], "role": r["role"], "ts": r["ts"],
                             "snippet": _snippet(str(r["content"] or ""), q)})
            out.append({"sid": sid, "title": sr["title"] or "新会话",
                        "created_at": sr["created_at"], "updated_at": sr["updated_at"],
                        "hits": hits, "total_hits": len(hits)})
    return out


@db_safe
def list_approval_records(limit: int = 200) -> list[dict]:
    """规则页数据：跨会话的审批记录（含系统判断 level / 人工审批 status）。"""
    with DB_LOCK:
        rows = _db.execute(
            "SELECT a.id,a.sid,a.tool,a.args,a.reason,a.status,a.ts,a.scope,a.risk,"
            "a.run_id,a.level,s.title AS session_title FROM approvals a "
            "LEFT JOIN sessions s ON s.sid=a.sid ORDER BY a.ts DESC LIMIT ?",
            (int(limit),)).fetchall()
        return [dict(r) for r in rows]


@db_safe
def save_review(approval_id: str, command_redacted: str, verdict: dict) -> None:
    with DB_LOCK, _db:
        _db.execute("INSERT OR REPLACE INTO ai_reviews"
                    "(approval_id,command_redacted,verdict,created_at) VALUES(?,?,?,?)",
                    (str(approval_id), str(command_redacted)[:4000],
                     json.dumps(verdict, ensure_ascii=False), time.time()))


@db_safe
def reviews_map() -> dict[str, dict]:
    with DB_LOCK:
        rows = _db.execute("SELECT approval_id,verdict,created_at FROM ai_reviews").fetchall()
    out = {}
    for r in rows:
        try:
            v = json.loads(r["verdict"])
            v["reviewed_at"] = r["created_at"]
            out[r["approval_id"]] = v
        except (json.JSONDecodeError, TypeError):
            continue
    return out


@db_safe
def get_approval(aid: str) -> dict | None:
    with DB_LOCK:
        r = _db.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
    return dict(r) if r else None


@db_safe
def orphan_upload_paths(sid: str) -> list[str]:
    """删除会话时待清理的孤儿附件：本会话上传且未删除、且不被其它会话引用。

    多个会话可能共享同一个 workdir 的 uploads/ 目录，所以必须排除被其它会话
    仍在引用的路径，绝不误删别处的附件。
    """
    with DB_LOCK:
        mine = _db.execute("SELECT kind,payload FROM events WHERE sid=? "
                           "AND kind IN ('file_uploaded','file_deleted') ORDER BY seq",
                           (sid,)).fetchall()
        others = _db.execute("SELECT payload FROM events WHERE sid<>? "
                             "AND kind='file_uploaded'", (sid,)).fetchall()
    added: dict[str, bool] = {}
    for r in mine:
        try:
            p = (json.loads(r["payload"]) or {}).get("path")
        except (json.JSONDecodeError, TypeError):
            continue
        if not p:
            continue
        if r["kind"] == "file_uploaded":
            added[p] = True
        else:
            added.pop(p, None)
    used_elsewhere = set()
    for r in others:
        try:
            p = (json.loads(r["payload"]) or {}).get("path")
        except (json.JSONDecodeError, TypeError):
            continue
        if p:
            used_elsewhere.add(p)
    return [p for p in added if p.startswith("uploads/") and ".." not in p
            and p.count("/") == 1 and p not in used_elsewhere]



# ---------------------------------------------------------------- VLM 识别结果缓存（v0.5.16 / v0.6.4）

@db_safe
def vlm_cache_get(key: str) -> dict | None:
    """命中返回 {text, kind, model, ms}，未命中返回 None。"""
    with DB_LOCK:
        row = _db.execute(
            "SELECT text, kind, model, ms FROM vlm_cache WHERE key=?", (key,)).fetchone()
    if not row:
        return None
    return {"text": row["text"], "kind": row["kind"],
            "model": row["model"], "ms": row["ms"]}


@db_safe
def vlm_cache_put(key: str, text: str, *, kind: str = "image",
                  model: str = "", ms: int = 0) -> None:
    """写入并顺带清理过期行。VLM_CACHE=False 时调用方不进来。"""
    days = int(config.cfg("VLM_CACHE_DAYS") or 0)
    cutoff = time.time() - max(0, days) * 86400
    with DB_LOCK, _db:
        _db.execute("INSERT OR REPLACE INTO vlm_cache(key,text,kind,model,ms,created_at) "
                    "VALUES(?,?,?,?,?,?)", (key, text, kind, model, ms, time.time()))
        if days > 0:
            _db.execute("DELETE FROM vlm_cache WHERE created_at < ?", (cutoff,))
