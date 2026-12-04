"""Office 文件读写：docx / pptx / xlsx。

依赖按需导入（python-docx / python-pptx / openpyxl），缺任何一个都不阻止应用启动，
只在真正调用到对应格式时给出明确的报错。
路径校验不在这里做：tools.run_office() 已经用 tools.safe() 把路径锁在会话工作目录内；
spec 里引用到的图片也通过同一个 resolve 回调校验。

v0.6.5 同版本修订：能力内聚。
- 默认主题（平台 CJK 字体、深蓝配色、封面/目录/章节/结束页、表头冻结）保留为默认值；
- hermes-agent microsoft-office（MIT）的精排思路改为 office_ext.py 里的受控库函数叠加进来：
  DOCX 页面/样式/runs/特殊块，PPTX 逐页背景/卡片要点/表格/形状/图片/图表定位，
  XLSX 单元格样式/合并/条件格式/图表。完整字段见 docs/office-spec.md；
- 不再要求模型先读技能文档：spec 说明直接写在 office 工具 schema 里。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from . import office_ext

SUPPORTED = {"docx", "pptx", "xlsx"}
ACTIONS = {"read", "inspect", "write", "append"}
_MAX_TEXT = 60_000

# 主题色：深蓝主色 + 青绿强调 + 浅底斑马纹
PRIMARY = "1F3A5F"
ACCENT = "2F8F83"
ZEBRA = "F4F6F9"


def cjk_font() -> str:
    """中文正文字体按平台挑：macOS 用苹方，其余（Linux / Windows）用微软雅黑。"""
    return "PingFang SC" if sys.platform == "darwin" else "Microsoft YaHei"


def deps() -> dict[str, bool]:
    out = {}
    for mod in ("docx", "pptx", "openpyxl"):
        try:
            __import__(mod)
            out[mod] = True
        except Exception:                                   # noqa: BLE001
            out[mod] = False
    return out


def _need(fmt: str):
    mod = {"docx": "docx", "pptx": "pptx", "xlsx": "openpyxl"}[fmt]
    try:
        return __import__(mod)
    except Exception as e:                                  # noqa: BLE001
        raise RuntimeError(
            f"处理 .{fmt} 需要 {mod}，当前环境未安装。"
            "请执行 pip install -r requirements.txt（或单独安装对应包）后重启应用。"
        ) from e


def fmt_of(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    if ext not in SUPPORTED:
        raise ValueError(f"office 只支持 .docx / .pptx / .xlsx，收到 .{ext or '无扩展名'}")
    return ext


def parse_spec(spec) -> dict:
    """spec 允许是 dict 或 JSON 字符串；模型常写成字符串，这里统一收口。"""
    if isinstance(spec, dict):
        return spec
    if isinstance(spec, (list, tuple)):
        raise ValueError("spec 必须是 JSON 对象，不能是数组")
    s = str(spec or "").strip()
    if not s:
        raise ValueError("spec 不能为空")
    try:
        v = json.loads(s)
    except json.JSONDecodeError as e:
        raise ValueError(f"spec 不是合法 JSON：{e}") from e
    if not isinstance(v, dict):
        raise ValueError("spec 解析后必须是 JSON 对象")
    return v


def _txt(x) -> str:
    return "" if x is None else str(x)


def _font_of(cfg: dict) -> str:
    return _txt(cfg.get("font") or "").strip() or cjk_font()


# ---------------------------------------------------------------- 读

def read(path: Path, fmt: str, limit: int = 400) -> str:
    limit = max(1, min(int(limit or 400), 2000))
    if fmt == "docx":
        _need("docx")
        from docx import Document
        doc = Document(str(path))
        lines = []
        for p in doc.paragraphs:
            t = p.text.strip()
            if not t:
                continue
            style = (p.style.name or "") if p.style is not None else ""
            tag = f"[{style}] " if style and style.lower().startswith("heading") else ""
            lines.append(tag + t)
            if len(lines) >= limit:
                break
        if len(lines) < limit:
            for i, tb in enumerate(doc.tables, 1):
                lines.append(f"[表格 {i}]")
                for row in tb.rows:
                    lines.append(" | ".join(_txt(c.text).strip() for c in row.cells))
                    if len(lines) >= limit:
                        break
                if len(lines) >= limit:
                    break
        body = "\n".join(lines)
        return f"[DOCX] {path.name} · {len(doc.paragraphs)} 段 / {len(doc.tables)} 表\n{body}"[:_MAX_TEXT]

    if fmt == "pptx":
        _need("pptx")
        from pptx import Presentation
        prs = Presentation(str(path))
        out = [f"[PPTX] {path.name} · {len(prs.slides)} 页"]
        n = 0
        for i, slide in enumerate(prs.slides, 1):
            out.append(f"[第 {i} 页]")
            for sh in slide.shapes:
                if not getattr(sh, "has_text_frame", False):
                    continue
                t = sh.text_frame.text.strip()
                if t:
                    out.append(t)
                    n += 1
                    if n >= limit:
                        break
            if n >= limit:
                break
        return "\n".join(out)[:_MAX_TEXT]

    _need("xlsx")
    import openpyxl
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        out = [f"[XLSX] {path.name} · sheet: {', '.join(wb.sheetnames)}"]
        for ws in wb.worksheets:
            out.append(f"[sheet {ws.title}] {ws.max_row or 0} 行 × {ws.max_column or 0} 列")
            for r, row in enumerate(ws.iter_rows(values_only=True), 1):
                if r > limit:
                    out.append(f"…（本表超过 {limit} 行，已截断）")
                    break
                out.append(" | ".join("" if v is None else _txt(v) for v in row))
        return "\n".join(out)[:_MAX_TEXT]
    finally:
        wb.close()


def inspect(path: Path, fmt: str) -> str:
    if fmt == "docx":
        _need("docx")
        from docx import Document
        d = Document(str(path))
        return (f"[DOCX] {path.name}\n段落 {len(d.paragraphs)} · 表格 {len(d.tables)} · "
                f"节 {len(d.sections)}\n前 5 段：" +
                " / ".join(p.text.strip()[:60] for p in d.paragraphs[:5] if p.text.strip()))
    if fmt == "pptx":
        _need("pptx")
        from pptx import Presentation
        p = Presentation(str(path))
        return (f"[PPTX] {path.name}\n页数 {len(p.slides)} · "
                f"尺寸 {p.slide_width}×{p.slide_height}\n"
                "每页标题：" + " / ".join(
                    (s.shapes.title.text.strip()[:60] if s.shapes.title else "（无标题）")
                    for s in p.slides[:12]))
    _need("xlsx")
    import openpyxl
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        return ("[XLSX] " + path.name + "\n" +
                "\n".join(f"sheet {w.title}: {w.max_row or 0} 行 × {w.max_column or 0} 列"
                          for w in wb.worksheets))
    finally:
        wb.close()


# ---------------------------------------------------------------- DOCX 主题

def _docx_rfonts(rPr, font: str):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rPr.insert(0, rf)
    for a in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rf.set(qn(a), font)


def _docx_style_font(d, font: str):
    """Normal / Title / Heading / Quote / List Bullet 都写进 styles.xml。"""
    for name in ("Normal", "Title", "Subtitle", "Quote", "List Bullet",
                 "Heading 1", "Heading 2", "Heading 3", "Heading 4",
                 "Heading 5", "Heading 6", "Heading 7", "Heading 8", "Heading 9"):
        try:
            st = d.styles[name]
        except KeyError:
            continue
        st.font.name = font
        rPr = st.element.get_or_add_rPr()
        _docx_rfonts(rPr, font)


def _docx_run(p, text: str, font: str, *, bold=False, color=None, size=None):
    from docx.shared import Pt, RGBColor
    r = p.add_run(text)
    r.bold = bold
    if size:
        r.font.size = Pt(size)
    if color:
        r.font.color.rgb = RGBColor.from_string(color)
    _docx_rfonts(r._element.get_or_add_rPr(), font)
    return r


def _docx_shade(cell, fill: str):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def _docx_footer(d, font: str, label: str = ""):
    """页脚：页码域 PAGE / NUMPAGES + 可选落款。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    for sec in d.sections:
        p = sec.footer.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if label:
            _docx_run(p, label + "   ", font, size=9)

        def field(instr: str):
            r = p.add_run()
            f = OxmlElement("w:fldChar")
            f.set(qn("w:fldCharType"), "begin")
            r._r.append(f)
            r2 = p.add_run()
            it = OxmlElement("w:instrText")
            it.set(qn("xml:space"), "preserve")
            it.text = f" {instr} "
            r2._r.append(it)
            r3 = p.add_run()
            e = OxmlElement("w:fldChar")
            e.set(qn("w:fldCharType"), "end")
            r3._r.append(e)

        field("PAGE")
        _docx_run(p, " / ", font, size=9)
        field("NUMPAGES")


