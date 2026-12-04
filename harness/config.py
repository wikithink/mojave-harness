"""配置中心：默认值 / 环境变量 / 运行时可变配置 / 路径与上下文。

安全相关项（工作区、预授权集合、沙箱模式）只在启动时从环境变量读，
运行时不可放宽，避免被界面或模型诱导绕过。
"""
from __future__ import annotations

import contextvars
import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

PACKAGE_DIR = Path(__file__).resolve().parent
HERE = PACKAGE_DIR.parent

ROOT = Path(os.getenv("AGENT_ROOT", str(HERE / "workspace"))).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
DB_PATH = Path(os.getenv("HARNESS_DB", str(HERE / "harness.db"))).resolve()
LOG_DIR = Path(os.getenv("HARNESS_LOG_DIR", str(HERE / "logs"))).resolve()
BACKUP_DIR = Path(os.getenv("HARNESS_BACKUP_DIR", str(HERE / "backups"))).resolve()
JOB_LOG_DIR = LOG_DIR / "jobs"
SNAPSHOT_DIR = HERE / ".harness_snapshots"
for _d in (LOG_DIR, BACKUP_DIR, JOB_LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)

SHELL_BIN = "/bin/zsh" if Path("/bin/zsh").exists() else "/bin/bash"
HOME = Path.home()

# 运行时上下文：仅对当前工具调用生效（asyncio.to_thread 会自动复制 context）
ALLOW_OUTSIDE = contextvars.ContextVar("allow_outside", default=False)
BYPASS_SANDBOX = contextvars.ContextVar("bypass_sandbox", default=False)
# 会话工作目录（相对 ROOT 的子目录），每个会话创建时锁定，整个会话不可改
SESSION_BASE = contextvars.ContextVar("session_base", default="")


def session_base() -> Path:
    """当前会话的根目录：不指定时就是工作区 ROOT。"""
    rel = str(SESSION_BASE.get() or "").strip()
    if not rel:
        return ROOT
    p = (ROOT / rel).resolve()
    return p if p.is_relative_to(ROOT) else ROOT


def expand_path(p) -> Path:
    """把用户给的路径展开成绝对路径：相对路径以「会话工作目录」为基准。"""
    s = os.path.expandvars(str(p))
    if s.startswith("~"):
        s = str(HOME) + s[1:]
    q = Path(s)
    if not q.is_absolute():
        q = session_base() / q
    try:
        return q.resolve()
    except (OSError, RuntimeError):
        return q


def _temp_dirs() -> tuple[Path, ...]:
    out: list[Path] = []
    for raw in ("/tmp", "/private/tmp", "/var/tmp", tempfile.gettempdir()):
        try:
            out.append(Path(raw).resolve())
        except (OSError, RuntimeError):
            continue
    return tuple(dict.fromkeys(out))


# 写系统临时目录不需要审批（用户口径：/tmp 本来就是随手写的，怕的是把系统搞坏）。
# macOS 上 /tmp 是 /private/tmp 的软链，且 $TMPDIR 通常在 /private/var/folders/.../T，
# 三个都收进来，避免 resolve() 之后判定失效。
TEMP_WRITE_DIRS = _temp_dirs()


def is_temp_write(p: Path) -> bool:
    try:
        q = Path(str(p)).resolve()
    except (OSError, RuntimeError):
        q = Path(str(p))
    # 工作区常常就放在 /tmp 下（测试夹具、部分用户配置）。此时不能因为「在 /tmp 下」
    # 就把「工作区内但不在本会话目录」的路径也放行，否则会话工作目录锁定会被绕过。
    if q.is_relative_to(ROOT):
        return False
    return any(q == d or q.is_relative_to(d) for d in TEMP_WRITE_DIRS)

