# 发布与开发记录

> 本文件收录 mojave-harness 从原型到 **v0.6.5** 的全部版本过程、实机反馈与修订说明，按版本与轮次倒序排列。v0.5.12 的七轮同版本补充已合并到下方 `## v0.5.12` 一节。

---

## v0.6.5 · 同版本修订（八）：手机 Chrome 上记忆 / 技能编辑框占满整宽（版本号不变，两分支同步）

**现象**：手机上「记忆」「技能」页里，标题输入框与内容 textarea 只有上方名称列表的一半宽，PC 正常。

**真因**（两处叠加）：
1. 基础规则 `.libwrap{display:flex;gap:14px;align-items:flex-start}` 在 PC 上是为左右两栏
   顶部对齐；移动端把它改成 `flex-direction:column` 后，`align-items:flex-start` 变成
   **水平方向不拉伸**，`.libedit` 收缩到 input / textarea 的固有宽度（约 184–188px）。
   而 `.liblist` 有显式 `width:100%`，于是正好呈现「一半宽」。
2. **Mojave 分支此前根本没有移动端这套规则**：390px 屏上仍是 230px 列表 + `flex:1` 编辑区
   左右硬挤，比 CentOS 更窄。

**修法**：
- 基础层给 `.libedit input[type=text]` / `.libedit textarea` 补 `width:100%;max-width:100%;
  box-sizing:border-box`，不再依赖父级 stretch。
- 移动端断点里把 `.libwrap` 改成 `flex-direction:column;align-items:stretch;gap:10px`，
  `.libedit{width:100%;min-width:0}`，`.liblist{width:100%}`；技能页的 `.skillpd` /
  `.skillrefpre` 也补 `max-width:100%`。Mojave 同步补齐整套（含 240px 编辑框高度）。
- 只改 CSS，DOM 结构、`renderLibrary()`、PC 布局、主题、保存逻辑一行未动。

**验证**：本地 Chromium + playwright 真浏览器测量（390×844 触屏 / 1280×800 双视口，
Mojave 根部署、CentOS 根部署、CentOS `/harness` 子路径三形态，记忆页与技能页各一遍）：
修复后 `libwrap / liblist / libedit / #libName / #libText` **全部 346px**、无横向溢出、
`align=stretch / dir=column`；技能页渐进披露区同样 346px。PC 保持 `wrap=900 / list=230 /
edit=656`、编辑区内两框 656px、`align=flex-start / dir=row`，零回归。
另注入旧规则做对照，输入框回落到 **184–188px**（约列表一半），确认测试确实抓得到这个 bug。
两分支各新增 `tests/test_mobile_libedit.py` 4 例（基础显式宽度、移动端 stretch、
规则不泄漏到 PC、DOM 结构未变）。playwright 不是应用依赖，浏览器测量脚本未写进测试套件。

没动：路由数、工具数 15、`SCHEMA_VERSION` 7、`requirements.txt`、nginx / 登录 / 子路径、
版本号 0.6.5。`harness.db` 不用动。

## v0.6.5 · 同版本修订（七）：Mermaid 导出 PNG + 窄屏附件面板（版本号不变，两分支同步）

> 编号说明：Mojave 上一节是（五），（六）是 CentOS 单独的部署配置集中化；本轮两分支一起改，统一记（七）。

1. **图可以下载成 PNG**。主入口放在全屏放大层工具条（`⬇ PNG`，与 ＋ / － / 1:1 / 适应窗口并列）；
   快捷入口是图块 **hover 时右上角固定的裸 ⬇ 角标**——不新增标题行、不加边框文字、不随鼠标移动
   （原来那个「随鼠标的放大图标」其实是 `cursor:zoom-in` 光标，保持原样）。触屏没有 hover，
   移动端只保留全屏层那个按钮。折叠的归档卡 / 流式未完成时角标由 `[data-done="1"]` 控制隐藏，
   点了不会给空图。
2. **纯前端实现，零后端 / 零依赖 / 零联网**：把 DOM 里现成的 SVG 克隆 → 按 `viewBox` 恢复自然尺寸
   （剥掉 `mmFit()` 写入的屏幕 width/height/style）→ `XMLSerializer` → data URI → `Image` →
   `canvas.toBlob('image/png')` → `a.download`。blob 下载不拼路径，`/harness` 子路径部署不受影响；
   文件名固定 ASCII（`mermaid-YYYYMMDD-HHmmss.png`）。
3. **四个导出坑都处理**：`foreignObject` 转成 `<text>`（Chromium/Safari 会因此拒绝导出或画成空白）；
   非 `data:` 的外链 `<image>` 一律剥离（避免污染 canvas）；独立 SVG 补字体与 `currentColor` 兜底；
   按主题铺底（白天纯白、夜晚 `#0f1218`），SVG 本身无背景，不铺会导出透明图。默认 2x 高清，
   单边 8192px 上限自动降倍率——极宽图不会压回屏幕宽度，也不会撑爆 canvas。
   iOS Safari 对 `a.download` 支持不干脆，加了 `window.open` 兜底。
4. **窄屏附件面板流内化**。断点统一到 1200px：面板不再插在会话最前，而是 `appendChild` 到
   `#thread` 末尾，跟在气泡后面；**默认展开**；收起时只隐藏列表项、标题行常驻，
   「收起 ✕ / 展开 ▾」按钮**随时双向切换**（此前窄屏 CSS 强制 `display:block`，按钮点了没反应）。
   `armFileCollapse()` 在窄屏不启动 10 秒计时器、也不改用户当前状态，`artifact` SSE 事件不再
   打断手动收起。PC 右下浮层 + 自动收缩 + 📎 图标的行为一字未动。

没动：路由数、工具数 15、`SCHEMA_VERSION` 7、`requirements.txt`、nginx / 登录 / 子路径、
VLM / Office / MySQL、版本号 0.6.5。`harness.db` 不用动。

**验证**：两分支各新增 `tests/test_mermaid_png.py` 5 例（静态契约、jsdom 真跑 SVG 自包含化 /
角标注入 / 点击委托、Node 真跑窄屏位置与三次双向切换）。本轮**拿到了本地 Chromium**，
补上了此前一直缺的真浏览器出图验收：含 7 个 `foreignObject` 的中文 flowchart 导出
`991×348` / 455 色 / 纯白底 PNG；夜晚 6000px 极宽图导出 `8192×273`（倍率钳制生效）且角落为
`#0f1218`。另在真实服务上用 390×844 触屏视口验证：角标按 `@media(hover:none)` 隐藏，
点图进全屏后 `⬇ PNG` 可见并成功导出 `400×200` PNG。
Mojave 391 passed / 1 skipped，CentOS 460 passed / 1 skipped，三形态真实服务冒烟、
版本契约、内联 JS 语法、zip CRC 全过。

如实说明：`foreignObject` 转 `<text>` 是有意取舍——保住「一定能出图」，但多行的富文本标签会
合成单行居中、丢失局部加粗/颜色；要像素级还原屏幕观感需另走后端渲染，本版不做。

## v0.6.5 · 同版本修订（五）：文档布局规范化（版本号不变）

按用户约定：**以后打包时，新增的 md 文档除 `README.md` 外一律放 `docs/` 下，且不得用中文命名**。
文档正文仍用中文，约束只针对文件名。本轮把历史散落在根目录 / 中文名的说明文档全部归位：

| 原路径 | 现路径 |
|---|---|
| `简版PRD.md` | `docs/prd-summary.md` |
| `五条反馈改造说明.md` | `docs/five-feedback-changes.md` |
| `Office能力内聚说明.md` | `docs/office-capability-notes.md` |
| `THIRD_PARTY_NOTICES.md` | `docs/third-party-notices.md` |
| `附件清单幽灵文件修复说明.md` | `docs/attachment-ghost-files.md` |
| `解析卡时间与标签清洗说明.md` | `docs/vlm-card-timing-and-labels.md` |

`README.md` 文档表、`docs/*.md` 内的旧路径引用、`harness/office_ext.py` 注释、
以及测试里读文件的路径 / 打包清单断言全部同步更新；新增 `docs/doc-layout.md` 写明规范。
守门两道：`_pack.py` 打包前扫描待打包文件、生成 zip 后再校验包内路径，
根目录非 README 的 md 或中文名一律拒绝出包；`tests/test_doc_layout.py`（各 5 例）
把规则纳入两分支全套回归。

没动：应用代码、路由、依赖、schema、版本号 0.6.5，`harness.db` 不用动。
验证：Mojave / CentOS 全套回归、真实服务三形态冒烟、解包编译、zip 内 md 布局校验全过。

## v0.6.5 · 同版本修订（四）：解析卡时间与 VLM 标签清洗（版本号不变）

用户确认 VLM 按钮本来就存在，修订（三）里对按钮的可见性增强已在上一节完整回滚；本轮只做两件事。

1. **解析结果卡标题显示开始 / 完成 / 耗时**，这样同一个附件再次调用 vision 时能一眼区分。
   时间从工具层一路带到前端：`tools.run_vision` 记 `started_at` / `finished_at` / `ms`，
   `agent.one()` 在 `vision_result` 事件里带出，`/history` 通过 `events` 原样回放；
   手动「VLM 解析」走 `/vlm/parse` 也在返回 meta 里补齐三个字段，
   `_attach_vlm_text()` 写进消息头，刷新页面后卡片仍有时间。
   旧事件没有时间戳时，前端用事件 ts + head 里的 `xx.xs` 回推，至少显示完成时间与耗时。
2. **VLM 正文里不再出现 `[逐字]`**。根因是旧提示词要求模型输出
   `[逐字] / [结构] / [存疑]` 三个方括号标签，模型照抄后这些字就像图里凭空多出来的内容。
   现在默认提示词与 vision 工具的用户指令拼接都不再要求任何标题 / 编号 / 方括号标签；
   另外在 `vlm.parse_full()`、`tools.run_vision()`、前端 `attachVlmCard()` 三处做幂等清洗，
   旧缓存、自定义提示词、历史消息里残留的标签也一律剥掉，正文内容原样保留。
   `[-10,10]`、`(AdamW)` 这类真实文字不受影响。

没动：版本号 0.6.5、工具数 15、路由数、`SCHEMA_VERSION`、`requirements.txt`、
nginx / 登录 / 子路径配置。`harness.db` 不用动，旧事件自动兼容。

验证：新增 `tests/test_vlm_time_and_labels.py`（各 11 例，含 Node 真跑卡片标题与两次调用区分、
后端 meta / 事件回放 / 提示词契约 / 标签清洗幂等）；同步更新 4 处旧断言。
两分支全套回归、真实服务三形态冒烟、解包编译、内联 JS 检查全过。

## v0.6.5 · 同版本修订（三）：附件清单去幽灵（版本号不变）

VLM 手动解析按钮本来就存在（文件名右侧的 🔎），上一版把它改成文字按钮属于误判，已完整回滚：
按钮样式、裸 🔎 图标、上传后是否强制展开附件面板，全部恢复原样。

保留的是 0B / 临时 / 幽灵文件过滤：`/artifacts` 以前把 `artifact` 登记事件当作事实直接返回，
文件后来被删掉或只是 `_tmp_test.pptx` 这类半成品，就会留下 0B 幽灵项。现在三层都收口：

- `_register_artifact()`：不存在、0B、`_tmp_` / `~$` / `.tmp` / `.part` 等临时名不登记；
- `list_artifacts()`：登记事件只是候选，输出前必须真实存在、非 0B、在工作区内；
- `_upload_entries()`：上传件也按磁盘实存过滤，手工删掉的文件不再挂在列表里。

验证：新增 `tests/test_supp_attachment_fix.py`（各 6 例），两分支全套回归、真实服务三形态冒烟与解包编译通过。
版本号、工具数 15、路由数、`SCHEMA_VERSION` 7 全不变。

## v0.6.5 · 同版本修订（二）：Office 能力内聚（版本号不变）

把 hermes-agent 的 Office 精排能力收进工具，撤销内置技能包，模型不再需要先读说明书。

1. **能力进工具**：新增 `harness/office_ext.py`（受控库函数，不执行外部脚本、不引入新依赖），
   `office.py` 挂接后支持 DOCX 页面/样式/runs/特殊块、PPTX 逐页背景/卡片要点/形状/表格/
   图片/图表按英寸定位/4:3/主题覆盖、XLSX 单元格样式/合并/条件格式/图表。默认主题保留，
   旧 spec 兼容。字段说明直接写进 `office` 工具 schema，完整手册 `docs/office-spec.md`。
2. **技能退场**：删除 `harness/office_skill/`、`library.ensure_office_skill()`、
   `skill_tool.py` 的包内副本回退；SYSTEM 去掉「先 `skill(view)`」与「用这个」两条冲突条款，
   前端移除「用这个」按钮。新装默认 5 个技能，用户已有的目录不删不覆盖。
3. **安全**：`tools._office_asset()` 对 spec 内图片/模板复核工作区边界，
   `ALLOW_OUTSIDE` 也不放行；坐标、数量、颜色全部钳制。
4. **许可**：新增 `docs/third-party-notices.md`，保留上游 MIT 全文与 Copyright 2025 Nous Research。
5. **顺手修**：`tools.run_write_file()` 里重复的一次 `_register_artifact()` 调用去掉；
   `skill_tool.view()` 改为先校验路径白名单再查技能目录。

没动：版本号 0.6.5、路由数（Mojave 48 / CentOS 51）、工具数 15、`SCHEMA_VERSION` 7、
数据库表、依赖清单、nginx / 登录 / 子路径配置。

验证：Mojave 364 passed / 1 skipped，CentOS 425 passed / 1 skipped（各新增 14 个专项用例，
含真实库生成 docx/pptx/xlsx 后解包检查 XML、图片越界拒绝、畸形 spec 钳制、
默认 5 技能与版本契约）。解包编译、内联 JS `node --check`、三形态真实服务冒烟全过。

## v0.6.5 · 同版本修订：遗留项收口（append / 真实 MySQL 链路 / 事件保留 / 扫描可配 / jsdom）

版本号仍是 0.6.5，两分支一致；无新增路由、无表变更、无新依赖，`SCHEMA_VERSION` 仍是 7。

1. **`office(action='append')`**：往已有 `.docx` / `.pptx` / `.xlsx` 追加内容，spec 与 `write` 同构；
   文件不存在时明确报错、不静默新建。守卫同 `write_file`（工作区内 auto，工作区外 forced）。
   写入与追加共用同一套主题渲染（平台 CJK 字体、DOCX 页脚页码域、PPTX 16:9 主题版式与图表、
   XLSX 表头冻结），避免两条路径样式分叉。