def _add_docx_blocks(d, blocks, font: str, resolve=None) -> int:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    if not isinstance(blocks, list):
        raise ValueError("docx spec.blocks 必须是数组")
    n = 0
    for b in office_ext.cap(blocks, office_ext.MAX_ITEMS):
        if not isinstance(b, dict):
            continue
        if office_ext.docx_block(d, b, font, resolve):
            n += 1
            continue
        typ = _txt(b.get("type") or "paragraph").lower()
        text = _txt(b.get("text") or "")
        if typ == "heading":
            lv = int(b.get("level") or 1)
            p = d.add_heading(level=min(max(lv, 1), 9))
            _docx_run(p, text, font, bold=True, color=PRIMARY)
        elif typ in ("bullet", "list"):
            items = b.get("items")
            if isinstance(items, str):
                items = [items]
            if not isinstance(items, list) or not items:
                items = [text]
            for it in items:
                p = d.add_paragraph(style="List Bullet")
                _docx_run(p, _txt(it), font)
        elif typ == "table":
            header = b.get("header") or []
            rows = b.get("rows") or []
            if not isinstance(rows, list):
                continue
            allrows = ([list(header)] if header else []) + [list(r) if isinstance(r, (list, tuple)) else [r] for r in rows]
            if not allrows:
                continue
            cols = max(len(r) for r in allrows)
            t = d.add_table(rows=len(allrows), cols=cols)
            for i, row in enumerate(allrows):
                for j in range(cols):
                    cell = t.cell(i, j)
                    cell.text = ""
                    p = cell.paragraphs[0]
                    _docx_run(p, _txt(row[j]) if j < len(row) else "", font,
                              bold=(i == 0 and bool(header)),
                              color="FFFFFF" if (i == 0 and bool(header)) else None)
                    if i == 0 and header:
                        _docx_shade(cell, PRIMARY)
                    elif i % 2 == 0:
                        _docx_shade(cell, ZEBRA)
        elif typ == "quote":
            p = d.add_paragraph()
            p.paragraph_format.left_indent = _EMU_CM(0.8)
            _docx_run(p, "「" + text + "」", font, color=ACCENT)
        elif typ == "pagebreak":
            d.add_page_break()
        elif text:
            p = d.add_paragraph()
            style = _txt(b.get("style") or "").strip()
            if style:
                try:
                    p.style = d.styles[style]
                except KeyError:
                    pass
            office_ext.apply_para(p, b)
            _docx_run(p, text, font)
        n += 1
    return n


