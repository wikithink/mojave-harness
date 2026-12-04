"""Office 精排扩展：把 hermes-agent 的视觉控制能力收进服务端受控 Python。

参考 NousResearch/hermes-agent 的 skills/productivity/microsoft-office（MIT，
Copyright 2025 Nous Research）中 docx_create.py / pptx_create.py / xlsx_create.py
的字段设计与渲染思路，重写为**库函数**而不是 CLI 脚本：

- 不执行任何外部脚本，不调用终端；
- 所有外部文件（图片、模板）必须经调用方传入的 resolve() 校验，落回会话工作目录；
- 坐标、数量、颜色都做钳制，防止畸形 spec 卡住服务或写出越界内容；
- 本模块只提供「可选字段」，office.py 里的默认主题（平台 CJK 字体、深蓝配色、
  封面 / 目录 / 章节 / 结束页、表头冻结）仍然是默认值，两者叠加而非替换。

许可：派生实现需在分发时保留上游 MIT 版权与许可声明，
见 docs/office-spec.md 与 docs/third-party-notices.md。
"""
from __future__ import annotations

import re
from pathlib import Path

MAX_ITEMS = 200          # 单页 / 单表最多元素
MAX_SHAPES = 20          # 单页 shapes / charts / images / tables 各自上限
HEX_RE = re.compile(r"^[0-9A-Fa-f]{6}$")
SAFE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}


def hex_color(x, default=None):
    """颜色只收 6 位 hex，非法值退回默认（不把任意字符串交给 RGBColor）。"""
    s = str(x or "").strip().lstrip("#")
    return s.upper() if HEX_RE.fullmatch(s) else default


def num(x, default=0.0, lo=-100.0, hi=100.0):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    if v != v:                                   # NaN
        return default
    return max(lo, min(hi, v))


def inch(x, default):
    from pptx.util import Inches
    return Inches(num(x, default, 0.0, 20.0))


def cap(seq, n=MAX_ITEMS):
    if not isinstance(seq, (list, tuple)):
        return []
    return list(seq)[:n]


def theme_of(cfg: dict) -> dict:
    """theme 可覆盖主色 / 强调色 / 浅底；非法值沿用默认。"""
    t = cfg.get("theme") if isinstance(cfg.get("theme"), dict) else {}
    return {
        "primary": hex_color(t.get("primary"), "1F3A5F"),
        "accent": hex_color(t.get("accent"), "2F8F83"),
        "zebra": hex_color(t.get("zebra"), "F4F6F9"),
    }


def _resolve_image(resolve, raw) -> Path:
    """把 spec 里的图片路径交给 tools.safe() 校验；失败一律拒绝，不静默忽略。"""
    rel = str(raw or "").strip().replace("\\", "/")
    if not rel or ".." in rel.split("/"):
        raise ValueError(f"图片路径非法：{rel!r}")
    if resolve is None:
        raise ValueError("图片需要会话工作目录内的相对路径（当前调用未提供路径校验）")
    try:
        p = Path(resolve(rel))
    except Exception as e:                                  # noqa: BLE001 回调拒绝也要归一成可读错误
        raise ValueError(f"图片路径未通过工作区校验：{rel}（{e}）") from e
    if not p.is_file():
        raise FileNotFoundError(f"图片不存在：{rel}")
    if p.suffix.lower() not in SAFE_EXT:
        raise ValueError(f"只允许常见图片格式：{rel}")
    return p


# ---------------------------------------------------------------- DOCX