PREAUTH_CMDS_DEFAULT = """
mkdir, touch, cp, mv, rm, ln, sed, perl, awk, chmod, tar, unzip, zip,
python3, python, python3.12, pip, pip3, pytest, tox, uv,
node, npm, npx, yarn, pnpm, tsc, esbuild, vite, jest,
go, cargo, rustc, make, cmake, gcc, clang, swift, java, javac, mvn, gradle,
ruby, bundle, php, composer, git, curl, wget, jq, sqlite3, docker,
"""
# 注意：bash / sh / zsh 不放进默认预授权 —— `curl x | sh` 这类管道执行必须弹审批卡。
# 自定义脚本请把脚本文件名（如 deploy.sh）加进 PREAUTH_CMDS。
PREAUTH_GIT_DEFAULT = "add,commit,checkout,switch,restore,merge,rebase,stash,reset,clean"

DEFAULTS: dict = {
    # 模型（deepseek-flash 现对应 DeepSeek-V4.1-Flash-1017；旧的 deepseek-v4-flash 已下线）
    "DS_MODEL": "deepseek-flash",
    "DS_BASE_URL": "https://api.deepseek.com",
    "DEEPSEEK_API_KEY": "",                    # 敏感，不落库、不回传前端
    # MySQL 工具：凭据只从启动环境变量 MYSQL_USER / MYSQL_PASSWORD 读；
    # 地址、端口、默认库可在设置页改。写库走审批卡，读库免审批。
    "MYSQL_HOST": "127.0.0.1",
    "MYSQL_PORT": 3306,
    "MYSQL_DB": "",
    "MYSQL_USER": "",                          # 敏感（环境变量）
    "MYSQL_PASSWORD": "",                      # 敏感（环境变量）
    "MYSQL_TIMEOUT": 10,
    "MYSQL_MAX_ROWS": 200,
    "THINKING": False,
    # 推理强度：主对话请求里的 reasoning_effort 参数值，默认 high。
    # 与 THINKING（是否输出思考过程）是两件事：前者控制模型推理深度，后者控制前端展示。
    "REASONING_EFFORT": "high",               # low | medium | high
    # 外网代理：默认关。开启后所有外网请求先直连，连不上再用本地代理重试一次。
    # 典型值是 Clash / Surge 一类本机 HTTP 代理端口。
    "PROXY_ENABLED": False,
    "WEB_PROXY": "http://127.0.0.1:7890",
    # 模型调用重试（429 / 5xx / 连接抖动）。0 = 关闭重试。
    "LLM_RETRY_MAX": 2,
    "LLM_RETRY_BASE_DELAY": 0.8,              # 秒，指数退避的基数，单次上限 8s
    # 循环与上下文
    "CTX_BUDGET": 65536,
    "KEEP_RECENT": 8,
    "MAX_STEPS": 30,
    "COMPACT_MODE": "summary",                # summary | truncate | off
    "SUMMARIZE_MODEL": "",                    # 空 = 同 DS_MODEL
    # 多模态 VLM（上传图片 / PDF 时用它把内容转成文字，再交给主模型看）。
    # VLM_API_KEY 只从启动环境变量读入，不落库、不回传前端；其余项可在设置页改。
    # 示例：VLM_BASE_URL=http://113.59.64.88:8087/v1  VLM_MODEL=qwen3-vl-8b
    # 本地文件无法给远端当 URL，一律用 data:…;base64 内嵌下发（OpenAI 兼容格式）。
    "VLM_BASE_URL": "",
    "VLM_MODEL": "",
    "VLM_API_KEY": "",                        # 敏感；启动时用环境变量 VLM_API_KEY 传入
    "VLM_AUTO": False,                        # 已停用：上传不再自动解析，保留键兼容旧库
    "VLM_TIMEOUT": 150.0,                    # 秒；实测单张 28s + 网关排队，60s 会把自己掐死
    "VLM_MAX_MB": 12,                        # 单文件大小上限 MB（base64 会膨胀约 1/3）
    "VLM_PROMPT": "请帮我识别并描述这张图片中的内容；若是文档 / PDF，请提取并整理其中的文字、表格与关键数据。",
    # —— VLM 场景化提质（v0.5.16 / v0.6.4）。默认值保守，关掉即回到上一版行为。
    "VLM_TEMPERATURE": 0.1,
    "VLM_MAX_TOKENS": 1600,
    "VLM_MAX_SIDE": 1920,             # 最长边；0 = 关闭缩放
    "VLM_JPEG_QUALITY": 88,
    "VLM_TILE_RATIO": 2.5,            # 高/宽超过此值纵向切片；0 = 不切
    "VLM_DEEP": False,                 # 二次校验（延迟约翻倍）
    "VLM_RETRY_MAX": 2,               # 429/5xx/超时重试次数；0 = 关闭
    "VLM_RETRY_BASE_DELAY": 0.8,
    "VLM_CACHE": True,
    "VLM_CACHE_DAYS": 30,
    "VLM_CONCURRENCY": 2,             # 全局唯一闸门，PDF 页级共用
    "VLM_PROMPT_VERSION": "p2",
    "VLM_PDF_MAX_PAGES": 20,          # 硬上限，超出截断并标记
    "VLM_PDF_DPI": 150,
    "VLM_PDF_TEXT_FIRST": True,
    "VLM_PDF_TEXT_MIN_CHARS": 100,
    "VLM_PDF_TEXT_RATIO": 0.8,
    "VLM_PDF_CONCURRENCY": 2,
    "VLM_PDF_TIMEOUT": 90.0,
    "VLM_PENDING_WAIT": 20.0,         # 「上传后立刻发送」时最多等解析多少秒
    "SUMMARIZE_MAX_INPUT": 24000,
    "COMPACT_USE_REAL_TOKENS": False,
    # 归档（压缩时只入库、供页面回看，不进模型上下文）
    # 含 ```mermaid 的消息走 ARCHIVE_HARD_MAX_CHARS：图源码被截断就永远画不出来。
    "ARCHIVE_MAX_CHARS": 32000,
    "ARCHIVE_HARD_MAX_CHARS": 120000,
    "ARCHIVE_REASONING_CHARS": 1200,          # 0 = 不保留思考过程
    # 工具
    "MAX_OBS_CHARS": 30000,
    "CLIP_TAIL_RATIO": 0.4,                  # 长输出截断时留给尾部的比例（报错/结论常在这里）
    "BASH_DEFAULT_TIMEOUT": 120,
    "BASH_MAX_TIMEOUT": 300,
    "MAX_CONCURRENT_TOOLS": 6,
    "MAX_CONCURRENT_TURNS": 2,
    "JOB_MAX": 6,
    "JOB_MAX_LOG_BYTES": 2_000_000,
    # 用量成本（默认 0：不显示金额，按服务商实际单价自行填）
    "PRICE_IN_PER_M": 0.0,
    "PRICE_OUT_PER_M": 0.0,
    # 会话标题（用模型自动生成，可手动改名）
    # 20s：标题是非流式独立请求，模型首 token 可能慢；旧值 10s 比 HTTP 超时还短，必然走兜底
    "AUTO_TITLE": True,
    "AUTO_TITLE_TIMEOUT": 20,
    # v0.5.11：AI 复核请求超时（秒），与标题一样是独立非流式轻量请求
    "REVIEW_TIMEOUT": 20.0,
    # 审批
    "APPROVE_TIMEOUT": 180,
    "PROJECT_MODE": False,                    # 启动限定，运行时不放宽
    "PREAUTH_CMDS": PREAUTH_CMDS_DEFAULT,     # 启动限定
    "PREAUTH_GIT_SUBCMDS": PREAUTH_GIT_DEFAULT,
    "EXTRA_PROTECTED_PATHS": "",              # 启动限定，逗号分隔
    "ALLOW_OUTSIDE_READ": True,               # 允许读工作区外（排障用），写一律审批
    "SANDBOX_MODE": "off",                    # off | seatbelt（启动限定）
    # 工作区 AGENTS.md 默认不读：它在工作区内、模型写工作区免审批，等于给模型留了
    # 一条改写自身指令的通道。要用必须显式打开，且它仍不是安全边界。
    "WORKSPACE_AGENTS": False,
    # 搜索
    "WEB_SEARCH": True,
    # auto = 依次快速尝试 ddg / bing，都失败才明确报错（国内 ddg 常不可达）
    "SEARCH_BACKEND": "auto",                 # auto | ddg | bing | searxng | tavily | bocha | custom | off
    "SEARCH_BASE_URL": "",
    "SEARCH_API_KEY": "",                     # 敏感
    "SEARCH_TIMEOUT": 8.0,
    "SEARCH_FALLBACK_LOCAL": True,
    # git
    "GIT_AUTO_SNAPSHOT": False,
    # 运维
    "EVENT_RETENTION_DAYS": 0,                # 0 = 不清理
    "BACKUP_KEEP": 7,
    "LONG_OUTPUT_CHARS": 2400,                # 前端长输出折叠阈值
    # 产出文件清单（GET /artifacts）：登记事件 + 工作区扫描兜底
    "ARTIFACT_SCAN_DEPTH": 3,                  # 扫描目录深度；0 = 只列登记过的
    "ARTIFACT_MAX_FILES": 60,                  # 最多列多少项
    "ARTIFACT_MAX_MB": 200,                    # 单文件大小上限（MB）
    "PORT": 8765,                             # 启动限定
}