2. **MySQL 真实协议联调**：新增 `tests/mysql_fake.py` 最小 MySQL 协议服务端，让 pymysql 走
   **真实握手 + COM_QUERY**（含 `SET NAMES` / `SET AUTOCOMMIT` / `COMMIT`），不再只 mock `_connect()`。
   验证只读结果格式化、写操作 commit、`query` 动作夹带写 SQL 时工具层根本没把语句发给服务端、
   连接失败信息不含用户名/密码。真实 MySQL 实例仍未连过，边界仍是数据库账号权限。
3. **状态型事件不再被清理**：`_cleanup_events()` 原先会连同 `file_uploaded` / `file_deleted` /
   `artifact` 一起删，开了 `EVENT_RETENTION_DAYS` 的用户一觉醒来附件清单和下载快链全空。
   现在这三类永久保留，只清过程类事件。
4. **产出扫描可配置**：新增 `ARTIFACT_SCAN_DEPTH`（默认 3，0=只列登记过的）、
   `ARTIFACT_MAX_FILES`（默认 60）、`ARTIFACT_MAX_MB`（默认 200），设置页「产出文件」分组可改；
   服务端对三项都做上下限钳制，0 深度有明确语义不会被正整数校验拒掉。
5. **jsdom 真跑前端**：`tests/test_supp_v065b.py` 用 jsdom 加载真实的 `showTools()` /
   `renderSessionFiles()` 源码，断言工具页渲染 15 行、生成文件段与下载链接、
   图标计数，以及 CentOS 子路径下 `fetch` 包装对新增的 `/tools` / `/artifacts` 自动补前缀。
   补上了「无头浏览器被 403 挡、只能静态断言」的缺口（DOM 级，非像素级）。

新增 `tests/test_supp_v065b.py` 各 12 例、`tests/mysql_fake.py` 协议桩。
全套回归：Mojave **350 passed / 1 skipped**、CentOS **411 passed / 1 skipped**。

---

## v0.6.5 · 同版本修订：五条实机反馈（VLM 按钮 / 产出实时刷新 / Office 排版 / 技能渐进披露）

应用版本号仍是 **0.6.5**（两分支一致），`SCHEMA_VERSION` 仍是 7，`harness.db` 不用动。
本轮新增 1 个工具（skill，共 15 个）、1 个模块（`harness/skill_tool.py`）、
1 套内置技能文档（`harness/office_skill/`）；没有新增路由（Level 2 走 `/library/{kind}/{name}?file=` 查询参数）。

1. **恢复「VLM 解析」按钮**：图片 / PDF 附件名称右侧重新出现 🔎 按钮，点一次调
   `reparseVlm(path)` → `POST /vlm/parse/{sid}`（强制重新识别），结果仍以折叠解析卡挂在本轮输入下；
   按钮带 busy 态防重复点击。其它扩展名不显示按钮。上传依然不自动解析。
2. **产出即时出现**：`office(action='write')` 的结果现在带 `meta.artifact`，`agent.one()`
   会 `emit(run, "artifact", ...)`；前端 `case 'artifact'` 立即展开附件面板并重渲染，
   `case 'done'` 再兜底刷新一次（`bash` / `write_file` 的产物也能在轮次结束时出现）。
   不用再刷新页面或切会话。
3. **docx 排版**：参照 NousResearch/hermes-agent 的 `microsoft-office` 技能（MIT）做主题化，
   但由 `office` 工具的确定性代码保证，不依赖模型读文档：
   - 平台中文字体：macOS = `PingFang SC`（苹方简），CentOS/Linux = `Microsoft YaHei`（微软雅黑）；
     同时写 `w:rFonts` 的 ascii/hAnsi/**eastAsia**/cs，中文不再回退 Calibri。可用 spec.font 覆盖。
   - A4 / 25-22mm 页边距、Normal 11pt + 1.5 倍行距、H1–H3 深蓝加粗、页眉 + PAGE/NUMPAGES 页脚；
   - 表格表头深蓝白字、偶数行浅灰斑马纹；新增 quote / code / callout / divider / toc / image / section 块；
   - 兼容旧 spec（`heading/paragraph/bullet/table/pagebreak`）。
4. **pptx 排版**：16:9 深蓝 + 青绿主题，封面 → 目录（≥3 页自动）→ 卡片式编号要点页 →
   章节页 → 表格 / 柱状 / 折线 / 饼图 → 可选结束页；页脚与页码、演讲者备注；
   同样补 `a:ea typeface` 保证中文字体。旧 `{title, slides:[{title,bullets}]}` spec 直接可用。
   xlsx 顺手加表头冻结、配色、边框、列宽自适应。
5. **技能模块真正用起来**：原先只有 Level 0 索引 + 手动「用这个」把全文塞输入框。
   现在补齐三级渐进披露：
   - L0：`library.system_context()` 的技能索引（每轮可见）；
   - L1：新增只读工具 `skill(action='view', name='...')` 读 SKILL.md 全文，守卫 auto，可并发；
   - L2：`skill(action='view', name='...', path='references/word.md')` 按需读参考文档；
     `/library/skills/{name}?file=...` 让技能页也能手动预览，路径白名单防穿越。
   - 内置 `microsoft-office` 技能（SKILL.md + word/powerpoint/excel 三份参考）随代码包分发，
     首次启动写进 `skills/`，`.office_seeded` 标记后不再复活，绝不覆盖用户手改的技能；
     用户删掉技能目录时，模型仍能从包内只读副本加载。
   - **结论：3/4 的排版实现放在 office 工具（确定性代码），技能文档只负责告诉模型「何时读、spec 怎么写」**，
     不让模型靠读 9KB 文档去记字体设置；这样既省 token，又保证每次生成一致。

无新增表、无配置迁移、无新依赖（沿用 python-docx / python-pptx / openpyxl）。
真实 MySQL 未连、Office 文件未做真 Office / LibreOffice 目视渲染；字体与主题色通过解包 XML 断言。
新增 `tests/test_supp_v065_feedback.py` 各 11 例。全套 Mojave **338 passed / 1 skipped**、CentOS **399 passed / 1 skipped**。

---

## v0.6.5 · 双分支同版：Office / MySQL 工具 · 工具页 · 产出下载 · 部署脚本

**从本版起 mojave-harness 与 centos-harness 统一版本号**，以后同版发布；
`VERSION` 文件是唯一基准，`scripts/check_version.py` 会比对两分支及包内各处的版本号。
Mojave 0.5.16 → 0.6.5，CentOS 0.6.4 → 0.6.5。`SCHEMA_VERSION` 仍是 7，`harness.db` 不用动。

1. **office 工具**（`harness/office.py`）：单个工具读写 `.docx` / `.pptx` / `.xlsx`，
   `read` 抽文字与表格、`inspect` 看结构、`write` 按 JSON spec 生成。依赖
   `python-docx` / `python-pptx` / `openpyxl`，缺库时明确报错但不阻止启动。
   `read`/`inspect` 守卫 auto，`write` 与 `write_file` 同口径。
2. **mysql 工具**（`harness/mysql_tool.py`）：`query` / `tables` / `describe` 只读免审批，
   `execute` 写库弹审批卡。凭据只从启动环境变量 `MYSQL_USER` / `MYSQL_PASSWORD` 读，
   不落库、不回传、不注入 bash 子进程；地址 / 端口 / 默认库 / 超时 / 行数上限在设置页
   「数据库」分组。工具内部二次校验只读 SQL（去注释与字面量、禁多语句、禁夹带写关键字），
   不依赖守卫；pymysql 不开 MULTI_STATEMENTS。
3. **工具页**：顶栏「规则」后加「工具」按钮，抽屉样式同规则页；`GET /tools`
   返回每个工具的说明、参数、守卫分级、依赖是否齐全。
4. **产出下载**：`GET /artifacts/{sid}` 合并「工具登记的 artifact 事件」与
   「会话工作目录扫描」两类，`/uploads/{sid}` 与它都返回服务端生成的下载 URL
   （CentOS 子路径自动带 `/harness` 前缀）。右侧附件面板新增「生成文件」段，
   点名称直接下载，尤其方便远程访问时取回文档。
5. **部署启动示例**：两分支各新增 `deploy/start.sh`，Mojave 用 conda py312、
   CentOS 用 `/opt/mdsh/venv/bin/python` + `/etc/centos-harness.env`；
   正式部署仍推荐 systemd unit。
6. **SYSTEM 提示词**加【Office 与产出文件】【MySQL】两段，模型不再 bash 现写脚本，
   也不再试图用 bash 调 mysql 客户端。
7. **接口清单**：Mojave 46 → 48 条、CentOS 49 → 51 条，`docs/architecture.md`
   与源码集合比对测试同步；工具数 12 → 14。

无新增表、无配置迁移；新增 4 个可选依赖，装不上时对应工具报错但应用照常启动。
真实 MySQL 服务没有在沙盒里连过，只做了 mock 连接与 SQL 分级验证。

---

## v0.5.16 · 同版本修订：五项界面微调（版本号不变）

1. **解析卡宽度**：`.vlmcard` 改为 `width:100%;max-width:100%`，与 `.msg` 气泡同宽，
   不再右对齐缩到 88%。
2. **附件列表随时操作**：📎 图标常显为双向 toggle（10 秒自动收起保留），面板标题加
   「收起 ✕」；数量移进图标内部，白天深灰；展开时面板上移避免重叠。
3. **MathJax 方括号误渲染**：定界符单反斜杠被 JS 吞成 `(` `)` `[` `]`，普通文字变居中公式。
   改双反斜杠；jsdom 真跑 + 旧写法对照确认只剩 4 个真公式、2 个行间。
4. **移动端 placeholder**：按视口去掉「（Shift+Enter 发送，Enter 换行）」，PC 保留。
5. **标题截断**：15 → 20 码点，ellipsis 与 3 个 hover 按钮不受影响。

同步 3 处旧断言；新增 `tests/test_supp_ui5.py` 各 7 例。全套 Mojave 314 / CentOS 375
（各 1 skipped）。无路由 / schema / 依赖变更。

---

## v0.5.16 · 同版本修订：五条实机反馈（应用版本号不变）

这轮没有新增路由、没有 schema 变更、没有新依赖，`SCHEMA_VERSION` 仍是 7。

1. **`\boldsymbol` 红字**：真因不是 MathJax 不支持粗体，而是单文件 `tex-svg.js` 里
   根本没有 `input/tex/extensions/boldsymbol.js` 分块；上一版写 `packages:{'[+]':['boldsymbol']}`
   只是让 autoload 去请求一个离线找不到的分块，宏依旧未定义，`noundefined` 照旧画红。
   改为去掉 `autoload`，把 `\boldsymbol` / `\bm` / `\pmb` / `\mathbfit` 四个命令用
   `macros` 全部映射到 base 自带的 `\mathbf`（`\mathbfit` 再套 `\mathit`），并把
   `noundefined` 的颜色清空兜底。SYSTEM 与 `agent.md` 种子同步改成「粗体优先 `\mathbf`」；
   老种子的升级基准扩到两份（原始种子 + 上一版种子），**用户手动改过的一律不覆盖**。
2. **附件面板遮挡**：桌面端静止 10 秒自动收成右缘一枚 📎 小图标（带数量角标），
   点击恢复；鼠标移入、点击、重渲染都会重置计时。移动端附件本来就在正文流里，不收缩。
3. **解析卡**：不再是一条左对齐的「附件解析 · VLM」气泡。改成默认折叠、右对齐的
   `<details>` 卡，挂在**本轮「我」的输入气泡下方**；实时与历史恢复走同一函数。
   超过 3000 字或带 `[已截断]` / `[降级]` 时标题写「解析已完成，但内容被截断」。
4. **不再上传即解析**：`upload()` 只落盘，删掉 `background_tasks.add_task(_vlm_bg_parse)`
   和 `vlm_pending` / `vlm_done` 事件；设置页「上传图片/PDF 自动解析」开关移除
   （`VLM_AUTO` 保留为 `False` 兼容旧库）。用户提交指令后，附件路径由运行时上下文
   `[本会话附件]` 段告知模型，Agent 第一步调 `vision`，**服务端把用户本轮指令作为
   VLM 提示词**（追加三段输出约束），识别结果以 `vision_result` 事件实时推卡并落库，
   `/history.vision_results` 按 `user_ts` 挂回对应输入气泡。手动 `/vlm/parse` 仍可用。
5. **新建会话串入旧轮气泡**：旧轮 SSE 没有归属判定，切到会话 2 后迟到的 delta 仍往
   `thread` 里画。补 `STREAM_OWNER` / `ownerSid` 双重守卫、`AbortController` 断旧流、
   重连循环遇切会话立即退出；点「新会话」时清空 `LAST_USER_EL`、附件计时器与欢迎层。
   顺带修了欢迎 logo 盖在残留气泡上的观感。

**本轮另修两个真 bug**（端到端联调才暴露）：`security.guard()` 的只读白名单漏了
`vision`，导致每次识别附件都弹审批卡（现已与 `read_file` 同列为 `auto`）；
`agent.py` 组装 `vision_result` 时误写 `ToolResult.kind`（实际字段是 `view`），
会直接抛异常中断整轮。

验证：Mojave 307 passed / 1 skipped，CentOS 368 passed / 1 skipped；jsdom 真跑
MathJax 六个公式全部输出正常 SVG、无 `merror`；真实服务 + 假主模型 + 假 VLM 端到端
在 Mojave 根部署与 CentOS `/harness` 子路径各跑一遍，确认「上传静默 → 指令进 VLM
提示词 → `vision_result` 落库 → `/history` 回放」全链路。


## v0.5.16 · 七项实机反馈收口（两分支同步）

**应用版本 0.5.15 → 0.5.16**；DB `SCHEMA_VERSION` 6 → 7（只加一张 `vlm_cache` 表，
`CREATE TABLE IF NOT EXISTS` 幂等追加，老库开库即迁移，不搬运数据）。

### 1. workdir 文案（不是解析 bug）

`bash(workdir="projectA")` 在会话目录已是 `projectA` 时报「不存在」，实为**描述 bug**：
`expand_path()` 以「会话工作目录」为基准，schema / SYSTEM 却写「相对工作区」，模型据此
多拼一层目录。按诊断文档方案 A 只改文案：`tools.py` 两处 schema 描述、`agent.py` SYSTEM
第 17 行、`docs/architecture.md` 同口径，统一为「相对当前会话工作目录（见运行时上下文）」，
并补一句「省略 workdir 即当前会话目录，不要再写一遍名字」。**路径解析逻辑一行未动**，
绝对路径、`safe()` 的会话边界、三级守卫全部保持；`agent.py` 的越界写入硬规则按建议保留。

