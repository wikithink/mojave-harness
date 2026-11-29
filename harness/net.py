"""外网访问的代理策略。

默认完全关闭，行为与没有这个模块时逐字节一致。开启后每个外网调用按
「先按原来的方式直连 → 连不上再用本地代理重试一次」执行。

为什么是「直连优先」而不是「一律走代理」：模型接口在国内直连通常是通的，
搜索里 bing 也常能直连，全量绕代理只会白白增加一跳延迟；而 ddg 恰恰是
直连不通、代理能通的那类。先试直连、失败才换代理，两边都照顾到。

几个刻意的设计：

- 直连阶段传空字典，不碰 `trust_env`。这样用户若本来靠系统环境变量
  `HTTPS_PROXY` 上网，开启本功能不会反而把那条路断掉。
- 代理阶段显式 `proxy=` 且 `trust_env=False`，保证只走设置里填的那一台，
  不被环境变量里的另一个代理覆盖。
- 只有「连不上」才换代理：连接异常、超时、408/425/429/5xx。
  400/401/403/404 是服务端正常回包，换代理也救不了，不浪费时间。
- 流式请求一旦开始逐行读 SSE，就绝不允许整轮重发（会重复吐出已推给
  前端的 delta）。调用方用 `can_retry` 关掉这扇门，见 `llm.stream_chat`。
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import httpx

from . import config

log = logging.getLogger("harness.net")

NETWORK_EXC = (
    httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
    httpx.ReadError, httpx.WriteTimeout, httpx.WriteError,
    httpx.PoolTimeout, httpx.RemoteProtocolError, httpx.ProxyError,
    OSError,
)
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})


class NetworkFailure(RuntimeError):
    """重试预算耗尽后仍连不上。

    用 RuntimeError 子类是为了让调用方原有的 `except RuntimeError` 文案不变，
    同时让 `arun` 能认出「这是网络层失败，可以换代理再试一轮」。
    """


def enabled() -> bool:
    return bool(config.cfg("PROXY_ENABLED")) and bool(proxy_url())


def proxy_url() -> str:
    """返回可用的代理地址；填得不合法就当没配，绝不把坏值塞给 httpx。"""
    raw = str(config.cfg("WEB_PROXY") or "").strip()
    if not raw:
        return ""
    try:
        u = urlparse(raw)
    except ValueError:
        return ""
    if u.scheme not in ("http", "https") or not u.hostname:
        return ""
    return raw


def validate_proxy(raw: str) -> str:
    """给 /config 保存时用：要么空（表示禁用），要么是合法 http(s) 代理。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    u = urlparse(s)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("代理地址必须是 http:// 或 https:// 开头且带主机名，例如 http://127.0.0.1:7890")
    return s


def option_plan() -> list[dict[str, Any]]:
    """调用方按顺序尝试的 httpx 客户端构造参数。"""
    if not enabled():
        return [{}]                              # 关闭时零改动
    return [{}, {"proxy": proxy_url(), "trust_env": False}]


def is_network_failure(e: BaseException) -> bool:
    if isinstance(e, (NetworkFailure, *NETWORK_EXC)):
        return True
    # 有些包装过的异常会把 httpx 错误放在 __cause__ 里
    c = getattr(e, "__cause__", None)
    return c is not None and isinstance(c, NETWORK_EXC)


def is_retryable_status(code: int) -> bool:
    return code in RETRYABLE_STATUS


def _should_switch(what: str, e: BaseException, last: bool,
                   can_retry: Callable[[BaseException], bool] | None) -> bool:
    if last or not is_network_failure(e):
        return False
    if can_retry is not None and not can_retry(e):
        return False
    p = proxy_url()
    log.warning("%s 直连失败（%s: %s），改用代理 %s 重试一次", what,
                type(e).__name__, e, p)
    return True


def run(fn: Callable[[dict[str, Any]], Any], what: str,
        *, can_retry: Callable[[BaseException], bool] | None = None):
    """同步执行。`fn(opts)` 内部自己建 httpx.Client 并完成解析。"""
    plan = option_plan()
    last: BaseException | None = None
    for i, opts in enumerate(plan):
        try:
            return fn(opts)
        except Exception as e:                 # noqa: BLE001 - 由下方规则决定是否换路
            last = e
            if not _should_switch(what, e, i == len(plan) - 1, can_retry):
                raise
    raise last  # type: ignore[misc]


async def arun(fn: Callable[[dict[str, Any]], Awaitable[Any]], what: str,
               *, can_retry: Callable[[BaseException], bool] | None = None):
    """异步执行，语义同 run。"""
    plan = option_plan()
    last: BaseException | None = None
    for i, opts in enumerate(plan):
        try:
            return await fn(opts)
        except Exception as e:                 # noqa: BLE001
            last = e
            if not _should_switch(what, e, i == len(plan) - 1, can_retry):
                raise
    raise last  # type: ignore[misc]


def describe() -> str:
    if not enabled():
        return "代理未启用（所有外网请求按原方式直连）"
    return f"直连优先，失败后重试 {proxy_url()}"


def system_hint() -> str:
    """告诉 Agent 代理可用。

    bash 里的 curl / wget 是模型自己写的命令，服务端不擅自改写（那会改变
    命令语义），只在 system 里给一句可用信息，让它直连失败时自己决定重试。
    代理关闭时返回空串，system prompt 一个字都不变。
    """
    if not enabled():
        return ""
    return ("\n\n[网络代理] 本机代理已启用：" + proxy_url() + "。应用内置的联网搜索与模型请求"
            "会先直连、连不上自动改走该代理；你在 bash 里用 curl / wget 访问外网时，"
            "若直连超时或被重置，可加 `-x " + proxy_url() + "` 或设置 HTTPS_PROXY 后重试。"
            "不要因为第一次连不上就断定网站不可达。")