def docx_pre(d, cfg: dict, font: str) -> None:
    """write 前：页面尺寸 / 页边距 / 自定义样式 / 页眉。"""
    from docx.shared import Mm, Pt, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    page = cfg.get("page") if isinstance(cfg.get("page"), dict) else {}
    margins = page.get("margins_mm") if isinstance(page.get("margins_mm"), dict) else {}
    for sec in d.sections:
        w = num(page.get("width_mm"), 210, 100, 400)
        h = num(page.get("height_mm"), 297, 100, 600)
        sec.page_width, sec.page_height = Mm(w), Mm(h)
        for attr, key, default in (
            ("top_margin", "top", 25), ("bottom_margin", "bottom", 25),
            ("left_margin", "left", 22), ("right_margin", "right", 22),
        ):
            setattr(sec, attr, Mm(num(margins.get(key), default, 0, 120)))

    from docx.enum.style import WD_STYLE_TYPE
    for st in cap(cfg.get("styles") or [], 30):
        if not isinstance(st, dict):
            continue
        name = str(st.get("name") or "").strip()[:40]
        if not name or name in ("Normal", "Title"):
            continue
        try:
            s = d.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        except Exception:                                  # noqa: BLE001 名字冲突就跳过
            continue
        if st.get("base"):
            try:
                s.base_style = d.styles[str(st["base"])]
            except KeyError:
                pass
        s.font.name = str(st.get("font") or font)
        s.font.size = Pt(num(st.get("size_pt"), 11, 6, 72))
        s.font.bold = bool(st.get("bold"))
        c = hex_color(st.get("color"))
        if c:
            s.font.color.rgb = RGBColor.from_string(c)

    header = str(cfg.get("header") or "").strip()
    if header:
        for sec in d.sections:
            p = sec.header.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            from .office import _docx_run
            _docx_run(p, header, font, size=9, color="8A94A6")


def docx_block(d, b: dict, font: str, resolve) -> bool:
    """处理 office.py 基础块之外的类型；返回 True 表示已消费。"""
    from docx.shared import Pt, RGBColor, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.text import WD_BREAK
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from .office import _docx_run, _docx_shade, _docx_footer

    typ = str(b.get("type") or "").lower()
    text = str(b.get("text") or "")

    if typ == "paragraph" and isinstance(b.get("runs"), list):
        p = d.add_paragraph()
        apply_para(p, b)
        if text:                                   # text + runs 可混用，先写正文再追加富文本
            _docx_run(p, text, font)
        for r in cap(b["runs"], 60):
            if not isinstance(r, dict):
                continue
            run = _docx_run(p, str(r.get("text") or ""), str(r.get("font") or font),
                            bold=bool(r.get("bold")), color=hex_color(r.get("color")),
                            size=num(r.get("size"), 11, 6, 72))
            run.italic = bool(r.get("italic"))
            run.underline = bool(r.get("underline"))
        return True

    if typ == "numbered":
        items = b.get("items") or []
        if isinstance(items, str):
            items = [items]
        for it in cap(items, 60):
            p = d.add_paragraph(style="List Number")
            _docx_run(p, str(it), font)
        return True

    if typ == "section":
        p = d.add_paragraph()
        _docx_run(p, text, font, bold=True, size=14, color="1F3A5F")
        return True

    if typ == "code":
        p = d.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.6)
        _docx_run(p, text, "Consolas", size=9.5)
        pPr = p._p.get_or_add_pPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:fill"), "F4F6F9")
        pPr.append(shd)
        return True

    if typ == "callout":
        t = d.add_table(rows=1, cols=1)
        cell = t.cell(0, 0)
        _docx_shade(cell, "EAF3F1")
        p = cell.paragraphs[0]
        label = str(b.get("label") or "提示").strip()
        if label:
            _docx_run(p, label + "：", font, bold=True, color="2F8F83")
        _docx_run(p, text, font)
        d.add_paragraph()
        return True

    if typ == "divider":
        p = d.add_paragraph()
        pPr = p._p.get_or_add_pPr()
        bd = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "6")
        bottom.set(qn("w:color"), "D8E2EE")
        bd.append(bottom)
        pPr.append(bd)
        return True

    if typ == "toc":
        p = d.add_paragraph()
        r = p.add_run()
        f = OxmlElement("w:fldChar")
        f.set(qn("w:fldCharType"), "begin")
        r._r.append(f)
        r2 = p.add_run()
        it = OxmlElement("w:instrText")
        it.set(qn("xml:space"), "preserve")
        it.text = ' TOC \\o "1-3" \\h \\z \\u '
        r2._r.append(it)
        r3 = p.add_run()
        e = OxmlElement("w:fldChar")
        e.set(qn("w:fldCharType"), "separate")
        r3._r.append(e)
        _docx_run(p, "（在 Word 中右键更新域以生成目录）", font, size=9)
        r4 = p.add_run()
        e2 = OxmlElement("w:fldChar")
        e2.set(qn("w:fldCharType"), "end")
        r4._r.append(e2)
        return True

    if typ == "image":
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        w = num(b.get("width_mm"), 120, 10, 260)
        p.add_run().add_picture(str(_resolve_image(resolve, b.get("path"))), width=Cm(w / 10))
        return True

    return False


