"""安全守卫：这是本项目的第一优先级。

核心规则（不可被任何预授权或「始终允许」绕过）：
  * 写工作区之外的路径、尤其系统路径 -> forced 审批，且禁止「本会话始终允许」
  * sudo / eval / base64 解码执行 -> forced 审批
  * 会话工作目录内、系统临时目录（/tmp 等）内的读写免审批
  * 只读操作、文件下载到免审批区、ping / curl 测联通、无害命令免审批
  * 命令替换 $(...) / heredoc / 内联脚本递归分析替换体与脚本，不再一律 forced
  * 纯读系统文件（排障用）默认放行并记审计
  * PROJECT_MODE 的预授权只对「工作区内、可静态判定的命令」生效
  * 可选 Seatbelt OS 级隔离（默认关，见 README）
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import config, db

READONLY_CMDS = {
    "ls", "pwd", "cat", "head", "tail", "wc", "find", "grep", "rg", "stat",
    "file", "which", "echo", "date", "du", "df", "tree", "true", "printf",
    "sort", "uniq", "diff", "env", "printenv", "uname", "id", "basename",
    "dirname", "realpath", "cut", "column", "tr",
}
# v0.4.2：sed / awk / perl 默认只是「文本过滤」，只有带 -i 才写文件。
# 之前把它们整体塞进 WRITE_CMDS，导致 `sed -n 1,120p /some/file` 这种纯只读取证
# 被当成越界写目标 -> forced 强制审批。用户实机抓到的真 bug。
TEXT_FILTER_CMDS = {"sed", "awk", "perl"}
GIT_READONLY = {
    "status", "log", "diff", "show", "branch", "remote", "tag", "blame",
    "rev-parse", "ls-files",
}
SHELL_META = [";", "&&", "||", "|", ">", "<", "`", "$(", "\n", "\r"]
# curl / wget 不带 -o 时只是取远端内容，本地文件系统上没有任何写动作。
# `curl x | sh` 里的 sh 仍是 unknown，不会被这里放走。
NETWORK_READ_CMDS = {"curl", "wget"}
# 引号包裹的绝对路径（cat "/etc/hosts"），补上引号掩码后会漏掉的那部分
QUOTED_ABS_PATH = re.compile(r"[\"']((?:~|\$HOME|\$\{HOME\}|/)[^\"'\n]+)[\"']")
SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|\n\r]")
FD_COPY = re.compile(r"\d*>&\d*")
REDIR_OUT = re.compile(r"\d*\s*>>?\s*[^\s;&|<>]+")
REDIR_IN = re.compile(r"\d*\s*<\s*[^\s;&|<>]+")
REDIR_TARGET = re.compile(r">>?\s*([^\s;&|<>]+)")
# 前置断言：只从 token 开头匹配，避免把 ".venv/bin/pip" 里的 "/bin/pip" 当成系统绝对路径
PATH_TOKEN = re.compile(r"(?<![\w.~])(?:~|\$HOME|\$\{HOME\}|/)[^\s\"'`;|&<>(){}\\]*")

WRITE_CMDS = {
    "rm", "rmdir", "mv", "cp", "mkdir", "touch", "tee", "dd", "install",
    "chmod", "chown", "chgrp", "ln", "truncate", "patch", "unlink",
    "zip", "tar", "unzip", "git", "pip", "pip3", "npm",
    "yarn", "pnpm", "gem", "composer", "brew", "make", "cmake", "docker",
}
INPLACE_FLAGS = {"-i", "--in-place", "-in-place"}
OUTPUT_FLAGS = {"-o", "--output", "-O", "--out", "--outfile"}
HIDDEN_EXEC = ("eval ", "eval\t", "base64 -d", "base64 --decode", "xargs sh",
               "xargs /bin/sh", "xargs bash", "xargs zsh")
SCRIPT_EXEC = {"python", "python3", "python3.12", "ruby", "perl", "node",
               "php", "sh", "bash", "zsh", "osascript"}
# 内联脚本里出现这些 API 才算「有写动作」；只是 print/import 的只读脚本不算
SCRIPT_WRITE_API = re.compile(
    r"open\s*\([^)]*['\"][wax+]"
    r"|\.write_text\s*\(|\.write_bytes\s*\(|\.write\s*\(|\.touch\s*\("
    r"|shutil\.(copy|move|rmtree|copytree|copy2|copyfile)"
    r"|os\.(remove|unlink|rename|replace|makedirs|mkdir|chmod|chown)"
    r"|Path\s*\([^)]*\)\s*\.\s*(write_text|write_bytes|unlink|mkdir|rename|touch)"
    r"|subprocess\.(call|run|Popen|check_output)"
    r"|\b(rm|mv|cp|tee|dd|install|chmod)\b",
    re.I,
)
# 带这些子命令的组合属于明确只读（避免 `npm config get prefix` 之类被当成写）
READONLY_SUBCMDS = {
    ("npm", "config"), ("npm", "list"), ("npm", "ls"), ("npm", "view"),
    ("pip", "list"), ("pip", "show"), ("pip", "freeze"),
    ("python3", "--version"), ("python", "--version"), ("node", "--version"),
    ("node", "-v"), ("git", "config"), ("go", "version"), ("cargo", "--version"),
}

SAFE_DEVICES = {"/dev/null", "/dev/zero", "/dev/stdout", "/dev/stderr", "/dev/fd/"}

# v0.5.3 系统性梳理（用户六条口径）：
#   ① 工作目录下的读写免审批  ② /tmp 下读写免审批  ③ 只读操作免审批
#   ④ 下载到工作目录 / /tmp 及子目录免审批  ⑤ ping / curl 测联通免审批
#   ⑥ 无害命令（shell 内建、控制结构、文本处理）免审批
# 底线不变：写工作区外 / 系统路径 -> forced 且禁「始终允许」。
# 真因（实机四条命令）：旧实现把 `$(...)` 一律判 hidden_exec forced；
# heredoc 体按行切成 shell 段；URL 里的 /articles/... 被当成越界写目标；
# 任何命令的 -o 都被当输出文件。以下逐项修掉。
URL_RE = re.compile(r"https?://[^\s\"'`;|&<>]+", re.I)
HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
SUBST_RE = re.compile(r"\$\((?:[^()]|\([^()]*\))*\)|`[^`]*`")
PIPE_EXEC_RE = re.compile(
    r"\|\s*(?:sudo\s+)?(?:sh|bash|zsh|python|python3|python3\.12|perl|ruby|node|php|osascript)\b", re.I)
SCRIPT_PATH_LITERAL = re.compile(r"['\"]((?:~|\$HOME|/|\./|\.\./)[^'\"\n]*)['\"]")
SCRIPT_REL_PATH = re.compile(
    r"['\"]([A-Za-z0-9_][A-Za-z0-9_.\-]*\.(?:txt|md|json|html|py|csv|log|xml|yaml|yml|png|jpg|jpeg|pdf|css|js|sh))['\"]")
SCRIPT_DYNAMIC = re.compile(
    r"os\.system|os\.popen|subprocess\.|eval\s*\(|exec\s*\(|pickle\.loads|pty\.spawn", re.I)
DOWNLOAD_CMDS = {"curl", "wget", "fetch", "aria2c"}
# 纯文件系统写命令：目标在免审批区时可直接放行；包管理器 / 构建工具即使写工作区
# 仍走后续判定（它们会执行安装脚本、出网），不因「写目标在工作区内」被自动放行。
SAFE_WRITE_CMDS = {"cp", "mv", "rm", "rmdir", "mkdir", "touch", "tee", "ln",
                   "truncate", "tar", "zip", "unzip", "install", "chmod",
                   "chown", "chgrp", "dd", "patch", "unlink"}
HARMLESS_CMDS = READONLY_CMDS | {
    # shell 内建与控制结构（不写文件）
    "cd", "pushd", "popd", "export", "set", "unset", "declare", "local",
    "read", "shift", "let", "for", "do", "done", "if", "then", "else",
    "elif", "fi", "while", "until", "case", "esac", "in", "function",
    "return", "break", "continue", "wait", "sleep", "test", "[", "false",
    "seq", "expr", "bc", "jobs", "fg", "bg", "umask", "ulimit", "times",
    # 网络测联通 / 解析（用户口径 ⑤）
    "ping", "ping6", "dig", "nslookup", "host", "traceroute", "curl", "wget",
    "ssh-keyscan", "whois", "getent",
}


@dataclass
class Guard:
    level: str                 # auto | approve | forced
    reason: str = ""
    allow_always: bool = True  # forced 一律 False
    targets: list[str] | None = None
    risk: str = ""             # outside_write | system_write | sudo | hidden_exec | normal


def _expand(raw: str) -> Path:
    # 相对路径以「会话工作目录」为基准，与 tools.safe() 保持一致
    return config.expand_path(raw)


def _is_inside(p: Path) -> bool:
    base = config.session_base()
    try:
        return p.is_relative_to(base)
    except (AttributeError, ValueError):
        return str(p).startswith(str(base) + "/")


def _is_safe_device(p: Path) -> bool:
    s = str(p)
    return any(s == d or s.startswith(d) for d in SAFE_DEVICES)


def _is_writable(p: Path) -> bool:
    """免审批的写目标：会话工作目录内 / 系统临时目录 / /dev/null 之类。"""
    return _is_inside(p) or config.is_temp_write(p) or _is_safe_device(p)


def _has_inplace(flags: list[str]) -> bool:
    """是否带原地编辑标志：-i / -i.bak / -pi.bak（perl）/ --in-place。

    只用于 sed / awk / perl，不能拿去判 grep -i（那是 ignore-case）。
    """
    for t in flags:
        if t in INPLACE_FLAGS:
            return True
        if t.startswith("-") and not t.startswith("--") and "i" in t[1:]:
            return True
        if t.startswith("--in-place"):
            return True
    return False


def _quote_mask(cmd: str) -> str:
    """引号内（含引号本身）填 \x00，其余原样保留，与原文等长。

    用来区分「真正的 shell 元字符」和 sed/grep 表达式里被引号包住的 > < | 等。
    实机 bug：`sed -e 's/<[^>]*>//g'` 里的 > 在引号内，旧实现把它当重定向。
    """
    out = list(cmd)
    quote = None
    i = 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            out[i] = "\x00"
            if c == quote:
                quote = None
            elif c == "\\" and i + 1 < len(cmd):
                out[i + 1] = "\x00"
                i += 2
                continue
        elif c in "\"'":
            out[i] = "\x00"
            quote = c
        i += 1
    return "".join(out)


def _redir_targets(cmd: str) -> list[str]:
    """只取引号外的 > / >> 目标，返回去掉包裹引号的原文片段。"""
    mask = _quote_mask(cmd)
    out = []
    for m in REDIR_TARGET.finditer(cmd):
        if mask[m.start()] == "\x00":          # > 本身在引号内，不是重定向
            continue
        raw = m.group(1).strip().strip('"\'')
        if raw and not raw.startswith("$") and not raw.startswith("("):
            out.append(raw)
    return out


def split_segments(cmd: str) -> list[str]:
    """按 shell 元字符切段，但忽略引号内的 ; | && 等。

    否则 `python3 -c "import sys;print(1)"` 里的分号会把一条命令切成两段，
    后半段被当成无法识别的命令，只读判定就会失效。
    掩码与原文等长，切完后用位置从原文取子串，保留引号里的真实内容。
    """
    masked = _quote_mask(cmd)
    out, start = [], 0
    for m in SEGMENT_SPLIT.finditer(masked):
        if m.start() > start:
            out.append(cmd[start:m.start()])
        start = m.end()
    if start < len(cmd):
        out.append(cmd[start:])
    return [s.strip() for s in out if s.strip()]


def _mask_for_paths(cmd: str) -> str:
    """引号内 + URL 内都填 \x00。

    实机真因：URL `https://www.nature.com/articles/xxx` 里的 /articles/xxx 被
    PATH_TOKEN 当成越界本地路径 -> 内联脚本「写操作且目标在工作区之外」误判 forced。
    """
    mask = list(_quote_mask(cmd))
    for m in URL_RE.finditer(cmd):
        for i in range(m.start(), min(m.end(), len(mask))):
            mask[i] = "\x00"
    return "".join(mask)


def extract_paths(cmd: str) -> list[Path]:
    # 在掩码上找位置，从原文取子串：引号内的 sed 表达式残片 / URL 路径都不再算本地路径
    mask = _mask_for_paths(cmd)
    out = []
    for m in PATH_TOKEN.finditer(mask):
        raw = cmd[m.start():m.end()]
        if len(raw) < 2 or raw.startswith("//"):
            continue
        if raw.startswith("http") or raw.startswith("$("):
            continue
        try:
            out.append(_expand(raw))
        except Exception:
            continue
    for raw in _redir_targets(cmd):
        try:
            out.append(_expand(raw))
        except Exception:
            continue
    for m in QUOTED_ABS_PATH.finditer(cmd):      # 补 cat "/etc/hosts" 这类
        raw = m.group(1)
        if raw.startswith("//") or "://" in raw:   # 引号里是 URL，不是本地路径
            continue
        try:
            out.append(_expand(raw))
        except Exception:
            continue
    return out


def split_heredocs(cmd: str) -> tuple[str, list[str]]:
    """把 heredoc 体从 shell 命令里剥离，返回 (主命令, 脚本文本列表)。

    旧实现用 split_segments 按 \n 切整条命令，脚本的每一行都被当成一个 shell 命令段：
    `import re,urllib.request,html` 的 base 变成 import -> unknown，整条判审批。
    """
    lines = cmd.splitlines(keepends=True)
    main: list[str] = []
    scripts: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        m = HEREDOC_RE.search(line)
        if not m:
            main.append(line)
            i += 1
            continue
        tag = m.group(2)
        main.append(line)                  # 保留 <<'EOF' 标记，供段判定识别
        i += 1
        buf: list[str] = []
        while i < len(lines) and lines[i].strip() != tag:
            buf.append(lines[i])
            i += 1
        if i < len(lines):
            i += 1                         # 跳过结束标记行
        scripts.append("".join(buf))
    return "".join(main), scripts


def extract_substitutions(cmd: str) -> list[str]:
    """取出 $(...) / `...` 的命令替换体，供递归分析（不再一律判 forced）。"""
    out = []
    for m in SUBST_RE.finditer(cmd):
        raw = m.group(0)
        out.append(raw[2:-1] if raw.startswith("$(") else raw[1:-1])
    return out


def strip_substitutions(cmd: str) -> str:
    return SUBST_RE.sub(" ", cmd)


def analyse_script(src: str) -> tuple[list[Path], bool, bool]:
    """返回 (写目标, 是否有动态执行, 是否有写动作)。

    f-string 占位符 /tmp/{name}.txt 归一成 /tmp/_.txt，仍落在系统临时目录；
    URL、正则里的 <> 都不算本地路径。相对文件名以会话工作目录为基准。
    """
    has_write = bool(SCRIPT_WRITE_API.search(src))
    dynamic = bool(SCRIPT_DYNAMIC.search(src))
    targets: list[Path] = []
    if has_write:
        for rx in (SCRIPT_PATH_LITERAL, SCRIPT_REL_PATH):
            for m in rx.finditer(src):
                raw = m.group(1)
                if "://" in raw:
                    continue
                raw = re.sub(r"\{[^}]*\}", "_", raw)
                raw = re.sub(r"%\([^)]*\)[sd]|%[sd]", "_", raw)
                try:
                    targets.append(_expand(raw))
                except Exception:
                    continue
    return targets, dynamic, has_write


def collect_write_targets(main: str, scripts: list[str],
                          subs: list[str]) -> tuple[list[Path], bool, bool]:
    """汇总所有「真正的写目标」；返回 (目标, 动态执行, 有写动作)。"""
    targets: list[Path] = []
    seen: set[str] = set()

    def add_all(items):
        for x in items:
            if str(x) not in seen:
                seen.add(str(x))
                targets.append(x)

    add_all(find_write_targets(main))
    for frag in subs:
        add_all(find_write_targets(frag))
    has_write = bool(targets)
    dynamic = False
    for src in scripts:
        t, d, w = analyse_script(src)
        add_all(t)
        dynamic |= d
        has_write |= w
    # python3 -c "..." / node -e "..." 这类内联脚本也要单独分析
    for seg in split_segments(strip_substitutions(main)):
        toks = seg.split()
        if not toks:
            continue
        base = toks[0].rsplit("/", 1)[-1]
        if base in SCRIPT_EXEC and any(t in ("-c", "-e") for t in toks[1:]):
            t, d, w = analyse_script(seg)
            add_all(t)
            dynamic |= d
            has_write |= w
    for frag in subs:
        if PIPE_EXEC_RE.search(frag) or any(x in frag for x in HIDDEN_EXEC):
            dynamic = True
    return targets, dynamic, has_write


def find_write_targets(cmd: str) -> list[Path]:
    """只返回「明确的写目标」路径。

    之前的实现把命令里出现的所有越界路径（ls /Applications、解释器自身路径）
    都当成写目标，导致纯只读取证命令被误判为「系统写入」。这里只认：
      ① 重定向 > >> 的目标  ② -o/--output 参数
      ③ sed/awk/perl 带 -i 时的文件参数（不带 -i 一律不算写）
      ④ 其它写类命令的位置参数（cp/mv/rm/tee/...）
    """
    targets: list[Path] = []

    def add(p: Path):
        if not _is_safe_device(p):
            targets.append(p)

    for raw in _redir_targets(cmd):
        add(_expand(raw))
    parts = split_segments(cmd)
    for seg in parts:
        toks = seg.split()
        if not toks:
            continue
        base = toks[0].rsplit("/", 1)[-1]
        flags = toks[1:]
        # ① 重定向 > >> 的目标在函数开头已统一收过（awk '{print}' > /etc/hosts 会命中）
        # ② -o / --output 只有下载类命令才是写目标。
        #    旧实现任何命令的 -o 都算，实机把脚本内容里的 token 误当成输出文件。
        if base in DOWNLOAD_CMDS:
            for j, t in enumerate(flags):
                if t in OUTPUT_FLAGS and j + 1 < len(flags):
                    add(_expand(flags[j + 1]))
        # ③ sed / awk / perl：只有 -i 才写文件；第一个非 flag token 是脚本，后面才是文件名
        if base in TEXT_FILTER_CMDS:
            if _has_inplace(flags):
                rest = [t for t in flags
                        if not t.startswith("-") and t not in INPLACE_FLAGS]
                for t in rest[1:]:
                    add(_expand(t))
            continue
        # ④ 其它写类命令的位置参数。cp / mv / ln / install 只有「最后一个」是写目标，
        #    源参数（哪怕在 /etc）只是被读取，不该把它算成越界写入。
        if base in WRITE_CMDS and base != "git":
            cand = [t for t in flags
                    if not t.startswith("-") and not t.startswith("$")
                    and not (base in ("tar", "zip", "unzip") and t in ("-cf", "-xf", "-zf"))
                    and not t.startswith("of=")]
            if base in ("cp", "mv", "ln", "install"):
                cand = cand[-1:]
            for t in cand:
                add(_expand(t))
        # dd 的 of= 不是位置参数，单独收（if= 是只读源，不收）
        for t in flags:
            if t.startswith("of=") and len(t) > 3:
                add(_expand(t[3:]))
    seen: set[str] = set()
    out = []
    for p in targets:
        if str(p) not in seen:
            seen.add(str(p))
            out.append(p)
    return out


def segment_verdict(seg: str) -> str:
    """单段判定：readonly / write / unknown。unknown = 无法静态判定，需审批。"""
    toks = seg.split()
    if not toks:
        return "unknown"
    base = toks[0].rsplit("/", 1)[-1]
    flags = toks[1:]
    if base == "sudo":
        return "write"
    # perl 也是脚本执行体，先按内联脚本判（含 -e / -c），再落到文本过滤判定
    if base in SCRIPT_EXEC and any(t in ("-c", "-e") for t in flags):
        return "unknown" if SCRIPT_WRITE_API.search(seg) else "readonly"
    if "<<" in seg and base in SCRIPT_EXEC:
        return "script"                     # heredoc 体已由 analyse_script 单独判定
    # sed / awk / perl：只有 -i 才是写；sed -n 1,120p / awk '{print}' 都是只读
    if base in TEXT_FILTER_CMDS:
        return "write" if _has_inplace(flags) else "readonly"
    if any(t in OUTPUT_FLAGS for t in flags) and base not in DOWNLOAD_CMDS:
        return "write"
    if (base, flags[0] if flags else "") in READONLY_SUBCMDS:
        return "readonly"
    if base == "git":
        sub = flags[0] if flags else ""
        return "readonly" if sub in GIT_READONLY else "write"
    if base in WRITE_CMDS:
        return "write"
    if base in READONLY_CMDS or base in NETWORK_READ_CMDS or base in HARMLESS_CMDS:
        return "readonly"
    return "unknown"


def project_preapproved(cmd: str) -> bool:
    """项目模式预授权：逐段检查首 token，且不允许任何越界路径。"""
    if not config.cfg("PROJECT_MODE"):
        return False
    if "`" in cmd or "$(" in cmd:
        return False
    cleaned = REDIR_IN.sub(" ", REDIR_OUT.sub(" ", FD_COPY.sub(" ", cmd)))
    m = _quote_mask(cleaned)
    if ">" in m or "<" in m:
        return False
    # 只读命令读系统路径是允许的；只有明确的写目标越界才不放行（临时目录除外）
    for p in find_write_targets(cmd):
        if not _is_writable(p):
            return False
    parts = split_segments(cleaned)
    if not parts:
        return False
    allowed = config.preauth_cmds() | READONLY_CMDS | NETWORK_READ_CMDS
    for seg in parts:
        toks = seg.split()
        if not toks:
            return False
        base = toks[0].rsplit("/", 1)[-1]
        if base == "sudo":
            return False
        if base == "git":
            sub = toks[1] if len(toks) > 1 else ""
            if sub not in GIT_READONLY and sub not in config.preauth_git_subcmds():
                return False
            continue
        if base not in allowed:
            return False
    return True


def guard_command(cmd: str) -> Guard:
    """判定顺序（用户六条口径 + 一条不可动摇的底线）：

      1 sudo                       -> forced（禁 always）
      2 eval / base64 解码 / 管道进解释器 -> forced（禁 always）
      3 收集真正的写目标（重定向 / 下载 -o / -i / 写命令参数 / 内联脚本）
      4 写目标落在工作区目录或 /tmp（及其子目录）之外 -> forced（禁 always）
      5 只读 / 无害 / 测联通 / 下载到免审批区 -> auto
      6 其余（包管理器、git 写操作、无法静态判定）-> 普通审批

    命令替换 $(...) 不再一律 forced：递归分析替换体，最坏也只是写 /tmp。
    heredoc 体不再按行切成 shell 段；URL 路径不再被当成本地写目标。
    """
    cmd = str(cmd or "")
    if not cmd.strip():
        return Guard("approve", "空命令", False, risk="normal")

    toks = cmd.split()
    if toks and toks[0].rsplit("/", 1)[-1] == "sudo":
        return Guard("forced", "sudo 提权会绕过工作区边界", False, risk="sudo")

    main, scripts = split_heredocs(cmd)
    subs = extract_substitutions(main)
    main_wo = strip_substitutions(main)

    # 1) 明确无法静态判定的执行体
    if any(x in main_wo for x in HIDDEN_EXEC):
        return Guard("forced", "含 eval / base64 解码等动态执行，无法静态判定真实动作",
                     False, risk="hidden_exec")

    # 2) 真正的写目标
    targets, dynamic, has_write = collect_write_targets(main, scripts, subs)
    outside: list[Path] = []
    seen: set[str] = set()
    for p in targets:
        if _is_writable(p) or str(p) in seen:
            continue
        seen.add(str(p))
        outside.append(p)
    if outside:
        protected = [p for p in outside if config.is_protected(p)]
        tag = "system_write" if protected else "outside_write"
        why = ("命令会写入工作区之外的系统/受保护路径" if protected
               else "命令会写入工作区之外的路径")
        return Guard("forced", f"{why}：{', '.join(str(p) for p in outside[:3])}",
                     False, targets=[str(p) for p in outside], risk=tag)

    # 3) 动态执行但写目标不可定位：普通审批，不升格为 forced
    if dynamic:
        return Guard("approve", "含无法静态判定的动态执行，需人工确认", False, risk="hidden_exec")

    # 4) 外部读取仅记审计；开关关闭时才审批。/tmp 读取也不算越界。
    outside_reads: list[Path] = []
    seen2: set[str] = set()
    for p in extract_paths(main):
        if _is_inside(p) or config.is_temp_write(p) or str(p) in seen2:
            continue
        seen2.add(str(p))
        outside_reads.append(p)
    if outside_reads and not config.cfg("ALLOW_OUTSIDE_READ"):
        return Guard("approve", "读取工作区之外的路径需要批准", True,
                     targets=[str(p) for p in outside_reads], risk="normal")

    parts = split_segments(main_wo)
    verdicts = [segment_verdict(x) for x in parts]
    audit_targets = [str(p) for p in outside_reads] or None

    # 5) 逐段只读 / 无害 / heredoc 脚本（脚本写目标已在第 2 步全部确认在免审批区）
    if parts and all(v in ("readonly", "script") for v in verdicts):
        return Guard("auto", "", True, targets=audit_targets, risk="normal")

    # 6) 写目标全在免审批区且命令可静态判定：纯文件系统写操作直接放行；
    #    包管理器 / 构建工具即便写工作区也继续往下走（会执行安装脚本、出网）。
    write_bases = [x.split()[0].rsplit("/", 1)[-1] for x in parts if x.split()]
    risky_exec = [b for b in write_bases if b in WRITE_CMDS and b not in SAFE_WRITE_CMDS]
    if targets and "unknown" not in verdicts and not risky_exec:
        return Guard("auto", "", True, targets=audit_targets, risk="normal")

    # 7) 项目模式预授权（启动限定）
    if project_preapproved(cmd):
        return Guard("auto", "", True, risk="normal")

    # 8) 其余：普通审批（黄色卡，可「始终允许」）
    if any(x in _quote_mask(main_wo) for x in SHELL_META):
        return Guard("approve", "含管道/重定向/多命令拼接，需人工确认", True, risk="normal")
    first = toks[0] if toks else ""
    if first == "git":
        sub = toks[1] if len(toks) > 1 else ""
        if sub in GIT_READONLY:
            return Guard("auto", "", True, risk="normal")
        return Guard("approve", f"git {sub or '(无子命令)'} 可能改变仓库状态", True, risk="normal")
    if first in READONLY_CMDS or first in HARMLESS_CMDS:
        return Guard("auto", "", True, risk="normal")
    return Guard("approve", f"命令 `{first}` 不在只读白名单内（可能执行代码、安装、删除或出网）",
                 True, risk="normal")

def guard_path(path: str) -> Guard:
    """Python 侧文件工具的写目标守卫。

    用户口径：工作区（含会话工作目录）内写文件免审批；系统临时目录（/tmp 等）也免审批；
    其余工作区外 / 系统路径写入一律强制审批，且禁止「始终允许」。
    """
    p = _expand(path)
    if _is_inside(p) or config.is_temp_write(p):
        return Guard("auto", "", True, risk="normal")
    tag = "system_write" if config.is_protected(p) else "outside_write"
    return Guard("forced", f"写入工作区之外的路径：{p}", False,
                 targets=[str(p)], risk=tag)


def guard(name: str, args: dict) -> Guard:
    if name in ("write_file", "edit_file"):
        return guard_path(str(args.get("path", "")))
    if name in ("read_file", "glob_files", "grep_files", "web_search",
                "vision",   # 只读：safe() 已校验路径，识别附件不该每次弹审批卡
                "skill",    # 只读：技能文档按需加载，不执行任何脚本
                "job_output", "git_log", "job_status"):
        return Guard("auto", "", True, risk="normal")
    if name == "bash":
        return guard_command(str(args.get("command", "")))
    if name == "job":
        action = str(args.get("action", ""))
        if action in ("output", "status", "list", "kill"):
            return Guard("auto" if action != "kill" else "approve", "", True, risk="normal")
        return guard_command(str(args.get("command", "")))
    if name in ("git_snapshot", "git_rollback"):
        if name == "git_rollback":
            # 唯一例外：会覆盖工作区内已有改动，可能丢代码 -> 保留一次确认（非红色强制卡）
            return Guard("approve", "回滚会覆盖工作区内的文件改动", True, risk="normal")
        return Guard("auto", "", True, risk="normal")
    if name == "office":
        act = str(args.get("action") or "read").strip().lower()
        if act in ("read", "inspect"):
            return Guard("auto", "", True, risk="normal")
        return guard_path(str(args.get("path", "")))
    if name == "mysql":
        act = str(args.get("action") or "query").strip().lower()
        if act in ("query", "read", "tables", "describe"):
            return Guard("auto", "", True, risk="normal")
        return Guard("approve", "写数据库需要人工批准", True, risk="normal")
    if name == "upload_file":
        return Guard("auto", "", True, risk="normal")
    return Guard("approve", f"未知工具 {name}", False, risk="normal")


# 「工具」页展示用的静态策略表：说明每个工具在守卫里的默认分级。
# 用静态文案而不是拿示例参数现算 guard()，避免示例参数恰好触发别的分支。
TOOL_POLICY = {
    "bash": "按命令静态分级：只读 auto／普通写 approve／工作区外写 forced",
    "read_file": "只读 · auto", "glob_files": "只读 · auto",
    "grep_files": "只读 · auto", "web_search": "只读 · auto",
    "vision": "只读 · auto", "git_log": "只读 · auto",
    "git_snapshot": "auto", "git_rollback": "需一次确认 · approve",
    "write_file": "写：工作区内 auto／工作区外 forced",
    "edit_file": "写：工作区内 auto／工作区外 forced",
    "office": "read / inspect 只读 auto；write / append 同 write_file",
    "mysql": "query / tables / describe 只读 auto；execute 写库需审批 approve",
    "skill": "只读 · auto（Level 0 索引 / Level 1 全文 / Level 2 参考）",
    "job": "start 按命令分级；output / status / list auto；kill approve",
}


def tool_policy(name: str) -> str:
    return TOOL_POLICY.get(name, "未知工具 · approve")




def call_key(name: str, args: dict) -> str:
    """「本会话始终允许」的匹配粒度。"""
    if name == "mysql":
        return "mysql:" + str(args.get("action") or "query").strip().lower()
    if name == "office":
        return "office:" + str(args.get("action") or "read").strip().lower()
    if config.cfg("PROJECT_MODE"):
        if name == "bash":
            toks = str(args.get("command", "")).split()
            return f"bash:{toks[0] if toks else ''}:{args.get('workdir', '.')}"
        if name in ("write_file", "edit_file"):
            return f"{name}:{Path(str(args.get('path', ''))).parent}"
    return name + ":" + json.dumps(args, ensure_ascii=False, sort_keys=True)


def is_always(sid: str, key: str) -> bool:
    return db.has_rule(sid, key)


def grant_always(sid: str, key: str, scope: str = "session") -> None:
    db.add_rule(sid, key, scope)


# ---------------------------------------------------------------- 可选 Seatbelt

SEATBELT_BIN = "/usr/bin/sandbox-exec"


def seatbelt_ready() -> bool:
    return config.cfg("SANDBOX_MODE") == "seatbelt" and Path(SEATBELT_BIN).exists()


def _sb_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def build_seatbelt_profile() -> Path:
    """生成 profile：默认允许，但按路径禁止写系统目录。

    采用「带 subpath 过滤的 deny」而不是「先 deny file-write* 再 allow 白名单」——
    Seatbelt 里 deny 规则优先，后者无法被后续 allow 覆盖，会误伤工作区写入。
    """
    lines = ["(version 1)", "(allow default)"]
    extra = [p.strip() for p in str(config.cfg("EXTRA_PROTECTED_PATHS")).split(",") if p.strip()]
    prefixes = list(config.SYSTEM_PROTECTED) + \
        [str(config.HOME / p) for p in config.SEATBELT_HOME_DENY] + extra
    for pref in prefixes:
        if pref == str(config.ROOT):
            continue
        # 若用户把工作区就设在某个受保护目录下，不能 deny 它，否则连项目都写不了
        try:
            if config.ROOT.is_relative_to(Path(pref)):
                continue
        except (ValueError, TypeError):
            pass
        lines.append(f'(deny file-write* (subpath "{_sb_escape(pref)}"))')
    p = config.LOG_DIR / "harness.sb"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def sandbox_prefix() -> list[str]:
    """只对自动放行的命令套沙箱；用户已 forced 审批的命令不套（尊重显式授权）。"""
    if not seatbelt_ready() or config.BYPASS_SANDBOX.get():
        return []
    return [SEATBELT_BIN, "-f", str(build_seatbelt_profile())]