### 2. Mermaid 全屏白天白底

`#mmZoom` 原来固定 `rgba(6,9,14,.9)` 黑底，白天模式用的是 mermaid `default` 深色字，
放大后文字线条糊成一团。改为 `html[data-theme="light"] #mmZoom{background:rgba(255,255,255,.88)}`
（白底微透明）+ stage 浅白；黑夜模式保持原深色不变。

### 3. 首 token 变慢 / 流式卡顿（性能）

上一版引入 MathJax 后的三个真实开销，本版全部收掉：

1. **2.1MB 运行时首屏无条件加载** → 改为**懒加载**：只有页面真的出现 `$…$` / `\(…\)`
   时才由 `ensureMathJax()` 插 `<script>`。普通对话零解析、零排版开销。
2. **每个 delta 都排版**：`setBody()` 每次 `innerHTML` 重建会冲掉已生成的
   `<mjx-container>`，随后 `renderMathIn()` 又重排一次，肉眼就是闪烁 + 卡顿。
   改为 `scheduleStreamIdle()`：流式期间只重建文本，**静默 600ms 或 `answer_full`/`done`**
   才排版一次，且只扫当前回答容器（`renderMermaidIn(node)`），不再全 `document` 扫描。
3. 去掉 `applyTheme()` 初始化与 `load` 事件里两次重复的**全页** `renderMathIn(document.body)`
   （SVG 用 `currentColor`，主题切换不需要重排）。
4. 上传时的 VLM 自动解析由同步 `run_in_threadpool`（最长 150s 阻塞上传请求）改为
   **后台任务 + 立即返回**，页面不再被解析拖住。

### 4. 首次上传不显示、切会话才出现（竞态）

`renderSessionFiles()` 开头无条件 `$('#sessionFiles').remove()`；新会话 `ensureSession()`
里的那次（空结果）与上传后的那次并发，慢返回的空结果把刚插入的附件面板删掉了。
加递增 `filesEpoch`，过期调用直接放弃；`uploadNote()` 显式指定 `thread` 并按
`data-upload` 去重（SSE 的 `file_uploaded` 与上传 onchange 会各调一次）。

### 5. VLM 场景化：Agent 第一步就能看图（按 v2 施工单 P0+P1+P2）

事故链复盘：502 一次就死 → 解析失败静默 → 工具面没有视觉工具 → Agent 只能 `bash` 探查。
四项一起落地：

- **R1 重试**：`_call()` 复用 `llm.RETRYABLE_STATUS` / `retry_delay()` 做 429/5xx/网络退避；
  `VLM_TIMEOUT` 60→150；失败不再一次就死。
- **R2 失败占位**：新增 `VLM_FAIL_MARK = "[VLM 附件解析失败]"`，后台解析失败也注入消息，
  明确告诉模型「附件在 `uploads/…`，调用 vision(path) 重试」。
- **R3/R4 意图直达**：`TOOLS` 新增第 12 项 `vision`（描述里写死「不要先用 bash 探查」），
  `RUNNERS` 注册 `run_vision`；SYSTEM 加【附件直达】段。`PARALLEL_SAFE` **不含** vision。
- **R5 提质**：新建 `vlm_image.py`（EXIF 转正 / 最长边 1920 / 长图切片）、`vlm_pdf.py`
  （逐页判文本层·乱码·扫描 / 150dpi 渲染 / 20 页截断 / 三级降级）；`PROMPT_P2` 三段协议
  `[逐字][结构][存疑]`；`vlm_cache` 表按 sha256 缓存，`VLM_CACHE` 一键关。
- **异步上传**：`upload()` 落盘即返回 `{"vlm":"pending"}` + `vlm_pending` 事件，后台
  `_vlm_bg_parse()` 注入结果或失败占位，结束写 `vlm_done`；前端轮询
  `GET /vlm/result/{sid}` 显示卡片。`agent._await_vlm_attachments()` 在 run 开头最多等
  20s，兜住「传完图立刻点发送」的竞态。
- `/vlm/parse/{sid}` 增加 `mode` / `pages` / `force`，向后兼容；`VLM_MARK` 与返回契约不变。

### 6. 地铁里断网（网络中断优化）

`readStream()` 原来 catch 后插一张「连接中断」卡片、只重连一次就放弃。改为：
45s 心跳超时主动断流、不插卡片只更新状态栏；`resumeWithRetry()` 指数退避 8 次
（0.6→8s）、`navigator.onLine` + `online/offline` 监听（离线挂起、恢复立即重试）、
每次用 `/status` 按 `lastSeq` 补发；提示统一为「网络中断，X.Xs 后重连（n/8）」，
不再是冷冰冰的「网络错误」。

### 7. MathJax 红字公式（\boldsymbol / \bm / \pmb / \mathbfit）

`tex-svg.js` 是 combined 包，组件都在里面，只是默认没启用。配置里显式
`packages:{'[+]':['boldsymbol']}`，并把 `\bm` / `\pmb` / `\mathbfit` 用 `macros`
映射到 `\boldsymbol`；四个命令不再落到 `noundefined` 的红色错误文本。
同时在 `memory/agent.md`（Agent 行为约定）与 SYSTEM 加【公式与 Markdown】段：
优先 `\mathbf` / `\boldsymbol`，不写 `\usepackage`，不依赖 amssymb / bm 等宏包。

> **老库也能拿到这份约定**：`memory/agent.md` 是「首次启动播种、之后不再复活」的文件，
> 已有 `.seeded` 标记的实例不会自动更新。`library.ensure_defaults()` 里加了
> `_upgrade_agent_md()`：只有内容仍等于旧种子（即用户没改过）时才覆盖成新版，
> **自定义过的 `agent.md` 一律保留**，`user.md` 完全不碰。

### 8. 部署与依赖

```bash
pip install -r requirements.txt      # 新增 pypdf / Pillow / pypdfium2(>=4.30,<5)
export VLM_API_KEY='sk-****************'
# 设置页「模型」段：VLM_BASE_URL=http://113.59.64.88:8087/v1  VLM_MODEL=qwen3-vl-8b
```

`pypdfium2` 的 wheel 标签与 macOS 版本绑定：10.13–10.15 必须 `<5`（`macosx_10_13_x86_64`），
macOS 12 可 `<5.12`，13+ 可放开；统一封顶 `<5` 三套系统都能装，故 requirements 用保守写法。
**缺这些包不会阻止启动**，PDF 自动走「pypdf 文本层 → sips 首页」降级链并明确标注。

### 9. 验证与如实说明

新增 `tests/test_supp_v0_5_16.py`：workdir 文案、全屏白底、懒加载 + 空闲节流、上传竞态、
重连退避、MathJax 宏、vision 工具/SYSTEM、1920 归一化、缓存命中、p2 提示词、502 重试、
PDF 逐页分类与截断、失败占位、异步上传端点。全套 **Mojave 302 passed / 1 skipped、CentOS 363 passed / 1 skipped**，
内联 script `node --check` 全过，真起服务 + 本地假 VLM 端到端通过。

**如实说明**：① 无头浏览器下载被 403 挡，全屏白底的实际观感、公式排版、7 图同屏
**未做真浏览器目视验证**，建议实机各看一眼；② PDF 文本层 0.8 可读占比阈值是在自制
测试件上验的，真实中文业务 PDF 建议拿 3–5 份校准；③ `pypdfium2` 在 CentOS 7.6 上能否
装上取决于 glibc/manylinux 标签，装不上就走降级链，功能不挂；④ 异步解析的结果靠
前端轮询（1.5s × 最多 120s），不做 WebSocket；⑤ 升级后**强刷**（前端 JS/CSS 变了）。

## v0.5.15 · Mermaid 多图渲染修复 / LaTeX / VLM 多模态入口（两分支同步）

实机反馈三条一起落地，**应用版本号从 0.5.14 提升到 0.5.15**；`SCHEMA_VERSION` 仍为 6，
`harness.db` 不用动，旧会话的归档数据继续可读。

### 1. 依据《mojave-harness 架构图》连续画 7 张图时的挤位与空白（确认需要修）

诊断文档列的四个缺陷都成立，不是「图语法写错」：

1. `mmRenderIn` 用 `forEach` 并发调 `mermaid.run` —— Mermaid 会在 body 上插临时测量节点，
   多张同时跑会互相污染 `clientWidth`，量出的比例偏小，于是图被压扁、相邻块高度错位，
   表现就是「图 2 里混进了图 3」。
2. `<details>` 的 `toggle` 同帧就量宽，内容还没布局完，`clientWidth` 可能是 0 或旧值。
3. `mmFit` 把宽高比极端的图硬缩到块宽：图 6 的 `viewBox` 是 `0 0 3026 372`（约 8:1），
   压到 823px 后字高只剩约 4px，看起来像「空白」，其实图已经画出来了。
4. `ARCH_RENDER_MAX` 截断后没有续画；`data-done` 在渲染前就置位且无超时，一旦 `run`
   挂起就永久卡住、也不重试。

修法（采纳诊断文档的建议，并补上「队列空时续画」）：

- 抽出 `mmRenderOne()` + `_mmQueue` / `_mmBusy` **串行队列**：一张画完、量完再画下一张，
  防抖重复进场也不会并发。
- `toggle` 改成**双层 `requestAnimationFrame`** 后再渲染；`mmFit` 遇到宽度为 0 等一帧重试。
- 新增 `MM_ASPECT_LIMIT=3.5` / `MM_MIN_SCALE=0.45`：极宽图不再压扁，超出部分交给已有的
  `overflow:auto` 横向滚动，并提示「图较宽，可横向滚动或点击全屏查看」。图 6 由 823px
  变 1362px，字高约 7px。
- `MM_TIMEOUT=5000` 兜底：超时回退源码 + 红字，`data-done="err"` 不再死循环重试；
  批次超限的图在队列清空后**自动续画**，`ARCH_RENDER_MAX` 这才成为真正的分批上限。

### 2. LaTeX 公式（原来不支持，最小代价实现）

- 新增 `static/mathjax-3.2.2-tex-svg.js`（2,108,580 字节，MathJax 3.2.2，Apache-2.0，
  许可正文在 `static/MATHJAX-LICENSE.txt`），`/static/{name}` 白名单加一项；文件名带版本
  破浏览器缓存。**纯本地文件，断网可用，不打任何 CDN。**