def apply_para(p, b: dict) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm
    align = str(b.get("align") or "").lower()
    if align in ("center", "right", "justify"):
        p.alignment = {"center": WD_ALIGN_PARAGRAPH.CENTER,
                       "right": WD_ALIGN_PARAGRAPH.RIGHT,
                       "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}[align]
    ind = b.get("indent")
    if ind is not None:
        p.paragraph_format.left_indent = Cm(num(ind, 0, 0, 10))


def docx_cover_break(d, cfg: dict) -> bool:
    """cover=true 时标题块后分页。"""
    from docx.enum.text import WD_BREAK
    if not bool(cfg.get("cover")):
        return False
    d.add_page_break()
    return True


# ---------------------------------------------------------------- PPTX

SHAPES = {
    "rectangle": "RECTANGLE", "rounded_rectangle": "ROUNDED_RECTANGLE",
    "oval": "OVAL", "diamond": "DIAMOND", "right_arrow": "RIGHT_ARROW",
    "chevron": "CHEVRON",
}


def pptx_slide_pre(s, item: dict, th: dict) -> None:
    """逐页背景色覆盖（非法值忽略）。"""
    from pptx.dml.color import RGBColor
    c = hex_color(item.get("background"))
    if c:
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = RGBColor.from_string(c)


def bullet_specs(item: dict) -> list[dict]:
    """把 bullets 统一成 {text,size,bold,italic,color,font,level}，字符串也兼容。"""
    raw = item.get("bullets") or []
    if isinstance(raw, str):
        raw = [raw]
    out = []
    for x in cap(raw, 12):
        if isinstance(x, dict):
            out.append({"text": str(x.get("text") or ""),
                        "size": num(x.get("size"), 18, 8, 40),
                        "bold": bool(x.get("bold")),
                        "italic": bool(x.get("italic")),
                        "color": hex_color(x.get("color")),
                        "font": str(x.get("font") or "").strip(),
                        "level": int(num(x.get("level"), 0, 0, 3))})
        else:
            out.append({"text": str(x), "size": 18, "bold": False,
                        "italic": False, "color": None, "font": "", "level": 0})
    return out


def pptx_cards(s, specs: list[dict], font: str, th: dict) -> None:
    """默认卡片式要点：圆角浅底 + 编号圆点 + 文本，视觉上比纯项目符号整齐。"""
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from .office import _pptx_ea

    n = len(specs)
    if not n:
        return
    top, gap = 1.55, min(0.95, 4.8 / max(n, 1))
    h = min(0.78, gap - 0.12)
    for i, sp in enumerate(specs):
        y = Inches(top + i * gap)
        card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,
                                 Inches(0.9), y, Inches(11.4), Inches(h))
        card.fill.solid()
        card.fill.fore_color.rgb = RGBColor.from_string(th["zebra"])
        card.line.fill.background()
        dot = s.shapes.add_shape(MSO_SHAPE.OVAL,
                                 Inches(1.12), y + Inches(0.14),
                                 Inches(0.42), Inches(0.42))
        dot.fill.solid()
        dot.fill.fore_color.rgb = RGBColor.from_string(th["accent"])
        dot.line.fill.background()
        tf = dot.text_frame
        tf.text = str(i + 1)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        for p in tf.paragraphs:
            p.alignment = PP_ALIGN.CENTER
            for r in p.runs:
                r.font.size = Pt(12)
                r.font.bold = True
                r.font.color.rgb = RGBColor.from_string("FFFFFF")
        box = s.shapes.add_textbox(Inches(1.75), y + Inches(0.06),
                                   Inches(10.3), Inches(h - 0.1))
        tf = box.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.text = sp["text"]
        for p in tf.paragraphs:
            p.level = sp["level"]
            for r in p.runs:
                r.font.size = Pt(sp["size"])
                r.font.bold = sp["bold"]
                r.font.italic = sp["italic"]
                if sp["color"]:
                    r.font.color.rgb = RGBColor.from_string(sp["color"])
                _pptx_ea(r, sp["font"] or font)


