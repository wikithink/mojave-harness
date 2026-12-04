# mojave-harness 0.5.16 · 五条实机反馈改造说明

应用版本号**不变**（仍是 `0.5.16`）；无新增路由、无 schema 变更、无新依赖，
`SCHEMA_VERSION` 仍是 7，`harness.db` 不用动。两分支同源同步（centos-harness 0.6.4 同样改）。

## 1. `\boldsymbol` 仍然红字

真因：打包进来的 `mathjax-3.2.2-tex-svg.js` 是 combined 单文件，里面**没有**
`input/tex/extensions/boldsymbol.js` 分块。上一版写 `packages:{'[+]':['boldsymbol']}`
只是让 autoload 去请求一个离线找不到的分块，宏依旧没定义，`noundefined` 组件照旧画红；
`\mathbf` 是 base 自带，所以换成它就好了——这与实测现象完全一致。

改法：`packages:{'[-]':['autoload']}` 去掉扩展自动加载；`\boldsymbol` / `\bm` /
`\pmb` / `\mathbfit` 四个命令全部用 `macros` 映射到 base 自带的 `\mathbf`
（`\mathbfit` 再套 `\mathit`），并把 `noundefined` 的颜色清空兜底。
SYSTEM 与 `memory/agent.md` 种子同步改为「粗体优先 `\mathbf`、不依赖任何扩展」；
老库自动升级的比对基准扩到两份（原始种子 + 上一版种子），**你手动改过的 agent.md
一律不覆盖**，包里也不带 `memory/`，不会盖掉个人约定。

这与你给的《boldsymbol-red-issue.md》诊断完全一致（单文件离线构建 + autoload
取不到 `input/tex/extensions/boldsymbol.js` → `noundefined` 画红）。采用的是文档里的
「方案 1（改用 `\mathbf`）」自动化版 + 「方案 4（关红字）」兜底，没有走方案 3 换全量包
或补扩展分块：那需要再下载一个几 MB 的文件，与「断网可用、只带一个 2.1MB js」的
约束冲突。jsdom 里真跑 `\boldsymbol{\sigma}` / `\bm` / `\pmb` / `\mathbfit` 六个样本，
全部输出正常 SVG、无 `merror`、无红色。

边界：映射只保证正体粗；希腊字母的粗斜体不保证，需要粗斜体写 `\mathbf{\mathit{...}}`。
附件提到的 `\ce`、`\cancel`、`\require` 以及 amssymb、physics、mhchem 等扩展命令
仍不支持，提示词里已让模型退回基础命令；真要用得换全量构建，不是这版的口径。

## 2. 附件列表 10 秒后自动收缩

桌面端静止 10 秒，右侧附件面板收成右缘一枚 📎 小图标（数量显示在图标内部），
图标**两种状态都常显**：收起态点开、展开态点收，面板标题也有「收起 ✕」按钮，随时可操作；
鼠标移入、点击、重渲染都会重置 10 秒计时。移动端附件本来就在正文流里、不遮挡，明确不收缩。
没有附件时小图标自动移除。

## 3. 附件解析卡：折叠、位置、截断提示

不再是一条左对齐的「附件解析 · VLM」气泡。改成 `<details>` 卡：**默认折叠**、宽度与 `.msg` 气泡一致（本轮又改为全宽），
通过 `LAST_USER_EL` 挂在**本轮「我」的输入气泡下方**（实时与历史恢复走同一函数）。
卡片超过 3000 字、或识别结果带 `[已截断]` / `[降级]` 时，标题写
「解析已完成，但内容被截断」；展开时才渲染其中的公式和 Mermaid 图。
失败卡同样折叠、带失败样式。

## 4. 上传不再自动解析，改为指令驱动

`upload()` 只落盘：删掉后台解析任务、`vlm_pending` / `vlm_done` 事件和前端轮询；
设置页「上传图片/PDF 自动解析」开关移除（`VLM_AUTO` 保留为 `False` 兼容旧库）。
你提交指令后：

- 运行时上下文多一段 `[本会话附件]`，把仍存在的附件路径告诉模型；
- Agent 第一步调 `vision(path=...)`，**服务端把你本轮指令作为 VLM 提示词**
  （追加三段输出约束：「只转写确实存在的内容 / 不补全 / 存疑标注」）；
- 结果以 `vision_result` 事件实时推卡，同时写进 `events` 表；
- 切会话回来由 `/history.vision_results` 按 `user_ts` 挂回原输入气泡下方。

手动 `/vlm/parse/{sid}`（附件条上的「VLM 解析」）仍可用，用默认转写提示词。
没配 VLM 或解析失败时上传照常成功，只是等不到识别结果。

## 5. 新会话串入旧轮气泡

旧轮 SSE 没有归属判定：会话 1 还在跑时点「新会话」，迟到的 delta 继续往已经清空的
`thread` 里画，于是会话 2 出现会话 1 的气泡、欢迎 logo 盖在上面。补三层：
`STREAM_OWNER` 全局判定、`readStream(res, ownerSid)` 逐帧判定、`AbortController`
在点新会话时主动断开旧流；重连循环发现会话已切走立即退出、不再刷状态。
同时清理 `LAST_USER_EL`、附件计时器与欢迎层状态。

