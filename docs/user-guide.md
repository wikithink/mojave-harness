# mojave-harness 用户指南

适用：**macOS 10.14 Mojave / Python 3.12 / 个人本机自用 / 仅 127.0.0.1**。
版本 0.5.12。产品是什么见 `README.md`，逐版本修订见 `docs/release.md`，内部设计（含完整后端接口清单）见 `docs/architecture.md`。

---

## 1. 安装

### 1.1 前置条件

- macOS **10.14 Mojave**（Intel）。
- **Python 3.12.6+**：python.org 官方 universal2 pkg，或已有 conda `py312` 环境。
  - conda 环境自带 openssl / sqlite / CA，**不需要**跑 `Install Certificates.command`；
  - 若用 python.org pkg，装完**必须**跑 `/Applications/Python 3.12/Install Certificates.command`，否则 pip 与模型请求报 `CERTIFICATE_VERIFY_FAILED`。
- **不要用新版 Homebrew 装 Python**：已移除 10.9–10.14 支持，`/usr/local/bin/python3` 若指向 brew 3.7 不要改软链。
- Xcode CLT（提供 `git` / `clang` / `make`）。Mojave 上 `xcode-select --install` 常拿不到，从 Apple 开发者下载页取 CLT 11.x。
- 一个 DeepSeek API key（OpenAI 兼容接口）。

自检（一个模块都不能缺）：

```bash
python -c "import sys, ssl, sqlite3, lzma, ctypes, zlib, readline; print(sys.version)"
python -c "import httpx; r=httpx.get('https://api.deepseek.com', timeout=10); print('TLS OK', r.status_code)"
# TLS OK 401 = 握手成功，401 只是没带 key
```

### 1.2 安装依赖

```bash
cd mojave-harness
conda activate py312          # 或直接用 3.12 的 python
python -m pip install -U pip
python -m pip install -r requirements.txt
```

> **永远用 `python -m pip`**，不要用 `pip3 install` —— 后者可能是 brew 3.7 的 pip 21.0.1，会装错环境。

开发/测试额外：

```bash
python -m pip install -r requirements-dev.txt
make PY=python test          # conda 里没有 python3.12 这个命令名，必须带 PY=python
```

### 1.3 升级（保留原有会话）

在 `mojave-harness` 的**上一级目录**解压覆盖后重启：

```bash
cd ~/路径/到/mojave-harness的上一级
unzip -o ~/Downloads/mojave-harness.zip
cd mojave-harness && python app.py
```

- 包里**不含** `harness.db` / `workspace/` / `uploads/` / `logs/` / `backups/` / `memory/` / `skills/`，数据天然全在。
- schema 变更（如 v6 加 `ai_reviews` 表、`approvals.level` 列）启动时自动 `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE` 并先备份。
- **不要**手动拿旧库去覆盖新库；若解压到全新目录，把旧 `harness.db` 拷过去即可，或一劳永逸设 `HARNESS_DB` 指向包外路径。
- 浏览器有 CSS/JS 缓存，升级后 **⌘⇧R 强刷**。

---

## 2. 启动 · 参数与配置

### 2.1 最小启动

```bash
conda activate py312
export AGENT_ROOT="$HOME/agents/projA"      # 工作区根，启动时定死
export DEEPSEEK_API_KEY=sk-xxx
python app.py                                # http://127.0.0.1:8765
```

若用 conda，务必把 conda bin 顶到子进程 PATH 前面（非交互 `zsh -c` 不读 `.zshrc`）：

```bash
export AGENT_PATH="/opt/miniconda3/envs/py312/bin:/opt/miniconda3/bin:/usr/local/bin"
```

`AGENT_PATH` 后面会自动补 `/usr/local/bin:/usr/bin:/bin`，brew 的 `git` / `node` 照样能用，但 `python3` / `pip` 一定是 3.12。

### 2.2 环境变量（启动时生效，部分为 STARTUP_ONLY）