def pptx_slide_post(s, item: dict, font: str, th: dict, resolve) -> None:
    """subtitle / tables / shapes / images / charts / slide_number 精确定位。"""
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from .office import _pptx_box, _pptx_ea

    sub = str(item.get("subtitle") or "").strip()
    if sub:
        _pptx_box(s, Inches(0.7), Inches(1.18), Inches(11.9), Inches(0.35),
                  sub, font, size=13, color="8A94A6")

    for tb in cap(item.get("tables") or [], MAX_SHAPES):
        if not isinstance(tb, dict):
            continue
        rows = tb.get("rows") or []
        if not isinstance(rows, list) or not rows:
            continue
        rows = cap(rows, 30)
        cols = max(len(r) if isinstance(r, (list, tuple)) else 1 for r in rows)
        shape = s.shapes.add_table(len(rows), cols,
                                   inch(tb.get("left"), 1), inch(tb.get("top"), 1.7),
                                   inch(tb.get("width"), 11), inch(tb.get("height"), 3))
        for i, row in enumerate(rows):
            cells = list(row) if isinstance(row, (list, tuple)) else [row]
            for j in range(cols):
                cell = shape.table.cell(i, j)
                cell.text = str(cells[j]) if j < len(cells) else ""
                for p in cell.text_frame.paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(13)
                        _pptx_ea(r, font)
                        if i == 0:
                            r.font.bold = True
                            r.font.color.rgb = RGBColor.from_string("FFFFFF")
                if i == 0:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string(th["primary"])

    for sh in cap(item.get("shapes") or [], MAX_SHAPES):
        if not isinstance(sh, dict):
            continue
        from pptx.enum.shapes import MSO_SHAPE as _S
        kind = SHAPES.get(str(sh.get("type") or "rectangle"), "ROUNDED_RECTANGLE")
        shape = s.shapes.add_shape(getattr(_S, kind),
                                   inch(sh.get("left"), 8), inch(sh.get("top"), 2),
                                   inch(sh.get("width"), 3), inch(sh.get("height"), 1))
        c = hex_color(sh.get("fill"), th["accent"])
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor.from_string(c)
        shape.line.fill.background()
        tf = shape.text_frame
        tf.text = str(sh.get("text") or "")
        for p in tf.paragraphs:
            p.alignment = PP_ALIGN.CENTER
            for r in p.runs:
                r.font.size = Pt(num(sh.get("size"), 16, 8, 40))
                tc = hex_color(sh.get("text_color"), "FFFFFF")
                r.font.color.rgb = RGBColor.from_string(tc)
                _pptx_ea(r, font)

    for im in cap(item.get("images") or [], MAX_SHAPES):
        if not isinstance(im, dict):
            continue
        p = _resolve_image(resolve, im.get("path"))
        s.shapes.add_picture(str(p), inch(im.get("left"), 1), inch(im.get("top"), 1.6),
                             width=inch(im.get("width"), 5))

    ct_map = {"bar": XL_CHART_TYPE.COLUMN_CLUSTERED, "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
              "bar_h": XL_CHART_TYPE.BAR_CLUSTERED, "line": XL_CHART_TYPE.LINE_MARKERS,
              "pie": XL_CHART_TYPE.PIE}
    for ch in cap(item.get("charts") or [], MAX_SHAPES):
        if not isinstance(ch, dict):
            continue
        cats = ch.get("categories") or []
        series = ch.get("series") or {}
        if not isinstance(cats, list) or not isinstance(series, dict):
            continue
        cd = CategoryChartData()
        cd.categories = [str(x)[:60] for x in cap(cats, 40)]
        for k, vals in list(series.items())[:8]:
            cd.add_series(str(k)[:60],
                          [num(v, 0, -1e12, 1e12) for v in cap(vals or [], 40)])
        ct = ct_map.get(str(ch.get("type") or "bar").lower(), XL_CHART_TYPE.COLUMN_CLUSTERED)
        frame = s.shapes.add_chart(ct,
                                   inch(ch.get("left"), 1.2), inch(ch.get("top"), 1.7),
                                   inch(ch.get("width"), 10.9), inch(ch.get("height"), 4.8), cd)
        frame.chart.has_title = True
        frame.chart.chart_title.text_frame.text = str(ch.get("title") or "图表")[:80]
        try:
            for p in frame.chart.chart_title.text_frame.paragraphs:
                for r in p.runs:
                    _pptx_ea(r, font)
        except Exception:                                     # noqa: BLE001
            pass

    sn = item.get("slide_number")
    if sn is not None and str(sn).lower() not in ("false", "0", "no"):
        _pptx_box(s, Inches(12.2), Inches(6.95), Inches(0.8), Inches(0.3),
                  str(sn), font, size=10, color="8A94A6")


