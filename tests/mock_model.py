"""本地 mock 模型服务：替代真实 DeepSeek，供可复现的端到端联调。

实现 /chat/completions 的流式 SSE（含分片 tool_calls、usage、[DONE]）与非流式摘要。
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class State:
    def __init__(self):
        self.script = "default"
        self.requests = []
        self.lock = threading.Lock()

    def set(self, script: str) -> None:
        with self.lock:
            self.script = script
            self.requests = []


STATE = State()


def _chunk(delta=None, usage=None) -> str:
    obj = {"choices": [{"delta": delta or {}, "index": 0, "finish_reason": None}]}
    if usage:
        obj["usage"] = usage
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


def _usage_chunk(tin: int, tout: int) -> str:
    return "data: " + json.dumps({"choices": [], "usage": {
        "prompt_tokens": tin, "completion_tokens": tout,
        "total_tokens": tin + tout}}) + "\n\n"


def _tool_call_chunks():
    # 故意把 arguments 拆成两片，验证 llm() 按 index 累积后再 json.loads
    return [
        _chunk({"content": "我先写一个文件。"}),
        _chunk({"tool_calls": [{
            "index": 0, "id": "call_1", "type": "function",
            "function": {"name": "write_file", "arguments": '{"path":"no'},
        }]}),
        _chunk({"tool_calls": [{
            "index": 0, "function": {"arguments": 'te.md","content":"# hi\\n"}'},
        }]}),
        _usage_chunk(120, 30),
    ]


def _sleep_chunks():
    args = json.dumps({"command": "python3 -c \"__import__('time').sleep(5)\"", "timeout": 10})
    return [
        _chunk({"tool_calls": [{
            "index": 0, "id": "call_sleep", "type": "function",
            "function": {"name": "bash", "arguments": args},
        }]}),
        _usage_chunk(80, 12),
    ]


def _final_chunks():
    return [_chunk({"content": "已完成，文件写好了。"}), _usage_chunk(140, 18),
            "data: [DONE]\n\n"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/_set/"):
            STATE.set(self.path[len("/_set/"):])
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        with STATE.lock:
            STATE.requests.append(body)
            script = STATE.script
        messages = body.get("messages", [])
        last = messages[-1].get("role") if messages else "user"
        stream = bool(body.get("stream"))

        # v0.5.7：模拟「端点不接受 reasoning_effort」的 400，验证主链路自动去掉重试
        if script == "reject_effort" and stream and body.get("reasoning_effort"):
            err = json.dumps({"error": {"message":
                "unsupported parameter: reasoning_effort is not supported"}}).encode()
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err)))
            self.end_headers()
            self.wfile.write(err)
            return

        if not stream:                       # 摘要 / 自动标题请求
            first = (messages[0].get("content") or "") if messages else ""
            is_title = "依据下述对话内容取一个中文标题" in first
            is_review = "安全复核助手" in first
            if is_review:
                # v0.5.11：AI 复核要求结构化 JSON，模拟合规回复
                content = json.dumps({
                    "category": "readonly", "is_write": False, "write_targets": [],
                    "risk": "normal", "suggested_level": "auto",
                    "reason": "纯只读命令，无写目标", "confidence": 0.91})
            else:
                content = "创建 README 文档" if is_title else "摘要：用户要求写文件，note.md 已生成。"
            out = json.dumps({"choices": [{"message": {"content": content}}],
                              "usage": {"prompt_tokens": 200, "completion_tokens": 40}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if script == "sleep" and last != "tool":
            parts = _sleep_chunks() + ["data: [DONE]\n\n"]
        elif last == "tool":
            parts = _final_chunks()
        else:
            parts = _tool_call_chunks() + ["data: [DONE]\n\n"]
        try:
            for p in parts:
                self.wfile.write(p.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def start() -> tuple[str, threading.Thread, ThreadingHTTPServer]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return f"http://127.0.0.1:{srv.server_port}", t, srv