# 只在启动时确定，运行时不可通过 /config 修改
STARTUP_ONLY = frozenset({
    "PROJECT_MODE", "PREAUTH_CMDS", "PREAUTH_GIT_SUBCMDS", "EXTRA_PROTECTED_PATHS",
    "SANDBOX_MODE", "PORT",
})
SECRET_KEYS = frozenset({"DEEPSEEK_API_KEY", "SEARCH_API_KEY", "VLM_API_KEY",
                          "MYSQL_USER", "MYSQL_PASSWORD"})
PERSIST_DENY = STARTUP_ONLY | SECRET_KEYS

ENUM_CHECKS = {
    "COMPACT_MODE": {"summary", "truncate", "off"},
    "SEARCH_BACKEND": {"auto", "ddg", "bing", "searxng", "tavily", "bocha", "custom", "off"},
    "REASONING_EFFORT": {"low", "medium", "high"},
}

# 老库里存着的「旧默认值」在升级后自动迁移到新默认值。
# 否则用户之前在设置页点过保存，DB 里的 DS_MODEL / CTX_BUDGET 会一直覆盖新默认，
# 表现为「我明明改了默认模型，怎么还是老名字」。
DEFAULT_UPGRADES: dict[str, tuple[str, str]] = {
    "CTX_BUDGET": ("16000", "65536"),
    "SEARCH_BACKEND": ("ddg", "auto"),
    "SEARCH_TIMEOUT": ("15.0", "8.0"),
    "AUTO_TITLE_TIMEOUT": ("10", "20"),
    "VLM_TIMEOUT": ("60.0", "150.0"),
}