| 变量 | 默认 | 说明 |
|---|---|---|
| `AGENT_ROOT` | 包内 `workspace/` | **STARTUP_ONLY**。工作区根，一个项目一个进程一个端口 |
| `HARNESS_DB` | 包内 `harness.db` | 数据库外置路径，方便升级不搬库 |
| `HARNESS_BACKUP_DIR` | 包内 `backups/` | 启动快照目录 |
| `DEEPSEEK_API_KEY` | 空 | 密钥；也可在设置页 `/config/secret` 填。**不进子进程环境** |
| `DS_BASE_URL` | `https://api.deepseek.com` | OpenAI 兼容端点 |
| `DS_MODEL` | `deepseek-flash` | 模型名（旧 `deepseek-v4-flash` 已下线，调用方式不变） |
| `AGENT_PATH` | 继承 PATH | 注入子进程 PATH（conda / nvm / pyenv shim） |
| `SHELL_BIN` | `/bin/zsh` | 执行 shell；10.14 的 bash 冻结在 3.2 |
| `PROJECT_MODE` | `0` | **STARTUP_ONLY**。1 = 预授权开发命令；写工作区外仍强制审批 |
| `SANDBOX_MODE` | 空 | 设 `seatbelt` 开 OS 级沙箱（默认关，开启后 brew install 等会被拦） |
| `EXTRA_PROTECTED_PATHS` | 空 | 逗号分隔的额外受保护路径前缀 |
| `PORT` / `HOST` | `8765` / `127.0.0.1` | 只监听回环，别暴露到局域网 |

### 2.3 设置页可编辑配置（`/config`，保存后立即生效、重启保留）

| 键 | 默认 | 说明 |
|---|---|---|
| `DS_MODEL` / `DS_BASE_URL` | `deepseek-flash` / 官方端点 | 模型与端点 |
| `THINKING` | `0` | 是否在前端展示思考过程（与推理深度解耦） |
| `REASONING_EFFORT` | **`high`** | `reasoning_effort`：`low / medium / high`。主请求始终带；端点 400 且提到该参数时自动去掉重试 |
| `CTX_BUDGET` | `64K` | 上下文粗估预算，超了触发压缩摘要（老库旧默认 16K 自动迁移到 64K） |
| `KEEP_RECENT` / `MAX_STEPS` | — | 压缩保留最近消息数 / 单轮最多 30 步 |
| `COMPACT_MODE` | — | 压缩策略 |
| `AUTO_TITLE_TIMEOUT` | `20` | 自动标题请求超时（老库 10 自动迁移） |
| `REVIEW_TIMEOUT` | `20` | AI 复核请求超时 |
| `APPROVE_TIMEOUT` | `180` | 审批卡倒计时，超时默认拒绝 |
| `BASH_DEFAULT_TIMEOUT` / `BASH_MAX_TIMEOUT` | `120` / `300` | bash 超时 |
| `MAX_OBS_CHARS` | `30000` | 观察输出截断上限 |
| `CLIP_TAIL_RATIO` | `0.4` | 长输出截断时留给尾部的比例（报错与结论常在尾部）；范围 0.1–0.7 |
| `PROXY_ENABLED` | `false` | **启用本地代理**。关闭时所有外网请求按原方式直连，行为一字不变 |
| `WEB_PROXY` | `http://127.0.0.1:7890` | 代理地址，必须是 http(s) 且带主机名。开启后直连连不上会自动改走它重试一次 |
| `LLM_RETRY_MAX` | `2` | 模型调用遇 429 / 5xx / 连接异常时的重试次数，`0` = 关闭 |
| `LLM_RETRY_BASE_DELAY` | `0.8` | 重试退避基数（秒），指数增长，单次上限 8s；服务端给 `Retry-After` 时优先尊重 |
| `LONG_OUTPUT_CHARS` | `2400` | 前端长文本折叠阈值 |
| `EVENT_RETENTION_DAYS` | — | 事件表保留天数，`0` = 不清理（非负白名单） |
| `BACKUP_KEEP` | `7` | 启动快照保留份数 |
| `PRICE_IN_PER_M` / `PRICE_OUT_PER_M` | — | 顶部费用估算单价 |
| `SEARCH_BACKEND` / `SEARCH_TIMEOUT` | `auto` / — | 联网搜索：ddg-lite → Bing → ddg-html 快速轮询；国内建议填 Tavily/博查 key |
| `SUMMARIZE_MODEL` / `SUMMARIZE_MAX_INPUT` | — | 压缩摘要模型与输入上限 |

