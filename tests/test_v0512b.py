"""v0.5.12 同版本文档整理包（版本号保持 0.5.12）：

1 搜索页：重置按钮、去分隔线与占位提示
2 规则页：左下「共计 N 条，选择 M 条」与翻页同一行；AI归纳与 AI复核同款橙色底但仍禁用
3 审批卡：AI 复核结果安全绿 / 危险红 / 不确定橙
4 README 重写为产品说明（是什么 / 特点 / 功能 / 依赖 / 部署）
5 新增 MIT LICENSE
6 docs/：release.md（迁移发布记录）、architecture.md（应用/技术/数据架构）、user-guide.md
7 版本号不变 0.5.12
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import harness

ROOT = Path(__file__).resolve().parent.parent


def _html():
    return (ROOT / "index.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 1 搜索页

def test_search_reset_and_no_group_divider():
    html = _html()
    # (1) 搜索按钮后面「重置」按钮，点击重绘搜索页
    assert '<button class="primary" id="searchGo">搜索</button>' in html
    assert '<button class="tiny" id="searchReset">重置</button>' in html
    assert html.index('id="searchGo"') < html.index('id="searchReset"')
    assert "$('#searchReset').onclick=()=>showSearch();" in html
    # 重置后是干净的空结果区
    assert "'<div id=\"searchOut\"></div>'" in html
    assert "输入关键词后回车或点「搜索」。" not in html
    # (2) 搜索框外层不再用 .group（带 border-bottom），也没有占位提示
    assert "'<div class=\"srchbar\">'+" in html
    assert "'<div class=\"group\"><div class=\"srchbar\">'" not in html
    assert ".group{" in html                       # 其它抽屉仍可用 .group
    assert "只查本机 SQLite" not in html
    assert "<h3>全文检索</h3>" not in html


# ---------------------------------------------------------------- 2 规则页

def test_rules_stat_bar_same_line_and_sum_primary():
    html = _html()
    # (1) 左下统计与上一页/下一页同一行
    assert ".rpage{display:flex;gap:8px;align-items:center;justify-content:space-between" in html
    assert ".rpage .rstat{color:var(--dim);font-size:11px;margin-right:auto}" in html
    assert ".rpage .rnav{display:flex;gap:8px;align-items:center}" in html
    assert '<span class="rstat" id="ruleStat">共计 ${rows.length} 条，选择 0 条</span>' in html
    assert '<span class="rnav"><button class="tiny" id="rulePrev"' in html
    assert "const syncStat=()=>" in html
    assert "stat.textContent=`共计 ${rows.length} 条，选择 ${n} 条`" in html
    assert ".rsel:checked" in html                # yy 只统计本页勾选
    assert "all.onchange=()=>{$('#drawerBody')" in html and "syncStat();" in html
    # (2) AI归纳与 AI复核同款 primary 橙色底，但仍 disabled
    assert '<button class="primary" id="ruleReview">AI复核</button>' in html
    assert '<button class="primary" id="ruleSum" disabled' in html
    assert ">AI归纳</button>" in html
    assert "button:disabled{opacity:.45;cursor:not-allowed}" in html
    # 分页 100 条/页未变
    assert "const RULE_PAGE_SIZE=100;" in html


# ---------------------------------------------------------------- 3 审批卡三色

def test_review_result_three_colors():
    html = _html()
    assert ".aireview.safe{color:var(--acc)}" in html          # 安全：绿
    assert ".aireview.danger{color:var(--err)}" in html        # 危险：红
    assert ".aireview.unsure{color:#f59e0b}" in html           # 不确定：橙
    assert ".aireview.err{color:var(--err)}" in html            # 失败：红
    assert "box.classList.remove('safe','danger','unsure','err');" in html
    assert "const danger=lv==='forced'" in html
    assert "const unsure=lv==='approve'||cat==='unknown'||cf<0.75;" in html
    assert "box.classList.add(danger?'danger':unsure?'unsure':'safe');" in html
    assert "box.classList.add('unsure');box.textContent='复核中…';" in html
    # 危险优先于不确定（forced + low confidence 仍红）
    src = html
    i = src.index("function renderReview(")
    j = src.index("async function aiReview(", i)
    fn = src[i:j]
    script = r"""
