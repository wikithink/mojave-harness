"""标题截断真因（v0.5.5）+ v0.5.6 三条修订：提示词 25 字 / 不干预长度 / 去掉重生成入口。

真因：clean_title() 里 `s[:18]` 按 Python 码点硬切。提示词要求「不超过18字」，
模型按汉字数理解，返回中英混排的「Mojave版Chrome高CPU原因排查」（21 码点）；
18 个码点正好落在「原」字，且标题里没有空格可回退到词边界，半截标题直接入库。
v0.5.6：提示词放宽到 25 字，clean_title 完全不按长度干预，移除「重新生成标题」。
"""
from __future__ import annotations

import uuid
from pathlib import Path

from harness import db, llm

BROKEN = "Mojave版Chrome高CPU原"
FULL = "Mojave版Chrome高CPU原因排查"
PROMPT_25 = "依据下述对话内容取一个中文标题，不要超过25字。只允许回复标题本身，不要回复其它任何内容。"


def test_root_cause_reproduced_then_fixed():
    """21 码点标题必须原样返回，不能再被切成 18 码点的半截词。"""
    assert len(FULL) == 21
    assert FULL[:18] == BROKEN          # 精确复现旧代码的产物
    assert llm.clean_title(FULL) == FULL
    assert llm.clean_title('"' + FULL + '"') == FULL
    assert llm.clean_title("标题：" + FULL) == FULL
    assert llm.clean_title("创建 README 文档") == "创建 README 文档"


def test_prompt_raised_to_25():
    assert llm.TITLE_PROMPT == PROMPT_25
    assert "25字" in llm.TITLE_PROMPT and "18字" not in llm.TITLE_PROMPT
    assert "只允许回复标题本身" in llm.TITLE_PROMPT


def test_clean_title_keeps_long_titles_intact():
    """v0.5.6：不硬切、不按长度拒绝、不改写 —— 模型给多长就保留多长。"""
    long = "排查 Mojave 上 Chrome 浏览器 CPU 占用偏高的完整过程与最终处理结论记录"
    assert len(long) > 40
    assert llm.clean_title(long) == long                    # 旧版会 return None 走兜底
    longer = "Mojave版Chrome高CPU原因排查与解决方案记录以及后续验证步骤的完整整理"
    assert llm.clean_title(longer) == longer
    assert llm.clean_title("解决 Mojave 下 Chrome 高 CPU 占用问题的完整方案") == \
           "解决 Mojave 下 Chrome 高 CPU 占用问题的完整方案"
    # 引号里的候选标题也不再有 {2,40} 上限
    quoted = "排查 Mojave 上 Chrome 浏览器 CPU 占用偏高的完整过程与最终处理结论记录以及后续补充"
    assert llm.clean_title('建议标题："' + quoted + '"') == quoted
    assert llm.clean_title('建议标题："' + FULL + '"') == FULL
    # 模型自己给了半截，代码也不改它（只做格式清洗）
    assert llm.clean_title(BROKEN) == BROKEN


def test_clean_title_still_rejects_instruction_echo():
    """长度不拦了，但「复述指令 / 解释」仍必须拦 —— 那是内容质量，不是长度。"""
    assert llm.clean_title("我们需要回答中文标题，不超过18字，需要提取标题。") is None
    assert llm.clean_title("请输出一个不超过25字的中文标题") is None
    assert llm.clean_title("根据对话内容取一个中文标题，要求如下") is None
    assert llm.clean_title("") is None
    # 复述式回复里带引号标题时仍从引号救回，且是完整标题
    assert llm.clean_title('我们需要回答用户：依据对话内容取一个中文标题。可能"' + FULL + '"') == FULL


def test_local_title_no_midword_cut():
    t = llm.local_title("请帮我把这个文件复制到 demo2 里面")
    assert t == "把这个文件复制到 demo2 里面"
    # 超长兜底：断在自然断点 / 中英交界并加 …，绝不把英文单词劈开
    long = llm.local_title("请帮我分析一下 " + "非常非常非常非常非常非常非常非常非常非常非常非常长的中文描述" * 3)
    assert len(long) <= llm.TITLE_MAX_CHARS + 1
    assert long.endswith("…")
    assert not long.endswith("READM") and llm.local_title("") == "新会话"
    mix = llm.local_title("请帮我处理 " + "Chrome 浏览器在 Mojave 系统里占用 CPU 非常高" * 4)
    assert mix.endswith("…") and len(mix) <= llm.TITLE_MAX_CHARS + 1


def test_db_set_title_no_hard_cut():
    sid = "t56-" + uuid.uuid4().hex[:8]
    longsid = "t56l-" + uuid.uuid4().hex[:8]
    db.ensure_session(sid)
    db.ensure_session(longsid)
    try:
        long = "Mojave版Chrome高CPU原因排查与解决方案记录" * 3
        db.set_title(longsid, long, manual=True)
        t = db.get_session(longsid)["title"]
        assert len(t) <= 61 and t.endswith("…")     # 自然断点，不是 [:60] 生切
        # 自动标题仍只写一次，手动改名后不被覆盖
        assert db.set_title(sid, FULL, manual=False)
        assert db.get_session(sid)["title"] == FULL
        assert db.get_session(sid)["auto_titled"] == 1
        assert not db.set_title(sid, "另一个标题", manual=False)
        assert db.get_session(sid)["title"] == FULL
    finally:
        db.delete_session(sid)
        db.delete_session(longsid)


def test_v056_static_contract():
    """提示词 25 字；clean_title 无长度干预；retitle / force / ↻ 全部移除。"""
    llm_src = (Path(__file__).resolve().parent.parent / "harness/llm.py").read_text(encoding="utf-8")
    assert PROMPT_25 in llm_src
    assert "不要超过18字" not in llm_src
    assert "s[:18]" not in llm_src and "flat[:18]" not in llm_src
    assert "len(s) > TITLE_MAX_CHARS" not in llm_src       # 不再按长度拒绝
    assert "{2,40}" not in llm_src and "{2,}" in llm_src   # 引号候选放开
    assert '"max_tokens": 64' in llm_src                   # 防服务端按 token 掐断
    assert "长度完全交给 TITLE_PROMPT" in llm_src
    assert llm.TITLE_MAX_CHARS == 40                       # 仅用于 local_title 兜底

    db_src = (Path(__file__).resolve().parent.parent / "harness/db.py").read_text(encoding="utf-8")
    assert "def set_title(sid: str, title: str, manual: bool = False) -> bool:" in db_src
    assert "force" not in db_src
    assert 'str(title or "").strip()[:60]' not in db_src

    app_src = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
    assert "retitle" not in app_src
    assert "library, llm, security" not in app_src
    assert "db.set_title(sid, title[:60], manual=True)" not in app_src

    html = (Path(__file__).resolve().parent.parent / "index.html").read_text(encoding="utf-8")
    assert "↻" not in html and "/retitle" not in html
    assert 'class="ret"' not in html and ".sitem .ret" not in html
    assert "重新生成标题" not in html and "标题已更新" not in html
    # 会话列表恢复 3 个 hover 图标，索引各司其职
    assert '<b class="ren" title="重命名">✎</b><b class="exp" title="导出会话">⇩</b><b class="del" title="删除">✕</b>' in html
    assert "d.querySelectorAll('b')[1].onclick=e=>{e.stopPropagation();window.open('/export/'" in html
    assert "d.querySelectorAll('b')[2].onclick=async e=>" in html
    assert "d.querySelectorAll('b')[3]" not in html
    # 前端标题截断放宽到 20 码点（ellipsis 仍由 CSS 接管，hover 按钮不被挤压）
    assert "return a.length>20?a.slice(0,20).join('')+'…':String(t||'');" in html
    assert 'id="asfoot"' in html and "mojave-harness · v" in html and "0.5.5 · ©" not in html
