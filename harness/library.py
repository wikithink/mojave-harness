"""记忆 / 技能：包目录下的一堆纯 Markdown 文件，零数据库、可用任何编辑器手改。

设计取舍（个人本机自用，尽量简单）：
  * memory/  —— 单个 .md 文件：user.md（长期偏好 / 个人画像）、agent.md（对 Agent 的长期约定）。
                内容每轮注入 system prompt，改完下一轮立刻生效。
  * skills/  —— 每个技能是**一个文件夹**，至少含 SKILL.md；文件夹里还可以有 .py/.js/
                样式表、参考文档等（参考 SkillHub 的技能包结构）。管理页只编辑 SKILL.md，
                其它文件原样保留。支持从本机选择 zip 包导入。
                system prompt 里只列技能名与一句话简介，点「用这个」把 SKILL.md 全文带入输入框。
  * 首次启动写入内置示例，之后删了不会复活（.seeded 标记）；v0.5.0 的「顶层 .md」
    老格式会自动迁移成文件夹，升级不丢内容。
  * 名称严格白名单，内容 ≤64KB；zip 导入做 zip-slip / symlink / 大小 / 扩展名防护。
"""
from __future__ import annotations

import io
import re
import shutil
import stat
import time
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

import httpx

from . import config, net

KINDS = {"memory": "memory", "skills": "skills"}
FILE_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{1,48}\.md$")
DIR_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{1,48}$")
MAX_BYTES = 64 * 1024
MAX_ZIP_BYTES = 8 * 1024 * 1024
MAX_ZIP_FILES = 200
MAIN_FILE = "SKILL.md"

ZIP_ALLOWED_EXTS = frozenset({
    ".md", ".markdown", ".txt", ".rst", ".log", ".py", ".js", ".mjs", ".cjs",
    ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".conf", ".css", ".scss", ".less", ".html", ".htm", ".xml", ".csv", ".tsv",
    ".sh", ".bash", ".zsh", ".sql", ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".svg", ".ico", ".pdf",
})

DEFAULT_MEMORY = {
    "user.md": """# 用户画像与长期偏好

- 语言：中文回答，简洁直接，不要客套与复述问题。
- 环境：macOS 10.14 Mojave，Python 3.12（miniconda py312），仅本机 127.0.0.1 自用。
- 安全：写工作区之外的系统路径必须先让我点确认；不要擅自扩大权限。
- 产出：文档用 Markdown；代码改动要能看到 diff。

（在这里写任何你希望 Agent 长期记住的事实、偏好、项目背景。）
""",
    "agent.md": "# Agent 行为约定\n\n- 先取证再动手；能只读就不要写。\n- 每个 Turn 可以连续多个 Step，完成后直接给结论，不要再调工具。\n- 写文件优先用 write_file / edit_file，方便我看 diff。\n- 遇到不确定的操作，把命令交给守卫，由我决定批准或拒绝。\n\n## Markdown 公式（LaTeX）约定\n\n行内用 `$E=mc^2$`，独占一行用 `$$…$$`；渲染器是本地 MathJax 3.2.2（断网可用）。\n\n- 粗体一律优先 `\\mathbf{x}`（基础命令，任何构建都可用）。`\\boldsymbol` / `\\bm` /\n  `\\pmb` / `\\mathbfit` 已在页面里映射到 `\\mathbf`，不会报红，但只保证正体粗，\n  希腊字母粗斜体不保证；需要粗斜体写 `\\mathbf{\\mathit{...}}`。\n- 渲染器是单文件离线构建，不加载任何扩展分块：不要写 `\\usepackage`，也不要输出\n  需要 amssymb、physics、mhchem 等扩展才能解析的命令。\n- 公式里不要写 Markdown 强调符号；`_` `*` `\\` 由公式占位保护，但请仍保持 TeX 语法完整。\n\n## 附件（图片 / PDF）\n\n上传附件不会自动解析。用户提交指令后，若指令涉及已上传的图片 / PDF，第一步调用\n`vision(path, mode=...)`；解析提示词由服务端自动取用户本轮指令，不需要你填写。\n不要用 bash 去 `ls` / `file` / `sips` / `sqlite3` 探查配置或拼 base64 请求接口。\n消息里以 `[VLM 附件解析]` 开头的内容是机器识别结果，直接使用、不要重复解析；\n带「存疑」的条目不得当作事实，引用数字前请与原文核对。\n\n（在这里写你希望 Agent 始终遵守的工作方式。）\n",
}