function mk(){return {classList:{_s:new Set(),add(...x){x.forEach(y=>this._s.add(y))},
  remove(...x){x.forEach(y=>this._s.delete(y))},toggle(x,v){v?this._s.add(x):this._s.delete(x)},
  has(x){return this._s.has(x)}},textContent:''};}
""" + fn + r"""
const b=mk();renderReview(b,{suggested_level:'forced',category:'unknown',risk:'system_write',
  is_write:true,confidence:0.2},null);
console.log(JSON.stringify([...b.classList._s]));
"""
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    cls = set(json.loads(r.stdout.strip()))
    assert "danger" in cls and "unsure" not in cls and "safe" not in cls


# ---------------------------------------------------------------- 4~6 文档重组

def test_readme_is_product_doc_not_release_log():
    t = (ROOT / "README.md").read_text(encoding="utf-8")
    assert t.startswith("# mojave-harness")
    assert "0.5.14" in t.splitlines()[0]
    for k in ("产品是什么", "核心特点", "功能清单", "依赖", "快速部署", "详细文档"):
        assert k in t, k
    # 发布过程记录已迁出 README
    assert "### v0.5.12 · 搜索页" not in t
    assert "### v0.5.11 ·" not in t
    assert "### v0.5.3 ·" not in t
    assert "docs/release.md" in t and "docs/architecture.md" in t
    assert "docs/user-guide.md" in t and "LICENSE" in t


def test_license_is_mit():
    t = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in t
    assert "Permission is hereby granted, free of charge" in t
    assert "THE SOFTWARE IS PROVIDED \"AS IS\"" in t
    # 不写死年份/姓名占位，交给用户自行填写；但版权行必须存在
    assert "Copyright (c)" in t


def test_docs_folder_three_files():
    docs = ROOT / "docs"
    assert docs.is_dir()
    rel = (docs / "release.md").read_text(encoding="utf-8")
    arc = (docs / "architecture.md").read_text(encoding="utf-8")
    ug = (docs / "user-guide.md").read_text(encoding="utf-8")
    # (1) release.md 收拢所有版本发布记录
    assert "发布与开发记录" in rel
    for v in ("0.5.12", "0.5.11", "0.5.3", "0.4.0", "0.3.2", "0.3.1"):
        assert v in rel, v
    assert "v0.5.12 · 搜索页" in rel
    # (2) architecture.md 三层架构
    assert "应用架构" in arc and "技术架构" in arc and "数据架构" in arc
    for k in ("FastAPI", "TAO", "SQLite", "SSE", "guard", "ai_reviews", "messages"):
        assert k in arc, k
    # (3) user-guide.md 参数与配置、安装、使用
    assert "参数与配置" in ug and "安装" in ug and "使用" in ug
    for k in ("AGENT_ROOT", "DEEPSEEK_API_KEY", "DS_MODEL", "REASONING_EFFORT",
              "CTX_BUDGET", "PROJECT_MODE", "SANDBOX_MODE", "make PY=python test"):
        assert k in ug, k
    assert "conda activate py312" in ug or "python3.12" in ug


# ---------------------------------------------------------------- 7 版本一致性

def test_version_stays_0512():
    """v0.5.12 同版本补充包留下的契约。v0.5.13 起应用版本已提升，
    断言同步到当前版本，但保留「不提前跳到下一版」的结构性检查。"""
    from pathlib import Path
    import re
    assert harness.__version__ == "0.5.14"
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'version="0.5.14"' in app
    assert "v0.5.14" in _html()
    assert "0.5.14" in app and "0.5.14" in _html()  # 版本已提升至 0.5.14
    assert "# mojave-harness v0.5.14" in (ROOT / "README.md").read_text(encoding="utf-8")
    # health 与测试断言同步
    assert re.search(r'j\["version"\] == "0\.5\.14"',
                     (ROOT / "tests/test_api.py").read_text(encoding="utf-8"))
