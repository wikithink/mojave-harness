"""最小 MySQL 协议服务端（仅测试用）。

让 pymysql 走**真实**的握手 + COM_QUERY 链路，而不是 monkeypatch `_connect()`。
不是 MySQL 实现：只认初始握手、COM_QUERY、COM_QUIT；认证直接放行，
SELECT/SHOW/DESCRIBE/WITH/EXPLAIN 回一个 1 列 2 行结果集，其余回 OK(affected=2)。

用它验证：连接参数、pymysql 初始化语句、只读结果格式化、写操作 commit、
以及「query 动作夹带写 SQL 时工具层是否根本没把 SQL 发给服务端」。
"""
from __future__ import annotations

import socket
import struct
import threading

CAP_LOWER = 0xA205
CAP_UPPER = 0x003A
SALT = b"12345678abcdefghijkl"          # 20 bytes

_READ = ("SELECT", "SHOW", "DESCRIBE", "DESC ", "WITH", "EXPLAIN")


def _pkt(seq: int, payload: bytes) -> bytes:
    return struct.pack("<I", len(payload))[:3] + bytes([seq & 0xFF]) + payload


def _lstr(b: bytes) -> bytes:
    n = len(b)
    if n < 251:
        return bytes([n]) + b
    return b"\xfc" + struct.pack("<H", n) + b


def _handshake() -> bytes:
    return (b"\x0a" + b"8.0.36-fake\x00" + struct.pack("<I", 7) +
            SALT[:8] + b"\x00" + struct.pack("<H", CAP_LOWER) +
            b"\x21" + struct.pack("<H", 0x0002) + struct.pack("<H", CAP_UPPER) +
            b"\x15" + b"\x00" * 10 + SALT[8:] + b"\x00" +
            b"mysql_native_password\x00")


def _ok(affected: int = 0) -> bytes:
    return (b"\x00" + bytes([affected & 0xFF]) + b"\x00" +
            struct.pack("<H", 0x0002) + struct.pack("<H", 0))


def _eof() -> bytes:
    return b"\xfe" + b"\x00\x00" + struct.pack("<H", 0x0002)


def _coldef(name: bytes = b"v") -> bytes:
    return (_lstr(b"def") + _lstr(b"") + _lstr(b"") + _lstr(b"") +
            _lstr(name) + _lstr(b"") + b"\x0c" +
            struct.pack("<H", 33) + struct.pack("<I", 1024) +
            b"\xfe" + struct.pack("<H", 0) + b"\x00" + b"\x00\x00")


def _recvn(c: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        part = c.recv(n - len(buf))
        if not part:
            return b""
        buf += part
    return buf


class FakeMySQL:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.queries: list[str] = []
        self._lock = threading.Lock()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _record(self, sql: str) -> None:
        with self._lock:
            self.queries.append(sql)

    def _loop(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(c,), daemon=True).start()

    def _client(self, c: socket.socket):
        with c:
            c.settimeout(5)
            try:
                c.sendall(_pkt(0, _handshake()))
                first = True
                while True:
                    hdr = _recvn(c, 4)
                    if len(hdr) < 4:
                        return
                    ln = hdr[0] | (hdr[1] << 8) | (hdr[2] << 16)
                    seq = hdr[3]
                    body = _recvn(c, ln) if ln else b""
                    if len(body) < ln:
                        return
                    s = seq + 1
                    if first:                          # HandshakeResponse41
                        first = False
                        c.sendall(_pkt(s, _ok()))
                        continue
                    cmd = body[0] if body else 0
                    if cmd == 0x01:                    # COM_QUIT
                        return
                    if cmd != 0x03:
                        c.sendall(_pkt(s, _ok()))
                        continue
                    sql = body[1:].decode("utf-8", "replace").strip()
                    self._record(sql)
                    if sql.upper().startswith(_READ):
                        c.sendall(_pkt(s, b"\x01"))
                        c.sendall(_pkt(s + 1, _coldef()))
                        c.sendall(_pkt(s + 2, _eof()))
                        c.sendall(_pkt(s + 3, _lstr(b"1")))
                        c.sendall(_pkt(s + 4, _lstr(b"2")))
                        c.sendall(_pkt(s + 5, _eof()))
                    else:
                        c.sendall(_pkt(s, _ok(2)))
            except (OSError, ValueError):
                return

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass
