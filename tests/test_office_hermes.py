"""v0.6.5 同版本修订（二）：Office 能力内聚。

把 hermes-agent 的精排字段吸收进 office 工具，撤销内置 microsoft-office 技能包，
模型不再需要先读技能文档。版本号保持 0.6.5。
"""
from __future__ import annotations

import base64
import json
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
VER = "0.6.5"

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==")


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def _tool(name: str) -> dict:
    from harness import tools
    return next(t["function"] for t in tools.TOOLS if t["function"]["name"] == name)


# ---------------------------------------------------------------- 1. DOCX 精排字段

def test_docx_hermes_fields_render(tmp_path):
    from harness import office
    spec = {
        "title": "验收报告", "header": "内部文档", "cover": True,
        "page": {"width_mm": 210, "height_mm": 297,
                 "margins_mm": {"top": 30, "left": 20}},
        "styles": [{"name": "MyStyle", "size_pt": 13, "bold": True, "color": "2F8F83"}],
        "blocks": [
            {"type": "paragraph", "text": "居中正文", "align": "center",
             "runs": [{"text": "加粗青绿", "bold": True, "color": "2F8F83"}]},
            {"type": "numbered", "items": ["第一步", "第二步"]},
            {"type": "code", "text": "pytest -q"},
            {"type": "callout", "label": "注意", "text": "数据以附件为准"},
            {"type": "section", "text": "附：口径"},
            {"type": "divider"},
            {"type": "toc"},
        ],
    }
    p = tmp_path / "r.docx"
    office.write(p, "docx", json.dumps(spec, ensure_ascii=False))
    with zipfile.ZipFile(p) as z:
        names = z.namelist()
        doc = z.read("word/document.xml").decode("utf-8")
        styles = z.read("word/styles.xml").decode("utf-8")
        header = "".join(z.read(n).decode("utf-8") for n in names
                         if n.startswith("word/header") and n.endswith(".xml"))
    assert "居中正文" in doc and "加粗青绿" in doc and "2F8F83" in doc
    assert "MyStyle" in styles
    assert "内部文档" in header
    assert "w:pgSz" in doc and "TOC" in doc        # 页面尺寸 + 目录域
    assert "第一步" in doc and "pytest -q" in doc and "注意" in doc
    assert "w:pgMar" in doc
    text = office.read(p, "docx")
    assert "加粗青绿" in text and "注意" in text       # 回读不丢


def test_docx_image_requires_workspace_resolver(tmp_path):
    from harness import office
    img = tmp_path / "ok.png"
    img.write_bytes(PNG_1PX)
    p = tmp_path / "img.docx"
    spec = {"title": "带图", "blocks": [{"type": "image", "path": "ok.png", "width_mm": 40}]}
    # 没有 resolve：明确拒绝，不静默跳过
    with pytest.raises(ValueError):
        office.write(p, "docx", spec)
    # resolve 抛错：同样拒绝
    with pytest.raises(ValueError):
        office.write(p, "docx", spec, resolve=lambda _x: (_ for _ in ()).throw(PermissionError("越界")))
    # 合法回调：真的嵌图
    assert "已生成 DOCX" in office.write(p, "docx", spec, resolve=lambda _x: img)
    with zipfile.ZipFile(p) as z:
        assert any(n.startswith("word/media/") for n in z.namelist())


def test_docx_traversal_path_is_rejected(tmp_path):
    from harness import office
    p = tmp_path / "bad.docx"
    spec = {"title": "x", "blocks": [{"type": "image", "path": "../../etc/passwd"}]}
    with pytest.raises(ValueError):
        office.write(p, "docx", spec, resolve=lambda _x: tmp_path / "whatever")


# ---------------------------------------------------------------- 2. PPTX 精排字段