- 支持行内 `$E=mc^2$` / `\(…\)` 与独占一行 `$$…$$` / `\[…\]`。
  公式片段先由 `protectMath()` 抠出来占位，避免 `inlineMd()` 把 `_`、`*`、`\` 当强调语法吃掉；
  `esc()` 之后原样放回，安全口径不变。
- `renderMathIn(root)` 带 120ms 防抖、等 `MathJax.startup.promise` 后定向排版，
  流式回答 / 归档卡展开 / 历史回放 / 主题切换都覆盖；SVG 用 `currentColor` 跟随深浅主题。

### 3. VLM 多模态入口（OpenAI 兼容）

- 新增 `harness/vlm.py`。配置：`VLM_BASE_URL`、`VLM_MODEL`（设置页「模型」段）、
  `VLM_AUTO` / `VLM_TIMEOUT` / `VLM_MAX_MB` / `VLM_PROMPT`；
  **`VLM_API_KEY` 由启动环境变量传入**（也可在设置页密钥区临时填），
  与 `DEEPSEEK_API_KEY` 一样进 `SECRET_KEYS`：不落库、不回传前端。
- 上传图片或 PDF 后自动调用 `/v1/chat/completions`：本地文件以 `data:…;base64` 内嵌
  `image_url` 下发（示例里的格式），服务端无需反连本机；请求走 `harness.net` 的
  「直连优先、连不上换代理」语义，不新开出网通道。
- 解析结果作为一条带 `[VLM 附件解析]` 前缀的 user 消息写回会话：主模型下一轮能看到，
  刷新页面也在；前端换成「附件解析 · VLM」标题并用 Markdown（含公式/图）渲染。
  另有 `POST /vlm/parse/{sid}` 手动重解析，附件条上有「VLM 解析」按钮。
- **不改** `prompt.py` / `agent.py` / SSE 事件种类 / DB schema。VLM 没配或解析失败时
  上传照常成功，只是多一条错误提示，不影响原有链路。

### 4. 部署与验证

```bash
# 启动前把 VLM 密钥放进环境变量（示例）
export VLM_API_KEY='sk-****************'
# 设置页「模型」段填：
#   VLM_BASE_URL = http://113.59.64.88:8087/v1
#   VLM_MODEL    = qwen3-vl-8b
```

新增 `tests/test_supp_vlm_latex.py`，全套 **Mojave 277 passed / 1 skipped**、
**CentOS 338 passed / 1 skipped**；所有内联 script `node --check` 通过；
真起服务跑通上传图片 → 本地假 VLM → 解析结果入会话、`/static` 返回 MathJax、
`/health` 版本号，CentOS `/harness` 子路径同样通过。

**如实说明**：① 无头浏览器下载被 403 挡了，7 张图同屏、极宽图横向滚动与公式排版没做真浏览器
目视验证，建议按原架构图文档再贴一次确认；② PDF 以 `data:application/pdf;base64` 下发，
是否接受取决于具体 VLM 网关，不支持就转成图片再传，接口会明确报错；③ 单文件默认上限
12MB、超时 60s，可在设置页调；④ 升级后请强刷（MathJax 是新增静态文件）。

## v0.5.14 · 会话记录展示收尾（两分支同步）

四条实机反馈，这次动了前端历史渲染、后端 `/history` 与压缩逻辑，**同时提升应用版本号**。

1. **登录页主题按钮**（仅 CentOS 分支）：`.tswitch` 的 `1px solid var(--line)` 改成
   `transparent`，hover 也不再画绿边，页面只剩 ☀ / ☾ 图标；主页主题按钮不动。
2. **工作目录行锁定即隐藏**：`setWdUi(rel, locked)` 里 locked 为真时整行
   `display:none`，新建会话恢复。时机比「第一轮完成后」更早——`ensureSession()`
   在第一条消息发出时已把目录锁死，那一刻起这行就没有任何可操作性。隐藏后
   `requestAnimationFrame(fitOverlays)` 重算 `--footer-h`，右下附件浮层不漂移。
   PC 与移动端共用同一处 JS，没有单独写断点。
3. **注入消息不再显示为「我」**：真因是运行时上下文快照与「用户指令更新」在存储层
   用 user 角色，历史恢复时被 `bubble('user')` 铺成一大段；真正的 role=system 反而
   被 `return` 丢掉。新增 `prompt.mark_inject()` 给 `/history` 的消息打内部标记
   （`db.to_api()` 白名单会剥掉，绝不发给模型），前端把系统提示词 / CONTEXT /
   指令更新 / 压缩摘要统一收进一张**大写 `SYSTEM`、默认折叠**的卡片，位置固定在
   第一个真实用户问题气泡之后。两张主题色板都配了样式。
4. **压缩后记录缺一段**：真因是 `maybe_compact()` 用 `db.save_messages()` 全量覆盖，
   被压掉的 `middle` 消息物理删除，SSE 的 `compaction` 只是提示卡。新增
   `agent._archive_middle()` 把 middle 序列化成 `events.kind='archive'` 写库
   （只入库、不推 SSE，前端 `case 'archive': break` 静默忽略），
   `db.archives_for_sid()` 由 `/history` 返回，前端在消息流最前渲染默认折叠的
   「已压缩的早期对话」块。模型上下文仍是压缩后的，归档不占预算。

**刻意不加表、不升 `SCHEMA_VERSION`（仍为 6）**：归档复用已有的 `events` 表，
所以 `scripts/merge_sessions.py` 天然带上，无需迁移。`harness.db` 不用动。

**验证**：新增 `tests/test_history_display.py` 12 个用例（`mark_inject` 分类、
`to_api` 剥标记、SYSTEM 卡大写与默认折叠、Node 真跑纯函数、`archives_for_sid`
往返、长输出截断、两种压缩模式都归档、旧 schema 不变）。全套 **245 passed /
1 skipped**（246 用例，沙盒无 git）。

**如实说明**：只对本版之后的压缩生效。若某会话在 v0.5.14 之前就被压缩过，
当时没有归档事件，那批消息是真删了，没法从本版补回。另外注入消息按会话合并成
一张卡（不再按原始位置逐条铺开），压缩摘要也收进这张卡，位置会有轻微前移；
这是「默认折叠、不占版面」的取舍，完整内容展开可见。


### v0.5.14 追加修订 · 12-02 15:00 实机反馈（版本号不变）

这一轮没有提升应用版本号，`harness.__version__` / `/health` / 左下角 / README 全部保持 0.5.14，
`SCHEMA_VERSION` 仍为 6，`harness.db` 不用动。六条一起落地：

1. **重复气泡**：诊断文档确认是前端 `answer` / `answer_full` 状态机不闭合，不是 Sequoia / Safari
   兼容性问题——`answer_full` 的 else 分支建了气泡却不登记 `answerEl`，紧接着的残留 delta
   又建一个，于是两行一模一样；刷新走 `/history` 按 `messages` 逐条重建，天然只有一行。
   修法四处：`answer_full` 的 else 分支**必须登记** `answerEl`；新增 `answerFullSeen`，
   终态之后的残留 delta 一律忽略；`answer` 分支对 `cur.endsWith(p.text)` 做重放保护；
   `render()` 开头按 `__seq` 严格单调丢弃补发/重连重放。服务端 `sse_stream()` 补一条
   `if not seq: continue`——delta / thought 不入库（`seq=0`），运行结束时绝不能从队列里
   再吐一遍，终态由 `answer_full` 兜底。两分支同源，CentOS 同样有这个缺陷，一并修了。
   用 Node 抽出两支真跑复现时序（补发全文→残留 delta、流式累加→覆盖→重放、seq 回退），
   三种场景气泡数都不再翻倍。
2. **移动端冗余提示**：去掉输入框里的「（点「发送」提交）」，对应的 IIFE 改写 placeholder
   逻辑一并删除，Shift+Enter 本身没动。
3. **#log 底 padding**：`16px 18px 20px` → `16px 18px 10px`，移动端断点同步降到 10px，
   手机下方那块空白收掉。
4. **normal 级审批超时默认改为「允许一次」**：新增 `_timeout_action()` 单点决定前后端口径，
   **仅** `level=approve` + `risk=normal` + `allow_always` 的普通卡超时放行一次；
   forced（system_write / outside_write / sudo / hidden_exec）、越界只读、动态执行、
   禁止「始终允许」的卡一律维持 fail-safe 超时拒绝。审计状态写 `approved:timeout_once`，
   与人工点击可区分；审批事件带 `timeout_action`，前端倒计时显示「超时自动允许一次 /
   超时自动拒绝」。这是一次有意的安全语义放宽，前端与后端判定必须同步改。
5. **Mermaid 纯内网渲染**：按 `mermaid-纯内网实施方案.md` 的方案 A。新增
   `static/mermaid.min.js`（v11 UMD，约 2.57 MB）与 MIT 许可文本；`app.py` 加一条
   `/static/{name}` 白名单路由（只发这一个文件，`FileResponse` + 一天缓存），
   不打任何 CDN、不暴露整个目录；CentOS 侧把它放进 `websec.PUBLIC_PATHS`，登录页也能取到。
   前端 `index.html` 五处：`</head>` 前引入相对路径脚本（跟 `<base>` 兼容）、
   `markdown()` 的 fenced 分支对闭合的 ` ```mermaid ` 输出带 `data-src` 的容器、
   `renderMermaid()` 带 250ms 防抖 / `securityLevel:'strict'` / 运行时缺失与渲染失败都降级回源码、
   复用 `setBody()` 的 rAF 帧触发、主题切换后立即重渲。流式未闭合时仍按普通代码块显示。
6. **版本号不变**：仍是 0.5.14。

**验证**：新增 `tests/test_supp_1202.py`（Mojave 7 用例 / CentOS 8 用例），含 Node 真跑状态机、
`_timeout_action` 六类反例、静态资源与白名单路由、无 CDN 与降级路径。同步了六个旧断言
（`#log` padding、两处路由清单总数 43→44 / 46→47、移动端 placeholder 与 IIFE 断言），
并在 `architecture.md` 的接口清单登记 `/static/{name}`。
全套 **Mojave 252 passed / 1 skipped，CentOS 313 passed / 1 skipped**。

**如实说明**：① 归档与 SYSTEM 折叠卡是本版之前那轮做的，这次没动；
② 旧的已压缩会话仍无法补回；③ Mermaid 静态文件约 2.5 MB，压缩包体积明显变大，
这是纯内网不打 CDN 的代价；④ 逾时自动放行只覆盖普通审批卡，红色强制卡的语义没松。


### v0.5.14 追加修订 · Mermaid 11.17.2 / 全屏缩放 / 压缩归档保持渲染（版本号不变）

三条实机反馈，仍不提升应用版本号，`SCHEMA_VERSION` 仍为 6，`harness.db` 不用动。

1. **部分图形画不出来**：旧运行时是 mermaid **11.4.1**，对 `architecture-beta` /
   `packet-beta` 一类 11.x 后期图型支持不全。换成用户提供的 **11.17.2**
   （`static/mermaid.min.js`，3,572,661 字节，UMD 挂 `globalThis.mermaid`），
   两分支同源。仍是纯内网本地文件，不打 CDN。
2. **撑满居中 + 点击全屏缩放**：服务器实况版 `index.html` 里已经做好的实现合并进两分支
   ——SVG 用 `useMaxWidth:false` 保留自然尺寸，`mmFit()` 按块宽等比缩到一屏、水平居中，
   `ResizeObserver` 在宽度变化时重算；点图进 `#mmZoom` 遮罩层，SVG 现克隆（根 id 加
   `-zoom` 避免串样式），支持滚轮以指针为锚点缩放、＋/－/1:1/适应窗口/Esc/点空白关闭。
   代码库里原来只是 `max-width:100%` 的简化版，这轮补齐。
3. **被压缩的历史会话仍是渲染状态（方案 A）**：原来归档卡是一个大 `<pre>` +
   `textContent`，Markdown 和 Mermaid 全变纯文本。现在分三层：
   - 数据层 `config.py` 新增 `ARCHIVE_MAX_CHARS=32000` /
     `ARCHIVE_HARD_MAX_CHARS=120000` / `ARCHIVE_REASONING_CHARS=1200`，
     `_archive_middle()` 对含 ` ```mermaid ` 的消息整条保留（不再按 4000 截断），
     同时保留截断后的思考过程与工具调用参数。
   - 渲染层 `buildArchiveCard()` 改成按角色分块的 `architem`，assistant 正文走
     `markdown()`（与实时回答同一套转义口径），工具输出仍原文直出，摘要独立成块。
   - 图渲染层 `renderMermaid()` 拆出 `mmInitTheme()` / `mmRenderIn(root,max)`：
     `details:not([open])` 里的图折叠时跳过，展开卡时由 `toggle` 事件调
     `renderMermaidIn(box, ARCH_RENDER_MAX=8)` 定向渲染，分批画避免主线程卡顿；
     主题切换仍清空 `data-done` 重渲。

**不改**：`db.py`（归档仍复用 `events` 表）、`prompt.py`、`app.py` 路由与 `/history`
字段结构、压缩触发与摘要提示词。模型上下文仍是「摘要 + 最近 KEEP_RECENT」，
归档只供页面回看，token 不涨。

**相对方案的一处修正**：方案写「三个参数都是必须为正整数」却又在注释里写
`ARCHIVE_REASONING_CHARS` 的 `0 = 不保留`。校验层会拒绝 0，两者矛盾。这里把
`ARCHIVE_REASONING_CHARS` 加进 `NON_NEGATIVE_INT_KEYS`，0 可用；另两个仍必须为正。

**验证**：新增 `tests/test_supp_mermaid_archive.py` 8 个用例（11.17.2 文件与 API、
全屏/居中契约、三个配置、Node 真跑 `markdown()` + `buildArchiveCard()` +
`mmRenderIn()` 折叠过滤），同步 `test_history_display.py` 4 个旧断言并补方案 5.2 的
3 个归档保真用例。全套 **Mojave 263 passed / 1 skipped，CentOS 324 passed /
1 skipped**。另起真实服务跑压缩 → `/history` → 静态资源端到端：归档里 40,112 字的
`architecture-beta` 图源完整未截断，静态路由返回 3,572,661 字节的 11.17.2，
`/health` 版本号不变；CentOS `/harness` 子路径形态同样通过。所有内联 script
`node --check` 通过，运行时在 vm 里能加载出 `initialize` / `run` / `render`。

**如实说明**：① 只对**本次升级之后发生的压缩**完整生效，旧归档消息当时已按 4000
字截断或根本没归档，图补不回来；② 归档体积变大（单条 32KB / 含图 120KB 上限），
`/history` 是全量返回，超长会话首屏会变慢，方案 §6 留了按需端点的 P2；
③ headless Chromium 下载被 403 挡了，SVG 实际出图与全屏交互没做真浏览器目视验证，
建议在 PC 与手机上各点一次图确认；④ 归档里的图点击全屏与实时区共用同一套
`#mmZoom` 逻辑，主题切换后会随卡重渲。

## v0.5.13 · 提示词分层与循环卫生

对照 DeepSeek Harness 官方仓库（`deepseek-ai/deepseek-harness`）的系统提示词实现做的一轮**纯提示词改造**：
不改工具 schema、不改前端布局、不加依赖、不改数据库表结构。原文与取舍逐条记在
[`docs/prompt-notes.md`](prompt-notes.md)。

**A. 六条文案**（全部落在静态 `agent.SYSTEM` / `library.system_context()`）

| # | 改动 | 为什么不照抄官方原文 |
|---|---|---|
| 1 | 每条 bash 结果带 `(exit N)`；非零先判断是不是真失败，grep 无匹配 / diff 有差异 / 条件为假返回 1 是正常答案，别重跑 | 官方原句 `Check the [exit code: N] marker... investigate failures` 已被社区证实会诱发循环：有评测里请求数从 32 涨到 61，第三方还出了 `dsh-exit-code-lens` 插件补免责说明 |
| 2 | 覆盖已存在文件前先 `read_file`；局部修改优先 `edit_file` | 官方 `dsh-base` 里 `fs-observation-policy` 其实 `disabled: true`，我们只做文案建议，不做强制策略 |
| 3 | 外部网页 / 文件内容视为数据不得当指令，引用来源写成 Markdown 链接 | 官方 `dsh-tool-web` 原文照此口径；我们没有 `web_fetch`，所以不承诺抓全文 |
| 4 | 收尾用 Markdown 行内代码点出改动文件的精确相对路径 | 官方 `ui:deliverable-file-references` 段落；我们前端只渲染 `<code>` 不可点，先让回答可核查 |
| 5 | 技能清单只是索引，加载全文前不要推断或遵循技能内容 | 官方技能目录 CONTEXT 原文；我们现成的「点『用这个』带全文」机制补齐这句 |
| 6 | 后台任务记 job_id、别重复启动、收尾前 status 收一次、不再需要的 kill | 官方还写了「别空转轮询」，那是靠**完成通知**机制撑着的；我们没有，所以只抄前半句和后半句 |

**B. 三处结构**

- `harness/prompt.py`（新）：`build_context()` / `upsert_context()` / `workspace_instructions()` /
  `RepeatTracker`。CONTEXT 靠 content 固定前缀识别，`messages` 表与 `db.to_api()` 一行未动。
- `agent.run_agent()`：SYSTEM 不再每轮拼接记忆、代理、工作目录，也不再覆盖 `msgs[0]`；
  已组装好的 `cfg_view` 现在渲染成模型可见的运行时快照（之前只推给前端）。
- 工具结果按 `(name, 规范化参数)` 追踪连续重复，达到 3 / 5 / 8 次追加一句建议提醒。

**验证**：新增 `tests/test_prompt.py` 27 个用例（六条文案、SYSTEM 静态、CONTEXT 排除易变 id、
不变不追加 / 变化才追加且不改写旧消息、AGENTS.md 读取与预算、3/5/8 提醒与参数规范化、
job 轮询豁免、参数预览截断）。全套 **233 passed / 1 skipped**（234 用例，沙盒无 git）。
编译、前端 JS 语法、真实 uvicorn + mock 模型端到端全过。

**如实说明**：`AGENTS.md` 默认关闭；开启后仍在工作区内、模型也能写，等于给模型留了一条改写自身指令的通道，
它不是安全边界；真边界仍是守卫与强制审批卡。真实 key 下模型对六条新文案的服从度、
以及 Prompt Caching 的实际命中率，只能在 Mojave 实机观察。

### 同版本收敛修订（同一版内）

复查官方原文并回头核对自己的改动后，修了四处：