DEFAULT_SKILLS = {
    "PPT生成": """# 技能：PPT 生成

根据我给的主题或素材，产出一份可直接用的演示文稿大纲：

1. 先确认受众、时长、场合；信息不足就只问一次。
2. 输出 8–12 页结构：每页给标题、3–5 个要点、建议配图/图表类型、 presenter 备注。
3. 需要文件时用 python-pptx 写 `slides.pptx` 到当前工作目录，并给出生成结果。
4. 最后用一段话说明整体叙事线。
""",
    "会议纪要": """# 技能：会议纪要

把粘贴的会议记录 / 转写文本整理成结构化纪要：

- 顶部：时间、参会人、主题（缺失就标「未提供」）。
- 正文：议题与结论（分点）、待办事项表格（事项 / 负责人 / 截止 / 状态）、遗留问题。
- 只写原文里有的信息，不推断、不补造；有歧义的地方用「待确认」标出。
- 输出 `会议纪要-YYYYMMDD.md` 并附 diff。
""",
    "数据分析": """# 技能：数据分析

对给定的 CSV / Excel / JSON 做一次轻量分析：

1. 先看结构：行列数、字段类型、缺失值、时间范围（用只读命令）。
2. 给出关键统计与 2–3 个值得看的趋势，说明口径。
3. 需要图时用 matplotlib 生成 PNG 存到工作目录，不要弹窗。
4. 结论分「事实」「推测」两段，明确区分。
""",
    "周报生成": """# 技能：周报生成

根据本周的会话记录 / git log / 任务清单，生成一份周报：

- 本周完成（按项目分组，带结果而不是动作）
- 进行中（含卡点）
- 下周计划（最多 3 条）
- 风险与需要协助的事项

写 `周报-YYYYMMDD.md`，不要编造没出现的进度。
""",
    "代码评审": """# 技能：代码评审

评审当前工作目录的改动（优先 `git diff`，没有仓库就评审指定文件）：

- 按「正确性 / 边界条件 / 安全 / 可读性 / 性能」分组，每条给出文件与行号。
- 只报能说明白理由的问题，按严重度排序，不凑数。
- 不直接改代码，除非我明确说「顺手修」。
""",
}


def check_kind(kind: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"未知的库类型：{kind}")
    return KINDS[kind]


def root(kind: str) -> Path:
    d = config.HERE / check_kind(kind)
    d.mkdir(parents=True, exist_ok=True)
    return d


def check_file_name(name: str) -> str:
    name = str(name or "").strip()
    if not FILE_RE.fullmatch(name):
        raise ValueError("记忆文件名只能是 1–48 个中英文/数字/_- 且以 .md 结尾，不能带路径")
    return name


def check_dir_name(name: str) -> str:
    name = str(name or "").strip()
    if name.lower().endswith(".md"):
        name = name[:-3]                      # 前端可能仍传 xxx.md，按目录名处理
    if not DIR_RE.fullmatch(name):
        raise ValueError("技能文件夹名只能是 1–48 个中英文/数字/_-，不能带路径或扩展名")
    return name


def _main_path(kind: str, name: str) -> Path:
    if kind == "skills":
        return root(kind) / check_dir_name(name) / MAIN_FILE
    return root(kind) / check_file_name(name)


def migrate_legacy_skills() -> list[str]:
    """v0.5.0 的技能是 skills/*.md，现改成 skills/<name>/SKILL.md。

    老目录已有 .seeded 标记，ensure_defaults() 会跳过，所以迁移必须独立执行。
    """
    d = root("skills")
    moved = []
    for f in sorted(d.glob("*.md")):
        if not f.is_file():
            continue
        sub = d / check_dir_name(f.stem)
        dst = sub / MAIN_FILE
        try:
            if not dst.exists():
                sub.mkdir(parents=True, exist_ok=True)
                dst.write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
            f.unlink(missing_ok=True)
            moved.append(sub.name)
        except OSError:
            continue
    return moved