# 模型旧名有两种（含 vision 实验版），按值匹配迁移
MODEL_UPGRADES = {"deepseek-v4-flash": "deepseek-flash",
                  "deepseek-v4-flash-vision-exp": "deepseek-flash"}
INT_KEYS = {
    "CTX_BUDGET", "KEEP_RECENT", "MAX_STEPS", "MAX_OBS_CHARS",
    "BASH_DEFAULT_TIMEOUT", "BASH_MAX_TIMEOUT", "MAX_CONCURRENT_TOOLS",
    "MAX_CONCURRENT_TURNS", "JOB_MAX", "JOB_MAX_LOG_BYTES", "APPROVE_TIMEOUT",
    "SUMMARIZE_MAX_INPUT", "EVENT_RETENTION_DAYS", "BACKUP_KEEP", "LONG_OUTPUT_CHARS",
    "SEARCH_TIMEOUT", "AUTO_TITLE_TIMEOUT", "LLM_RETRY_MAX",
    "ARCHIVE_MAX_CHARS", "ARCHIVE_HARD_MAX_CHARS", "ARCHIVE_REASONING_CHARS",
    "VLM_MAX_MB",
    "VLM_MAX_TOKENS", "VLM_MAX_SIDE", "VLM_JPEG_QUALITY", "VLM_RETRY_MAX",
    "VLM_CACHE_DAYS", "VLM_CONCURRENCY", "VLM_PDF_MAX_PAGES", "VLM_PDF_DPI",
    "VLM_PDF_TEXT_MIN_CHARS", "VLM_PDF_CONCURRENCY", "VLM_PENDING_WAIT",
    "MYSQL_PORT", "MYSQL_TIMEOUT", "MYSQL_MAX_ROWS",
    "ARTIFACT_SCAN_DEPTH", "ARTIFACT_MAX_FILES", "ARTIFACT_MAX_MB",
}
FLOAT_KEYS = {"PRICE_IN_PER_M", "PRICE_OUT_PER_M", "SEARCH_TIMEOUT", "REVIEW_TIMEOUT",
              "LLM_RETRY_BASE_DELAY", "CLIP_TAIL_RATIO", "VLM_TIMEOUT",
              "VLM_TEMPERATURE", "VLM_TILE_RATIO", "VLM_RETRY_BASE_DELAY",
              "VLM_PDF_TIMEOUT", "VLM_PDF_TEXT_RATIO"}