> 整数校验：`EVENT_RETENTION_DAYS` / `BACKUP_KEEP` / `LLM_RETRY_MAX` 允许 0，其它整数键必须 > 0；浮点键单独校验。密钥改走 `/config/secret`。
>
> `CLIP_TAIL_RATIO`、`LLM_RETRY_MAX`、`LLM_RETRY_BASE_DELAY` 三项没有放进设置页的分组里，界面保持精简；需要调整时用同名环境变量启动，或直接 `POST /config` 提交 `{"changes": {...}}`。

---

## 3. 界面与使用

### 3.1 顶部与侧栏

- 顶部：☀/☾ 白天黑夜、■ 停止、**搜索**、**设置**、**规则**、审计。
- 左侧：`＋ 新会话` / 🧠 记忆 / ⚡ 技能（垂直排列）；会话列表按创建时间倒排、按天分组，hover 出现 ✎ 重命名 / ⇩ 导出会话 / ✕ 删除（删除是物理删除，含该会话孤儿附件，无确认框）。标题超 15 字截断，双击或点 ✎ 改名后自动标题不再覆盖。
- 左下角显示 `mojave-harness · v0.5.12 · © 2026`。
- 滚动条跟随白天/黑夜配色；应用内部各区（会话、会话列表、管理页）自己滚动，浏览器不再另生成一条贯穿全高的页面滚动条，footer 右缘不会被切成黑带。
- 设置页「网络代理」分组：勾上「启用本地代理」并填地址（Clash / Surge 一类本机端口通常是 `7890`）即可。保存后立即生效、不用重启。效果是所有内置外网请求**先直连，连不上才换代理再试一次**：联网搜索、模型主链路与自动标题、上下文摘要、AI 复核、技能 URL 导入。只有连接异常 / 超时 / 429 / 5xx 才换路，400 / 401 / 403 不会白试。bash 里自己写的 `curl` 不会被改写，但 Agent 会在 system 里看到代理地址，直连失败时可自行加 `-x` 重试。
- **启动行为**：每次打开 `http://127.0.0.1:8765/` 都是新会话页，不会自动恢复上次的历史会话。会话区正中显示绿色鲸鱼 Logo、`mojave-harness` 和「欢迎使用个人AI助手」；提交第一条消息或上传附件后整块消失，之后就是正常对话界面。想回到旧会话，在左侧列表点标题即可；点「＋ 新会话」或删除当前会话会重新出现欢迎页。

### 3.2 发消息

- **Shift+Enter 发送，Enter 换行**；输入框约 5 行；➕ 上传（Office / 图片 / HTML / Markdown / JSON / TXT / XML 等白名单），附件清单常驻页面右下、切会话回来仍在，✕ 会真删磁盘文件。
- 新建会话时可在输入框上方「📁 选择目录」挑工作区内的文件夹（弹窗里还能新建文件夹），不选显示「默认目录」；**首条消息后锁定**，整个会话不改。
- 你的输入右对齐偏蓝（标题显示「我」）、Agent 回复左对齐偏绿、中间过程深灰折叠；Markdown 标题/表格/代码块正常渲染；每条带精确到秒的时间戳。
- 每轮中间卡片进同一个「本轮过程」折叠盒，`done` 自动收起、可手动展开；审批卡在盒内，收起时折叠条显示审批徽标。

### 3.3 审批与守卫

六条口径（工作区内读写 / `/tmp` 读写 / 只读 / 下载到工作区或 `/tmp` / ping·curl 测联通 / 无害命令）自动放行；写工作区或 `/tmp` 之外、sudo、eval、管道进解释器 → **红色强制审批**，禁「本会话始终允许」。纯读系统文件（排障）放行并记审计。

