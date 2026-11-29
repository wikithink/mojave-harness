"""可复现的端到端联调：真实 uvicorn 进程 + 本地 mock 模型，跑完整链路。

注意：ASGITransport 会把整个 SSE 响应缓冲完才返回，测不到「运行中」状态，
因此 409 / 取消 / 断线续看必须起真实服务。覆盖：
G02 端到端、G03 取消、G04 断线续看、G07 用量、G09 diff、G18 幂等/409、G19 压缩。
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

from tests import mock_model

APP_DIR = Path(__file__).resolve().parent.parent


@contextmanager
def live_server(mock_url: str, extra_env: dict | None = None):
    root = Path(tempfile.mkdtemp(prefix="harness-live-"))
    (root / "ws").mkdir(exist_ok=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = os.environ.copy()
    env.update({
        "AGENT_ROOT": str(root / "ws"),
        "HARNESS_DB": str(root / "harness.db"),
        "HARNESS_LOG_DIR": str(root / "logs"),
        "HARNESS_BACKUP_DIR": str(root / "backups"),
        "DEEPSEEK_API_KEY": "test-key-not-real",
        "DS_BASE_URL": mock_url,
        "PROJECT_MODE": "1",
        "WEB_SEARCH": "0",
        "GIT_AUTO_SNAPSHOT": "0",
        "SANDBOX_MODE": "off",
        "BACKUP_KEEP": "3",
        "PORT": str(port),
    })
    if extra_env:
        env.update(extra_env)
    p = subprocess.Popen([sys.executable, "app.py"], cwd=str(APP_DIR), env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    base = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(base_url=base, timeout=1.0) as c:
            for _ in range(60):
                try:
                    if c.get("/health").status_code == 200:
                        break
                except httpx.ConnectError:
                    time.sleep(0.15)
            else:
                raise RuntimeError("服务未能在 9s 内启动")
        yield base, root
    finally:
        p.terminate()
        try:
            out, _ = p.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            out, _ = p.communicate()
        if os.getenv("HARNESS_TEST_VERBOSE"):
            print(out[:4000])


async def iter_events(res):
    """把 SSE 流解析成 (seq, kind, payload)。"""
    block: list[str] = []

    def parse(b):
        seq, kind, data = 0, "message", ""
        for l in b:
            if l.startswith("id:"):
                seq = int(l[3:].strip() or 0)
            elif l.startswith("event:"):
                kind = l[6:].strip()
            elif l.startswith("data:"):
                data += l[5:].strip()
        if data and not data.startswith(":"):
            try:
                return seq, kind, json.loads(data)
            except json.JSONDecodeError:
                return None
        return None

    async for line in res.aiter_lines():
        if line.strip() == "":
            if block:
                ev = parse(block)
                block = []
                if ev:
                    yield ev
        else:
            block.append(line)
    if block:
        ev = parse(block)
        if ev:
            yield ev


def sid():
    return "e" + os.urandom(5).hex()


def test_full_tao_loop_with_diff_usage_and_idempotency():
    url, _, srv = mock_model.start()
    mock_model.STATE.set("default")
    try:
        with live_server(url) as (base, root):
            async def impl():
                async with httpx.AsyncClient(base_url=base, timeout=30) as c:
                    s = sid()
                    events, duplicate, run_id = [], None, None
                    async with c.stream("POST", "/chat/" + s, json={"message": "写个 md 文档"},
                                        headers={"Idempotency-Key": "fixed-key"}) as res:
                        assert res.status_code == 200
                        async for seq, kind, p in iter_events(res):
                            events.append((kind, p))
                            if kind == "meta":
                                run_id = p["run_id"]
                            if kind == "tool_call" and duplicate is None:
                                duplicate = await c.post("/chat/" + s, json={"message": "重复"})
                    kinds = [k for k, _ in events]
                    for k in ("meta", "ctx_usage", "answer", "answer_full", "tool_call",
                              "observation", "token_usage", "session_title", "done"):
                        assert k in kinds, f"缺少事件 {k}，实际 {kinds}"
                    # v0.4.3：标题必须来自「第一轮问答 → 同一模型 → 回复即标题」，不是本地兜底
                    titles = [(p["title"], p.get("source")) for k, p in events
                              if k == "session_title"]
                    assert titles and titles[0][0] == "创建 README 文档", titles
                    assert titles[0][1] == "model", f"标题不该走兜底：{titles}"
                    title_reqs = [r for r in mock_model.STATE.requests
                                  if (r.get("messages") or [{}])[0].get("content")
                                  and str((r.get("messages") or [{}])[0].get("content") or "")
                                  .startswith("依据下述对话内容取一个中文标题")]
                    assert len(title_reqs) == 1, "第一轮只应发一次标题请求"
                    tr = title_reqs[0]
                    assert tr.get("stream") is False and "tools" not in tr
                    assert "写个 md 文档" in tr["messages"][1]["content"]   # 第一轮问题
                    sess = next(x for x in (await c.get("/sessions")).json()["sessions"]
                                if x["sid"] == s)
                    assert sess["title"] == titles[0][0] and sess["auto_titled"] is True
                    assert duplicate is not None and duplicate.status_code == 409
                    assert duplicate.json()["run_id"] == run_id

                    done = dict(events)["done"]
                    assert done["status"] == "done" and done["steps"] >= 2
                    assert done["in_tokens"] > 0 and done["out_tokens"] > 0

                    obs = [p for k, p in events if k == "observation"][0]
                    assert obs["view"] == "diff" and "# hi" in (obs["diff"] or "")
                    assert (root / "ws" / "note.md").read_text() == "# hi\n"
                    assert (await c.get("/diffs/" + s)).json()["diffs"], "diff 应落库"
                    # 审计：每轮的工具守卫判定必须落库，审计页才有「新增记录」
                    audit = (await c.get("/audit/" + s)).json()
                    assert audit["events"], "守卫审计应落库"
                    assert any(e["kind"] == "guard" and "write_file" in e["text"]
                               for e in audit["events"]), audit["events"]
                    assert len(mock_model.STATE.requests) >= 2   # 两轮模型请求

                    # 幂等重连：只补本轮事件，立即结束（不空等 15s）
                    t0 = time.time()
                    res2 = await c.post("/chat/" + s, json={"message": "写个 md 文档"},
                                        headers={"Idempotency-Key": "fixed-key"})
                    replay = [(k, p) async for _, k, p in iter_events(res2)]
                    assert time.time() - t0 < 6
                    assert any(k == "done" for k, _ in replay)
                    assert (await c.get(f"/runs/{run_id}")).json()["status"] == "done"
                    await c.delete("/sessions/" + s)
            asyncio.run(impl())
    finally:
        srv.shutdown()


def test_disconnect_then_resume():
    url, _, srv = mock_model.start()
    mock_model.STATE.set("default")
    try:
        with live_server(url) as (base, root):
            async def impl():
                async with httpx.AsyncClient(base_url=base, timeout=30) as c:
                    s = sid()
                    run_id, since, seen = None, 0, []
                    # 用 stream 才能真正中途断开
                    async with c.stream("POST", "/chat/" + s,
                                        json={"message": "写文件"}) as r2:
                        async for seq, kind, p in iter_events(r2):
                            seen.append(kind)
                            if seq:
                                since = seq
                            if kind == "meta":
                                run_id = p["run_id"]
                            if kind == "tool_call":
                                break
                    await r2.aclose()
                    assert "tool_call" in seen and run_id

                    res3 = await c.get(f"/stream/{run_id}", params={"since": since})
                    more = [(k, p) async for _, k, p in iter_events(res3)]
                    kinds = [k for k, _ in more]
                    assert "observation" in kinds and "answer_full" in kinds and "done" in kinds
                    assert (root / "ws" / "note.md").exists()
                    st = (await c.get("/status/" + s)).json()
                    assert st["running"] is False and st["status"] == "done"
                    await c.delete("/sessions/" + s)
            asyncio.run(impl())
    finally:
        srv.shutdown()


def test_cancel_running_command():
    url, _, srv = mock_model.start()
    mock_model.STATE.set("sleep")
    try:
        with live_server(url) as (base, root):
            async def impl():
                async with httpx.AsyncClient(base_url=base, timeout=30) as c:
                    s = sid()
                    run_id, done, t0 = None, None, time.time()
                    async with c.stream("POST", "/chat/" + s, json={"message": "跑个长命令"}) as res:
                        async for seq, kind, p in iter_events(res):
                            if kind == "meta":
                                run_id = p["run_id"]
                            if kind == "tool_call" and run_id:
                                r = await c.post(f"/runs/{run_id}/cancel")
                                assert r.status_code == 200, r.text
                            if kind == "done":
                                done = p
                    assert done is not None and done["status"] == "cancelled", done
                    assert time.time() - t0 < 8, "取消不应等到 sleep 结束"
                    assert (await c.get(f"/runs/{run_id}")).json()["status"] == "cancelled"
                    await c.delete("/sessions/" + s)
            asyncio.run(impl())
    finally:
        srv.shutdown()


def test_compaction_in_real_loop():
    url, _, srv = mock_model.start()
    mock_model.STATE.set("default")
    try:
        with live_server(url, {"CTX_BUDGET": "100", "KEEP_RECENT": "2"}) as (base, root):
            async def impl():
                async with httpx.AsyncClient(base_url=base, timeout=30) as c:
                    s = sid()
                    # 先积累一轮历史，第二轮就会超过预算并调用真实摘要接口
                    r0 = await c.post("/chat/" + s, json={"message": "第一轮"})
                    await r0.aclose()
                    res = await c.post("/chat/" + s, json={"message": "第二轮继续"})
                    kinds = [k async for _, k, _ in iter_events(res)]
                    assert "compaction" in kinds and "done" in kinds, kinds
                    hist = (await c.get("/history/" + s)).json()["messages"]
                    assert any(m.get("compacted") for m in hist), "摘要应落库"
                    await res.aclose()
                    await c.delete("/sessions/" + s)
            asyncio.run(impl())
    finally:
        srv.shutdown()