def _EMU_CM(x):
    from docx.shared import Cm
    return Cm(x)


def _docx_cover(d, cfg, font):
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    title = _txt(cfg.get("title") or "").strip()
    if title:
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _docx_run(p, title, font, bold=True, color=PRIMARY, size=26)
    for key, sz in (("subtitle", 14), ("author", 10)):
        v = _txt(cfg.get(key) or "").strip()
        if v:
            p = d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _docx_run(p, v, font, size=sz)


# ---------------------------------------------------------------- PPTX 主题

def _pptx_ea(run, font: str):
    """给 run 写 <a:ea typeface=…>，PowerPoint 里中文才不会回退成宋体。"""
    from lxml import etree
    from pptx.oxml.ns import qn
    rPr = run._r.get_or_add_rPr()
    try:
        rPr.get_or_add_latin().typeface = font
    except AttributeError:
        run.font.name = font
        rPr = run._r.get_or_add_rPr()
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = etree.SubElement(rPr, qn("a:ea"))
    ea.set("typeface", font)


def _pptx_text(tf, text: str, font: str, *, size=18, bold=False, color=None):
    from pptx.util import Pt
    from pptx.dml.color import RGBColor
    tf.text = text
    for p in tf.paragraphs:
        for r in p.runs:
            r.font.size = Pt(size)
            r.font.bold = bold
            if color:
                r.font.color.rgb = RGBColor.from_string(color)
            _pptx_ea(r, font)