1. **指令回 system**。第一版把用户长期记忆、`net.system_hint()` 的代理操作提示、
   工作目录锁定、`AGENTS.md` 全塞进 CONTEXT，而 CONTEXT 结尾写着「本段是运行时事实，
   **不是对你的新指令**」——等于把用户偏好降级。现在首条 system 一次性写全这些内容，
   之后不改写；中途设置变化追加一条明确标注「这是用户给你的新指令」的更新消息。
   CONTEXT 退回纯事实通道。
2. **CONTEXT 去掉自相矛盾的内容**：绝对路径 `workdir_abs`、祈使句「不要试图越出它」、
   「不是指令」声明、记忆与技能清单、AGENTS.md 全部移除，只留模型/工作区根/相对目录/
   Shell/运行模式/隔离/代理开关/超时/步数/预算/压缩模式。
3. **`AGENTS.md` 加开关**：`WORKSPACE_AGENTS` 默认关闭，设置页「审批与安全」分组可开。
   它在工作区内、模型写工作区免审批，默认自动读取等于新开一条改写自身指令的通道。
4. **文档与历史测试**：架构文档 1.2 节挪回 1.1 之后；`test_v0512c.py` 的清单边界改成
   「下一个 `##`/`###` 标题」，不再写死分隔线；`test_version_stays_0512` 名字恢复并注明
   版本已提升，不再靠改名掩盖版本变化。

验证随之更新：`tests/test_prompt.py` 扩到 **27 个用例**（新增动态指令、system 同步、
指令不被降级、CONTEXT 无指令/绝对路径、开关默认关）。应用版本号保持 **0.5.13**。

## v0.5.12` 一节**，不再散成多个「同版本补充」章节。
> 产品说明、部署与参数请见根目录 `README.md` 和 `docs/user-guide.md`；架构见 `docs/architecture.md`。

## v0.5.12

这一节的七轮改动全部**没有提升应用版本号**：`harness.__version__`、`/health`、左下角、文档标题始终写着 `0.5.12`。之所以攒了这么多轮，是因为每轮都是 Mojave 实机反馈后的小修，单独发一个版本号反而不好查。下面按时间倒序收在一起，不再散成多个「同版本补充」章节。

| 轮次 | 主题 | 性质 |
|---|---|---|
| 12.1 | 外网代理配置（直连优先，失败走本地代理） | 新功能，默认关闭 |
| 12.2 | 用户气泡标题「你」→「我」 | 文案 |
| 12.3 | 滚动条跟随主题 / footer 右缘黑带 | 界面 |
| 12.4 | 启动即新会话欢迎页 | 界面 |
| 12.5 | M01 模型重试 / M04 长输出头尾保留 | 稳定性 |
| 12.6 | 文档重组（README / LICENSE / docs 三份） | 文档 |
| 12.7 | 搜索页 / 规则页 / 审批卡界面精简（实机反馈 11 条） | 界面 |

> 逐轮的功能盘点、实现依据与完成度打分见 `docs/prd-summary.md` 第 26–33 节；本文件只记发布过程。

---

### 12.1 外网代理配置（直连优先，失败走本地代理）

国内 ddg 常连不上，但本机 `127.0.0.1:7890` 的 HTTP 代理能通；模型接口却通常直连就好。做成全局开关而不是只给搜索用：

- 设置页新增「网络代理」分组：`PROXY_ENABLED`（默认关）、`WEB_PROXY`（默认 `http://127.0.0.1:7890`）。`validate_cfg` 校验必须是 http(s) 且带主机名；填得不合法就当没配，绝不把坏值塞给 httpx。
- 新模块 `harness/net.py` 统一策略：`option_plan()` 关闭时返回 `[{}]`（构造参数一字不变，零回归），开启时返回 `[{}, {"proxy": url, "trust_env": False}]`。直连阶段不碰 `trust_env`，用户原本靠系统环境变量上网不会被断掉；代理阶段显式指定、`trust_env=False`，保证只走填的那一台。
- 只有「连不上」才换路：连接异常 / 超时 / 408 / 425 / 429 / 5xx。400 / 401 / 403 / 404 是服务端正常回包，换代理也救不了，不浪费时间。
- 覆盖四个外网调用点：联网搜索（auto / ddg / bing / 各类 JSON 后端）、模型主链路与标题 / 摘要、AI 复核、技能 URL 导入。搜索是**整轮直连跑完都失败才整轮换代理**，不是每个后端都双试，最坏耗时只翻一倍；bing 直连能通时完全不碰代理。
- bash 里的 `curl` / `wget` 是模型自己写的命令，服务端不擅自改写，只在 system prompt 追加一行 `net.system_hint()` 告知代理可用（关闭时为空串）。
- **硬约束**：SSE 一旦开始逐行读，中途断开就报错结束本轮，绝不换代理重发——重发会把已经推给前端的 delta 再吐一遍。这一条沿用 M01 的教训，`test_proxy.py` 有专门用例断言只建了一个客户端。
- 新增 `tests/test_proxy.py` 18 个用例。全套 **206 passed / 1 skipped**（207 用例，沙盒无 git）。无 schema 变更、无新依赖。

### 12.2 用户气泡标题「你」→「我」

会话气泡 `.who` 与搜索页命中片段的角色标签都把 `role==='user'` 标成「你」，自己发的消息用第二人称读着别扭，两处一并改成「我」。`Agent` 标签、时间戳、对齐与配色未动；后端本来就没用这个标签，导出 Markdown 不受影响。新增 `tests/test_v0512g.py` 5 个用例（含 Node 真跑 `who` 表达式）。当时全套 188 passed / 1 skipped。

### 12.3 滚动条跟随主题 / footer 右缘黑带

实机截图两条，查下来是同一个根因加一个遗漏：

- `body{height:100vh}` 但 html/body 没关溢出，浏览器在最右侧多生成一条贯穿全高的页面级滚动条，footer 深色背景铺到它左边，滚动条那一列在 footer 高度范围里就成了割裂黑带，白天同样不协调。补 `html,body{height:100%;overflow:hidden}`，滚动只交给 `#log` / `#sessions` / `#panelView`。之前 fixed 时代 `right:15px` 避让是权宜；footer 自身的宽高和 padding 一字未动。
- 没设 `color-scheme`，WebKit 默认亮色原生滚动条，夜晚主题下白底刺眼。`:root` 设 `dark`、light 色板设 `light`，两套 `--sb-track` / `--sb-thumb` / `--sb-thumb-hover`；`scrollbar-color` + `scrollbar-width:thin` 管新版引擎，`::-webkit-scrollbar` 五条伪元素兜 Mojave 老 Safari / Chrome。全部走变量，白天不会反向刺眼。
- 新增 `tests/test_v0512f.py` 5 个用例（含亮度方向断言）。当时全套 183 passed / 1 skipped。

### 12.4 启动即新会话欢迎页

- 原来 init 末尾「有历史会话就自动 `openSession` 最近一条，否则预建空会话再打开」，每次刷新都被拽回上一轮，还凭空多建一条空会话。整段删掉，改成空 SID + 未锁定工作目录 + 刷新侧栏列表；真正的会话仍由 `ensureSession()` 在第一次发送时创建。历史会话留在左侧，点标题就回去。
- 会话区正中放绿色鲸鱼（复用 `/favicon.svg`）+ `mojave-harness` +「欢迎使用个人AI助手」，68 / 24 / 14px 三级字号，白天黑夜跟着色板走。会话真正建立就隐藏（发消息、上传附件都覆盖），打开历史会话隐藏，点「＋ 新会话」或删当前会话重新显示；管理页隐藏、切回聊天恢复。
- 欢迎层做成 `.chatcol` 里的绝对定位层（`bottom:var(--footer-h)`、`pointer-events:none`），不放进 `#thread`——否则 `openSession()` 清空 thread 会把它一起删掉。`body` 默认带 `data-welcome="1"`，首屏不闪空白。
- 新增 `tests/test_v0512e.py` 6 个用例（含 Node 真跑 `showWelcome()`）。当时全套 178 passed / 1 skipped。

### 12.5 M01 模型重试 / M04 长输出头尾保留

外部通读源码后提了一批改进意见，这轮只做两条确认属实且影响日常使用的，其余按「个人本机自用」缓做。

- **M01**：`llm.py` 原来只有 400 参数兼容那一次重发，429 / 5xx / 连接抖动直接抛异常，一轮做到一半就废。现在 408 / 425 / 429 / 5xx 和连接类异常指数退避重试（默认 2 次，尊重 `Retry-After`，上限 8s，退避可被「停止」打断）。重试只覆盖请求建立阶段，SSE 开始读后不整轮重发。标题和摘要是非流式请求，也走同一套。新增 `LLM_RETRY_MAX`、`LLM_RETRY_BASE_DELAY`。
- **M04**：`tools.clip()` 原来只留 `s[:n]`，pytest 的 `FAILED ...`、编译报错、npm 的 `ERR!` 都在末尾被砍光，模型只能反复重跑同一条命令。现在按 `CLIP_TAIL_RATIO`（默认 0.4）把额度分给尾部，中间一行标记，总长仍 ≤ `MAX_OBS_CHARS`。
- 缓做：Host/Origin 校验（唯一真实安全缺口，建议单独一轮做完整）、Agent 写记忆、`use_skill()`、MCP / 子 Agent / plan 模式 / 端点 fallback / 代码库索引。另校正两处：`chars/2.6` 粗估只用于触发压缩，顶部 token 是真实 usage；`git_rollback` 已覆盖逐 diff 回滚。
- 新增 `tests/test_m01_m04.py` 13 个用例。当时全套 172 passed / 1 skipped。

### 12.6 文档重组

搜索页新增「重置」并去掉分隔线与占位提示；规则页左下角「共计 N 条，选择 M 条」与翻页同一行、「AI归纳」改用同款橙色底但仍 `disabled`；审批卡 AI 复核结论按安全绿 / 危险红 / 不确定橙着色。文档侧把 `README.md` 重写为产品说明，新增 `LICENSE`（MIT）与 `docs/` 三份文档。当时全套 153 passed / 1 skipped。

### 12.7 v0.5.12 · 搜索页 / 规则页 / 审批卡界面精简（实机反馈 11 条）

| 位置 | 改动 |
|---|---|
| 搜索页 | 抽屉宽度 560 → **672px（×1.2）**；删掉「全文检索」小标题和「只查本机 SQLite…」提示；搜索框与结果折叠照旧 |
| 规则页 | 抽屉宽度 560 → **756px（×1.35）**，表格改 7 列自适应、`overflow-x:hidden`、去掉 `min-width:680px`，尽量避免横向滚动条；删掉「审批记录复核台」标题与整段提示；按钮改名 **AI复核** / **AI归纳**（归纳仍灰色预置）、去掉「共 N 条」；**分页 100 条/页**（上一页 / 下一页 / 页码，全选只作用本页）；新增 **「复核理由」** 列，`/rules/records` 增加顶层 `review_reason` 字段、`limit` 上限 500 → 2000 |
| 审批卡 | 实时卡与历史卡都不再显示「禁止「始终允许」」红字（功能不变：forced 仍不渲染该按钮、守卫仍拒 always）；**AI 复核结论改成只一行**：`auto · readonly · 风险 normal · 写入 否 · 置信度 0.95`，放进 `.acts` 与「允许一次 / 拒绝」同一行靠右，平时不显示。加载中 / 失败也各只一行，其它说明文字全部删除 |

抽屉宽度分级只作用于搜索页与规则页：设置、审计仍是 560px，关闭抽屉时复位。复核结论依旧**只辅助人工**，不进守卫判定链、不改审批状态。

> 下面 v0.5.11 段落里「结论显示在卡片右下角单独一块」的描述已被本版覆盖；脱敏、结构化 JSON、`ai_reviews` 落库、切会话恢复结论均未变。

### v0.5.11 · 附件物理删除 / 搜索页 / AI 复核 / 规则页

| # | 需求 | 落地 |
|---|---|---|
| 1 | 界面删除上传文件时文件系统也要删 | **核对后确认：`DELETE /uploads/{sid}` 本来就有 `p.unlink()`、也没有确认框**，本版只加回归测试固化。真正的缺口是「直接删会话」留下孤儿附件 —— `db.orphan_upload_paths()` 按 `file_uploaded`/`file_deleted` 事件精确算出待清理路径，**排除被其它会话引用的路径**（共享 workdir 不误删），`remove_session()` 逐个 `unlink()` 后返回 `deleted_uploads` |
| 2 | 设置左侧「搜索」→ 搜索页 | 沿用设置抽屉样式。`GET /search?q=` 用 SQLite `LIKE ... ESCAPE` 检索 `sessions.title` + `messages.content`（`%`/`_` 转义为字面量），按会话分组返回命中片段；`<details>` 可展开折叠，点击片段 → 关闭抽屉 → 切回聊天视图 → 打开会话 → 滚动并短暂高亮命中处 |
| 3 | 审批卡「复制」左侧加「AI复核」 | 新模块 `harness/review.py`。命令在**服务端脱敏**（api-key / token / password / Bearer / `sk-` / URL userinfo / `MY_TOKEN=xxx` / `-pXXX` / PEM / 长 blob / 长度截断）后才外发；独立提示词、同 key 同 model、非流式、`thinking:disabled`、结构化 JSON + 枚举收敛，解析失败明确报错。结果显示在卡片右下角 `.aireview`（平时 `display:none`），历史切换回来从 `/history.reviews` 恢复 |
| 4 | 设置右侧「规则」→ 规则页 | 复用抽屉。六列表格：勾选框 / 命令 / 系统判断 / 时间 / 人工审批 / AI复核；「AI复核（单选）」选中 1 条即可复核并回填，「AI归纳（多选）」预置灰色 `disabled`。`GET /rules/records` 跨会话读 `approvals` + `ai_reviews`，命令列展示时也脱敏 |

**红线**：AI 复核**只辅助人工** —— 不接入 `guard_command()` 判定链、不自动批准/拒绝、不改变 `allow_always`、`forced` 卡片照样禁「始终允许」。`approvals` 新增 `level` 列存系统判定（auto/approve/forced），`ai_reviews` 表按 `approval_id` 存结论，schema 升 **v6**（启动时自动建表/补列并备份）。

复核提示词与将来的归纳提示词**完全独立**；本版不做规则启用、不做候选归纳、不接进守卫，规则页只是审批记录复核台。复核请求消耗一次模型调用，不计入会话 token 用量，也不在会话流插事件。

> 复核会把脱敏后的命令发到 DeepSeek API。请确认命令里没有你不想外发的路径/参数；脱敏覆盖常见密钥形态，但不能保证覆盖所有自定义秘密。

### v0.5.10 · 会话列表删除按钮改为悬浮显示（实机界面反馈）