def test_pptx_hermes_precise_layout(tmp_path):
    from harness import office
    from pptx.util import Inches
    spec = {
        "title": "汇报", "slide_size": "4:3", "agenda": False,
        "theme": {"primary": "334155", "accent": "0EA5E9"},
        "slides": [
            {"title": "第一页", "background": "F8FAFC",
             "bullets": [{"text": "营收 +12%", "size": 22, "bold": True, "color": "334155"},
                         {"text": "利润率 +2pt", "level": 1}],
             "notes": "备注一"},
            {"title": "第二页", "subtitle": "口径：合并报表",
             "tables": [{"rows": [["风险", "对策"], ["汇率", "对冲"]],
                         "left": 1, "top": 1.8, "width": 8, "height": 2}],
             "shapes": [{"type": "rounded_rectangle", "fill": "0EA5E9",
                         "text": "结论", "left": 7, "top": 4, "width": 2.5, "height": 0.8}],
             "charts": [{"type": "pie", "title": "占比", "categories": ["A", "B"],
                         "series": {"2026": [1, 2]}, "left": 1, "top": 3, "width": 5, "height": 3}],
             "slide_number": "2"},
        ],
    }
    p = tmp_path / "deck.pptx"
    msg = office.write(p, "pptx", spec)
    assert "4:3" in msg
    from pptx import Presentation
    prs = Presentation(str(p))
    assert prs.slide_width == Inches(10)
    # 封面 1 页 + 2 内容页；agenda=false 不插目录，未给 closing 不插结束页
    assert len(prs.slides) == 3
    with zipfile.ZipFile(p) as z:
        names = z.namelist()
        slides = "".join(z.read(n).decode("utf-8") for n in names
                         if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
        notes = "".join(z.read(n).decode("utf-8") for n in names
                        if n.startswith("ppt/notesSlides/notesSlide") and n.endswith(".xml"))
        charts = [n for n in names if n.startswith("ppt/charts/chart")]
    assert "334155" in slides and "0EA5E9" in slides       # 主题覆盖生效
    assert "roundRect" in slides                            # 形状真的画了
    assert "结论" in slides and "口径：合并报表" in slides
    assert "对冲" in slides and charts
    assert "备注一" in notes
    assert "F8FAFC" in slides                               # 逐页背景
    text = office.read(p, "pptx")
    assert "营收 +12%" in text and "汇报" in text


def test_pptx_default_cards_replace_plain_bullets(tmp_path):
    from harness import office
    p = tmp_path / "cards.pptx"
    office.write(p, "pptx", {"title": "卡片", "slides": [
        {"title": "结论", "bullets": ["要点一", "要点二", "要点三"]}]})
    with zipfile.ZipFile(p) as z:
        slides = "".join(z.read(n).decode("utf-8") for n in z.namelist()
                         if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
    assert "roundRect" in slides and "ellipse" in slides      # 卡片 + 编号圆点
    assert "要点一" in slides and "• 要点一" not in slides     # 不再是纯 • 文本串


def test_pptx_bad_spec_cannot_hang_service(tmp_path):
    from harness import office
    p = tmp_path / "junk.pptx"
    spec = {"title": "x", "slides": [{"title": "y",
             "shapes": [{"type": "not_a_shape", "left": 999, "top": -50,
                         "width": 1e9, "fill": "nothex", "text": "ok"}] * 40}]}
    assert "已生成 PPTX" in office.write(p, "pptx", spec)   # 钳制后仍能出文件


# ---------------------------------------------------------------- 3. XLSX 精排字段

def test_xlsx_hermes_fields_render(tmp_path):
    from harness import office
    import openpyxl
    p = tmp_path / "s.xlsx"
    spec = {"sheets": [{"name": "明细", "freeze": "B2", "autofilter": True,
                        "rows": [["项目", "金额"], ["A", 100], ["B", 300]],
                        "column_widths": {"A": 22},
                        "merges": ["D1:E1"],
                        "cells": [{"ref": "D1", "value": "合计", "bold": True,
                                   "fill": "1F3A5F", "color": "FFFFFF", "align": "center"}],
                        "conditional_formats": [{"range": "B2:B100",
                                                 "operator": "greaterThan", "value": 200}],
                        "charts": [{"type": "bar", "title": "金额",
                                    "range": "A1:B3", "anchor": "H2"}]}]}
    assert "已生成 XLSX" in office.write(p, "xlsx", spec)
    wb = openpyxl.load_workbook(p)
    ws = wb["明细"]
    assert ws.freeze_panes == "B2"
    assert ws.column_dimensions["A"].width == 22
    assert "D1:E1" in [str(r) for r in ws.merged_cells.ranges]
    assert ws["D1"].value == "合计" and ws["D1"].font.bold
    assert "1F3A5F" in str(ws["D1"].fill.fgColor.rgb)
    assert ws.auto_filter.ref and len(ws._charts) == 1
    assert len(ws.conditional_formatting._cf_rules) >= 1
    assert "A" in office.read(p, "xlsx")


# ---------------------------------------------------------------- 4. 能力内聚 / 技能退场

def test_office_schema_is_self_contained():
    from harness import agent, tools
    desc = json.dumps(_tool("office"), ensure_ascii=False)
    for key in ("runs", "callout", "shapes", "background", "slide_size",
                "conditional_formats", "theme", "docs/office-spec.md"):
        assert key in desc, key
    skill_desc = json.dumps(_tool("skill"), ensure_ascii=False)
    assert "microsoft-office" not in skill_desc
    assert "不需要先读技能" in skill_desc
    assert "skill(action='view', name='microsoft-office')" not in agent.SYSTEM
    assert "spec 的全部字段直接写在 office 工具" in agent.SYSTEM
    assert "技能清单只是索引" in agent.SYSTEM                # 旧索引条款语义保留
    assert len(tools.TOOLS) == 15


def test_builtin_office_skill_is_gone():
    from harness import library, skill_tool
    assert not hasattr(library, "ensure_office_skill")
    assert not (ROOT / "harness" / "office_skill").exists()
    assert not hasattr(skill_tool, "BUNDLED")
    assert "用户点「用这个」" not in library.system_context.__doc__
    ctx = library.system_context()
    assert "用这个" not in ctx
    h = _html()
    assert "libUse" not in h and "用这个" not in h and "手动带入全文" not in h


def test_default_skills_are_five(tmp_path, monkeypatch):
    from harness import config, library
    monkeypatch.setattr(config, "HERE", tmp_path)
    library.ensure_defaults()
    names = [x["name"] for x in library.list_items("skills")]
    assert len(names) == 5, names
    assert "microsoft-office" not in names
    assert not (tmp_path / "skills" / "microsoft-office").exists()
    assert not (tmp_path / "skills" / ".office_seeded").exists()


def test_skill_tool_still_works_for_user_skills(tmp_path, monkeypatch):
    from harness import config, skill_tool
    monkeypatch.setattr(config, "HERE", tmp_path)
    d = tmp_path / "skills" / "我的技能"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("# 我的技能\n\n按三步走。", encoding="utf-8")
    (d / "references").mkdir()
    (d / "references" / "more.md").write_text("细节", encoding="utf-8")
    assert "我的技能" in skill_tool.run("list")
    assert "按三步走" in skill_tool.run("view", "我的技能")
    assert "细节" in skill_tool.run("view", "我的技能", "references/more.md")
    with pytest.raises(ValueError):
        skill_tool.run("view", "我的技能", "../../etc/passwd")


def test_office_asset_guard_rejects_outside(tmp_path, monkeypatch):
    from harness import config, tools
    monkeypatch.setattr(config, "session_base", lambda: tmp_path)
    inner = tmp_path / "ok.png"
    inner.write_bytes(PNG_1PX)
    assert tools._office_asset("ok.png") == inner
    with pytest.raises(PermissionError):
        tools._office_asset("../outside.png")


# ---------------------------------------------------------------- 5. 文档 / 许可 / 版本

def test_docs_and_license_present():
    spec = (ROOT / "docs" / "office-spec.md").read_text(encoding="utf-8")
    for key in ("DOCX", "PPTX", "XLSX", "theme", "conditional_formats", "docs/third-party-notices.md"):
        assert key in spec
    notice = (ROOT / "docs/third-party-notices.md").read_text(encoding="utf-8")
    assert "MIT License" in notice and "Nous Research" in notice
    assert "hermes-agent" in notice


def test_version_is_still_065():
    import harness
    assert harness.__version__ == VER
    assert (ROOT / "VERSION").read_text(encoding="utf-8").strip() == VER
    assert (ROOT / "harness" / "office_ext.py").is_file()