# ---------------------------------------------------------------- XLSX

def xlsx_sheet_post(ws, sh: dict, font: str) -> None:
    """单元格样式 / 冻结 / 列宽 / 合并 / 筛选 / 条件格式 / 图表。"""
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.formatting.rule import CellIsRule

    fr = str(sh.get("freeze") or "").strip()
    if re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,5}", fr):
        ws.freeze_panes = fr

    for col, w in (sh.get("column_widths") or {}).items() if isinstance(sh.get("column_widths"), dict) else []:
        key = str(col).upper()
        if re.fullmatch(r"[A-Z]{1,3}", key):
            ws.column_dimensions[key].width = num(w, 12, 4, 80)

    for c in cap(sh.get("cells") or [], MAX_ITEMS):
        if not isinstance(c, dict):
            continue
        ref = str(c.get("ref") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,5}", ref):
            continue
        cell = ws[ref]
        if "value" in c:
            cell.value = c["value"]
        st = {"name": font, "size": num(c.get("size"), 11, 6, 40),
              "bold": bool(c.get("bold")), "italic": bool(c.get("italic"))}
        fg = hex_color(c.get("color"))
        if fg:
            st["color"] = fg
        cell.font = Font(**st)
        fill = hex_color(c.get("fill"))
        if fill:
            cell.fill = PatternFill("solid", fgColor=fill)
        if c.get("align"):
            cell.alignment = Alignment(horizontal=str(c["align"]), wrapText=bool(c.get("wrap")))
        elif c.get("wrap"):
            cell.alignment = Alignment(wrapText=True)
        if c.get("border"):
            side = Side(style="thin", color="D8E2EE")
            cell.border = Border(left=side, right=side, top=side, bottom=side)

    for rg in cap(sh.get("merges") or [], 40):
        rg = str(rg).upper()
        if re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,5}:[A-Z]{1,3}[1-9]\d{0,5}", rg):
            try:
                ws.merge_cells(rg)
            except Exception:                                # noqa: BLE001
                pass

    if sh.get("autofilter") and ws.max_row and ws.max_column:
        ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"

    for cf in cap(sh.get("conditional_formats") or [], 20):
        if not isinstance(cf, dict):
            continue
        rg = str(cf.get("range") or "").upper()
        if not re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,5}:[A-Z]{1,3}[1-9]\d{0,5}", rg):
            continue
        op = str(cf.get("operator") or "greaterThan")
        if op not in ("greaterThan", "lessThan", "equal", "notEqual"):
            op = "greaterThan"
        fill = hex_color(cf.get("fill"), "FDE9E7")
        try:
            ws.conditional_formatting.add(
                rg, CellIsRule(operator=op, formula=[str(num(cf.get("value"), 0))],
                               fill=PatternFill("solid", fgColor=fill)))
        except Exception:                                    # noqa: BLE001
            pass

    for ch in cap(sh.get("charts") or [], 6):
        if not isinstance(ch, dict):
            continue
        from openpyxl.chart import BarChart, LineChart, PieChart, Reference
        kind = str(ch.get("type") or "bar").lower()
        cls = {"bar": BarChart, "line": LineChart, "pie": PieChart}.get(kind, BarChart)
        c = cls()
        c.title = str(ch.get("title") or "图表")[:80]
        rng = str(ch.get("range") or "").upper()
        if re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,5}:[A-Z]{1,3}[1-9]\d{0,5}", rng):
            try:
                from openpyxl.utils.cell import range_boundaries
                c1, r1, c2, r2 = range_boundaries(rng)
                ref = Reference(ws, min_col=c1, min_row=r1, max_col=c2, max_row=r2)
                c.add_data(ref, titles_from_data=bool(ch.get("titles_from_data")))
                ws.add_chart(c, str(ch.get("anchor") or "H2")[:6])
            except Exception:                                # noqa: BLE001
                pass