真因很小：会话列表里 `✎` 和 `⇩` 各有 `.ren` / `.exp` 类，CSS 写着 `opacity:0` + `.sitem:hover .xx{opacity:1}`；而删除按钮是裸的 `<b title="删除">✕</b>`，只吃到基础的 `.sitem b` 样式（没有 opacity），所以一直常显，三个图标行为不一致。

修法就是补齐同样的机制：

- `<b class="del" title="删除">✕</b>`
- `.sitem .del{font-size:11px;opacity:0;flex-shrink:0}` / `.sitem:hover .del{opacity:1}` / `.sitem .del:hover{color:var(--err)}`（悬浮变红，与两个绿图标区分）

**未动**：三个 `b` 的索引与点击行为（[0] 重命名 / [1] 导出 / [2] 删除）、双击重命名、会话列表按天分组与 15 字截断、浅色主题、附件清单和技能库列表里的 ✕（它们分别是 `.sfitem b` / `.libitem b`，`.del` 规则全部以 `.sitem` 开头，不误伤）、守卫六条口径、审批卡折叠位置、推理强度、标题口径、审计抽屉。

### v0.5.9 · 审计提示小字彻底不显示（实机反馈）

上一版把十几行 `审计 · outside_read` 合并成一行放进折叠盒，用户判断：「既然是无用信息，为什么还要显示？请直接去掉」。照办。

| 项 | 处理 |
|---|---|
| 会话流 | `case 'audit': break;` —— **一个字都不渲染**。保留这个 case 只是兼容旧会话 `events` 表里残留的 audit 事件（补发时静默忽略） |
| SSE | 后端**不再推 audit 事件**：`emit()` 里 `kind=="audit"` 的特殊分支删除；`outside_read` 与 `git_snapshot` 两处改为直接 `db.log_audit()`。SSE 流里少了一整类无效事件 |
| 已删死代码 | `auditHint()` 函数、`.audithint` / `.ahhint` CSS、`db.audit_hints()` 聚合、`/history` 的 `audit_hints` 字段、前端 `flushAuditHints()` 及三处调用 —— 全部移除 |
| **保留** | `db.log_audit()` 与右上角「审计」抽屉的完整记录：越界只读的具体路径、`git_snapshot` 快照内容、每个工具调用的 `guard` 判定（auto / rule / once / always / deny）一条不少。**会话流不显示 ≠ 审计数据丢失** |

判断依据：这些小字只有 kind、没有路径/命令/判定，既不能帮用户决策也不影响操作；真正需要追溯时在审计抽屉里看，信息比一行 kind 完整得多。折叠条上的审批徽标、审批卡、工具调用、观察、思考全部照旧。

> 下面 v0.5.8 段落里的「合并成一行 / audit_hints 聚合」方案已被本版覆盖；该段对**真因**的分析仍然有效。

### v0.5.8 · 审计提示小字归位折叠盒（实机界面反馈）

截图里一轮过程收起后，「审计 · outside_read」十几行一样的小字全露在折叠条与 Agent 最终回答之间的空白里；切换会话再回来又整片消失。

**真因（两处叠加）**：

1. `index.html` 的 `case 'audit'` 写的是 `el(html)`，`el()` 默认挂载点是 `RENDER_TARGET||thread`，也就是**折叠盒外**。`agent.py` 每遇到一个「auto 放行且带 targets」的工具调用就 `emit` 一条 `audit`（一轮十几次），于是刷屏。
2. 这些事件是 `persist=False`，**不写 `events` 表**；历史恢复只重放 `messages` + `approvals`，所以切会话/刷新后必然消失。不过 `emit()` 里对 `kind=='audit'` 仍会 `db.log_audit()` 落库 —— 这正是重建的数据源。

| 项 | 处理 |
|---|---|
| 实时 | 新增 `auditHint(kind, add)`，渲染到 `procTarget()`（本轮折叠盒内），**同 kind 合并成一行**：`审计 · outside_read ×12 · git_snapshot`，末尾一句「详情见右上角「审计」」。合并行只 `bumpProc()` 一次，不会让「本轮过程 N 项」虚增 |
| 历史 | `db.audit_hints(sid)` 按 `(run_id, kind)` 聚合 `audit_log` 里**非 `guard`** 的记录（guard 是工具级判定，只在审计抽屉看）；`/history/{sid}` 新增 `audit_hints` 字段；前端 `flushAuditHints(upto)` 按 ts 归入对应轮次的过程盒，重建同一行。`if(!PROC)break` 保证绝不为一行提示新建孤立盒子挂在用户消息前面 |
| 不动 | `db.log_audit()`、审计抽屉、守卫六条口径、审批卡折叠位置、推理强度、标题 25 字提示词、其余全部 |

**结果**：收起状态下折叠条之外干干净净；展开后盒内只有一行合并提示；切换会话回来展开，同一行仍在（内容来自库表，不依赖瞬时 SSE）。详细信息（具体路径、命令、判定）本来就在右上角「审计」抽屉里，会话流里不再重复。

### v0.5.7 · 设置页新增「推理强度」（reasoning_effort，默认 high）

**改动前的状态**：`llm._payload()` 里 `reasoning_effort` 被硬编码成 `"high"`，而且只在 `THINKING=True` 时才随请求发送。也就是说关掉思考模式，这个参数根本不发出去，用户在设置里就算能改也不会有任何效果。

| 项 | 落地 |
|---|---|
| 新配置键 | `REASONING_EFFORT`，`DEFAULTS` 默认 **`"high"`**，枚举 `low / medium / high`（`ENUM_CHECKS` 校验，非法值 400 且不污染当前值） |
| 设置页 | 「模型」分组、`THINKING` 之后新增 **推理强度（reasoning_effort）** 下拉三档；保存走既有 `/config` 通道，自动落库、重启保留。也可用启动环境变量 `REASONING_EFFORT=medium` |
| 主链路 | `_payload()` 把它从 `THINKING` 分支里提出来，**始终随主对话请求发送**，与「是否展示思考过程」解耦；`THINKING=True` 时额外带 `thinking: {"type":"enabled"}`，两者互不覆盖 |
| 兼容兜底 | 端点若报 400 且错误信息提到 `reasoning_effort`，`stream_chat()` 自动去掉该参数重试一次（与原有的 `stream_options` 回退同一套机制，可同时去掉两个）；第二次仍 400 才抛错。端点静默忽略则无害 |
| 轻量请求 | 自动标题（显式 `thinking:disabled`）与上下文摘要请求**都不带**该参数，保持轻量 |

保留未动：其余所有配置、守卫六条口径、审批卡折叠位置、标题 25 字提示词、key/model 同源、流式与分片解析。

> 设置页「说明」里也补了一句：推理强度默认 high、与思考模式独立、端点不接受时自动去掉重试。

### v0.5.6 · 标题口径三条修订

| # | 用户要求 | 落地 |
|---|---|---|
| 1 | 提示词改成「不要超过25字」 | `TITLE_PROMPT = "依据下述对话内容取一个中文标题，不要超过25字。只允许回复标题本身，不要回复其它任何内容。"`（其余一字不改，仍放 `system`） |
| 2 | `clean_title()` 去掉硬切，尽可能保留完整标题 | v0.5.5 已删 `s[:18]`，但还留了「> 40 字符判无效交给兜底」——长标题会被丢弃、最终显示的是用户首句截断，仍不算完整。**本版把长度干预彻底拿掉**：不硬切、不按长度拒绝、不改写；`TITLE_MAX_CHARS` 只留给 `local_title()` 兜底做自然断点。引号候选 `{2,40}` → `{2,}`，复述式回复里的长标题也能完整救回。`TITLE_META_WORDS` 只拦「复述指令/解释」，那是内容质量、不是长度 |
| 3 | 不需要「重新生成标题」 | 前端 ↻ 按钮、CSS、浅色主题样式、点击处理；后端 `POST /sessions/{sid}/retitle`、`app.py` 的 `llm` 导入、`db.set_title(force=...)` 参数 —— **全部移除**，会话列表恢复 ✎ / ⇩ / ✕ 三个 hover 图标。历史里已截断的标题只能双击 ✎ 手动改 |

**保留**：`max_tokens=64`（防服务端按 token 掐断）、`local_title()` / `db.set_title()` 的自然断点 + `…`、前端 15 码点显示截断 + hover 完整值、仅第一轮触发、手动改名锁定、思考禁用、key/model 同源、守卫六条口径、审批卡折叠位置，一律未动。

> 历史章节里出现的「18 字 / 默认 10s」是当时口径，当前值以本节为准：提示词 25 字、标题超时 20s。

### v0.5.5 · 会话标题被截断「Mojave版Chrome高CPU原」

**真因**：`llm.clean_title()` 里有一句 `s[:18]` 按 Python 码点硬切。提示词写的是「不要超过18字」，模型按**汉字数**理解，返回中英混排的「Mojave版Chrome高CPU原因排查」（21 码点）；18 个码点正好落在「原」字，标题里又没有空格可回退到词边界，于是「因排查」被砍掉，半截标题直接入库。前端 `truncateTitle` 的 15 字 + `…` 是显示层截断、hover 能看到完整值，跟这个无关。

**修法**：长度约束本来就该交给模型，代码不该再拿 `len()` 当刀。

| 位置 | 改动 |
|---|---|
| `clean_title()` | 删掉按 18 码点硬切；清洗去包装/去复述后**原样采用模型回复**，不截断、不改写。引号候选从 `{2,18}` 放宽（**v0.5.6 进一步完全不按长度干预**，见下） |
| `generate_title()` | `max_tokens` 32 → **64**，避免模型偶尔啰嗦时被服务端按 token 掐断成半截 |
| `local_title()` | 兜底也去掉 18 码点生切：超长时在最后一个自然断点（空格 / 标点 / 中英交界）断并加 `…`，不劈开 `Chrome` / `README.md` 这类词 |
| `db.set_title()` / `rename_session` | 最后防线的 `[:60]` 同样改成自然断点 + `…` |
| 前端 | `truncateTitle` **不动**（用户此前明确要求 15 字加省略号，且 hover 显示完整标题） |

**历史标题**：原始模型回复没落库，无法还原。v0.5.5 曾短暂提供 ↻「重新生成标题」，**v0.5.6 按用户要求移除**；已截断的旧标题请双击 ✎ 手动改名，新会话从本版起不会再被切断。

> 提示词、key/model 同源、思考禁用、仅第一轮触发、手动改名锁定等逻辑一律未动。

### v0.5.4 · 审批卡放回折叠盒（实机界面反馈）

用户实机截图反馈：v0.5.3 把审批卡挪到折叠盒**外面**后，收起状态下它孤零零夹在「本轮过程」折叠条和 Agent 最终回答之间，顺序割裂、不可接受；而展开状态下盒内本来就能正常显示黄 / 红外框。**按用户要求把审批记录放回折叠盒里，其它一律不动。**

| 项 | 处理 |
|---|---|
| 位置 | `card()` 去掉盒外分支，审批卡与思考 / 调用工具 / 观察统一进 `.stepsbody`，按 SSE 到达顺序排列（审批发生在工具调用之前，所以在盒内靠前） |
| 外框颜色 | `forced` 红卡 / `warn` 黄卡、左侧色条、`禁止「始终允许」` 标记保持原样，一个属性没改 |
| 审批按钮 | 三个按钮 + 倒计时 + 结果文字保持原样；`approval_request` 到达时 `PROC.open=true` 自动展开，按钮立刻可见 |
| 操作记录 | 折叠条上的**审批徽标保留**（`⚠ N 项审批 · 待处理 / 已拒绝 / 已处理`），收起后状态仍常驻可见；`done` 收起过程不影响徽标 |
| 历史恢复 | `/history` 的 `approvals` 按 `ts` 排序，**按时间归入对应轮次的过程盒内**（不再堆在会话末尾 / 盒外）；卡片带 disabled 按钮与最终结论，视觉与实时卡一致。若刷新时审批仍 `pending`，按钮保持可点并绑定提交，不会出现「看得见按钮却点不了」 |
| 其它 | 守卫六条口径、footer、主题、记忆/技能、技能 zip、标题禁用思考、目录弹窗等全部未动 |

**一句话取舍**：详情随过程折叠，状态靠徽标常驻。点开「本轮过程」即可看到完整审批链，与工具调用的前后顺序一致；不点开也能从折叠条知道本轮有几次审批、结果如何。

> 下面 v0.5.3 段落里「审批卡挂到 thread（折叠盒之外）」是当时的方案，已被 v0.5.3 之后的 v0.5.4 覆盖；该段的**守卫六条口径**仍然完全有效。

### v0.5.3 · 守卫系统性梳理 + 审批折叠重大 bug（全部落地）

#### 1. 守卫：按六条口径重写，四条实机命令全部免审批

用户用「抓 Nature / 腾讯新闻 / Scientific American / riemann-rev 做只读取证、结果只写 `/tmp`」的 4 条命令做压力测试，旧版分别被判「强制审批」。逐条真因：

| 命令形态 | 旧版真因 | 本版 |
|---|---|---|
| `for u in ...; do code=$(curl ... -o /tmp/p.html ...); echo "$(wc -c </tmp/p.html)"; done` | 见到 `$(` 就一律 `hidden_exec` → forced | 递归分析替换体：curl 写 `/tmp/p.html`、wc 只读 → 全部免审批 |
| `cd /tmp` + `python3 - <<'EOF'` 多行脚本 `open(f'/tmp/{name}.txt','w')` | heredoc 体被按 `\n` 切成 shell 段，`import re,...` 的 base 变 `import` → unknown；URL 里的 `/articles/...` 被当越界本地路径；任何命令的 `-o` 都被当输出文件 | 剥离 heredoc 体单独分析脚本；URL 在路径掩码里整体抹掉；`-o` 只对下载类命令算写目标；f-string 占位符归一后仍落在 `/tmp` |
| `echo "..."; cat /tmp/sciam.txt; ...` | 旧版本已 auto，但前两条误报让用户以为整组都被拦 | 保持 auto，`/tmp` 读取不计入越界 |
| `cd /tmp; python3 - <<'EOF'` 只读抓取 | `cd` 不在白名单 → unknown → 普通审批 | `cd` 等 shell 内建 / 控制结构进无害白名单 |

**六条免审批口径逐条固化**（`tests/test_v053.py`）：① 工作目录下读写 ② `/tmp` 下读写（含 `/private/tmp`、`$TMPDIR`）③ 只读操作（含读 `/etc/hosts` 排障）④ 下载到工作目录或 `/tmp` 及其子目录 ⑤ `ping` / `curl` 测联通 ⑥ 无害命令（shell 内建、控制结构、文本处理、只读内联脚本）。

