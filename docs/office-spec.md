# office 工具 · spec 字段手册

`office(action='write'|'append', path='report.docx', spec=<JSON 字符串>)`。
`spec` 必须是**字符串形式的 JSON 对象**（不是对象），`read` / `inspect` 不需要它。
`write` 新建，`append` 往已有文件追加且文件不存在时报错。路径一律相对当前会话工作目录。

不写的字段全部走默认主题：macOS 用苹方简 `PingFang SC`，Linux / Windows 用
`Microsoft YaHei`；深蓝 `1F3A5F` + 青绿 `2F8F83` + 浅底 `F4F6F9`；PPTX 默认 16:9，
自动生成封面、目录（内容页 ≥3 时）与结束页（给了 `closing` 时）。

## 通用

| 字段 | 说明 |
|---|---|
| `font` | 覆盖平台中文字体，如 `"宋体"`；会同时写进 `ascii/hAnsi/eastAsia/cs` 或 `a:ea` |
| `theme` | `{"primary":"1F3A5F","accent":"2F8F83","zebra":"F4F6F9"}`，只收 6 位 hex |

## DOCX

```json
{
  "title": "项目验收报告", "subtitle": "2026 年度", "author": "项目组",
  "header": "内部文档", "footer": "harness · ", "cover": true,
  "page": {"width_mm": 210, "height_mm": 297,
           "margins_mm": {"top": 25, "bottom": 25, "left": 22, "right": 22}},
  "styles": [{"name": "MyStyle", "base": "Normal", "font": "宋体",
              "size_pt": 12, "bold": true, "color": "1F3A5F"}],
  "blocks": [
    {"type": "heading", "text": "一、总体结论", "level": 1},
    {"type": "paragraph", "text": "本项目按计划完成，", "align": "center",
     "runs": [{"text": "关键指标全部达标", "bold": true, "color": "2F8F83"}]},
    {"type": "bullet", "items": ["要点一", "要点二"]},
    {"type": "numbered", "items": ["第一步", "第二步"]},
    {"type": "table", "header": ["指标", "目标", "实测"],
     "rows": [["响应时间", "<200ms", "168ms"]]},
    {"type": "quote", "text": "结论基于 11 月压测。"},
    {"type": "code", "text": "pytest -q"},
    {"type": "callout", "label": "注意", "text": "数据以附件表格为准。"},
    {"type": "section", "text": "附：口径说明"},
    {"type": "divider"},
    {"type": "toc"},
    {"type": "image", "path": "uploads/chart.png", "width_mm": 120},
    {"type": "pagebreak"}
  ]
}
```

- `blocks[].type`：`heading` / `paragraph` / `bullet` / `numbered` / `table` / `quote` /
  `code` / `callout` / `section` / `divider` / `toc` / `image` / `pagebreak`。
- `paragraph` 可用 `runs[]`（`text/bold/italic/underline/size/color/font`）、
  `align`（center/right/justify）、`indent`（厘米）、`style`（已定义的样式名）。
- `cover: true` 在标题块后分页；`toc` / 页码是 Word 域，打开 Word 时才更新结果。
- `image.path` 必须是**会话工作目录内**的相对路径，服务端用 `tools.safe()` 再校验一次，
  开了「允许写工作区外」也不会放行；只收常见图片格式。

## PPTX

```json
{
  "title": "2026 年度经营汇报", "subtitle": "经营分析会", "footer": "内部资料",
  "closing": "谢谢 · 请指正", "agenda": false, "slide_size": "16:9",
  "slides": [
    {"layout": "section", "title": "第一部分 · 经营结果"},
    {"title": "全年结论", "subtitle": "口径：合并报表",
     "bullets": [{"text": "营收 4.2 亿，同比 +12%", "bold": true, "size": 20},
                 {"text": "汇率影响约 600 万", "level": 1}],
     "notes": "强调毛利率改善来自产品结构。"},
    {"title": "季度走势", "background": "FFFFFF",
     "charts": [{"type": "bar", "title": "营收（亿元）",
                 "categories": ["Q1", "Q2"], "series": {"2026": [0.9, 1.2]},
                 "left": 1.2, "top": 1.7, "width": 10.9, "height": 4.8}]},
    {"title": "风险与对策",
     "tables": [{"rows": [["风险", "对策"], ["汇率", "自然对冲"]],
                 "left": 1, "top": 1.7, "width": 11, "height": 2}],
     "shapes": [{"type": "rounded_rectangle", "fill": "2F8F83",
                 "text": "结论", "text_color": "FFFFFF",
                 "left": 8, "top": 5, "width": 3, "height": 0.8}],
     "slide_number": "4"}
  ]
}
```

