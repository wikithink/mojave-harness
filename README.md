# mojave-harness v0.6.5

在 **macOS 10.14 Mojave** 上用**纯 Python 3.12** 跑起来的、个人本机自用的 Agent Web 应用：把大模型、TAO 循环、bash 执行、文件读写、会话持久化、流式输出与审批守卫装进一个只监听 `127.0.0.1` 的小服务里。

> 版本过程与逐次实机反馈已迁到 [`docs/release.md`](docs/release.md) 的 `## v0.6.5` 最新章节（v0.5.12 的同版本补充收在下方合并章节）；架构见 [`docs/architecture.md`](docs/architecture.md)；全部参数、安装与使用见 [`docs/user-guide.md`](docs/user-guide.md)；许可见 [`LICENSE`](LICENSE)（MIT）。

---

## 1. 产品是什么

一句话：**一个能读写你本机文件、能跑命令行、能多轮对话、但每一步危险动作都要你亲自点头的 DeepSeek Agent**。

它不是聊天壳子，而是复刻了 Harness 的核心骨架——一个 Turn 里包含多个 Step：模型思考 → 解析分片 `tool_calls` → 守卫判定 → 执行工具 → 把观察结果回填会话 → 再请求模型，直到给出最终回答。服务端 100% Python 3.12；浏览器端只有单文件 `index.html` 里的原生 JS（`fetch` + `ReadableStream`），**没有 Node、没有前端构建链**。

定位边界很清楚：**个人、本机、Mojave、只监听回环**。不做多用户、不做鉴权、不做 HTTPS、不做远程沙箱。

---

## 2. 核心特点

- **Mojave 原生可跑**：CPython ≥3.12.6（官方 pkg 或 conda `py312`）；`/bin/zsh -c` 绕开冻结在 3.2 的 bash；Safari 不认 SVG favicon 就同时给 ICO/PNG。
- **安全第一**：写工作区/`/tmp` 之外、sudo、eval、管道进解释器 → 红色强制审批，禁「本会话始终允许」；服务端密钥不进子进程环境；可选 Seatbelt OS 级沙箱。
- **守卫是混合静态分析**，不是一堆正则：引号感知状态机 + heredoc 剥离 + 递归替换体 + 白名单 + `Path.resolve()` 路径语义。六条口径自动放行，纯读系统文件也放行并记审计。
- **两层 SSE 流**：上游 httpx 逐行读 `data:`、分片 `arguments` 按 index 缓冲拼完再解析；下游逐事件 flush，`seq` 作 SSE `id:` 兼断线补发游标。
- **会话全持久**：SQLite 10 张表 + 事件补发 + 启动快照备份；上下文压缩、自动标题、精确到秒的时间戳、按天分组的会话列表。
- **界面克制**：白天/黑夜、Markdown 渲染、过程整体折叠、审批徽标、输入右对齐 / 回复左对齐、复制按钮收进标题行、用户气泡标题为「我」而非「你」。
- **启动即新会话页**：刷新不自动回到历史会话；会话区正中是绿色鲸鱼 Logo + 应用名 +「欢迎使用个人AI助手」，发出第一条消息（或上传附件）后整块消失。历史会话仍在左侧，点一下即可回去。
- **滚动条跟随主题**：去掉贯穿全高的页面级滚动条（应用内部各区自己滚），`color-scheme` + `scrollbar-color` + WebKit 伪元素三套兜底，夜晚深轨道灰滑块、白天浅轨道，Mojave 老 Safari 也不冒白底。
- **本地代理可选**：设置页开关 + 地址（默认 `http://127.0.0.1:7890`）。开启后所有外网请求**先直连、连不上自动改用代理再试一次**，覆盖联网搜索、模型主链路、标题/摘要、AI 复核、技能 URL 导入；默认关闭时行为完全不变。
- **可管理**：记忆（`user.md` / `agent.md`）、技能文件夹（含 zip 导入）、搜索页、规则页、审计抽屉、后台任务、diff 下载、导出会话。
- **AI 复核只辅助人工**：命令脱敏后交同 key/model 做结构化判断，一行三色结论；**不接进守卫判定链、不自动批准或拒绝**。