OLD_AGENT_MD = "# Agent 行为约定\n\n- 先取证再动手；能只读就不要写。\n- 每个 Turn 可以连续多个 Step，完成后直接给结论，不要再调工具。\n- 写文件优先用 write_file / edit_file，方便我看 diff。\n- 遇到不确定的操作，把命令交给守卫，由我决定批准或拒绝。\n\n（在这里写你希望 Agent 始终遵守的工作方式。）\n"


PREV_AGENT_MD = '# Agent 行为约定\n\n- 先取证再动手；能只读就不要写。\n- 每个 Turn 可以连续多个 Step，完成后直接给结论，不要再调工具。\n- 写文件优先用 write_file / edit_file，方便我看 diff。\n- 遇到不确定的操作，把命令交给守卫，由我决定批准或拒绝。\n\n## Markdown 公式（LaTeX）约定\n\n行内用 `$E=mc^2$`，独占一行用 `$$…$$`；渲染器是本地 MathJax 3.2.2（断网可用）。\n\n- 粗体、粗斜体优先写 `\\mathbf{x}`、`\\boldsymbol{v}`、`\\mathbfit{v}`；\n  `\\bm{x}` / `\\pmb{x}` 也能用，但**不要**依赖额外的 LaTeX 宏包（渲染器只加载了\n  `base / ams / newcommand / boldsymbol / noundefined`，`\\usepackage` 一律无效）。\n- 不确定某个命令是否受支持时，改用最基本的 `\\mathbf` / `\\mathit`，不要输出\n  需要 amssymb、bm、physics 等宏包才能解析的命令。\n- 公式里不要写 Markdown 强调符号；`_` `*` `\\` 由公式占位保护，但请仍保持 TeX 语法完整。\n\n## 附件（图片 / PDF）\n\n用户上传附件并让你描述 / 解析 / 提取时，第一步调用 `vision(path, mode=...)`，\n不要用 bash 去 `ls` / `file` / `sips` / `sqlite3` 探查配置或拼 base64 请求接口。\n消息里以 `[VLM 附件解析]` 开头的内容就是机器识别结果，直接使用、不要重复解析；\n带「存疑」的条目不得当作事实，引用数字前请与原文核对。\n\n（在这里写你希望 Agent 始终遵守的工作方式。）\n'


def _upgrade_agent_md(d: Path, defaults: dict) -> None:
    """老库已有 .seeded 也要能拿到新版约定：只在用户没改过（内容仍等于旧种子）时覆盖，
    自定义过的一律保留。不碰 user.md。
    """
    f = d / "agent.md"
    try:
        if not f.is_file():
            return
        cur = f.read_text(encoding="utf-8").strip()
        # 老库（原始种子）与上一版（含 boldsymbol 措辞的种子）都升级；
        # 用户自己改过的一律保留，绝不覆盖。
        if cur in (OLD_AGENT_MD.strip(), PREV_AGENT_MD.strip()):
            f.write_text(defaults["agent.md"], encoding="utf-8")
    except OSError:
        pass


def ensure_defaults() -> None:
    """只在目录首次创建时写内置文件；之后用户删掉不会复活。"""
    migrate_legacy_skills()
    for kind, defaults in (("memory", DEFAULT_MEMORY), ("skills", DEFAULT_SKILLS)):
        d = root(kind)
        marker = d / ".seeded"
        if marker.exists():
            if kind == "memory":
                _upgrade_agent_md(d, defaults)
            continue
        for name, content in defaults.items():
            if kind == "skills":
                sub = d / name
                sub.mkdir(parents=True, exist_ok=True)
                f = sub / MAIN_FILE
            else:
                f = d / name
            if not f.exists():
                f.write_text(content, encoding="utf-8")
        marker.write_text(str(time.time()), encoding="utf-8")