- 顶层：`title/subtitle/footer/closing/agenda/slide_size(16:9 | 4:3)/theme/slides`。
  `agenda:false` 关闭自动目录；不写 `closing` 就不生成结束页；不写 `title` 就不生成封面。
- 每页：`title` / `subtitle` / `bullets`（字符串或 `{text,size,bold,italic,color,font,level}`）/
  `notes` / `layout`（`section` 为深蓝章节页）/ `background`（6 位 hex）/
  `tables` / `shapes` / `images` / `charts` / `slide_number` / `footer`（覆盖全局页脚）。
- 坐标单位统一是**英寸**；`shapes[].type` 支持 `rectangle / rounded_rectangle / oval /
  diamond / right_arrow / chevron`；`charts[].type` 支持 `bar / bar_h / line / pie`。
- 只有要点、没有表格/图形/图表/图片时，默认渲染成**卡片式要点**（圆角浅底 + 编号圆点），
  不再是一串 `• ` 文本；给了精排元素就退回常规文本框，避免元素互相压住。
- 单页元素上限 20，单个 spec 最多 60 页；颜色非法值退回默认，坐标钳在 0–20 英寸。

## XLSX

```json
{
  "sheets": [{
    "name": "明细", "freeze": "A2", "autofilter": true,
    "rows": [["项目", "数量", "金额"], ["A", 3, 120], ["B", 5, 250]],
    "column_widths": {"A": 18, "C": 14},
    "merges": ["E1:F1"],
    "cells": [{"ref": "E1", "value": "合计", "bold": true,
               "fill": "1F3A5F", "color": "FFFFFF", "align": "center", "wrap": true}],
    "conditional_formats": [{"range": "C2:C100", "operator": "greaterThan",
                             "value": 200, "fill": "FDE9E7"}],
    "charts": [{"type": "bar", "title": "金额", "range": "A1:C3", "anchor": "H2"}]
  }]
}
```

- 首行固定按表头渲染：深蓝底白字加粗、冻结 `A2`、列宽按内容估算并加自动筛选。
  `freeze` 可覆盖冻结位置。
- 以 `=` 开头的字符串按公式写入（工具不算值，Excel / LibreOffice 打开才计算）。
- `charts[].type` 支持 `bar / line / pie`；条件格式 `operator` 支持
  `greaterThan / lessThan / equal / notEqual`。

## 读与结构

- `office(action='read', path=..., limit=400)`：DOCX 抽段落与表格，PPTX 逐页抽文本，
  XLSX 逐 sheet 抽单元格值（只读模式，`data_only=True`）。
- `office(action='inspect', path=...)`：看页数 / 段数 / sheet 行列数，不返回全文。
- 生成的文件会登记成 `artifact` 事件，页面右侧「生成文件」清单直接给下载链接；
  收尾时在回答里写出精确相对路径。

## 边界

- 只支持 `.docx` / `.pptx` / `.xlsx`，旧二进制 `.doc/.ppt/.xls` 请先转换。
- 不做 WYSIWYG 精排、不渲染成图片（那需要 LibreOffice）；复杂的母版、动画、
  Word 修订/批注仍可让模型用 `bash` 写脚本兜底，产出同样会进右侧清单。
- 依赖：`python-docx` / `python-pptx` / `openpyxl`，缺哪个只在调用对应格式时报错。
- `read` / `inspect` 免审批；`write` / `append` 与 `write_file` 同口径（写工作区内免审批）。

## 许可与来源

精排字段与渲染思路参考
[NousResearch/hermes-agent `skills/productivity/microsoft-office`](https://github.com/NousResearch/hermes-agent/tree/main/skills/productivity/microsoft-office)
（`docx_create.py` / `pptx_create.py` / `xlsx_create.py`，MIT，Copyright 2025 Nous Research）。
本实现是重写为服务端库函数的派生作品，见 `docs/third-party-notices.md`。
**我们只取函数实现思路，不执行技能目录里的任何脚本，也不引入新的 Python 依赖。**
