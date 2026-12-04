"""MySQL 读写工具。

凭据只从启动环境变量读（MYSQL_USER / MYSQL_PASSWORD），不落库、不回传前端、
不注入 bash 子进程。连接地址 / 端口 / 默认库走设置页。

安全口径：
- query / tables / describe 只读，守卫判 auto；工具内部再做一次只读 SQL 校验，
  即使模型绕过守卫也写不进去。
- execute 会改动数据，守卫判 approve，必须人工在审批卡上点一次。
- 禁止多语句、注释夹带、字符串字面量里的关键字伪装；pymysql 不开 CLIENT.MULTI_STATEMENTS。
"""
from __future__ import annotations

import re
from . import config

_READ_HEAD = {"SELECT", "WITH", "SHOW", "DESCRIBE", "DESC", "EXPLAIN"}
_WRITE_HEAD = {"INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "ALTER",
               "DROP", "TRUNCATE", "RENAME"}
_FORBID_READ = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|TRUNCATE|REPLACE|RENAME|GRANT|REVOKE|"
    r"SET|CALL|USE|LOAD|OUTFILE|DUMPFILE|LOAD_FILE|INTO|HANDLER|LOCK|UNLOCK)\b", re.I)
_COMMENT = re.compile(r"/\*.*?\*/|--[^\n]*|#[^\n]*", re.S)
_LITERAL = re.compile(r"'(?:''|\\.|[^'\\])*'|\"(?:\"\"|\\.|[^\"\\])*\"|`[^`]*`", re.S)
_TABLE_NAME = re.compile(r"^[A-Za-z0-9_$]+$")


def deps() -> dict[str, bool]:
    try:
        __import__("pymysql")
        return {"pymysql": True}
    except Exception:                                        # noqa: BLE001
        return {"pymysql": False}


def status() -> dict:
    d = deps()
    return {"available": d["pymysql"],
            "configured": bool(config.cfg("MYSQL_USER") and config.cfg("MYSQL_PASSWORD")),
            "host": str(config.cfg("MYSQL_HOST")), "port": int(config.cfg("MYSQL_PORT")),
            "database": str(config.cfg("MYSQL_DB")), "deps": d}


def _clean(sql: str) -> str:
    """去注释、去字面量、去首尾空白与结尾分号；返回用于分级判定的骨架。"""
    s = _COMMENT.sub(" ", str(sql or ""))
    s = _LITERAL.sub(" '' ", s)
    return s.strip().rstrip(";").strip()


def classify(sql: str) -> str:
    """只读 / 写 / 非法。工具内部二次把关，不依赖守卫。"""
    s = _clean(sql)
    if not s:
        raise ValueError("SQL 不能为空")
    if ";" in s:
        raise ValueError("一次只允许执行一条 SQL，不要写分号拼接多语句")
    head = re.split(r"\s+|\(", s, 1)[0].upper()
    if head in _READ_HEAD:
        bad = _FORBID_READ.search(s)
        if bad:
            raise ValueError(f"只读查询里不允许出现 {bad.group(0).upper()}（防止 SELECT 夹带写入）")
        return "read"
    if head in _WRITE_HEAD:
        return "write"
    raise ValueError(f"不支持的 SQL 起始语句 {head}；只读用 SELECT/SHOW/DESCRIBE/EXPLAIN，写入用 INSERT/UPDATE/DELETE/DDL")


def _connect():
    try:
        import pymysql
    except Exception as e:                                   # noqa: BLE001
        raise RuntimeError("MySQL 工具需要 pymysql，请 pip install -r requirements.txt 后重启") from e
    user = str(config.cfg("MYSQL_USER") or "").strip()
    pwd = str(config.cfg("MYSQL_PASSWORD") or "")
    if not user or not pwd:
        raise RuntimeError("未配置 MySQL 凭据：请在启动环境变量里设置 MYSQL_USER / MYSQL_PASSWORD")
    try:
        return pymysql.connect(
            host=str(config.cfg("MYSQL_HOST") or "127.0.0.1"),
            port=int(config.cfg("MYSQL_PORT") or 3306),
            user=user, password=pwd,
            database=str(config.cfg("MYSQL_DB") or "") or None,
            charset="utf8mb4",
            connect_timeout=max(1, int(config.cfg("MYSQL_TIMEOUT") or 10)),
            read_timeout=max(1, int(config.cfg("MYSQL_TIMEOUT") or 10)),
            write_timeout=max(1, int(config.cfg("MYSQL_TIMEOUT") or 10)),
            client_flag=0,          # 不开 MULTI_STATEMENTS
            autocommit=False,
        )
    except Exception as e:                                   # noqa: BLE001
        # 绝不把带凭据的 DSN 拼进错误信息
        raise RuntimeError(f"MySQL 连接失败：{type(e).__name__}: {e}") from None


def _rows_text(cur, limit: int) -> str:
    cols = [d[0] for d in (cur.description or [])]
    rows = cur.fetchmany(limit)
    out = [" | ".join(_c(x) for x in cols), "-" * 40]
    out += [" | ".join(_c(x) for x in r) for r in rows]
    if len(rows) == limit:
        out.append(f"…（最多返回 {limit} 行，已截断）")
    out.append(f"（共返回 {len(rows)} 行）")
    return "\n".join(out)


def _c(x) -> str:
    return "" if x is None else str(x)


def run(action: str, sql: str = "", table: str = "", limit: int | None = None) -> str:
    act = str(action or "").strip().lower()
    cap = max(1, min(int(limit or config.cfg("MYSQL_MAX_ROWS") or 200), 2000))
    if act == "tables":
        sql, act = "SHOW TABLES", "query"
    elif act == "describe":
        t = str(table or "").strip()
        if not _TABLE_NAME.fullmatch(t):
            raise ValueError("table 只能含字母、数字、下划线和 $")
        sql, act = f"DESCRIBE `{t}`", "query"
    elif act in ("query", "read"):
        act = "query"
    elif act in ("execute", "write"):
        act = "execute"
    else:
        raise ValueError("action 只能是 query / execute / tables / describe")

    kind = classify(sql)
    if act == "query" and kind != "read":
        raise ValueError("query 只能执行只读 SQL；写操作请用 action=execute（需人工审批）")
    if act == "execute" and kind != "write":
        raise ValueError("execute 只能执行写 SQL；只读请用 action=query")

    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            if act == "execute":
                conn.commit()
                return (f"[MySQL 写入完成] 影响 {cur.rowcount} 行"
                        + (f" · lastrowid={cur.lastrowid}" if cur.lastrowid else ""))
            return "[MySQL 只读结果]\n" + _rows_text(cur, cap)
    except Exception:
        try:
            conn.rollback()
        except Exception:                                    # noqa: BLE001
            pass
        raise
    finally:
        try:
            conn.close()
        except Exception:                                    # noqa: BLE001
            pass
