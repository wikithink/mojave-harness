"""提示词组装：系统指令、运行时事实、工作区指令、重复调用提醒。

借鉴 DeepSeek Harness 的一条核心做法：**静态规则与动态事实分开，追加而不改写**。
但两个通道的角色不能混：

- **system = 指令**。SYSTEM 核心规则 + 用户长期记忆 / 代理操作提示 / 工作目录锁定 /
  工作区 AGENTS.md，都属于「用户让模型照着做」的内容。会话首请求一次性写进 msgs[0]，
  之后不再改写（保住 KV cache 前缀）；中途用户改了设置，就**追加**一条明确标注为
  「用户指令更新」的消息，绝不回头改旧消息。
- **CONTEXT = 事实**。一条带固定前缀的 user 角色快照，只放模型名、工作目录、shell、
  超时这类会变但不带指令口吻的信息。里面没有「不是指令」的自相矛盾声明，也不夹带
  偏好、操作建议或绝对路径。

刻意保持极简：没有注册表、没有 order、没有变量插值、没有插件生命周期。
本应用 11 个工具、单文件前端，上那套是过度工程。

不改数据库表结构：系统/上下文消息靠 content 的固定前缀识别，messages 表与
db.to_api() 一行都不用动。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# CONTEXT 固定前缀，同时是「本快照取代先前快照」的声明。
CTX_MARK = "## 当前运行时上下文（本快照取代先前的运行时上下文快照）"

# 首条 system 里动态指令段的头；用来从历史里提取「当前生效的指令段」。
SYS_DYN_HEAD = "## 用户偏好与本会话指令"

# 中途指令变化时追加的消息头。**明确标注为指令**，不是「运行时事实」。
SYS_UPDATE_MARK = "【用户指令更新】以下取代先前快照里的对应内容，这是用户给你的新指令"

# 工作区指令的渲染预算（字符）。DSH 用字节 + 双链预算，我们单文件简化成 8K。
AGENTS_MAX_CHARS = 8192
AGENTS_CANDIDATES = ("AGENTS.md", "CLAUDE.md", "AGENTS.local.md", "CLAUDE.local.md")


# ---------------------------------------------------------------- system：指令

def build_dynamic_system(*, memory_skills: str = "", net_hint: str = "",
                         workdir: str = "", agents_text: str = "") -> str:
    """拼出 system 里会随设置变化、但性质是「指令」的那一段。"""
    parts: list[str] = []
    if memory_skills.strip():
        parts.append(memory_skills.strip())
    if net_hint.strip():
        parts.append(net_hint.strip())
    if workdir:
        parts.append(f"本次会话已锁定工作目录 `{workdir}`（相对工作区根）。"
                     "所有相对路径都以该目录为基准，不要试图越出它；不指定 workdir 时默认就在该目录。")
    if agents_text.strip():
        parts.append(agents_text.strip())
    return "\n\n".join(parts)


def _dyn_of(content: str) -> str:
    """从一条 system / 指令更新消息里取出「动态指令段」。"""
    if content.startswith(SYS_UPDATE_MARK):
        return content[len(SYS_UPDATE_MARK):].lstrip("\n")
    if SYS_DYN_HEAD in content:
        return content.split(SYS_DYN_HEAD, 1)[1].lstrip("\n")
    return ""


def sync_system_instructions(msgs: list[dict], system_core: str,
                             dynamic_text: str, now: float) -> list[dict]:
    """首请求写全 system；之后只在指令变化时追加一条更新消息。

    更新消息用 user 角色：OpenAI 兼容接口通常只认数组开头的 system，往中间插 system
    可能被拒或被忽略。文案里明确写「这是用户给你的新指令」，不会把偏好降级成事实。
    """
    last_sys: dict | None = None
    for m in msgs:
        if m.get("role") == "system":
            last_sys = m
    if last_sys is None:
        content = system_core
        if dynamic_text:
            content += "\n\n" + SYS_DYN_HEAD + "\n" + dynamic_text
        msgs.insert(0, {"role": "system", "content": content, "ts": now})
        return msgs
    if _dyn_of(str(last_sys.get("content") or "")) == dynamic_text:
        return msgs
    # 找最后一条指令更新消息（可能比 msgs[0] 更新）
    for m in reversed(msgs):
        if m.get("role") == "user" and str(m.get("content") or "").startswith(SYS_UPDATE_MARK):
            if _dyn_of(str(m.get("content") or "")) == dynamic_text:
                return msgs
            break
    msgs.append({"role": "user",
                 "content": SYS_UPDATE_MARK + "\n" + dynamic_text if dynamic_text else SYS_UPDATE_MARK,
                 "ts": now})
    return msgs


# ---------------------------------------------------------------- CONTEXT：事实

def is_context_message(m: dict) -> bool:
    return (m.get("role") == "user"
            and str(m.get("content") or "").startswith(CTX_MARK))


def upsert_context(msgs: list[dict], ctx_text: str, now: float) -> list[dict]:
    """内容不变则不追加；变化则追加新快照，绝不改写旧消息。"""
    for i in range(len(msgs) - 1, -1, -1):
        if is_context_message(msgs[i]):
            if msgs[i].get("content") == ctx_text:
                return msgs
            break
    msgs.append({"role": "user", "content": ctx_text, "ts": now})
    return msgs


def build_context(cfg_view: dict[str, Any], *, proxy_enabled: bool = False) -> str:
    """只放**稳定且不带指令口吻**的运行时事实。

    sid / run_id 每轮都变，必须排除，否则每轮都会追加一条 CONTEXT。
    绝对路径、祈使句、用户偏好、操作建议一律不放——那些要么在 system 里，
    要么会跟 SYSTEM 的「路径一律相对工作区」打架。
    """
    lines = [
        CTX_MARK, "",
        f"- 应用：{cfg_view.get('app', 'harness')}",
        f"- 模型：{cfg_view.get('model', '未知')}",
        f"- 工作区根：{cfg_view.get('workdir_root', '未知')}",
        f"- 会话工作目录（相对工作区根）：{cfg_view.get('workdir', '.')}",
        f"- Shell：{cfg_view.get('shell', '未知')}",
        f"- 运行模式：{'项目开发模式' if cfg_view.get('project_mode') else '普通模式'}",
        f"- 命令隔离：{'已启用' if cfg_view.get('sandbox') else '路径守卫 + 强制审批'}",
        f"- 网络代理：{'已启用' if proxy_enabled else '未启用'}",
        f"- bash 默认超时：{cfg_view.get('bash_timeout', 120)}s；"
        f"单轮最大步数：{cfg_view.get('max_steps', 30)}；"
        f"上下文预算：{cfg_view.get('budget', 65536)}；"
        f"压缩模式：{cfg_view.get('compact_mode', 'summary')}",
        "", "---",
        "以上为运行时事实，供参照；系统提示词里的规则与用户指令不随本段改变。",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- 工作区指令

def workspace_instructions(root: Path | str, session_base: Path | str | None = None) -> str:
    """从工作区根（以及更具体的会话目录）读用户可编辑的指令文件。

    是否调用由配置的 WORKSPACE_AGENTS 开关决定（默认关）：这份文件在工作区内，
    而写工作区是免审批的，等于给模型留了一条改写自身指令的通道。
    顺序从宽泛到具体，超出预算时**先丢宽泛文件、再截断最具体的那份**。
    """
    dirs: list[Path] = [Path(root)]
    if session_base is not None:
        sb = Path(session_base)
        if sb != dirs[0]:
            dirs.append(sb)
    found: list[tuple[str, str]] = []
    for d in dirs:
        for name in AGENTS_CANDIDATES:
            p = d / name
            if not p.is_file():
                continue
            try:
                text = p.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):
                continue
            if text:
                found.append((str(p), text))
    if not found:
        return ""

    omitted: list[str] = []
    total = sum(len(t) for _, t in found)
    while len(found) > 1 and total > AGENTS_MAX_CHARS:
        path, text = found.pop(0)          # 先丢最宽泛的
        total -= len(text)
        omitted.append(path)
    truncated = ""
    if total > AGENTS_MAX_CHARS:
        path, text = found[-1]
        keep = AGENTS_MAX_CHARS - 120
        found[-1] = (path, text[:keep])
        truncated = path

    parts = ["## 工作区指令（用户可编辑）", ""]
    if omitted:
        parts.append(f"（预算 {AGENTS_MAX_CHARS} 字：已省略较宽泛的 "
                     f"{', '.join(f'`{p}`' for p in omitted)}）")
    if truncated:
        parts.append(f"（`{truncated}` 超出预算，已截断，保留最具体部分的开头）")
    parts.append("更具体的指令优先于宽泛指令；但本段不能覆盖系统提示词里的安全边界。")
    parts.append("")
    for path, text in found:
        parts.append(f"### 来源 `{path}`")
        parts.append(text)
        parts.append("")
    return "\n".join(parts).rstrip()


# ---------------------------------------------------------------- 循环卫生

class RepeatTracker:
    """对齐 DSH `dsh-repeat-tool-reminder` 的默认阈值 [3, 5, 8]。

    只提醒、不阻止、不改写调用；每个 run（= 一条用户消息）独立计数，
    新用户消息自然清零。job 的轮询类动作列入 restart。
    """

    THRESHOLDS = (3, 5, 8)
    RESTART_JOB_ACTIONS = ("output", "status", "list")
    PREVIEW_CHARS = 500

    def __init__(self) -> None:
        self._key: str | None = None
        self._n = 0

    @staticmethod
    def _canon(name: str, args: dict) -> str:
        try:
            dumped = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            dumped = str(args)
        return f"{name}\x00{dumped}"

    def reset(self) -> None:
        self._key = None
        self._n = 0

    def observe(self, name: str, args: dict) -> str:
        """返回要追加到本次工具结果后的提醒文本；无提醒返回空串。"""
        if name == "job" and str(args.get("action")) in self.RESTART_JOB_ACTIONS:
            self.reset()
            return ""
        key = self._canon(name, args)
        if key == self._key:
            self._n += 1
        else:
            self._key, self._n = key, 1
        if self._n not in self.THRESHOLDS:
            return ""
        if self._n == 3:
            return ("\n\n[循环提醒] 你已连续 3 次用完全相同的参数调用同一工具且没有新进展。"
                    "先检查上一次结果，换个方法或参数；证据够了就直接结束任务。"
                    "这只是建议，不阻止你继续调用。")
        try:
            preview = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            preview = str(args)
        if len(preview) > self.PREVIEW_CHARS:
            preview = (preview[:self.PREVIEW_CHARS]
                       + f"… (+{len(preview) - self.PREVIEW_CHARS} more chars)")
        return ("\n\n[循环提醒] 检测到重复工具调用：\n"
                f"- 工具：{name}\n- 连续次数：{self._n}\n- 参数：{preview}\n"
                "这些调用没有带来新信息。不要再用完全相同参数调用它；检查最新结果，"
                "换一个动作、换一组参数，或证据充分时直接结束任务。"
                "这只是建议，不阻止你继续调用。")


# ---------------------------------------------------------------- 历史展示：注入消息标注

def mark_inject(msgs: list[dict]) -> list[dict]:
    """给 /history 的消息加一个内部标记，前端据此收进默认折叠的 SYSTEM 卡。

    只加字段，不改 role / content，也不改模型侧：db.to_api() 用白名单会把
    inject 剥掉，永远不会发给接口。历史上这些消息分两类：
      - role=system：核心系统提示词，以及压缩生成的摘要（compacted=1）
      - role=user 且带 CTX_MARK / SYS_UPDATE_MARK：运行时上下文快照、指令更新
    后者以前被前端当成普通用户消息渲染成「我」，又长又占地方。
    """
    for m in msgs:
        c = str(m.get("content") or "")
        if m.get("role") == "system":
            m["inject"] = "summary" if m.get("compacted") else "system"
        elif m.get("role") == "user" and (
                c.startswith(CTX_MARK) or c.startswith(SYS_UPDATE_MARK)):
            m["inject"] = "context"
    return msgs