# 这几个键 0 有明确语义（事件不清理 / 不保留备份 / 关闭重试），不能按「必须为正整数」拒掉
NON_NEGATIVE_INT_KEYS = frozenset({"EVENT_RETENTION_DAYS", "BACKUP_KEEP", "LLM_RETRY_MAX",
                                    "ARCHIVE_REASONING_CHARS", "VLM_MAX_SIDE",
                                    "VLM_MAX_TOKENS", "VLM_RETRY_MAX",
                                    "ARTIFACT_SCAN_DEPTH"})
BOOL_KEYS = {"THINKING", "COMPACT_USE_REAL_TOKENS", "WEB_SEARCH",
             "SEARCH_FALLBACK_LOCAL", "GIT_AUTO_SNAPSHOT", "ALLOW_OUTSIDE_READ",
             "AUTO_TITLE", "PROXY_ENABLED", "WORKSPACE_AGENTS", "VLM_AUTO",
             "VLM_DEEP", "VLM_CACHE", "VLM_PDF_TEXT_FIRST"}

RUNTIME: dict = {}


def _coerce(key: str, raw: str):
    default = DEFAULTS[key]
    if isinstance(default, bool) or key in BOOL_KEYS:
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if key in FLOAT_KEYS:
        try:
            return float(raw)
        except ValueError:
            return default
    if isinstance(default, int) or key in INT_KEYS:
        try:
            return int(float(raw))
        except ValueError:
            return default
    return raw


def load_env() -> None:
    for key in DEFAULTS:
        raw = os.getenv(key)
        if raw is not None and raw != "":
            RUNTIME[key] = _coerce(key, raw)
    # 空串也算显式关闭（如 THINKING=0 / WEB_SEARCH=0 已被 _coerce 处理）
    if os.getenv("WEB_SEARCH") == "0":
        RUNTIME["WEB_SEARCH"] = False


def cfg(key: str):
    return RUNTIME.get(key, DEFAULTS[key])


def set_cfg(key: str, value) -> None:
    """运行时配置写入（调用方需先校验白名单）。"""
    RUNTIME[key] = value