def _pptx_box(slide, left, top, width, height, text, font, *, size=18,
              bold=False, color=None, fill=None):
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    tb = slide.shapes.add_textbox(left, top, width, height)
    if fill:
        tb.fill.solid()
        tb.fill.fore_color.rgb = RGBColor.from_string(fill)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    _pptx_text(tf, text, font, size=size, bold=bold, color=color)
    for p in tf.paragraphs:
        p.alignment = PP_ALIGN.LEFT
    return tb


def _pptx_bg(slide, color: str):
    from pptx.dml.color import RGBColor
    bg = slide.background
    bg.fill.solid()
    bg.fill.fore_color.rgb = RGBColor.from_string(color)


def _pptx_chart(slide, spec: dict, font: str):
    from pptx.util import Inches
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    cats = spec.get("categories") or []
    series = spec.get("series") or {}
    if not isinstance(cats, list):
        cats = [cats]
    cd = CategoryChartData()
    cd.categories = [_txt(c) for c in cats]
    for k, vals in (series.items() if isinstance(series, dict) else []):
        cd.add_series(_txt(k), [float(v) if isinstance(v, (int, float)) else 0 for v in (vals or [])])
    kind = _txt(spec.get("type") or "bar").lower()
    ct = XL_CHART_TYPE.COLUMN_CLUSTERED if kind in ("bar", "column") else XL_CHART_TYPE.LINE
    chart = slide.shapes.add_chart(ct, Inches(1.2), Inches(1.7),
                                   Inches(10.9), Inches(4.8), cd).chart
    chart.has_title = True
    chart.chart_title.text_frame.text = _txt(spec.get("title") or "图表")
    try:
        for p in chart.chart_title.text_frame.paragraphs:
            for r in p.runs:
                _pptx_ea(r, font)
    except Exception:                                       # noqa: BLE001
        pass
    return chart


def _pptx_slide(prs, item: dict, font: str, footer: str, *, section=False,
                th=None, resolve=None):
    from pptx.util import Inches
    th = th or office_ext.theme_of({})
    blank = prs.slide_layouts[6]
    s = prs.slides.add_slide(blank)
    _pptx_bg(s, th["primary"] if section else "FFFFFF")
    office_ext.pptx_slide_pre(s, item, th)
    title = _txt(item.get("title") or "")
    foot = _txt(item.get("footer") or footer).strip()
    if section:
        _pptx_box(s, Inches(0.9), Inches(2.6), Inches(11.5), Inches(1.4),
                  title, font, size=34, bold=True, color="FFFFFF")
        _pptx_box(s, Inches(0.9), Inches(4.1), Inches(11.5), Inches(0.5),
                  th["accent"], font, size=12, color=th["accent"])
    else:
        _pptx_box(s, Inches(0.7), Inches(0.35), Inches(11.9), Inches(0.9),
                  title, font, size=28, bold=True, color=th["primary"])
        _pptx_box(s, Inches(0.7), Inches(1.2), Inches(11.9), Inches(0.04),
                  "", font, size=1, fill=th["accent"])
        # 默认改成卡片式要点；模型给的逐条 size/bold/color/font/level 也能生效
        specs = office_ext.bullet_specs(item)
        rich = any(k in item for k in ("tables", "shapes", "images", "charts"))
        if specs and not rich:
            office_ext.pptx_cards(s, specs, font, th)
        elif specs:
            body = "\n".join("• " + x["text"] for x in specs)
            _pptx_box(s, Inches(0.9), Inches(1.6), Inches(11.4), Inches(4.6),
                      body, font, size=18)
        if foot:
            _pptx_box(s, Inches(0.7), Inches(6.95), Inches(11.9), Inches(0.35),
                      foot, font, size=10, color="8A94A6")
    office_ext.pptx_slide_post(s, item, font, th, resolve)
    notes = _txt(item.get("notes") or "").strip()
    if notes:
        # 新建 slide 的 has_notes_slide 为 False；直接访问 notes_slide 才会创建 notes part
        s.notes_slide.notes_text_frame.text = notes
    return s


def _add_pptx_slides(prs, slides, font: str, footer: str = "", resolve=None, th=None) -> int:
    if not isinstance(slides, list):
        raise ValueError("pptx spec.slides 必须是数组")
    n = 0
    for item in office_ext.cap(slides, 60):
        if not isinstance(item, dict):
            continue
        _pptx_slide(prs, item, font, footer,
                    section=_txt(item.get("layout") or "").lower() == "section",
                    th=th, resolve=resolve)
        n += 1
    return n