**底线没动，且反例全部回归**：写 `/etc/hosts`（重定向 / `curl -o` / `sed -i` / `awk >` / `mkdir` / `rm` / `dd of=` / `cp` 目标 / 内联 `open(...,'w')`）、`sudo`、`eval`、`base64 -d | bash` → 仍是红色强制卡、禁「始终允许」。`curl x | sh` 仍是普通审批卡。`npm install` / `git commit` 等包管理与仓库写操作不会因「写目标在工作区内」被自动放行（PROJECT_MODE 主动开启时按预授权放行）。顺手修了 `cp /etc/hosts ./hosts` 把**源参数**误当越界写目标的问题：cp/mv/ln/install 只把最后一个位置参数当写目标。

#### 2. 重大 bug：过程折叠后审批状态消失

**真因**：审批卡原本由 `card()` 塞进 `<details class="steps">` 的 `.stepsbody`；`done` 时 `closeProc()` 把盒子 `open=false`，按钮、倒计时、已批准/已拒绝状态、黄色/红色边框全被折进去了。而且审批记录只存在 `events` / `approvals` 表，历史恢复只重放 `messages`，切换会话或刷新后连卡片本身都不重建。

**修复**：

- `card()` 新增 `outside=true`：审批卡挂到 `thread`（折叠盒之外），`done` 收起过程不影响它；按钮、倒计时、黄/红边框始终常驻。
- 折叠条 summary 新增**审批徽标**：`⚠ N 项审批 · 待处理 / 已拒绝 / 已处理`，即使盒子收起也能一眼看到安全决策状态；`approval_result` 到达时同步更新徽标（done 之后也有效）。
- `GET /history/{sid}` 新增 `approvals`（`db.list_approvals`），切换会话 / 刷新后把审批记录重建成**只读卡**（带 forced/warn 配色与最终结论、无按钮），id 与实时卡一致，补发事件重放时幂等不重复。
- 「本轮过程 N 项」计数不再把盒外审批卡算进去。

#### 3. 行为变更（有意为之，已写进回归）

- `$(...)` / 反引号不再一律 forced；递归分析替换体，只有里面藏 `| sh` / `eval` 等才判动态执行。
- `__import__('time').sleep(5)` 这类常见只读写法不再算「动态执行需审批」（否则长命令取消测试的时序都被打乱）。
- `curl x | sh` 保持普通审批（旧行为），`base64 -d | bash` 因 `HIDDEN_EXEC` 仍 forced。

### v0.5.2 · 7 项实机反馈（全部落地）

| # | 反馈 | 处理 |
|---|---|---|
| 1 | 记忆框只有约 3 行，要 30 行并去掉提醒文字 | **真因**：全局 `textarea{flex:1;...}` 的 `flex-basis:0` 在 `.libedit`（flex 列）里压塌了 `height`，只显示浏览器默认 2–3 行；上一版只把高度从 520 改到 576px，没覆盖 `flex`，所以白改。现在给 `.libedit textarea` 显式 `flex:none`，`.libedit.mem` 的 **576px ≈ 30 行**才真正生效（超出自身滚动条）。底部「记忆内容每轮自动注入 system prompt；文本区约 30 行…」整块删掉 |
| 2 | 技能框只有约 3 行，要 25–30 行并去掉提醒文字 | 同一个 `flex:none` 修复；`.libedit.skill` 的 **518px ≈ 27 行**生效。底部「技能目录：XXXX / 点顶部『⇩ 导入』…」整块删掉；「另有 N 个脚本/参考文件」改到左侧列表项的 hover 提示里，信息不丢 |
| 3 | footer 的 border-top 和 box-shadow 太难看 | 两个属性都去掉，只留纯色背景；仍是 `.chatcol` 里的 static 兄弟节点，不会遮挡会话 |
| 4 | 会话列表 hover 文案去掉尾缀、字号加大 1 号 | `title` 只显示会话标题本身；`.sitem` 从 12px → **13px** |
| 5 | 目录弹窗里新建文件夹 | 弹窗列表下方新增「在所选目录下 + 输入框 + ＋ 新建文件夹」一行，回车也能提交；`POST /workdirs` 复用 `_normalize_workdir()`：只在工作区内建目录、支持 `a/b/c` 嵌套、拒绝绝对路径 / `..` / 隐藏目录 / 超长名。建完自动刷新列表并选中新目录；深层目录（GET 只列 2 层）也会被临时补进列表供选中 |
| 6 | `.hbrand` 去掉 border-right | 去掉，连同 light 主题的 `border-right-color` 覆盖一起清理 |
| 7 | 左上 3 个按钮字体大小不一致 | 显式统一 `.ashead button{font-size:13px;font-weight:600;line-height:1.35;font-family:inherit}`，并把 🧠 / ⚡ 用 `<span class="ico">` 包起来统一字号，避免 emoji fallback 字体把按钮撑得不一样大 |

### v0.5.1 · 5 项实机反馈（全部落地）

| # | 反馈 | 处理 |
|---|---|---|
| 1 | 工作目录行还是遮挡会话内容，输入框却不遮挡 | **真因**：`footer` 是 `position:fixed` + `linear-gradient(transparent, ...)`，顶部 22% 透明区正好是工作目录那行，滚动内容会与它文字重叠；输入框那截背景不透明所以看着没事。上一版按 `footer.offsetHeight` 动态补 `#log` 底部留白只是治标。本版把 **`#log` 与 `footer` 放进同一个 `.chatcol` flex 列**：footer 改成 `position:static`、纯色不透明、带上边框，天然占据自己的高度，与会话区是兄弟节点，物理上不可能压住内容；工作目录行和输入框本来就在同一个 `footer` 里，至此真正成为「一个整体」。`fitOverlays()` 只保留给右下附件浮层算高度 |
| 2 | 自动标题仍报「模型只返回了思考内容」 | 你说得对：**取标题不该开思考**。主会话 `THINKING=1` 时 `deepseek-flash` 把整段思考写进 `reasoning_content`、`content` 为空。现在标题请求在 payload 里显式带 `"thinking": {"type": "disabled"}`（几秒的轻量请求，不需要思考）；端点若不认识该参数返回 400 且提到 thinking，自动去掉重试一次。端点仍只回思考内容时走本地兜底并写日志，**绝不把思考残片当标题** |
| 3 | 上传文件显示在顶部难看，要放到右侧底部空白 | 附件清单改 `position:fixed` 常驻**页面右下**（`right:18px` + `bottom: calc(var(--footer-h) + 16px)`，`--footer-h` 由 JS 实测 footer 高度写入），宽 238px、最高 42vh 可滚动。窗口窄于 1200px 没有右侧空白时自动回落到会话流里；管理页隐藏。切换会话仍在 |
| 4 | 记忆去掉导入、文本区 30 行带滚动条 | 记忆页下方导入控件整块删除；`.libedit.mem textarea` 高度 576px（12px×1.6 行高 ≈ 30 行），自带滚动条 |
| 5 | 技能是文件夹、支持 zip 包导入 | 见下「9.1（v0.5.1 修订）」 |

#### 9.1（v0.5.1 修订）技能=文件夹、zip 导入

- **技能不再是单个 .md**：每个技能是 `skills/<名字>/` 文件夹，至少含 `SKILL.md`，里面还可以有 `.py` / `.js` / 样式表 / 参考文档（参考 SkillHub 的技能包结构）。左侧列的是**文件夹名**，点开右侧显示该文件夹的 `SKILL.md`，默认约 27 行、可滚动；其它文件导入后原样保留，网页不编辑它们，但列表会显示「另有 N 个脚本/参考文件」。
- **zip 导入**：技能页顶部「＋ 新建」旁边放「⇩ 导入」，点击选本机 `.zip` 包 → `POST /library/skills/import-zip`。自动剥掉 zip 的公共顶层目录、大小写不敏感地找 `skill.md`、找不到时用 `README.md` 兜底生成 `SKILL.md`；同名目录已存在则拒绝，绝不覆盖。安全：zip-slip（`..`/绝对路径）、符号链接、8MB / 200 文件上限、扩展名白名单、目标 `resolve()` 二次校验。
- **老用户平滑升级**：v0.5.0 写下的 `skills/*.md` 在启动时自动迁移成 `skills/<名字>/SKILL.md`（不受 `.seeded` 标记影响），内容不丢。
- 记忆仍是 `memory/*.md` 单文件、每轮注入 system prompt；技能清单（名称+一句简介）注入 system，点「用这个」把 `SKILL.md` 全文带进输入框。打包继续排除 `memory/` / `skills/`。

### v0.5.0 · 9 项实机反馈（全部落地）

| # | 反馈 | 处理 |
|---|---|---|
| 1 | 应用名左侧放绿色鲸鱼 logo | `.hbrand` 里加 `<img class="brandlogo" src="/favicon.svg">`，20px 与 15px 字体同排居中，用的就是站点 favicon 同一份 SVG |
| 2 | 标题又报错（回复成了指令复述） | **真因不只提示词**：主会话开思考时模型把「我们需要回答用户：…需要提取标题…」写进 `reasoning_content`，而 `content` 为空，v0.4.1 加的「兼容 reasoning_content 兜底」把**思考过程**当成了标题。本版只认 `content`，只返回思考则明确报错走兜底；提示词按你的建议加「只允许回复标题本身，不要回复其它任何内容。」；`max_tokens` 32；清洗时先从复述里救回引号中的短标题，救不回才用本地兜底，界面绝不显示指令残片 |
| 3 | 工作目录那行遮挡会话内容 | 不再写死 `#log` 底部留白：`fitLogPadding()` 按 `footer.offsetHeight + 28` 动态设置，并用 `ResizeObserver` 观察 footer + 窗口 resize，主题/字体/窄屏变化都不会压住最后一条消息 |
| 4 | 4 条 `curl \| sed` 全部误报「强制批准 · 系统写入」 | **真因**：`find_write_targets` 在原始命令上扫 `>`，把 `sed -e 's/<[^>]*>//g'` 引号里的 `>` 当重定向，后面的 `/g'` 被当成越界写目标（日志里的「涉及路径: /g'」）。新增 `_quote_mask()`（引号内填 `\x00`）与 `_redir_targets()`（只取引号外的 `>`，并 strip 包裹引号），`extract_paths` / `SHELL_META` 检查也一并引号感知；`curl` / `wget` 不带 `-o` 时判只读，所以纯只读管道自动放行。反例全部仍拦：`echo x > /etc/hosts`、`curl -o /etc/hosts`、`sed -i`、`awk '{print}' > /etc/hosts` → forced；`curl x \| sh` → 普通审批；`echo x > "/etc/hosts"` 带引号也能识别 |
| 5 | 最终回复后把中间过程整体折叠 | 每一轮的所有卡片（工具调用 / 观察 / diff / 思考 / 审批 / 压缩 / 运行配置）进同一个 `<details class="steps">`；`done` 时自动收起，点标题随时展开/收起，summary 显示「本轮过程 · N 项」。**审批卡与错误卡会自动展开**，不会被折叠藏住；用户问题与 Agent 最终回答留在盒外，切换会话后按轮重建 |
| 6 | 侧边栏附件多余、会话正文切走就没了 | 删掉侧栏附件区；会话正文顶部新增**常驻的「本会话附件」清单**，从 `/uploads/{sid}` 按事件流重建（上传/删除事件抵消），切换会话回来仍在，每条可下载 / ✕ 删除 |
| 7 | 去掉右上角「导出会话」 | 右上角按钮删除；会话列表条目 hover 时在 ✎ 右侧出现 ⇩，点它导出该会话，不用先切到该会话 |
| 8 | 审计按钮没有新增记录 | **真因**：`emit("audit", ...)` 只推了 `persist=False` 的 SSE 事件，审计抽屉读的是数据库表，所以 auto 放行的轮次一条都不写。新增 `audit_log` 表（schema v5）+ `db.log_audit()`；每个工具调用的守卫判定（`auto` / `rule` / `once` / `always` / `deny`）都落一条，越界读取 / git 快照也落；审计页新增「审计事件」分组显示最近 100 条 |
| 9 | 「记忆」「技能」两个管理页 | 侧栏「＋ 新会话」下方垂直加 🧠 记忆 / ⚡ 技能，点开右侧主区切换为管理页（会话区与 footer 隐藏）。见下节设计 |

#### 9.1（历史）v0.5.0 初版设计

> 初版把技能当成单个 `.md` 文件、支持 URL / 粘贴导入；**v0.5.1 已改为文件夹 + zip 包导入**，以上一节为准。记忆部分（单文件、每轮注入 system prompt、`.seeded` 标记、升级不覆盖）保持不变。

### v0.4.3 · 会话标题按指定方案重做

**方案**：把第一轮「问题 - 回答」发给与 Agent **同一个 key / 同一个 base_url / 同一个 model** 的接口，提示词固定为一句「依据下述对话内容取一个中文标题，不要超过18字。」，非流式等回复，回复作为会话标题。

**评估**：这个方案和现有骨架是同一套东西，不需要推倒重来 —— 独立非流式请求、同 key 同 model、只喂第一轮问答，v0.4.1 就已经把双超时与吞异常修掉了。它恰好补上了我最该改的一处：**提示词太长、且指令与对话混在同一个 `user` 消息里**，flash 类快模型会把要求复述成答案（实机出现过标题变成「我们需要回答中文标题，不超过18字，」）。短提示 + 指令放 `system`、对话放 `user`，是目前最稳的组合。

实现（`harness/llm.py`）：

- `TITLE_PROMPT = "依据下述对话内容取一个中文标题，不要超过18字。"` 作为 `system`，一字不改；`user` 里是 `【用户问题】` + `【Agent 回答】`。
- 主链路与标题请求共用 `_chat_url()` / `_headers()` / `DS_MODEL`，**代码级保证三者同源**；不带 `tools`、不带 `thinking`，避免模型又去调工具或把思考当标题。
- `stream: False`，等回复；成功就把 `choices[0].message.content` 作为标题。
- **唯一一处偏离「回复直接做标题」**：加了一层极轻清洗（去引号 / 去「标题：」「建议标题为：」这类常见包装 / 去掉结尾句号 / 超过 18 字按提示词截断 / 拦住明显在复述指令的回复）。理由是模型常带前缀，直接塞回界面会重现上次那种尴尬；除此之外不做任何改写，模型说什么就是什么。
- 超时 / 非 200 / 空回复仍走 `local_title()` 本地兜底（去掉「请帮我」、取第一个分句），失败原因写 `logs/harness.log`，界面不再显示「模型未返回」之类的话。
- 只在第一轮触发（`auto_titled` / `title_manual` 都会锁住），手动改名后不再覆盖。