def validate_cfg(key: str, value) -> tuple[bool, str]:
    if key not in DEFAULTS:
        return False, f"未知配置项 {key}"
    if key in STARTUP_ONLY:
        return False, f"{key} 只能在启动环境变量里设置，运行时不可修改（安全考虑）"
    if key in ENUM_CHECKS and value not in ENUM_CHECKS[key]:
        return False, f"{key} 只能是 {sorted(ENUM_CHECKS[key])}"
    if isinstance(DEFAULTS[key], bool) or key in BOOL_KEYS:
        if not isinstance(value, bool):
            return False, f"{key} 需要布尔值"
    elif key in FLOAT_KEYS:
        try:
            v = float(value)
        except (TypeError, ValueError):
            return False, f"{key} 需要数字"
        if v < 0:
            return False, f"{key} 不能为负"
    elif isinstance(DEFAULTS[key], int) or key in INT_KEYS:
        try:
            v = int(value)
        except (TypeError, ValueError):
            return False, f"{key} 需要整数"
        if v < 0 or (v == 0 and key not in NON_NEGATIVE_INT_KEYS):
            if key in NON_NEGATIVE_INT_KEYS:
                return False, f"{key} 不能为负数"
            return False, f"{key} 必须为正整数"
    if key in ("DS_BASE_URL", "SEARCH_BASE_URL", "VLM_BASE_URL") and value and not str(value).startswith(("http://", "https://")):
        return False, f"{key} 必须是 http(s) URL"
    if key == "WEB_PROXY":
        s = str(value or "").strip()
        if s:
            u = urlparse(s)
            if u.scheme not in ("http", "https") or not u.hostname:
                return False, "代理地址必须是 http:// 或 https:// 开头且带主机名，例如 http://127.0.0.1:7890"
    return True, ""


def public_config() -> dict:
    """给前端看的配置：不含任何密钥，不含启动限定项的当前值以外信息。"""
    out = {}
    for key, default in DEFAULTS.items():
        if key in SECRET_KEYS:
            continue
        out[key] = {"value": cfg(key), "default": default,
                    "editable": key not in STARTUP_ONLY and key != "PORT"}
    out["has_api_key"] = bool(cfg("DEEPSEEK_API_KEY"))
    out["has_search_key"] = bool(cfg("SEARCH_API_KEY"))
    out["has_vlm_key"] = bool(cfg("VLM_API_KEY"))
    out["vlm_ready"] = bool(cfg("VLM_API_KEY") and cfg("VLM_BASE_URL") and cfg("VLM_MODEL"))
    out["has_mysql_user"] = bool(cfg("MYSQL_USER"))
    out["has_mysql_password"] = bool(cfg("MYSQL_PASSWORD"))
    out["mysql_ready"] = bool(cfg("MYSQL_USER") and cfg("MYSQL_PASSWORD"))
    out["workdir_root"] = str(ROOT)
    out["shell"] = SHELL_BIN
    out["db_path"] = str(DB_PATH)
    return out


def preauth_cmds() -> set[str]:
    raw = str(cfg("PREAUTH_CMDS")).replace("\n", " ")
    return {x.strip() for x in raw.split(",") if x.strip()}


def preauth_git_subcmds() -> set[str]:
    return {x.strip() for x in str(cfg("PREAUTH_GIT_SUBCMDS")).split(",") if x.strip()}


# ---------------------------------------------------------------- 安全路径常量

SYSTEM_PROTECTED = (
    "/etc", "/usr", "/bin", "/sbin", "/System", "/Library", "/Applications",
    "/private", "/var", "/opt", "/dev", "/Volumes", "/Network", "/cores",
)
HOME_PROTECTED = ("Library", "Applications", ".ssh", ".gnupg", "Desktop", "Documents", "Downloads")
# Seatbelt 里 deny 优先且无法用 allow 覆盖，所以不能整体 deny ~/Library（会拦住 pip/npm 缓存），
# 只拒绝真正敏感的子目录。路径守卫（is_protected）仍按 HOME_PROTECTED 的大目录判定。
SEATBELT_HOME_DENY = (
    "Library/Keychains", "Library/Preferences", "Library/Containers",
    ".ssh", ".gnupg", "Applications", "Desktop", "Documents", "Downloads",
)


def protected_prefixes() -> list[str]:
    extra = [p.strip() for p in str(cfg("EXTRA_PROTECTED_PATHS")).split(",") if p.strip()]
    home_extra = [str(HOME / p) for p in HOME_PROTECTED]
    return [str(ROOT)] + list(SYSTEM_PROTECTED) + home_extra + extra


def is_protected(path: Path) -> bool:
    """是否属于「工作区外的受保护路径」（系统路径或用户主目录下的敏感目录）。"""
    p = str(path)
    for pref in protected_prefixes():
        if pref == str(ROOT):
            continue
        if p == pref or p.startswith(pref + "/"):
            return True
    return False


load_env()