def _pptx_cover(prs, cfg, font, footer, primary=PRIMARY):
    from pptx.util import Inches
    blank = prs.slide_layouts[6]
    s = prs.slides.add_slide(blank)
    _pptx_bg(s, primary)
    _pptx_box(s, Inches(1.0), Inches(2.3), Inches(11.3), Inches(1.5),
              _txt(cfg.get("title") or "演示文稿"), font, size=40, bold=True, color="FFFFFF")
    sub = _txt(cfg.get("subtitle") or "")
    if sub:
        _pptx_box(s, Inches(1.0), Inches(3.9), Inches(11.3), Inches(0.7),
                  sub, font, size=20, color="D8E2EE")
    if footer:
        _pptx_box(s, Inches(1.0), Inches(6.5), Inches(11.3), Inches(0.4),
                  footer, font, size=11, color="A8B8CC")
    return s


def _pptx_toc(prs, slides, font, footer, primary=PRIMARY):
    from pptx.util import Inches
    blank = prs.slide_layouts[6]
    s = prs.slides.add_slide(blank)
    _pptx_box(s, Inches(0.8), Inches(0.6), Inches(11.7), Inches(0.9),
              "目录", font, size=30, bold=True, color=primary)
    titles = [_txt(x.get("title") or "") for x in slides
              if isinstance(x, dict) and _txt(x.get("title") or "")]
    body = "\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1)) or "（无章节）"
    _pptx_box(s, Inches(1.1), Inches(1.8), Inches(11.0), Inches(4.6),
              body, font, size=20)
    if footer:
        _pptx_box(s, Inches(0.8), Inches(6.95), Inches(11.7), Inches(0.35),
                  footer, font, size=10, color="8A94A6")
    return s


def _pptx_closing(prs, text, font, primary=PRIMARY):
    from pptx.util import Inches
    blank = prs.slide_layouts[6]
    s = prs.slides.add_slide(blank)
    _pptx_bg(s, primary)
    _pptx_box(s, Inches(1.0), Inches(2.8), Inches(11.3), Inches(1.4),
              text, font, size=40, bold=True, color="FFFFFF")
    return s


# ---------------------------------------------------------------- XLSX 主题

def _xlsx_header(ws, font: str):
    from openpyxl.styles import Font, PatternFill, Alignment
    fill = PatternFill("solid", fgColor=PRIMARY)
    for cell in ws[1]:
        cell.font = Font(name=font, bold=True, color="FFFFFF")
        cell.fill = fill
        cell.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"
    widths = {}
    for row in ws.iter_rows():
        for c in row:
            widths[c.column_letter] = max(widths.get(c.column_letter, 10),
                                          min(48, len(_txt(c.value)) * 2 + 4))
    for col, w in widths.items():
        ws.column_dimensions[col].width = max(10, w)


def _add_xlsx_sheets(wb, sheets, font: str, resolve=None) -> tuple[int, int]:
    if not isinstance(sheets, list):
        raise ValueError("xlsx spec.sheets 必须是数组")
    nrows = 0
    for sh in office_ext.cap(sheets, 20):
        if not isinstance(sh, dict):
            continue
        name = _txt(sh.get("name") or f"Sheet{len(wb.sheetnames) + 1}")[:31]
        name = re.sub(r"[\\/*?:\[\]]", "_", name) or "Sheet"
        new = name not in wb.sheetnames
        ws = wb.create_sheet(title=name) if new else wb[name]
        rows = sh.get("rows") or []
        if not isinstance(rows, list):
            continue
        start = ws.max_row if not new and ws.max_row and ws.max_row > 1 else 0
        for row in rows:
            ws.append(list(row) if isinstance(row, (list, tuple)) else [row])
            nrows += 1
        if start == 0 or new:
            _xlsx_header(ws, font)
        office_ext.xlsx_sheet_post(ws, sh, font)
    return len(wb.sheetnames), nrows


# ---------------------------------------------------------------- 写 / 追加