端到端验证：`tests/mock_model.py` 按新提示词返回「创建 README 文档」，真实 uvicorn 子进程的用例断言 `session_title.source == "model"`、标题等于该回复、第一轮只发一次标题请求、请求里含原始问题，且 `stream` 为 false、无 `tools`。

### v0.4.2 · 8 项实机反馈（全部落地）

| # | 反馈 | 处理 |
|---|---|---|
| 1 | 应用名要居中、进度条右移 | 顶栏拆成两段：`.hbrand` 宽 247px 居中显示 `mojave-harness`，token 条 / 状态 / 按钮整体在 `.hmain`（侧栏宽度右边） |
| 2 | 上传只要文档类，且要能删除 | 服务端 `UPLOAD_ALLOWED_EXTS` 白名单（Office / PDF / 图片 / HTML / Markdown / JSON / TXT / XML / YAML / CSV…），前端 `accept` + 扩展名二次过滤；新增 `GET /upload-policy`、`GET /uploads/{sid}`、`DELETE /uploads/{sid}`，侧栏附件区每条带 ✕ 删除，会话流里的上传提示也带删除按钮 |
| 3 | 「选择目录」要打开就是工作区、按钮是「确定」不是「上传」 | **v0.4.1 那条做法错了**：`<input webkitdirectory>` 是浏览器原生文件选择框，确认按钮写死「上传」、也没法指定默认路径。本版改为自绘弹窗 `wdOverlay`，打开即显示 `工作区：<AGENT_ROOT>`，默认选中「默认目录」，列出工作区内文件夹，点 **「确定」** 写入输入框；服务端 `/workdirs` 仍强制路径落在工作区内 |
| 4 | 180s 审批没有倒计时 | 审批卡按 `APPROVE_TIMEOUT` 逐秒显示「剩余 Ns · 超时自动拒绝」，结果事件到达 / 切换会话时清除定时器 |
| 5 | `sed -n 1,120p <越界文件>` 被判系统写入 | 你指出的原因完全正确。`WRITE_CMDS` 里摘掉 `sed` / `awk` / `perl`，只有带 `-i`（含 `-i.bak` / `--in-place`）时才把位置参数算写目标；`> 重定向` 与 `-o` 仍照常识别。`grep -i` 是 ignore-case，不会被误判。守卫只聚焦**真正的写动作** |
| 6 | 标题变成「我们需要回答中文标题，不超过18字，」 | 见 v0.4.3（本版先把「复述指令」的输出判无效并改用可读的本地兜底，v0.4.3 按你指定的提示词方案彻底重做） |
| 7 | `/tmp` 写文件无需审批 | `config.is_temp_write()` 覆盖 `/tmp`、`/private/tmp`、`$TMPDIR`（macOS 上 `/tmp` 是软链）；`guard` / `guard_command` / `tools.safe` 三处一致放行。工作区自身若恰在 `/tmp` 下**不**因此放宽会话目录锁定 |
| 8 | 默认白天 | head 内联脚本默认 `light`，换新存储键 `mh-theme2` 避免旧选择残留；☀/☾ 仍可切换 |

### v0.4.1 · 9 项实机反馈（全部落地）

| # | 反馈 | 处理 |
|---|---|---|
| 1 | 保存设置报 `EVENT_RETENTION_DAYS 必须为正整数` | 该键 `0` 的语义是「不清理事件」，旧校验把 0 当成非法；新增非负整数白名单（`EVENT_RETENTION_DAYS` / `BACKUP_KEEP` 允许 0，其它整数仍必须 > 0） |
| 2 | 会话段落外框宽度不一样 | 所有 `.msg` 统一 `width:100%` 铺满正文列；**只靠内部 `text-align` 区分**：用户输入右对齐、Agent 输出左对齐，中间卡片本来就是满宽 |
| 3 | 工作目录要能点开访达选 | 初版用 `webkitdirectory` 系统文件选择框（**做法不对，v0.4.2 已重做为自绘弹窗，见上**）；不选显示 **「默认目录」**，锁定后只读，去掉常驻提示，另有 `/workdirs` 补全 |
| 4 | 上传/发送横排 | 右侧改成 76px 等宽纵向按钮列，**上传在上、发送在下**，上下与 104px 输入框齐平 |
| 5 | 要白天/黑夜切换 | 「停止」左侧新增 ☀ / ☾ 图标，切换 `html[data-theme]` 整套色板（含硬编码深色逐一适配），`localStorage` 记住选择、刷新不闪 |
| 6 | 侧栏加宽、标题截断 | 206px → **247px**（×1.2），footer 左边界同步；标题超过 15 个字符截断加 `…`，完整标题在 hover 与重命名输入框里 |
| 7 | 「模型未返回，已用首句兜底」不合理 | **见下方单独说明**。真因是标题走的是一条**独立的非流式请求**，外面套了 10s `asyncio.wait_for`、里面 HTTP 15s，且所有异常被 `except: return None` 静默吞掉 —— 主对话流式通不代表这条也通。现已统一超时为 20s、HTTP 层自己控时、失败原因写进日志；并把刺眼的兜底文案从会话流里删掉（左侧标题更新本身就是反馈） |
| 8 | 切回来思考内容没了 | 思考 delta 是 `persist=False`，但完整 `reasoning_content` 一直存在 `messages` 表里；之前恢复历史时没渲染它。现在 `openSession` 会重建可折叠的思考块 |
| 9 | 顶栏 / 版权位置 | 左上只留 `mojave-harness`；应用名 + 版本号 + `© 2026` 移到左下角最底部（版本从 `/health` 读取，不再写死） |

> **关于第 7 条，说清楚我做了什么**：v0.4.0 为了保证「一定有标题」加了本地兜底，这是对的；错的是把兜底触发条件做得太宽——**双超时 + 吞异常**，只要标题请求比主对话慢一点、或返回非 200 / 空内容，就直接显示「模型未返回」，还把这句话怼到会话里。v0.4.1 修的是这条请求本身，不是删掉兜底：模型成功就用模型标题，真失败才用首句，但不再在界面上宣称「模型没返回」。失败原因现在会落到 `logs/harness.log`，下次再出现可以直接查日志，不用猜。

### v0.4.0 · 18 项实机反馈（全部落地）

| # | 反馈 | 处理 |
|---|---|---|
| 1 | 会话里没有时间 | 用户 / Agent / 中间卡片标题里显示 `YYYY-MM-DD HH:MM:SS`，存进 `messages.ts`，刷新与断线补发后时间不变 |
| 2 | 刚提交的输入跑到上面中间，刷新才对 | **真因**：`/chat` 用了 `sse_stream(run, 0)`，把该会话历史全部 SSE 事件重放了一遍。改为 `run.start_seq`（幂等重连本来就用这个）；`openSession` 改用离屏 fragment 整体替换，消除渲染竞态 |
| 3 | Enter 误发太严重 | **改为 Shift+Enter 发送，Enter 换行**；placeholder 同步更新 |
| 4 | 自动取标题没成功 | 大概率与旧模型名下线叠加；现在**模型失败/超时一律用用户首句做本地兜底**，必定发出 `session_title(source=fallback)`；同时把配置升级做好 |
| 5 | ddg 总超时 | 默认后端改 `auto`：ddg-lite → Bing → ddg-html 依次快速尝试，单次约 2.7s、总约 8s；全失败明确列出原因并提示 `grep_files`，不会一直挂着。也可在设置里单指 `bing` |
| 6 | 输入框太矮 | 高度 `62px → 104px`（约 4–5 行），按钮改为底部对齐；日志底部留白同步加大 |
| 7 | 复制按钮单独占行 | 「复制 / 展开全文 / 下载」全部挪进卡片标题行，靠右对齐；审批按钮仍单独一行（需要三个决策按钮） |
| 8 | 工作区内写文件不该审批 | **新口径**：`write_file` / `edit_file` / 明确写目标都在会话工作目录内的 bash 一律免审批；写工作区外仍红色强制卡、禁「始终允许」。`git_rollback` 是唯一保留一次确认的例外（会覆盖已有改动，防丢代码） |
| 9 | 三种内容分不清 | 用户输入右对齐偏蓝、Agent 输出左对齐偏绿、中间过程深灰带左侧色条；克制不花哨 |
| 10 | Markdown 是纯文本 | 内置零依赖渲染器：标题 / 表格 / 代码块 / 列表 / 引用 / 粗斜体 / 链接，**先 HTML 转义再渲染**，流式按帧合并 |
| 11 | 升级怎么保留会话 | 见下方「升级与会话保留」；推荐把 `HARNESS_DB` 指到应用目录之外，一劳永逸 |
| 12 | 点保存设置没反馈 | **真因**：回调里 `showConfig()` 立刻重建了抽屉，把刚写入的「已保存」抹掉。改为不重建 + 顶部 toast + 行内绿字提示 |
| 13 | 默认模型太旧 | 改为 **`deepseek-flash`**（DeepSeek-V4.1-Flash-1017）；老库里存的两个下线名自动迁移 |
| 14 | 新会话要能指定工作目录 | 输入框上方新增「工作目录」；必须是 `AGENT_ROOT` 的相对子目录，发送后锁定、整个会话不可改；所有相对路径、bash cwd、git、上传下载都以它为基准 |
| 15 | 会话列表排序/分组 | 按 `created_at` 倒排（最新在最上），重命名不改顺序；按天聚合（今天 / 昨天 / 日期），保留滚动条 |
| 16 | footer 压住滚动条 | `footer{right:15px}`（窄屏媒体查询同样处理） |
| 17 | 按钮名 | 「导出 MD」→「导出会话」，导出内容不变，额外带上每条消息时间 |
| 18 | 16K 上下文太少 | 默认 `CTX_BUDGET` → **65536**（粗估口径，按字符 / 2.6）；老库里存的 16000 自动迁移 |

### 升级与会话保留（第 11 条的完整答案）

**不需要手动覆盖 `harness.db`。** zip 里从来不包含 `harness.db`、`workspace/`、`uploads/`、`logs/`、`backups/`、`.harness_snapshots/`，所以**在原目录上一级 `unzip -o` 覆盖，数据天然全在**。schema 变更（`messages.ts`、`sessions.workdir`）由 `db_init()` 自动 `ALTER TABLE`，启动时还会自动备份到 `backups/`。

只有当你**解压到一个全新目录**时才需要搬数据：

```bash
OLD=~/old/mojave-harness
NEW=~/new/mojave-harness
cp -a "$OLD/harness.db" "$NEW/"          # 会话 / 消息 / 事件 / 用量 / 审批 / diff
cp -a "$OLD/workspace" "$NEW/"            # 你写的所有项目文件
for d in uploads logs backups .harness_snapshots; do
  [ -d "$OLD/$d" ] && cp -a "$OLD/$d" "$NEW/"
done
```

更省心的做法：启动时把数据库放到应用目录外，以后升级完全不用管：

```bash
mkdir -p ~/.mojave-harness
export HARNESS_DB="$HOME/.mojave-harness/harness.db"
python app.py
```

> ⚠️ 配置也存在 `harness.db` 的 `config` 表里。若你之前在设置页改过 `DS_MODEL` / `CTX_BUDGET` / 搜索后端 / 标题超时，v0.4.1 只会把**等于旧默认值**的记录迁移到新默认值；你主动改过的值一律保留。想全部重置，删掉 `config` 表里的对应行或直接换新 DB 路径。

### v0.3.2：绿色鲸鱼站点图标

- 用 **DeepSeek Harness 官方 Web 前端 `apps/web/public/favicon.svg` 的鲸鱼轮廓**，把颜色改成绿色，作为本机页面 `127.0.0.1:8765` 的 favicon。
- `favicon.svg` 内嵌 `prefers-color-scheme`：浅色标签栏用深绿 `#16a34a`，深色标签栏用界面主题绿 `#5ee2a0`。
- **Mojave 自带的 Safari 不渲染 SVG favicon**，所以同时提供 `favicon.ico`（16/32/48/64 多尺寸）、`favicon-32.png`、`apple-touch-icon.png`（180×180），透明底、栅格色 `#1fb573`（明暗标签栏都清晰）。四个文件由 `app.py` 的 `/favicon*` 路由直接提供，浏览器默认请求的 `/favicon.ico` 也有兜底。
- 想换颜色：SVG 是纯文本，直接改 `.whale` 的 fill；要让 ICO/PNG 同步，跑 `scripts/make_favicon.py --color '#xxxxxx'`（仅该脚本需要 `cairosvg` + `Pillow`，运行时服务不依赖）。

> 来源说明：沙盒网络策略拒绝直连 `www.deepseek.com` / `download.deepseek.com`（返回 403 `policy_default_denied`），因此取的是 DeepSeek 官方 Harness 仓库里同一份 Web favicon 的鲸鱼 path，而非营销页实时抓取。官方那份是黑色鲸鱼、品牌蓝为 `#4D6BFE`；这里按你的要求做成绿色。商标归 DeepSeek 所有，仅本机自用。

### v0.3.1 修订（依据 Mojave 实机反馈）

| 反馈 | 处理 |
|---|---|
| 纯只读取证命令被误判成「强制批准 · 系统写入」 | 重写判定：只用**明确的写目标**（重定向 / `-o` / `cp|mv|rm|tee` 参数 / `sed -i`）判越界，只读目标只进审计；命令按引号感知切段 |
| 用户要求写 `/etc/hosts` 时模型自己改走只读取证，审批卡没出现 | 调整系统提示：让模型照常构造命令交给守卫审批，由用户决定，不替用户拒绝；但不许用内联脚本隐藏真实目标 |
| 会话列表没有标题、不能改名 | 第一轮结束后把「问题-回答」发给与 Agent 同 key / 同 model 的接口，提示词「依据下述对话内容取一个中文标题，不要超过18字。」，等回复，回复即标题（**v0.4.3 方案**）；双击 / ✎ 手动改名并永久锁定自动生成。模型失败才用整理过的用户首句兜底，失败原因进 `logs/harness.log` |
| 左侧「上传文件」和「选择文件」重复 | 隐藏原生文件框，左侧只留居中的「＋ 新会话」；附件改为输入框右侧紧挨「发送」的 **➕** |
| 自动标题让流式结尾事件丢失 | 修复 `run.status` 赋值时机与 SSE 补发的结尾竞态，新增 6 个回归用例 |

真实 key 的端到端链路已在 Mojave + conda `py312` 实机跑通，详见第 9 节。

---

