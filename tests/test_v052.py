"""v0.5.2 第七轮实机反馈：管理页文本区高度真因 / 目录弹窗新建 / 纯 UI 微调。"""
from __future__ import annotations

import asyncio
import shutil
import uuid
from pathlib import Path

import httpx

from harness import config


def _name(prefix="wdtest"):
    return prefix + uuid.uuid4().hex[:8]


def _clean(rel: str):
    p = (config.ROOT / rel).resolve()
    if p == config.ROOT or not p.is_relative_to(config.ROOT):
        return
    shutil.rmtree(p, ignore_errors=True)
    # 顺手清掉可能残留的空父目录（只清测试专属的）
    parent = p.parent
    while parent != config.ROOT and parent.is_relative_to(config.ROOT) and parent.name.startswith("wdtest"):
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def test_create_workdir_route_and_boundary():
    """POST /workdirs 只在工作区内建目录；越界 / 隐藏 / 空名一律 400。"""
    import app as A

    rel = _name() + "/src"
    try:
        async def impl():
            tr = httpx.ASGITransport(app=A.app)
            async with httpx.AsyncClient(transport=tr, base_url="http://t") as c:
                r = await c.post("/workdirs", json={"path": rel})
                assert r.status_code == 200, r.text
                assert r.json() == {"ok": True, "path": rel}
                assert (config.ROOT / rel).is_dir()
                assert (config.ROOT / rel).resolve().is_relative_to(config.ROOT.resolve())

                for bad, why in (("../evil", "越界"), ("/etc/harness", "绝对路径"),
                                 (".hidden", "隐藏目录"), ("", "空名"),
                                 ("a/../b", ".. 段"), ("~/x", "~ 展开"),
                                 ("x" * 210, "超长")):
                    rb = await c.post("/workdirs", json={"path": bad})
                    assert rb.status_code == 400, (why, bad[:30], rb.status_code, rb.text)
                # GET 列表仍只列工作区内目录
                j = (await c.get("/workdirs")).json()
                assert "root" in j and isinstance(j["dirs"], list)
        asyncio.run(impl())
    finally:
        _clean(rel.split("/")[0])


def test_frontend_v052_static_contract():
    html = (Path(__file__).resolve().parent.parent / "index.html").read_text(encoding="utf-8")
    # 1/2) 管理页文本区真因：全局 textarea{flex:1} 压塌 height，必须 flex:none；
    #      记忆 576px≈30 行、技能 518px≈27 行；两段提醒文字删干净
    assert ".libedit textarea{height:520px;flex:none;" in html
    assert ".libedit.mem textarea{height:576px}" in html
    assert ".libedit.skill textarea{height:518px}" in html
    assert "记忆内容每轮自动注入 system prompt；文本区约 30 行" not in html
    assert "点顶部「⇩ 导入」选择本机 zip 包" not in html
    assert "技能目录：<b>" not in html
    # 附加文件数改到列表 hover 提示，信息不丢
    assert "个脚本/参考文件" in html and "escAttr(x.excerpt" in html
    # 3) footer 去掉上边框与阴影
    assert "footer{position:static;flex-shrink:0;padding:10px 14px 14px;background:var(--bg)}" in html
    assert "box-shadow:0 -8px 20px" not in html
    # 4) 会话列表字号加大 1 号、hover 文案去掉尾缀
    assert "font-size:13px;color:var(--dim)}" in html
    assert "双击重命名" not in html
    assert 'title="${esc(s.title||s.sid)}"' in html
    # 5) 目录弹窗新建文件夹
    for k in ('id="wdNewName"', 'id="btnWdNew"', "＋ 新建文件夹",
              "async function openWdPicker(select)", "if(want&&!dirs.includes(want))dirs.push(want)",
              "fetch('/workdirs',{method:'POST'", "await openWdPicker(j.path)"):
        assert k in html, k
    assert '.wdnew{' in html
    # 6) hbrand 去掉 border-right
    assert ".hbrand{width:247px;flex-shrink:0;display:flex;align-items:center;justify-content:center;gap:8px;font-size:15px" in html
    assert "html[data-theme=\"light\"] .hbrand{border-right-color" not in html
    # 7) 三个按钮字号/字重/行高一致
    assert ".ashead button{width:100%;text-align:center;padding:6px 8px;font-size:13px;font-weight:600;line-height:1.35;font-family:inherit}" in html
    assert ".ashead button .ico{font-size:13px" in html
    assert '<span class="ico">🧠</span> 记忆' in html and '<span class="ico">⚡</span> 技能' in html
    assert 'id="asfoot"' in html and "mojave-harness · v" in html and "0.5.1 · ©" not in html