def read_extra(kind: str, name: str, rel: str) -> str:
    """Level 2：读技能文件夹里的参考文档（只读、白名单、防穿越）。"""
    if check_kind(kind) != "skills":
        raise ValueError("只有技能支持参考文件")
    d = root(kind) / check_dir_name(name)
    raw = str(rel or "").strip().replace("\\", "/")
    if (not raw or raw.startswith("/") or ".." in PurePosixPath(raw).parts
            or not re.fullmatch(r"[A-Za-z0-9_\-/\u4e00-\u9fff.]{1,160}", raw)):
        raise ValueError("参考文件路径非法")
    p = (d / raw).resolve()
    if not p.is_relative_to(d.resolve()) or not p.is_file():
        raise FileNotFoundError(f"参考文件不存在：{raw}")
    if p.suffix.lower() not in {".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".csv"}:
        raise ValueError("只允许读 Markdown / 文本 / 配置类参考文件")
    return p.read_text(encoding="utf-8", errors="replace")[:MAX_BYTES]


def excerpt(text: str) -> str:
    for line in text.splitlines():
        line = line.strip().lstrip("#").strip()
        if line and not line.startswith("（"):
            return line[:60]
    return ""


def list_items(kind: str) -> list[dict]:
    ensure_defaults()
    out = []
    if kind == "skills":
        for sub in sorted(p for p in root(kind).iterdir() if p.is_dir() and not p.name.startswith(".")):
            f = sub / MAIN_FILE
            if not f.is_file():
                continue
            try:
                txt = f.read_text(encoding="utf-8")
            except OSError:
                txt = ""
            extras = sorted(p.relative_to(sub).as_posix() for p in sub.rglob("*")
                            if p.is_file() and p != f and not p.name.startswith("."))
            extra = len(extras)
            out.append({"name": sub.name, "size": f.stat().st_size,
                        "mtime": f.stat().st_mtime, "excerpt": excerpt(txt),
                        "files": max(0, extra), "file_list": extras[:40]})
    else:
        for f in sorted(p for p in root(kind).glob("*.md") if p.is_file()):
            try:
                txt = f.read_text(encoding="utf-8")
            except OSError:
                txt = ""
            out.append({"name": f.name, "size": f.stat().st_size,
                        "mtime": f.stat().st_mtime, "excerpt": excerpt(txt), "files": 0})
    return out


def get_item(kind: str, name: str) -> str:
    check_kind(kind)
    f = _main_path(kind, name)
    if not f.is_file():
        raise FileNotFoundError(f"{name} 不存在")
    return f.read_text(encoding="utf-8")


def put_item(kind: str, name: str, content: str) -> dict:
    check_kind(kind)
    f = _main_path(kind, name)
    data = str(content or "").encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ValueError(f"内容超过 {MAX_BYTES // 1024}KB 上限")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(str(content or ""), encoding="utf-8")
    canon = f.parent.name if kind == "skills" else f.name
    return {"ok": True, "name": canon, "size": len(data)}


def delete_item(kind: str, name: str) -> dict:
    check_kind(kind)
    if kind == "skills":
        d = root(kind) / check_dir_name(name)
        shutil.rmtree(d, ignore_errors=True)
        return {"ok": True, "name": d.name}
    f = root(kind) / check_file_name(name)
    f.unlink(missing_ok=True)
    return {"ok": True, "name": f.name}


def _fetch(url: str) -> str:
    u = urlparse(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("只支持 http / https 链接")
    host = u.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.startswith(
            ("10.", "192.168.", "169.254.", "172.16.", "172.17.", "172.18.",
             "172.19.", "172.2", "172.30.", "172.31.")):
        raise ValueError("不允许导入内网地址")
    def once(opts: dict) -> str:
        with httpx.Client(timeout=15.0, follow_redirects=True,
                          headers={"User-Agent": "mojave-harness/1.0"}, **opts) as c:
            r = c.get(url.strip())
        if r.status_code != 200:
            raise ValueError(f"链接返回 {r.status_code}")
        if len(r.content) > MAX_BYTES:
            raise ValueError(f"远程内容超过 {MAX_BYTES // 1024}KB 上限")
        return r.content.decode("utf-8", "replace")

    try:
        return net.run(once, "技能链接导入")
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"拉取失败：{type(e).__name__}: {e}")


def import_item(kind: str, name: str, url: str = "", content: str = "") -> dict:
    """从 URL 或粘贴内容导入（API 保留；网页技能页现在主推 zip 包）。"""
    check_kind(kind)
    text = _fetch(url) if url.strip() else str(content or "")
    if not text.strip():
        raise ValueError("内容为空")
    return put_item(kind, name, text)


def import_zip(kind: str, data: bytes, name: str = "") -> dict:
    """导入一个技能文件夹 zip：解压到 skills/<name>/，确保里面有 SKILL.md。

    安全：zip-slip（.. / 绝对路径 / symlink）、文件数与总体积上限、扩展名白名单、
    目标目录 resolve 二次校验；同名目录已存在则拒绝，绝不覆盖用户已有技能。
    """
    check_kind(kind)
    if kind != "skills":
        raise ValueError("只有技能支持 zip 包导入；记忆请直接编辑 .md 文件")
    if len(data) > MAX_ZIP_BYTES:
        raise ValueError(f"zip 包超过 {MAX_ZIP_BYTES // 1024 // 1024}MB 上限")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f"不是有效的 zip 包：{e}")

    infos = [i for i in zf.infolist() if not i.is_dir()]
    if not infos:
        raise ValueError("zip 包里没有文件")
    if len(infos) > MAX_ZIP_FILES:
        raise ValueError(f"文件数超过 {MAX_ZIP_FILES} 个")
    if sum(i.file_size for i in infos) > MAX_ZIP_BYTES:
        raise ValueError("解压后内容超过 8MB")

    norm: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
    for i in infos:
        raw = i.filename.replace("\\", "/")
        p = PurePosixPath(raw)
        if p.is_absolute() or ".." in p.parts or raw.startswith("/") or ":" in p.parts[0]:
            raise ValueError(f"zip 内含非法路径：{i.filename}")
        mode = (i.external_attr >> 16) & 0o170000
        if mode == stat.S_IFLNK:
            raise ValueError(f"zip 内含符号链接，已拒绝：{i.filename}")
        if p.suffix.lower() and p.suffix.lower() not in ZIP_ALLOWED_EXTS:
            continue                       # 跳过可执行文件 / 二进制垃圾，不中止导入
        norm.append((i, p))

    # 常见 zip 会带一层顶层目录（如 multi-search-engine/SKILL.md），自动剥掉
    tops = {p.parts[0] for _, p in norm if len(p.parts) > 1}
    if len(tops) == 1 and all(len(p.parts) > 1 for _, p in norm):
        common = tops.pop()
        norm = [(i, PurePosixPath(*p.parts[1:])) for i, p in norm]
        folder = name or common
    else:
        folder = name or "导入技能"
    folder = check_dir_name(folder)

    dest = root(kind) / folder
    if dest.exists():
        raise ValueError(f"技能文件夹「{folder}」已存在，请先重命名或删除再导入")
    dest.mkdir(parents=True)
    dest_resolved = dest.resolve()
    written = 0
    try:
        for i, p in norm:
            if not p.parts:
                continue
            target = (dest / Path(*p.parts)).resolve()
            if not target.is_relative_to(dest_resolved):
                raise ValueError(f"zip 内含越界路径：{i.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(i))
            written += 1
        main = dest / MAIN_FILE
        if not main.exists():
            # 大小写不敏感地找 skill.md / SKILL.MD；README.md 作为最后兜底
            for f in sorted(dest.rglob("*")):
                if f.is_file() and f.name.lower() == "skill.md":
                    main.write_bytes(f.read_bytes())
                    break
            else:
                readme = next((f for f in dest.rglob("*")
                               if f.is_file() and f.name.lower() == "readme.md"), None)
                if readme:
                    main.write_bytes(readme.read_bytes())
        if not main.exists():
            raise ValueError("zip 里找不到 SKILL.md / skill.md，无法作为技能导入")
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return {"ok": True, "name": folder, "files": written,
            "main": MAIN_FILE}


CTX_TAG = "## 长期记忆与可用技能（由「记忆 / 技能」页面管理）\n"


def system_context() -> str:
    """注入 system prompt 的一小段；只放记忆正文 + 技能清单，不塞技能全文。"""
    try:
        ensure_defaults()
        parts = [CTX_TAG]
        for name in ("user.md", "agent.md"):
            f = root("memory") / name
            if f.is_file():
                t = f.read_text(encoding="utf-8").strip()
                if t:
                    parts.append(f"【{name}】\n{t[:1800]}\n")
        names = []
        for it in list_items("skills"):
            names.append(f"- {it['name']}：{it['excerpt'] or '（无简介）'}")
        if names:
            parts.append("【可用技能】这里只是索引，加载全文前不要推断或遵循技能内容；"
                         "需要时用 skill(action='view', name='...') 按需加载全文：\n"
                         + "\n".join(names[:20]) + "\n")
        out = "\n".join(parts)
        return ("\n" + out) if len(parts) > 1 else ""
    except OSError:
        return ""


ensure_defaults()