---

## 3. 功能清单

| 能力域 | 已有 |
|---|---|
| 对话 | 多轮 TAO、流式输出、分片 tool_calls、thinking 折叠、`reasoning_effort`、上下文压缩、自动标题（25 字提示词、同 key/model）、停止/取消、断线补发 |
| 工具 | bash（可指定 workdir）、read_file / write_file / edit_file、glob / grep、web_search、git 快照/回滚、后台 job、并行只读 |
| 安全 | 三级守卫（auto/approve/forced）、强制审批卡与倒计时、超时默认拒绝、「始终允许」规则表、审计抽屉、可选 Seatbelt、AI 复核（脱敏+结构化 JSON） |
| 会话 | SQLite 持久化、按天分组倒排、重命名/删除/导出、标题 hover 截断、孤儿附件清理、启动备份与 schema 自动迁移 |
| 文件 | 上传白名单、附件常驻清单与真删、下载、diff 视图、Markdown 渲染与 XSS 转义、导出会话 MD |
| 界面 | 搜索页（重置/折叠/跳转高亮）、规则页（七列/100 条分页/统计/AI复核单选/AI归纳预置）、设置页（保存反馈/推理强度）、记忆页、技能页、白天黑夜、新会话欢迎页（发消息后自动隐藏） |
| 网络 | 联网搜索多后端自动回退、本地代理（默认关，直连优先 / 失败换代理）、模型请求重试与流式不重发约束 |
| 运维 | 运行时配置、`/health`、轮转日志、token 用量与费用、pytest 246 用例 + 本地 mock 模型 + 真实服务端到端 |

工作区根目录的 `AGENTS.md` 由 `WORKSPACE_AGENTS` 控制（**默认关**，设置页「审批与安全」）；它在工作区内、模型也能写，开启后仍**不能当安全边界**。

**明确不做**（与「个人本机自用」冲突）：多用户鉴权、HTTPS 暴露、插件体系、子 Agent、多模态、远程沙箱；「AI归纳 / 规则启用 / 一键全停」为预置占位，后续再开放。

---

## 4. 依赖

**运行时**

```
Python 3.12.6+（python.org universal2 pkg 或 conda py312）
macOS 10.14 Mojave + Xcode CLT（git / clang / make）
一个 DeepSeek API key（OpenAI 兼容接口）
```

`requirements.txt`：

```
fastapi>=0.110,<1
uvicorn>=0.27,<1
httpx>=0.26,<1
pydantic>=2,<3
python-multipart · pypdf · Pillow · pypdfium2（后三项仅 PDF 分页用，缺了自动降级）>=0.0.9,<1
```

`requirements-dev.txt` 额外 `pytest>=8,<9`。`scripts/make_favicon.py` 单独需要 `cairosvg` + `Pillow`，服务本身不依赖。

⚠️ 别用新版 Homebrew 装 Python（已移除 10.9–10.14 支持）；conda 环境自带 CA，不用跑 `Install Certificates.command`，python.org pkg 则**必须**跑。永远用 `python -m pip`，别用 `pip3`。

---

## 5. 快速部署

```bash
# 1) 环境（已有 conda py312 就跳过安装）
conda activate py312
python -c "import ssl,sqlite3,lzma,ctypes,zlib,readline; print('modules OK')"
python -c "import httpx; print('TLS OK', httpx.get('https://api.deepseek.com',timeout=10).status_code)"  # 401 = 握手成功

# 2) 装依赖
cd mojave-harness
python -m pip install -r requirements.txt

# 3) 启动（AGENT_ROOT 启动时定死，一个项目一个进程一个端口）
export AGENT_ROOT="$HOME/agents/projA"
export AGENT_PATH="/opt/miniconda3/envs/py312/bin:/opt/miniconda3/bin:/usr/local/bin"
export DEEPSEEK_API_KEY=sk-xxx
python app.py                         # http://127.0.0.1:8765
```