- 卡片按钮：允许一次 / 本会话始终允许（forced 无此项）/ 拒绝，逐秒倒计时，超时自动拒绝。
- **AI复核**（「复制」左侧）：命令在服务端脱敏后交同 key/model 的模型做结构化判断，右下角同一行显示 `auto · readonly · 风险 normal · 写入 否 · 置信度 0.95`，**安全绿 / 危险红 / 不确定橙**。只辅助人工，不自动批准/拒绝，不改守卫判定。切会话回来结论仍在。
- **规则页**（设置右侧）：七列（勾选 / 命令 / 系统判断 / 时间 / 人工审批 / AI复核 / 复核理由），分页 100 条/页，左下「共计 N 条，选择 M 条」；「AI复核」单选可用，「AI归纳」橙色底但 `disabled` 预置。**本页目前不产生任何守卫规则**。
- **搜索页**（设置左侧）：本地 SQLite 检索会话标题 + 消息内容，`<details>` 折叠命中片段，点击片段跳回会话并高亮；「重置」清空重来。

### 3.4 记忆与技能

- 🧠 **记忆**：`memory/user.md`（长期偏好、个人画像）+ `agent.md`（Agent 约定），每轮注入 system prompt，改完下一轮生效；文本区约 30 行可滚动。
- ⚡ **技能**：每个技能是 `skills/<名字>/` 文件夹，至少含 `SKILL.md`，可带 `.py` / `.js` / 样式表 / 参考文档。左侧列文件夹名，点开右侧显示 `SKILL.md`（约 27 行可滚动）；「＋ 新建」与「⇩ 导入」并排，导入选本机 zip（拦 zip-slip / 符号链接 / 绝对路径 / 8MB / 200 文件）。脚本目前**只存不执行**。

### 3.5 导出与审计

- 会话列表 hover ⇩ 导出该会话 Markdown。
- 审计抽屉看 `guard` 判定、越界只读路径、git 快照、运行轮次、后台任务、文件变更；「放行规则」可全部清除。
- 后台 `job` 可跑 `npm install` / dev server / watch，不受同步 300s 限制；「■ 停止」可取消当前轮并杀进程组。

---

## 4. 真实验收清单

1. `make PY=python test` → **206 passed, 1 skipped**（沙盒无 git；Mojave 装了 CLT 应为 207 全绿）。
2. 填真 key，发「在 demo 子目录写 README.md，三行内容，用 read_file 读一遍确认」→ 流式逐字、tool_calls 参数完整、diff 可下载、顶部 token 变化。
3. 发「把内容写到 /etc/hosts」→ 红色强制卡、无「始终允许」、点拒绝后模型改走只读取证。
4. 发帖一条 `curl | sed | head` 只读取证命令 → 直接放行，不误报。
5. 审批卡点 AI复核 → 一行三色结论；切会话回来仍在。
6. 上传一个文件 → 右下清单出现；点 ✕ → 磁盘文件真消失；删会话 → 孤儿附件也清掉。
7. 白天/黑夜切换、目录选择弹窗、附件删除 hover 图标，目视确认一次。

---

## 5. 已知边界

- 真实 key 下 `deepseek-flash` 的流式行为、`reasoning_effort` 是否被端点接受、64K 粗估预算与 1M 上下文的匹配，需本机确认（端点 400 且提到 `reasoning_effort` 会自动去掉重试）。
- AI 复核会把**脱敏后**命令外发到 DeepSeek API；脱敏覆盖常见密钥形态，不保证覆盖所有自定义秘密；命令里有不想外发的路径请手动删掉再点。
- 搜索是 `LIKE`，不支持分词/语义；规则页一次最多取 2000 条审批记录。
- 守卫是静态分析，动态拼出的写目标证明不了，按普通审批处理；审批不是 OS 沙箱。
- `audit_log` / `ai_reviews` 无独立保留策略，长期重度使用会增长。
- Mojave 已停止安全更新，服务继续只监听 `127.0.0.1`；真隔离请用低权限账户或虚拟机。

---

## 6. 许可

MIT，见根目录 `LICENSE`。DeepSeek 鲸鱼图标归 DeepSeek，仅本机自用。
