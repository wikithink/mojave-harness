# v0.6.5 同版本修订（二）：Office 能力内聚

版本号没动，仍是 0.6.5。

## 为什么要改

先澄清一个一直容易说岔的地方：docx / pptx / xlsx 的读写**从来都在 `office` 工具里**，
技能包只是三份说明书。问题出在「说明书」这个形态——

- 模型必须先主动调 `skill(action='view')` 读一遍，才知道 spec 该怎么写；它偷懒跳过时，
  生成的就是最简陋的文档。之前那次「49 轮才调 VLM」就是同类问题。
- 说明书里写了 `cover / runs / callout / shapes / background / tables / slide_size` 等一批字段，
  实现根本不认，模型照着写就静默丢掉，结果反而更难看。
- SYSTEM 里还留着一条旧规则，说「在用户点『用这个』把全文带进来之前，不要遵循技能内容」，
  和新的「按需 `skill(view)`」直接打架。

所以这轮做的不是「把读写从技能搬回工具」，而是**把说明书变成能力**，让模型一步就能生成。

## 改了什么

1. 新增 `harness/office_ext.py`。参考
   NousResearch/hermes-agent 的 `microsoft-office` 技能里 `docx_create.py` /
   `pptx_create.py` / `xlsx_create.py`（MIT，Copyright 2025 Nous Research）的字段设计，
   重写成服务端受控库函数：不跑终端、不执行技能目录里的脚本、不装新依赖。

   - DOCX：页面尺寸与页边距、自定义样式、`runs` 富文本、numbered / code / callout /
     section / divider / toc / image 块、段落对齐与缩进。
   - PPTX：4:3、逐页背景色、卡片式默认要点、按英寸定位的表格 / 形状 / 图片 / 图表、
     单页副标题与页码、主题色覆盖。
   - XLSX：单元格级样式、合并、冻结位置覆盖、列宽、自动筛选、条件格式、图表。

2. `office.py` 的默认主题**没有被替换**，新字段全是可选：不写就仍旧是苹方简 / 微软雅黑、
   深蓝封面 / 目录 / 章节 / 结束页、表头冻结。旧 spec 照常能用，测试里专门验了。

3. `office` 工具的 schema 里直接写全字段摘要，`docs/office-spec.md` 是完整手册（含三个
   格式的 JSON 示例）。`docs/third-party-notices.md` 放上游 MIT 许可全文与署名。

4. 内置技能包退场：删掉 `harness/office_skill/`、`library.ensure_office_skill()`，
   `skill_tool.py` 不再有「包内只读副本」回退；SYSTEM 里两条冲突条款清掉，
   前端「用这个」按钮拿掉。新装只剩 5 个用户流程类技能，`skill` 工具继续服务你自建的技能包。

5. 安全：`tools._office_asset()` 对 spec 里引用的图片 / 模板再校验一次，
   必须落在会话工作目录内，开了「允许写工作区外」也不放行；坐标钳在 0–20 英寸，
   单页元素上限 20，颜色只收 6 位 hex，畸形 spec 不会把服务卡住。

6. 顺手修了两处小的：`run_write_file()` 里重复登记了一次产出事件；
   `skill_tool.view()` 改成先判路径白名单再查技能目录，技能不存在时也挡得住 `..`。

## 没动什么

版本号 0.6.5、工具数 15、路由数（Mojave 48 / CentOS 51）、`SCHEMA_VERSION` 7、
数据库表、`requirements.txt`、nginx / 登录 / 子路径配置，全都没变。

已有部署里如果还留着 `skills/microsoft-office/`，它不会被删也不会被覆盖，
只是不再参与生成；想清掉直接删目录即可。

## 验证

Mojave 364 passed / 1 skipped，CentOS 425 passed / 1 skipped，各新增 14 个专项用例：
真实库生成三种文件后解包查 XML、图片越界拒绝、畸形 spec 钳制、默认 5 技能、
版本与许可文件契约。解包编译、内联 JS 检查、三形态真实服务冒烟全过。

两点如实说：无头浏览器拿不到，PPTX 的卡片式要点和 Word 排版**没做像素级目视验证**，
建议实机各生成一份看一眼；`pptx_from_template.py` 那类品牌模板能力、Word 修订/批注、
渲染成 PNG 都没做，复杂母版仍可让模型用 `bash` 写脚本兜底。