浏览器打开 `http://127.0.0.1:8765/`。第一句可以发：

> 在 demo 子目录写一个 README.md，三行内容，然后用 read_file 读一遍确认。

**升级**：在 `mojave-harness` 的上一级目录 `unzip -o` 覆盖后重启即可。包里不含 `harness.db` / `workspace` / `uploads` / `logs` / `backups` / `memory` / `skills`，**数据天然全在，不用动数据库**；schema 变更启动时自动建表补列并先备份。升级后 **⌘⇧R 强刷**。

**测试**：`make PY=python test`（conda 里没有 `python3.12` 这个命令名）→ 沙盒 245 passed / 1 skipped，Mojave 装了 CLT 应为 246 全绿。

完整环境变量、设置页配置、界面操作与验收清单见 [`docs/user-guide.md`](docs/user-guide.md)。

---

## 6. 安全模型（一句话版）

`safe()` 只约束 Python 侧文件工具；一旦你在红色强制卡上点「允许一次」，那条 bash 就以**当前用户权限**执行——**审批是 UX 层，不是 OS 沙箱**。真隔离请：专属低权限账户 / 虚拟机、项目目录单独挂载、先 `git init` 便于回滚、服务只监听 `127.0.0.1`（Mojave 已停止安全更新）。完整三层防线见 [`docs/architecture.md`](docs/architecture.md) 与用户指南第 3.3 节。

---

## 7. 详细文档

| 文件 | 内容 |
|---|---|
| [`README.md`](README.md) | 本文件：产品是什么、特点、功能、依赖、快速部署 |
| [`docs/release.md`](docs/release.md) | 从原型到 v0.6.5 的全部发布与开发记录；**v0.5.12 的七轮同版本补充合并在 `## v0.5.12` 一节** |
| [`docs/architecture.md`](docs/architecture.md) | 应用架构（含 **48 个后端接口清单**）/ 技术架构 / 数据架构、模块依赖、SQLite 表、安全边界 |
| [`docs/user-guide.md`](docs/user-guide.md) | 全部环境变量与设置项、安装、界面使用、验收清单、已知边界 |
| [`docs/prompt-notes.md`](docs/prompt-notes.md) | 与 DeepSeek Harness 官方提示词的原文对照与本应用的取舍 |
| [`docs/prd-summary.md`](docs/prd-summary.md) | 功能点盘点与扩展建议（含逐版本实现对照） |
| [`docs/doc-layout.md`](docs/doc-layout.md) | 文档布局约定：新增 md 放 docs/、不用中文命名 |
| [`LICENSE`](LICENSE) | MIT 许可 |

---

## 8. 许可

MIT（见 [`LICENSE`](LICENSE)）。绿色鲸鱼图标沿用 DeepSeek Harness 前端同一份 SVG path 改色，商标归 DeepSeek，仅本机自用。

---

## v0.6.5 新增（两分支同版）

- `office` 工具：读写 `.docx` / `.pptx` / `.xlsx`，生成的文件在右侧「生成文件」清单可直接下载。
- `mysql` 工具：只读免审批、写库弹审批卡；凭据走环境变量 `MYSQL_USER` / `MYSQL_PASSWORD`，
  地址 / 端口 / 默认库在设置页「数据库」分组。
- 顶栏新增「工具」页，展示全部 15 个工具的说明、参数、守卫分级与依赖状态。
- `deploy/start.sh` 启动示例；`VERSION` + `scripts/check_version.py` 保证两分支版本号一致。
- 新增可选依赖：`python-docx` / `python-pptx` / `openpyxl` / `PyMySQL`；
  装不上不影响启动，只影响对应工具。详见 `docs/user-guide.md` 的 v0.6.5 章节。