def write(path: Path, fmt: str, spec, resolve=None) -> str:
    cfg = parse_spec(spec)
    font = _font_of(cfg)
    th = office_ext.theme_of(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "docx":
        _need("docx")
        from docx import Document
        d = Document()
        office_ext.docx_pre(d, cfg, font)
        _docx_style_font(d, font)
        _docx_cover(d, cfg, font)
        office_ext.docx_cover_break(d, cfg)
        blocks = cfg.get("blocks") or []
        n = _add_docx_blocks(d, blocks, font, resolve)
        if not n and not _txt(cfg.get("title") or ""):
            raise ValueError("docx spec 不能为空：至少要给 title 或 blocks")
        _docx_footer(d, font, _txt(cfg.get("footer") or cfg.get("author") or ""))
        d.save(str(path))
        return f"已生成 DOCX：{path.name}（{n} 个内容块 · 字体 {font}）"

    if fmt == "pptx":
        _need("pptx")
        from pptx import Presentation
        from pptx.util import Inches
        prs = Presentation()
        ratio = _txt(cfg.get("slide_size") or "16:9").strip()
        prs.slide_width = Inches(10 if ratio == "4:3" else 13.333)
        prs.slide_height = Inches(7.5)
        slides = cfg.get("slides") or []
        if not isinstance(slides, list) or not slides:
            raise ValueError("pptx spec.slides 不能为空，至少给一页")
        footer = _txt(cfg.get("footer") or "").strip()
        if _txt(cfg.get("title") or "").strip():
            _pptx_cover(prs, cfg, font, footer, primary=th["primary"])
        if cfg.get("agenda") is not False and len(slides) >= 3:
            _pptx_toc(prs, slides, font, footer, primary=th["primary"])
        _add_pptx_slides(prs, slides, font, footer, resolve=resolve, th=th)
        closing = _txt(cfg.get("closing") or "").strip()
        if closing:
            _pptx_closing(prs, closing, font, primary=th["primary"])
        prs.save(str(path))
        return (f"已生成 PPTX：{path.name}（{len(prs.slides)} 页 · {ratio} · 字体 {font}）")

    _need("xlsx")
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    sheets = cfg.get("sheets") or []
    if not isinstance(sheets, list) or not sheets:
        raise ValueError("xlsx spec.sheets 不能为空，至少给一个 sheet")
    nsh, nrows = _add_xlsx_sheets(wb, sheets, font, resolve=resolve)
    wb.save(str(path))
    return f"已生成 XLSX：{path.name}（{nsh} 个 sheet / {nrows} 行 · 字体 {font}）"


def append(path: Path, fmt: str, spec, resolve=None) -> str:
    """往已有文件追加；文件不存在时报错（不静默新建，避免误覆盖语义混淆）。"""
    if not path.is_file():
        raise FileNotFoundError(f"append 需要已存在的文件：{path.name}（新建请用 action=write）")
    cfg = parse_spec(spec)
    font = _font_of(cfg)

    if fmt == "docx":
        _need("docx")
        from docx import Document
        d = Document(str(path))
        _docx_style_font(d, font)
        n = _add_docx_blocks(d, cfg.get("blocks") or [], font, resolve)
        if not n:
            raise ValueError("append 的 docx spec.blocks 不能为空")
        d.save(str(path))
        return f"已追加 DOCX：{path.name}（新增 {n} 个内容块，现共 {len(d.paragraphs)} 段）"

    if fmt == "pptx":
        _need("pptx")
        from pptx import Presentation
        prs = Presentation(str(path))
        slides = cfg.get("slides") or []
        if not isinstance(slides, list) or not slides:
            raise ValueError("append 的 pptx spec.slides 不能为空")
        n = _add_pptx_slides(prs, slides, font,
                             _txt(cfg.get("footer") or "").strip(),
                             resolve=resolve, th=office_ext.theme_of(cfg))
        prs.save(str(path))
        return f"已追加 PPTX：{path.name}（新增 {n} 页，现共 {len(prs.slides)} 页）"

    _need("xlsx")
    import openpyxl
    wb = openpyxl.load_workbook(str(path))
    sheets = cfg.get("sheets") or []
    if not isinstance(sheets, list) or not sheets:
        raise ValueError("append 的 xlsx spec.sheets 不能为空")
    nsh, nrows = _add_xlsx_sheets(wb, sheets, font, resolve=resolve)
    wb.save(str(path))
    return f"已追加 XLSX：{path.name}（新增 {nrows} 行，现共 {nsh} 个 sheet）"