## 端到端联调暴露并修掉的两个真 bug

- `security.guard()` 的只读白名单漏了 `vision`：每次识别附件都弹审批卡（要等 normal
  超时自动允许一次才能继续）。现已与 `read_file` 同列为 `auto`，`safe()` 仍校验路径。
- `agent.py` 组装 `vision_result` 时误写 `ToolResult.kind`，实际字段是 `view`，
  会抛异常中断整轮。已改为 `vr.view`。

## 验证

- 全套回归：Mojave **307 passed / 1 skipped**、CentOS **368 passed / 1 skipped**
  （新增 `tests/test_supp_5fix.py` 各 10 个用例，含 Node 真跑折叠卡、自动收缩、
  流式归属守卫，以及 jsdom 真跑 MathJax 六个公式全部正常 SVG、无 `merror`）。
- 真实服务 + 假主模型 + 假 VLM 端到端：Mojave 根部署、CentOS `/harness` 子路径
  各跑一遍，确认「上传静默 → 用户指令进入 VLM 提示词 → `vision_result` 落库 →
  `/history` 回放」全链路通过。
- 所有内联脚本 `node --check`、Python `compileall` 通过。

## 升级

```bash
unzip -o mojave-harness.zip      # 在上一级目录执行
# 重启服务；harness.db 不用动
```

改了 HTML/CSS/JS 和后端，**浏览器务必 ⌘⇧R 强刷**（静态资源有 1 天缓存）。
CentOS 分支的 nginx / systemd / 登录鉴权一行未动，`HARNESS_BASE_PATH` 与
`location` 仍成对生效。

## 如实说明

- 无头浏览器下载被 403 挡，10 秒收缩的观感、解析卡折叠位置、Mermaid/公式出图
  没做真浏览器目视验证，建议 PC 与手机各点一次确认。
- 旧会话里由上一版「上传自动解析」写入的 `[VLM 附件解析]` 消息仍按卡片渲染，
  但因为没有 `user_ts`，会挂在该会话最后一个用户气泡下面，不是严格对应那一轮。
- 解析卡只显示前 3000 字；完整识别结果已交给主模型，不受影响。
- PDF 识别能力仍取决于你的 VLM 网关；`VLM_API_KEY` 只在本进程内存，重启需重新设置。


---

## 后续同版本修订：五项界面微调（版本号仍 0.5.16）

1. **附件解析卡宽度**：`.vlmcard` 去掉 `margin-left:auto` 与 `max-width:min(780px,88%)`，
   改成 `width:100%;max-width:100%;box-sizing:border-box`，与其它 `.msg` 气泡同宽；
   默认折叠、挂在「我」的输入下方不变。
2. **附件列表随时双向操作**：10 秒自动收起保留；📎 图标改为常显 toggle（收起态展开、
   展开态立即收起），面板标题新增「收起 ✕」按钮；数量从右上角角标移到图标内部，
   白天模式数字改深灰 `#40506a`。展开时面板上移 62px，避免与图标重叠。
3. **MathJax 把方括号当公式**：根因是 `index.html` 的定界符写成 JS 字符串里的**单反斜杠**
   `['\(','\)']` / `['\[','\]']`，反斜杠被 JS 吞掉后 `(` `)` `[` `]` 直接成了公式定界符，
   所以 `[逐字]`、`[PDF 20/58 页]`、`(AdamW)` 被渲染成居中公式。改成双反斜杠后，
   jsdom 真跑同一段文本：4 个真公式 / 2 个行间，普通方括号圆括号全部还原；
   同时做了「改回旧写法」的对照，确认这条测试真能抓到回归。`\(...\)` / `\[...\]`
   也恢复可用，`hasTeX()` 的判定本来就正确，未动。
4. **移动端输入框提示**：`syncInputPlaceholder()` 按视口宽度设置 placeholder，
   移动端去掉「（Shift+Enter 发送，Enter 换行）」，PC 端保留；窗口变化同步。
5. **会话标题截断**：`truncateTitle()` 15 → 20 码点，更长仍交给 `.sitem span` 的
   `text-overflow:ellipsis`；3 个 hover 按钮 `flex-shrink:0`，不会被挤走。

两分支同源同步。新增 `tests/test_supp_ui5.py` 各 7 个用例（含 Node 真跑定界符求值、
jsdom 真跑方括号对照、附件 toggle 双向、移动端 placeholder、标题截断）。
同步 3 处旧断言（标题 15→20、Node stub 补 `setAttribute`/`classList`）。
全套回归：Mojave **314 passed / 1 skipped**、CentOS **375 passed / 1 skipped**。
无新增路由、无 schema 变更、无新依赖，`SCHEMA_VERSION` 仍是 7，`harness.db` 不用动。

**升级**：整包覆盖 + 重启 + ⌘⇧R 强刷（MathJax 配置在首屏脚本里，浏览器缓存住旧
`index.html` 会看不出第 3 条的修复）。无头浏览器仍被 403 挡，建议实机贴一段
`[逐字] 测试 (AdamW) $E=mc^2$` 目视确认一次。
