# mojave-harness 简版 PRD · 功能点说明与扩展建议

| 项 | 内容 |
|---|---|
| 文档版本 | v3.6（功能盘点稿 + v0.3 实现对照 + v0.3.1 实机反馈 + v0.3.2 站点图标 + v0.4.0 十八项 + v0.4.1 九项 + v0.4.2 八项 + v0.4.3 标题方案 + v0.5.0 九项 + v0.5.1 五项 + v0.5.2 七项 + v0.5.3 守卫梳理 + v0.5.4 审批卡归位 + v0.5.5 标题截断 + v0.5.6 三条修订 + v0.5.7 推理强度 + v0.5.8 审计提示归位 + v0.5.9 提示彻底移除 + v0.5.10 删除按钮悬浮 + v0.5.11 搜索/AI复核/规则页 + v0.5.12 界面精简与分页 + 同版本文档重组 + 架构接口清单 + M01/M04 + 新会话欢迎页 + 滚动条配色 + 用户标签 + 外网代理，见第 8~33 节） |
| 日期 | 2026-11-27 |
| 对应实现 | 盘点基准为 v0.2；**第 3 节的 P0/P1 已在 v0.3 全部实现**，实现包为 `mojave-harness.zip`（v0.3：`app.py` + `harness/` 6 模块 + `index.html` + `tests/` 32 用例） |
| 运行环境 | macOS 10.14 Mojave + CPython 3.12 + fastapi / uvicorn / httpx；服务端纯 Python，前端单文件原生 HTML+JS |
| 盘点口径 | 只依据已落盘代码，不把「设计上打算做」算作「已有」；每条标注验证状态 |

---

## 1. 实用性目标与验收标准

**一句话目标**：在老 Mac 上，用纯 Python 3.12 做一个能真正干活的本地 Agent —— 在**指定项目目录**里闭环完成「建项目 → 写代码 → 跑测试/构建 → 看报错 → 修改 → 交付结论」，过程可见、可中断、可追溯、安全可控，而不是一个能聊天的演示页面。

按使用强度分两层，本 PRD 以 **L1 为必须达成**，L2 作为扩展判断依据：

| 层级 | 目标 | 验收标准（可勾） |
|---|---|---|
| **L1 个人本机开发可用** | 单人在自己 Mac 上，拿它做一个真实小项目 | ① 能指定任意项目根目录；② 能调起本机 PATH 里的 CLI 与脚本（含 venv / node / git / make）；③ 能建子目录并在其中多轮写码、装依赖、跑测试；④ 流式看到每一步 Thought / Action / Observation；⑤ 长任务与危险动作可控；⑥ 刷新/断线后会话不丢；⑦ 出问题能查到哪一步执行了什么 |
| **L2 小团队 / 近生产可用** | 多人共用、可审计、可运维 | ⑧ 身份鉴权与权限分级；⑨ OS 级隔离而非 UX 审批；⑩ 用量/成本可见；⑪ 日志轮转、备份、迁移、监控；⑫ 自动化测试与发布流程 |

**当前结论**：**L1 的「能力面」基本齐了，但「可靠性面」和「安全硬边界」还差最后一公里；L2 基本未覆盖。** 更关键的是，**所有依赖真实模型的路径都还没端到端验证过**（沙盒无 API key），这是当前最大的未知项，优先级高于任何新功能。

完成度速览：

| 能力域 | 完成度 | 判断 |
|---|---|---|
| TAO 核心循环 | 85% | 循环、分片 tool_calls、多 Step、步数上限都有；缺取消与并行 |
| 工具体系 | 80% | 7 个工具覆盖开发主链路；缺持久终端、后台任务、diff |
| 上下文与会话 | 75% | 压缩、持久化、补发都有；计数是粗估，补发不续跑 |
| 审批与安全 | 55% | UX 审批完备且 fail-safe；**不是 OS 级隔离**，项目模式下基本放开 |
| Web 与流式 | 80% | 双层 SSE、审批卡、历史恢复、补发齐全；缺停止按钮与结构化卡片 |
| 运行环境适配 | 90% | Mojave 的证书、shell、工具链、SQLite 坑都处理了 |
| 工程可靠性 | 40% | 无测试套件随包、无日志轮转、无迁移、无监控、无端到端联调 |
| 多人 / 生产 | 10% | 仅回环监听 + 单机串行，无鉴权 |

---

## 2. 已有功能（逐项对照）

状态说明：`✅ 已有` / `⚠️ 部分`；验证状态：`自测通过` / `冒烟通过` / `未端到端验证`。

### A. 核心循环（F01–F08）

| 编号 | 功能点 | 状态 | 实现依据 | 验证 |
|---|---|---|---|---|
| F01 | TAO 循环：一个 Turn 含多个 Step，Observation 回填后再请求模型 | ✅ | `agent()` 的 `for step in range(MAX_STEPS)`，tool 结果 append 进 `msgs` | 自测（压缩边界）+ 冒烟（不含模型） |
| F02 | 流式下 `tool_calls.arguments` 按 `index` 分片累积、拼完才解析 | ✅ | `llm()` 中 `acc["tool_calls"]` 缓冲 | 未端到端验证 |
| F03 | 上层 SSE 逐 delta 推 `answer` / `thought`，下层 `StreamingResponse` 转发 | ✅ | `emit(persist=False)` + `sse()` + 前端 `ReadableStream` | 未端到端验证 |
| F04 | 无工具调用即结束本轮；异常与超步数都发 `error` / `done` | ✅ | `agent()` 的 break / for-else | 自测（SSE 帧）+ 冒烟 |
| F05 | 同会话串行锁，避免连发消息交错 | ✅ | `TURN_LOCKS[sid] = asyncio.Lock()` | 逻辑自测未覆盖并发 |
| F06 | 系统提示词按运行模式动态拼接（普通 / 项目开发） | ✅ | `SYSTEM` + `if PROJECT_MODE` 分支 | 自测（模式开关） |
| F07 | thinking 模式：`reasoning_content` 单独推送并随下一轮回传 | ⚠️ | `THINKING=1` 时 `payload` 与 `a["reasoning_content"]` | **未验证**；模型版本差异（V4/legacy 回传规则相反）需实机确认 |
| F08 | 单 Turn 步数上限 30、模型请求超时 180s / 连接 20s | ✅ | `MAX_STEPS`、`httpx.Timeout` | 配置自测 |

### B. 工具体系（F09–F18）

| 编号 | 功能点 | 状态 | 实现依据 | 验证 |
|---|---|---|---|---|
| F09 | `bash`：调本机 PATH 里任意 CLI / 脚本，含组合命令 | ✅ | `subprocess.Popen([SHELL_BIN, "-c", cmd])` | 自测（pwd / 花括号 / 超时） |
| F10 | `workdir` 指定子目录，路径受 `AGENT_ROOT` 约束；不存在时给明确错误 | ✅ | `args["workdir"]` → `safe()` → `cwd` | 自测（越界 / 不存在） |
| F11 | 完整登录环境继承 + 服务端密钥剔除 | ✅ | `build_env()` / `SERVER_ENV_DENY` | 自测（VIRTUAL_ENV 拿到、key 拿不到） |
| F12 | `AGENT_PATH` 注入 pyenv / nvm / conda shim | ✅ | `build_env()` 优先用注入值 | 自测 |
| F13 | 超时 `killpg` 整个进程组、输出截断、只读文件大小上限 | ✅ | `run_bash` / `clip()` / `run_read` 512KB / `run_grep` 2MB | 自测（sleep 3 timeout 1） |
| F14 | `read_file` / `write_file`（整文件覆盖，自动建父目录）/`edit_file`（唯一字符串精确替换） | ✅ | `RUNNERS` | 自测（写入/修改/多次匹配报错） |
| F15 | `glob_files` / `grep_files`：纯标准库，跳过 `.git` / `node_modules` / 二进制 | ✅ | `Path.glob` + Python `re`，不依赖系统 grep | 自测 |
| F16 | `web_search`：DuckDuckGo HTML，零 key，失败返回明确 Observation | ⚠️ | `run_web_search()` | **未验证**；国内网络常不可达，换后端要改代码，未配置化 |
| F17 | 工具异常统一转成 `[错误] …` 作为 Observation 喂回模型（错误不终止循环） | ✅ | `run_tool()` 的 try/except | 自测 |
| F18 | 工具 schema 只暴露 `name/description/parameters`，内部字段不进模型请求 | ✅ | `TOOLS` + `to_api()` 过滤 `compacted` | 自测 |

### C. 上下文与会话（F19–F28）

| 编号 | 功能点 | 状态 | 实现依据 | 验证 |
|---|---|---|---|---|
| F19 | 上下文压缩：超阈值调模型生成结构化摘要，替换旧消息并落库 | ✅ | `maybe_compact()` / `SUMMARIZER` | 自测（mock 摘要成功分支） |
| F20 | 压缩边界不拆散 `assistant(tool_calls)` 与其 `tool` 结果 | ✅ | `while cut > 0 and body[cut]["role"] == "tool"` | 自测 |
| F21 | 摘要接口失败降级为硬截断，本轮不崩 | ✅ | `summarize()` 返回 `None` 分支 | 自测（降级分支） |
| F22 | 保留最近 `KEEP_RECENT` 条完整消息，已有摘要可再压缩 | ✅ | `parts` 收集 `compacted` 消息 | 自测 |
| F23 | token 估算（字符数 / 2.6 中英混合折中）与 `usage` 事件、前端进度条 | ⚠️ | `estimate()` | 自测；**粗估非官方计数**，压缩时机可能偏早/偏晚 |
| F24 | SQLite 四表：`sessions` / `messages` / `events` / `approvals` | ✅ | `SCHEMA` | 冒烟（增删改查） |
| F25 | 消息按序整体替换写入，压缩后仍一致；会话列表与删除 | ✅ | `save_messages()` / `list_sessions()` / `delete_session()` | 自测 + 冒烟 |
| F26 | 事件单调递增 `seq` 作 SSE `id:`，支持 `/events?since=N` 断线补发 | ✅ | `append_event()` / `events_since()` | 自测 + 冒烟 |
| F27 | 流式 delta 不逐条入库，每 Step 落 `answer_full`；补发时覆盖重建回答 | ✅ | `emit(persist=False)` + 前端 `replay` 模式 | 自测（事件序号） |
| F28 | 刷新页面恢复历史（含摘要卡、工具调用、观察记录、配置卡） | ✅ | `/history/{sid}` + `openSession()` | 冒烟（空会话）；有内容的历史渲染未端到端验证 |

### D. 审批与安全（F29–F37）

| 编号 | 功能点 | 状态 | 实现依据 | 验证 |
|---|---|---|---|---|
| F29 | 只读工具 + 只读命令白名单（`ls/cat/find/git status…`）自动放行 | ✅ | `READONLY_CMDS` / `GIT_READONLY` | 自测（14 组用例） |
| F30 | 写文件 / 编辑 / 未知工具 / 元字符命令 / 非白名单命令弹审批卡 | ✅ | `approval_required()` | 自测（双模式） |
| F31 | 三档决策：允许一次 / 本会话始终允许 / 拒绝；超时 180s **默认拒绝** | ✅ | `ask_approval()` + `/approve/{aid}` | 冒烟（404 路径）+ 逻辑自测 |
| F32 | 拒绝当作 Observation 回填，引导模型改走只读路径而非重试 | ✅ | `agent()` 的 else 分支文本 | 逻辑核对 |
| F33 | 审批记录落 `approvals` 表可审计 | ✅ | `record_approval()` / `finish_approval()` | 自测（DB 写入） |
| F34 | 项目开发模式：写文件免卡、`PREAUTH_CMDS` 预授权、组合命令按段检查首 token | ✅ | `PROJECT_MODE` / `project_preapproved()` | 自测（放行/拦截各 8 组） |
| F35 | 带路径命令按文件名判定（`.venv/bin/pip` → `pip`） | ✅ | `toks[0].rsplit("/", 1)[-1]` | 自测 |
| F36 | 命令替换（反引号 / `$(...)`）、残留重定向一律不放行 | ✅ | `project_preapproved()` 前置检查 | 自测 |
| F37 | 「始终允许」粒度：项目模式按「首 token + workdir」，普通模式精确匹配 | ✅ | `call_key()` | 自测 |
| — | **工作区硬边界** | ⚠️ | `safe()` **只约束 Python 侧文件工具与 workdir**；bash 内写绝对路径不受限 | 自测仅覆盖 Python 侧越界 |

### E. Web 与交互（F38–F44）

| 编号 | 功能点 | 状态 | 实现依据 | 验证 |
|---|---|---|---|---|
| F38 | 单文件前端，零 Node / 零构建；`fetch` + `ReadableStream` 读 SSE | ✅ | `index.html` | JS 语法检查 |
| F39 | 会话列表 / 新建 / 删除 / 切换，标题取首条消息前 40 字 | ✅ | `/sessions*` + `refreshSessions()` | 冒烟 |
| F40 | 审批卡实时渲染、按钮禁用、结果回写状态 | ✅ | `approval_request` / `approval_result` 分支 | 未端到端验证 |
| F41 | 思考过程折叠面板、工具调用卡、观察卡、压缩卡、错误卡、配置卡 | ✅ | `render()` 各 case | 未端到端验证 |
| F42 | 运行配置卡显示工作区 / shell / 模式 / 超时 / 上下文预算 | ✅ | `meta` 事件 + `configShown` | 冒烟（启动日志同值） |
| F43 | 断线补发并提示「可继续发消息」 | ✅ | `replay()` | 未端到端验证 |
| F44 | 响应式 CSS（窄屏会话栏横向滚动）、Enter 发送 / Shift+Enter 换行 | ✅ | `@media` / `keydown` | 静态检查 |

### F. 运行环境与健壮性（F45–F49）

| 编号 | 功能点 | 状态 | 实现依据 | 验证 |
|---|---|---|---|---|
| F45 | 固定回环监听 `127.0.0.1`，uvicorn `--loop asyncio --http h11` 规避旧系统编译 | ✅ | `__main__` | 冒烟（真实启动） |
| F46 | shell 自动探测 `/bin/zsh`，缺失回退 `/bin/bash`（绕开 bash 3.2） | ✅ | `SHELL_BIN` | 冒烟（沙盒回退 bash） |
| F47 | SQLite 启动时写事务探测；运行中 `disk I/O error` 带现有数据回退内存库并重试 | ✅ | `db_init()` / `db_safe()` / `_fallback_to_memory()` | 冒烟连跑 6 次全绿 |
| F48 | 环境变量配置化（约 20 项），启动打印当前模式与关键参数 | ✅ | 文件头常量 + `__main__` | 冒烟 |
| F49 | Mojave 部署说明（官方 pkg、证书脚本、Homebrew 弃用、CLT 版本） | ✅ | `README.md` | 文档核对 |

### G. 路由清单（8 个）

`GET /`（静态页）· `GET/POST /sessions` · `DELETE /sessions/{sid}` · `GET /history/{sid}` · `GET /events/{sid}?since=` · `POST /chat/{sid}` · `POST /approve/{aid}`

---

## 3. 未做功能与必要性判断

按「是否挡住 L1 实用性目标」排序。**必要性结论：优先 P0 的第 1/2/3/5 项，其余按需；P2 在当前目标下不建议投入。**

### P0 — 挡住真实开发，建议先做

| 编号 | 缺口 | 为什么影响实用性 | 最小实现建议 | 量级 |
|---|---|---|---|---|
| G01 | **OS 级隔离** | 项目模式下 `rm / python3 / curl / git reset` 已预授权，`safe()` 管不到 bash 里的绝对路径；一次幻觉或一次注入就能删工作区外文件、出网、装包。当前「安全」只是 UX 审批 | 进程跑在专属低权限账户或虚拟机；macOS 用 `sandbox-exec` Seatbelt profile 限制文件读写与网络；**代码侧先补** bash 命令的绝对路径/`..` 静态扫描（缓解，不替代隔离） | 中 |
| G02 | **端到端联调** | F02/F03/F07/F16/F19/F28/F40/F43 全都没跑过真实模型；工具分片、thinking 回传规则、SSE 双层是否真能闭环，目前只是逻辑正确 | 用真实 key 在 Mac 上跑「建 Flask 项目 → 写测试 → pytest → 修 → 答」全流程，逐条勾第 6 节验收清单；把自测脚本固化进包 | 小 |
| G03 | **任务取消 / 停止** | 发出去只能等 `MAX_STEPS=30` 或 bash 300s 超时；模型跑偏时只能杀进程，`agent()` 是 `create_task` 无句柄 | 每个 Turn 生成 `turn_id`，前端加「停止」按钮 → `POST /cancel/{turn_id}` → `asyncio.Event` 在 Step 边界检查、`killpg` 当前子进程 | 小 |
| G04 | **断线续跑 / 运行状态可见** | 补发只补显示；后台 `agent` task 断线后仍在跑并写库，前端却显示「完成/中断」，用户再发消息会被会话锁排队，容易误判卡死 | `runs` 表记录 Turn 状态（running/done/cancelled），前端按 `/status/{sid}` 轮询；补发时区分「已结束」与「仍在跑」，禁止在 running 时重复提交 | 中 |
| G05 | **持久终端 / 后台任务** | `npm install`、dev server、全量测试、watch 模式没法后台运行再轮询；同步最多等 300s，且每次都是新 shell | 加 `job_start` / `job_output(job_id, wait, timeout_ms)` / `job_kill`，进程组 + 输出环形缓冲；或直接引入持久 PTY | 中 |
| G06 | **并行工具调用** | `for t in c["tool_calls"]` 全串行，多个只读 `grep/glob/read` 本可并发；长任务 Round Trip 累积明显 | 只读工具用 `asyncio.gather` 并发（限 4~8），写工具仍顺序执行；保持 tool 结果按 id 回填顺序 | 小 |
| G07 | **真实 token / 用量 / 成本** | `estimate()` 是字符除以 2.6，压缩时机不准；无 usage 统计，无法判断一次任务烧了多少 | 用响应里的 `usage` 字段累计，模型不支持时接 tiktoken 估算；前端显示本轮/累计 token 与预估费用 | 小 |
| G08 | **审批状态持久化** | `PENDING` 与 `ALWAYS` 都在内存，重启即失效；服务重启时等待中的审批会卡到 180s 超时才自动拒绝 | `ALWAYS` 落表（带作用域与过期时间）；启动清理 `status=pending` 的孤儿审批为 `denied:restart` | 小 |

### P1 — 提升体验与可运维性，值得做

| 编号 | 缺口 | 价值 | 建议 |
|---|---|---|---|
| G09 | diff / 文件变更视图 | 现在只看到「已写入」「已修改」，审不了改了什么，回滚靠自己 `git diff` | `write/edit` 前后存快照，推 `diff` 事件，前端并排渲染 |
| G10 | 文件上传 / 下载 | 生成物、日志、二进制没法取回；模型也读不了用户给的素材 | `POST /upload` + `GET /files/{path}`（仍受 `safe()`） |
| G11 | 结构化工具卡片 | 现在全是 `<pre>` 纯文本，终端/diff/搜索/错误无区分，长输出刷屏 | 工具返回 `{type, payload}`，前端分卡渲染 + 折叠 + 复制 |
| G12 | git 工作流封装 | 现在全靠模型自己敲 `git add/commit`，容易漏或写错 | 加 `git_snapshot` / `git_rollback` 工具，Turn 开始自动打快照 |
| G13 | 多模型切换与密钥管理 | `DS_MODEL` / `DS_BASE_URL` 只能环境变量 + 重启 | 配置页 + `/config` 接口，密钥只存服务端内存不回前端 |
| G14 | 搜索后端配置化 | DDG 国内不可达，换 SearXNG / 博查 / Tavily 要改 `run_web_search()` | 抽成 `SEARCH_BACKEND` + 适配器，失败自动降级到本地 grep |
| G15 | 审计 UI | `approvals` 表有数据但无界面，出事只能查库 | 会话详情页列出所有审批与工具调用，支持按时间回放 |
| G16 | 自动化测试 / CI 随包 | 目前只有一次性自测脚本，未随包交付；改动后无回归保障 | 把自测 + 冒烟固化成 `tests/`，加 `pytest`，附 `make test` |
| G17 | 日志轮转 / DB 备份与迁移 | 长期跑 `harness.db` 无备份、schema 无版本号、日志无限增长 | 加 `schema_version` 表、定时备份、日志按天切分 |
| G18 | 限流 / 幂等 | 重复点击发送会排队两个 Turn；无并发上限 | `Idempotency-Key` + 全局并发信号量 |
| G19 | 压缩策略可配 | 摘要模型、阈值、硬截断保护写死在代码里 | 加 `SUMMARIZE_MODEL` / `COMPACT_MODE`，超长时优先保 tool 结果 |
| G20 | 长 Observation 折叠与引用 | 30K 字符输出直接铺满屏幕 | 默认折叠，显示首尾各 N 行，可展开/复制 |

### P2 — 当前目标下**不建议**现在做

理由：与「个人本机自用」目标冲突，或会显著破坏单文件/零依赖的简洁性，投入产出比低。

- 多用户鉴权、权限分级、HTTPS、公网部署（Mojave 已停安全更新，服务应保持回环 + 单机）
- 插件体系 / 事件总线 / 子 Agent 委派（官方 Harness 的架构复杂度，当前单文件不需要）
- 多模态输入、图片理解、语音
- 远程沙箱、分布式执行、K8s
- 移动端深度适配、国际化、主题系统
- 计费系统、配额商城类能力

---

## 4. 建议扩展路线

| 阶段 | 目标 | 内容 | 完成定义（DoD） |
|---|---|---|---|
| **第 0 期：先验证**（最先做） | 把「逻辑正确」变成「真能跑」 | G02 端到端联调 + 固化 G16 测试 | 真实 key 下完成一次「建项目→写码→pytest 失败→修复→通过→总结」全流程，12 类 SSE 事件均可观察，自测/冒烟进包 |
| **第 1 期：能放心干活** | 补齐 L1 的安全与可控 | G01 隔离、G03 取消、G04 状态可见、G08 审批持久化 | 越权 bash 被 OS 拦住；任何时刻可停止；刷新页面能看出「还在跑」；重启后审批规则不丢 |
| **第 2 期：能干长活** | 支撑真实项目体量 | G05 后台任务、G06 并行、G07 用量、G09 diff、G12 git 快照 | `npm install` 可后台轮询；多只读搜索并发；每次改动可审阅可一键回滚；成本可见 |
| **第 3 期：好维护** | 从原型变工具 | G10/G11/G13/G14/G15/G17/G18/G19/G20 按需取 | 有审计页、有配置页、有回归测试、有备份 |
| **第 4 期（仅当需要 L2）** | 团队可用 | 鉴权 / HTTPS / 监控 / 远程沙箱 | 通过多人并发与安全评审 |

**取舍建议**：如果只做一个人的开发助手，做到第 2 期就够用，第 3 期挑 G09 / G11 / G16 即可；P2 全部延后。

---

## 5. 风险与边界清单

| 风险 | 现状 | 影响 | 缓解 |
|---|---|---|---|
| 审批 ≠ 沙箱 | 项目模式下高危命令免卡，`safe()` 管不到 bash 绝对路径 | 不可逆的真实动作 | 低权限账户 / 虚拟机 / Seatbelt；项目目录单独挂载；先 `git init` |
| 模型链路未验证 | 无真实 key，`tool_calls` 分片、thinking 回传、压缩摘要均未实跑 | 可能首跑即失败 | 第 0 期优先；先关 `THINKING` 跑通基础链路 |
| Mojave 已停安全更新 | 只监听 `127.0.0.1` | 局域网暴露即高危 | 保持回环，不配反向代理到公网 |
| 证书 / 运行时 | 依赖 `Install Certificates.command`、3.12.6+ pkg、旧 CLT | pip 与 API 全挂 | 按 README 自检 `ssl/sqlite3/lzma/ctypes` |
| SQLite 落盘 | 沙盒测的是内存回退路径 | Mac 上行为未实测 | 首启确认 `harness.db` 生成且可写；回退会打印警告 |
| 上下文压缩 | 粗估 + 模型摘要，摘要本身可能丢细节 | 长任务「失忆」 | 关键信息写进项目文件而非只靠对话；调 `KEEP_RECENT` |
| 无取消 / 后台任务 | 长命令只能等或超时 | 卡住时只能杀进程 | 第 1/2 期补 |
| 单机串行 | 跨会话不互斥、无限流 | 多会话并发时 DB 争用 | 保持单人使用；需要时补 G18 |

---

## 6. 本机验收清单（L1）

在 Mojave 上按顺序勾，勾完即代表达到「个人本机开发可用」：

- [ ] `python3.12 -c "import ssl,sqlite3,lzma,ctypes,zlib,readline"` 通过；`Install Certificates.command` 已执行
- [ ] `python3.12 app.py` 启动，界面配置卡显示预期 `AGENT_ROOT` / shell / 模式
- [ ] 发一句「在 `demo` 子目录建 Flask 项目并写测试」，能看到 `mkdir` → `write_file` → `pip install` → `pytest` 多 Step 流式输出
- [ ] 带 `workdir` 的命令在正确目录执行；故意传 `../../etc` 被拒绝
- [ ] 故意让测试失败，Agent 能读报错、`edit_file` 修复、再跑通过并给结论
- [ ] 普通模式下写文件弹审批卡；三档决策分别行为正确；180s 不处理自动拒绝
- [ ] 长命令触发超时后进程组被杀，无残留进程
- [ ] 刷新页面历史完整恢复；流中途断网后补发事件且不重复渲染回答
- [ ] 连续对话触发一次压缩，摘要卡出现，后续回答仍连贯
- [ ] 审批记录能在 `approvals` 表查到；`harness.db` 文件真实生成且可写
- [ ] `PROJECT_MODE=0` 与 `=1` 各跑一次，确认默认行为没有被意外放宽

---

## 7. 附录

**环境变量速查**（默认值）：`DEEPSEEK_API_KEY`（必填）· `DS_MODEL=deepseek-v4-flash` · `DS_BASE_URL=https://api.deepseek.com` · `AGENT_ROOT=./workspace` · `AGENT_PATH`（注入 shim）· `PROJECT_MODE=0` · `PREAUTH_CMDS` / `PREAUTH_GIT_SUBCMDS` · `HARNESS_DB` · `CTX_BUDGET=16000` · `KEEP_RECENT=8` · `MAX_STEPS=30` · `APPROVE_TIMEOUT=180` · `MAX_OBS_CHARS=30000` · `BASH_DEFAULT_TIMEOUT=120` · `BASH_MAX_TIMEOUT=300` · `THINKING=0` · `WEB_SEARCH=1` · `PORT=8765`

**SSE 事件类型（12 种）**：`meta` · `usage` · `answer` · `answer_full` · `thought` · `tool_call` · `observation` · `approval_request` · `approval_result` · `compaction` · `error` · `done`

**工具（7 个）**：`bash` · `read_file` · `write_file` · `edit_file` · `glob_files` · `grep_files` · `web_search`

**验证覆盖说明**：本轮已通过 Python 3.12 语法编译、前端 JS 语法检查、纯逻辑自测（双模式审批 / 预授权分段 / workdir 越界 / 环境继承与密钥隔离 / 超时 killpg / 文件工具 / 持久化 / 压缩双分支 / SSE 帧）、真实 uvicorn 启动的 8 条路由冒烟（连跑 6 次）。**未覆盖**：任何真实模型请求、真实流式链路、thinking 模式、联网搜索、浏览器端交互与断线场景。

**v0.1 → v0.2 变更**：新增 `workdir`、完整登录环境继承与密钥剔除、`PROJECT_MODE` 预授权开关、`call_key` 粒度放宽、超时/步数/输出额度调大、运行配置卡；修复输出头 `str.format` 花括号崩溃、SQLite 磁盘错误 500。

---

## 8. v0.3 实现对照（P0 + P1 全部落地）

> 本节是 v1.1 追加。第 3 节的 20 项缺口按原编号全部实现，代码位置见下表；
> 表格中的「状态」取代第 3 节的「待做」判断。

### 8.1 总体变化

- 代码从单文件 `app.py` 拆为 `app.py` + `harness/` 6 个模块，便于测试与维护；服务端仍纯 Python 3.12，前端仍单文件 `index.html`。
- 安全模型重构为**三层**：代码级路径守卫（默认开、不可绕）→ 可选 Seatbelt OS 隔离 → 部署边界。用户强调的「写系统文件肯定需要授权」落实为 `forced` 审批：**禁止「始终允许」、禁止被 `PROJECT_MODE` 预授权覆盖**。
- 运行模型从「一次 HTTP 连接 = 一轮」改为 **RunHub**：事件写 SQLite + 广播给订阅者，断线可 `/stream?since=N` 续看；`runs` 表让「还在跑」可见。
- 新增 `tests/` 32 个用例（v0.3 当时，v0.4.0 已增至 60 个），其中端到端用**本地 mock 模型 + 真实 uvicorn 子进程**（ASGITransport 会缓冲整个 SSE，测不到运行中状态）。

### 8.2 逐项对照

| 编号 | 状态 | 实现 |
|---|---|---|
| G01 | ✅ | `security.guard_command` 的 forced 规则（越界写 / 系统写 / sudo / 命令替换 / 内联脚本带越界路径）；`build_seatbelt_profile` + `SANDBOX_MODE=seatbelt`；`server_env_deny` 剔除密钥 |
| G02 | ✅ 已完成 | 包内有可复现的 **mock 端到端**（完整 TAO、diff、usage、409、幂等、断线续看、取消、压缩、自动标题）；**真实 API key 联调已由用户在 Mojave + conda `py312` 实机完成**：TLS 握手、依赖安装、页面、首句多 Step 任务、md 下载、token 显示全部通过，线上模型也接受了 `include_usage` |
| G03 | ✅ | `POST /runs/{id}/cancel` → `cancel_event` + `Task.cancel()` + `killpg`；前端「■ 停止」 |
| G04 | ✅ | `runs` 表 + `/status/{sid}` + RunHub 订阅 + `/stream/{run_id}?since=N`；断线后台继续跑，前端自动重连补齐并实时收尾 |
| G05 | ✅ | `job` 工具（start/output/kill/status/list），日志落 `logs/jobs/`、进程组、状态入库 |
| G06 | ✅ | `agent.execute_calls` 对只读工具 `asyncio.gather` + `TOOL_SEM`，结果按原顺序回填 |
| G07 | ✅ | `stream_options.include_usage` 累计真实 token，`usage` 表 + `token_usage` 事件 + 顶栏；单价可配（默认 0，不编造价格） |
| G08 | ✅ | `approval_rules` 表（24h 过期）+ 启动清理 pending 孤儿 + 审计页清除按钮 |
| G09 | ✅ | `ToolResult(view='diff')` + `diffs` 表 + 前端 +/- 着色卡片 |
| G10 | ✅ | `POST /upload/{sid}`、`GET /files/{path}`（`safe()` 约束）、`GET /export/{sid}` 导出会话 Markdown |
| G11 | ✅ | `view ∈ terminal/text/diff/search/files/error`，分类图标与样式 |
| G12 | ✅ | `git_snapshot` / `git_log` / `git_rollback`（强制审批）+ `GIT_AUTO_SNAPSHOT` |
| G13 | ✅ | `GET/POST /config`、`POST /config/secret`（只进内存、不落库、不回传）；启动限定项运行时不可放宽 |
| G14 | ✅ | `SEARCH_BACKEND=ddg/searxng/tavily/bocha/custom/off`，失败提示降级 `grep_files` |
| G15 | ✅ | `GET /audit/{sid}` + 前端审计抽屉（审批 / 运行 / 任务 / 变更 / 放行规则） |
| G16 | ✅ | `tests/` 32 用例 + `Makefile` + `requirements-dev.txt` |
| G17 | ✅ | `RotatingFileHandler`(2MB×5)、启动备份 `backups/harness-*.db`（保留 7 份）、`schema_meta` v3 + 幂等补列 |
| G18 | ✅ | 全局轮次信号量 + `Idempotency-Key` + 同会话运行中 409 带 `run_id` |
| G19 | ✅ | `COMPACT_MODE=summary/truncate/off`、`SUMMARIZE_MODEL`、`COMPACT_USE_REAL_TOKENS`、`KEEP_RECENT` |
| G20 | ✅ | 前端超过 `LONG_OUTPUT_CHARS` 显示首尾 + 展开全文 / 复制 |

**额外补齐**（用户本轮明确要求）：`workdir`、完整登录环境继承 + 密钥剔除、`AGENT_PATH`、写 `.md` 文档的工具描述、会话导出 MD、命令分段预授权、流式 delta 不逐条入库、SQLite 磁盘错误自动回退。

### 8.3 完成度重估（对照第 1 节）

| 能力域 | v0.2 | v0.3 | 变化 |
|---|---|---|---|
| TAO 核心循环 | 85% | 95% | 取消、并行、RunHub、用量 |
| 工具体系 | 80% | 95% | 后台任务、git 快照、diff、上传下载 |
| 上下文与会话 | 75% | 90% | 真实 token、压缩策略可配、运行状态、断线续看 |
| 审批与安全 | 55% | 85% | forced 审批、规则持久化、可选 Seatbelt、密钥隔离 |
| Web 与流式 | 80% | 95% | 停止、设置、审计、结构化卡片、折叠、导出 |
| 工程可靠性 | 40% | 85% | 32 用例、mock 端到端、日志轮转、备份、迁移、幂等 |
| 多人 / 生产（L2） | 10% | 10% | **按用户「个人使用」要求明确不做** |

**结论**：L1「个人本机开发可用」的能力面与可靠性面基本齐了；**唯一未闭合的是真实 API key 的端到端验证**（G02），以及 L2 按用户要求永久排除。

### 8.4 仍然存在的风险（不因本版消失）

1. **审批 ≠ OS 沙箱**：forced 卡片上点「允许一次」后，bash 以当前用户权限执行，能写系统文件、出网、删除。默认关闭的 Seatbelt 与低权限账户才是不可绕过的那层。
2. **模型链路实机已通，thinking 仍待验**：`stream_options.include_usage`、流式 `tool_calls` 分片、多 Step SSE 已在 Mojave + 真实 key 上验证通过；只剩 `THINKING=1` 的 `reasoning_content` 回传规则未实机确认（V4 与 legacy 规则相反），建议保持关闭。
3. **Mojave 已停安全更新**：服务保持 `127.0.0.1`，不配公网反向代理。
4. **Seatbelt 为可选实验项**：profile 用「按 subpath deny 写」避免误伤工作区，但开启后 `brew install`（写 `/usr/local`）会被 OS 拦，需自行确认在你的机器上生效。
5. **无持久 PTY**：`job` 是后台进程 + 日志，不是交互终端；TTY 类命令仍会卡到超时。
6. **压缩仍是粗估**：默认字符数 / 2.6，可切真实 token 触发。

---

## 9. v0.3.1 · Mojave 实机反馈与修订（v1.2 追加）

用户环境：macOS 10.14 Mojave，brew Python 3.7.2（`/usr/local/bin/python3`）+ miniconda 的 `py312` 环境（`/opt/miniconda3/envs/py312`）。最终**未安装 python.org 3.12.10**，直接用 conda `py312`：`httpx.get('https://api.deepseek.com')` 返回 `TLS OK 401`、`python -m pip install -r requirements.txt` 成功、页面打开、`pytest` 33 passed（当时用例数，Mojave 有 git 所以无 skip）。

### 9.1 实机结果

| 验收项 | 结果 |
|---|---|
| conda 自带 CA 链 | ✅ 无需 `Install Certificates.command`（python.org pkg 才需要） |
| 依赖隔离 | ✅ `python -m pip` 只装进 `py312`，brew 3.7 未受影响 |
| 页面 / 静态资源 | ✅ `uvicorn --loop asyncio --http h11` 在 10.14 正常 |
| 「在 demo 子目录写 README.md 并 read_file 确认」 | ✅ 全流程成功：流式回答、`tool_calls` 分片、2 步 TAO、md 可下载、顶栏真实 token（5901） |
| 测试 | ✅ 33 passed（含 git 快照用例，沙盒里那条是 skip） |
| 唯一 warning | Starlette 的 `PendingDeprecationWarning: Please use import python_multipart instead`，来自上游兼容 shim，功能正常，可过滤 |

### 9.2 用户提出的 6 点反馈与处理

| # | 反馈 | 定性 | 处理 |
|---|---|---|---|
| 1 | 首个任务全部成功 | ✅ 确认 | 真实 key 的端到端链路闭合，G02 收尾 |
| 2 | 「写 `/etc/hosts`」弹出的卡里还有可点的「本会话始终允许」 | ⚠️ **理解偏差 + 1 处体验问题** | 那张卡是模型改走**只读取证**后含 `;` 组合命令触发的普通审批（chip `normal`），不是写系统文件的 forced 卡；真正 forced 卡（图 2）已正确隐藏「始终允许」。但模型**替用户拒绝**了写入，等于绕过审批机制 → 调整系统提示：照常构造命令交给守卫，由用户决定 |
| 3 | 无自动会话标题、不能改名 | ✅ 真缺口 | 第一轮结束后模型生成 ≤18 字中文标题（`session_title` 事件 + 落库）；双击 / ✎ 改名，手动改名永久锁定自动生成；`POST /sessions/{sid}/title`；`AUTO_TITLE` 可关 |
| 4 | 左侧「上传文件」「选择文件」重复 | ✅ 真 bug | 原生 `<input type=file>` 未被 CSS 隐藏（选择器写在了 `.asfoot` 而非 `.ashead`）。现隐藏，只保留输入框右侧紧挨「发送」的 **➕** |
| 5 | 左侧只留居中的「新会话」 | ✅ 排版 | `.ashead` 改 `justify-content:center`，去掉上传按钮 |
| 6 | 全是只读的命令却报「强制批准 · 系统写入」 | ✅ **真 bug（最严重）** | 旧 `has_write_intent()` 把命令里**所有**越界路径（`ls /Applications`、解释器自身 `/opt/.../python3`）当写目标，只要带 `python3 -c` 就 forced。重写为 `find_write_targets()`：只认重定向目标 / `-o` 参数 / `-i` / 写类命令的文件参数；只读目标只进审计。并新增 `split_segments()` 按引号感知切分，避免 `python3 -c "import sys;print(1)"` 里的分号把一条命令切两段 |

### 9.3 修订过程中发现并修复的连带问题

- **系统提示与审批语义冲突**：原提示写「用户不批准就不要尝试」，模型据此自行改走只读取证，用户想验的 forced 卡根本没出现。改为「照常构造命令交给守卫审批，不替用户拒绝；但不许用 `python -c` / 命令替换 / 符号链接隐藏真实写入目标」。
- **SSE 结尾竞态**：`run.status = "done"` 原设在 `emit(done)` 之前，自动标题生成多一次模型往返，制造窗口让 `sse_stream` 看到 `status != running` 且队列空就提前退出，漏掉 `session_title` 与 `done`。修复：状态赋值移到所有事件发完之后；`sse_stream` 增加已发序号集合 `sent` + 结束前重扫 DB 补发。
- 上述两点都由端到端测试捕获，非推测。

### 9.4 验证覆盖

`pytest tests -q` → **39 passed, 1 skipped**（沙盒无 git；Mojave 上应为 40 passed）。新增 6 个回归用例：只读探测命令不误报、只读组合自动放行、真实写操作仍 forced、内联脚本写目标可定位/不可定位、会话标题自动与手动锁定、重命名接口。端到端新增断言 `session_title` 事件与标题落库。

### 9.5 仍待用户勾选（交互项）

强制审批卡在「明确点名 write_file / 重定向」话术下的实际呈现、停止按钮、断线续看、审计页、Seatbelt 可选隔离、`THINKING=1`。详见 README 第 9 节清单。

---

## 10. v0.3.2 · 站点图标（v1.3 追加）

用户反馈：`http://127.0.0.1:8765` 页面没有 favicon，要求用 `https://www.deepseek.com/harness/` 的 favicon，并把蓝色鲸鱼改成绿色。

### 10.1 来源与如实说明

- 沙盒网络策略拒绝直连 `www.deepseek.com` 与 `download.deepseek.com`（403 `policy_default_denied`），页面解析服务也两次失败，因此**没有实时抓到营销页的图标文件**。
- 改从 DeepSeek 官方 Harness 仓库 `apps/web/public/favicon.svg` 取得**同一套鲸鱼轮廓**（50×50 viewBox、单条 path）；该文件是 Harness Web 前端实际使用的 favicon。
- 官方这份是**黑色**鲸鱼（`fill="#000"`），DeepSeek 品牌蓝为 `#4D6BFE`；用户口中的「蓝色鲸鱼」应是官网通用 favicon 的印象。按用户要求统一做成绿色，未保留任何蓝/黑填充。
- 商标归 DeepSeek 所有，仅用于用户本机自用，不做公开分发。

### 10.2 实现

| 文件 / 位置 | 内容 |
|---|---|
| `favicon.svg` | 官方鲸鱼 path + `.whale` 类；`prefers-color-scheme: light` → `#16a34a`，`dark` → 界面主题绿 `#5ee2a0` |
| `favicon.ico` | 16/32/48/64 多尺寸，透明底，栅格色 `#1fb573` |
| `favicon-32.png` / `apple-touch-icon.png` | 32 / 180 px，同色透明底 |
| `app.py` `site_icon()` | 四个 `/favicon*` 路由，带 `Cache-Control: public, max-age=86400`；`/favicon.ico` 同时兜底浏览器默认请求 |
| `index.html` `<head>` | 依次声明 SVG / PNG32 / ICO / apple-touch-icon |
| `scripts/make_favicon.py` | 可选改色脚本，读 `favicon.svg` 的 path 重渲染栅格图；仅它需要 `cairosvg` + `Pillow`，运行时服务零新增依赖 |

**关键兼容性**：Mojave 自带 Safari 不渲染 SVG favicon（Safari 26 之前均不支持），只给 SVG 会「加了但看不见」。因此 ICO/PNG 兜底是必需项，不是冗余。

### 10.3 验证

新增 2 个用例（图标文件绿色且无官方蓝/黑、ICO 头合法、HTML 四个 link 齐全；四个路由 200 + content-type + 缓存头）。全套 `41 passed, 1 skipped`（沙盒无 git；Mojave 上应为 42 passed）。`favicon.svg` 保持纯文本可编辑，改色不需要重新拉官网资源。

> 第 1–7 节是 v0.2 的盘点与建议，第 8 节是 v0.3 的实现结论，第 9 节是 v0.3.1 实机修订，第 10 节是 v0.3.2 站点图标，第 11 节是 v0.4.0 十八项，第 12 节是 v0.4.1 九项，第 13 节是 v0.4.2 八项与 v0.4.3 标题方案，第 14 节是 v0.5.0 九项，第 15 节是 v0.5.1 五项，第 16 节是 v0.5.2 七项，第 17 节是 v0.5.3 守卫梳理，第 18 节是 v0.5.4 审批卡归位，第 19 节是 v0.5.5 标题截断；守卫口径以第 17 节为准，审批卡位置以第 18 节为准，标题长度以第 20 节为准（第 19 节为 v0.5.5 当时方案，已被覆盖）；推理强度以第 21 节为准；审计提示的最终口径以第 23 节为准（第 22 节为 v0.5.8 当时方案，已被覆盖）；会话列表图标以第 24 节为准；搜索 / AI 复核 / 规则页以第 25 节为准；界面精简与分页以第 26 节为准；文档重组以第 27 节为准；架构接口清单以第 28 节为准。


---

## 11. v0.4.0 · 第二轮 Mojave 实机反馈（v1.4 追加）

用户已在 Mojave + miniconda `py312` 上完成真实 key 联调（建 `demo/README.md` → 读回确认 → 下载成功、用量显示正常），随后提交 18 条体验反馈。本节全部为**已实现**状态；第 1–7 节里与此处冲突的旧描述（如 F39「标题取首条消息前 40 字」、G16「32 用例」）以本节为准。

### 11.1 十八项对照

| # | 反馈 | 实现位置 | 验证 |
|---|---|---|---|
| 1 | 消息精确到秒的时间 | `messages.ts`、`events.payload.ts`；`index.html:fmtTime()` 渲染在 `.who` / `.t` 标题行 | `test_message_timestamps_persist`、`test_emit_adds_timestamp` |
| 2 | 刚提交的输入跑到上面中间 | **根因** `/chat` 误用 `sse_stream(run, 0)` 重放历史全部 SSE 事件 → 改 `run.start_seq`；`openSession` 改用离屏 fragment + `openEpoch`/`openInFlight` 消除竞态 | `test_chat_passes_start_seq_not_zero`、`test_sse_stream_replays_only_after_start_seq` |
| 3 | Enter 误发 | 改 **Shift+Enter 发送、Enter 换行**；工作目录输入框 Enter 跳到正文 | 前端静态契约断言 |
| 4 | 自动标题没成功 | 旧模型名下线叠加「模型失败就静默放弃」→ 现在一律用用户首句 18 字兜底，必定发 `session_title(source=fallback)` | `test_auto_title_fallback_in_real_run_loop`（真实主循环） |
| 5 | ddg 总超时 | 默认后端 `auto`：ddg-lite → Bing → ddg-html 依次快速尝试；`SEARCH_TIMEOUT 8.0`；全失败明确列出原因 + 提示 `grep_files` | `test_parse_search_html_flavors`、实跑 0.66s 返回 |
| 6 | 输入框太矮 | `textarea` 62px → 104px，按钮底部对齐，日志留白加大 | 静态断言 |
| 7 | 复制按钮独占一行 | 「复制 / 展开全文 / 下载」移入 `.tacts` 标题行靠右；审批三按钮仍单独成行 | 静态断言 |
| 8 | 工作区内写文件不该审批 | `guard_path()` 与 `guard_command()` 第 6 分支：明确写目标全在会话工作目录内 → `auto`；工作区外仍 `forced` 且禁 always；`git_rollback` 保留一次确认（防覆盖丢代码） | `test_inside_writes_auto_outside_writes_forced`、`test_guard_path_and_modes` |
| 9 | 三类内容分不清 | 用户右对齐 `#1c2a3c`、Agent 左对齐 `#15251d`、过程卡 `#141821` + 左侧色条；无渐变/花哨装饰 | 静态断言 |
| 10 | Markdown 纯文本 | 内置零依赖 `markdown()`：标题 / 表格 / 代码块 / 列表 / 引用 / 粗斜体 / 链接；**先 `esc()` 再渲染**，流式 `requestAnimationFrame` 合帧 | Node 实跑 `MARKDOWN_OK`（含 XSS 转义验证） |
| 11 | 升级保留会话 | zip 不含 `harness.db` / `workspace` / `uploads` / logs / backups / snapshots → 原目录上一级别覆盖即全保留；`db_init()` 自动 `ALTER TABLE`；README 新增「升级与会话保留」含全新目录搬迁脚本与 `HARNESS_DB` 外置方案 | 打包排除清单核对 |
| 12 | 保存设置没反馈 | **根因** 回调里 `showConfig()` 重建抽屉把刚写入的提示抹掉 → 改为不重建 + 行内绿字 + 顶部 toast | 静态断言（含注释锚点） |
| 13 | 默认模型名 | `DS_MODEL=deepseek-flash`（DeepSeek-V4.1-Flash-1017）；`MODEL_UPGRADES` 迁移两个下线旧名 | `test_defaults_v040`、`test_config_upgrade_from_old_db_values` |
| 14 | 新会话指定工作目录 | `POST /sessions {workdir}` + `_normalize_workdir()`（相对、禁 `..`/绝对/变量、自动 mkdir）；写入 `sessions.workdir` 后**无修改接口**；`SESSION_BASE` ContextVar 贯穿 `tools.safe` / `security._expand` / bash cwd / git / glob / grep / 上传下载 | `test_session_workdir_create_validate_and_lock`、`test_session_workdir_is_locked`、`test_session_workdir_confines_paths_and_guard`、`test_run_bash_defaults_to_session_workdir`、`test_upload_download_scoped_to_session_workdir` |
| 15 | 列表排序与按天聚合 | `ORDER BY created_at DESC, rowid DESC`，重命名不改顺序；`daygroup`（今天 / 昨天 / 日期）sticky，保留滚动条 | `test_sessions_sorted_by_created_at_and_rename_keeps_order` |
| 16 | footer 压住滚动条 | `footer{right:15px}`（含窄屏媒体查询） | 静态断言 |
| 17 | 按钮名 | 「导出 MD」→「导出会话」；导出内容额外带每条消息时间 | 静态断言 + 路由测试 |
| 18 | 16K 太少 | `CTX_BUDGET=65536`；`DEFAULT_UPGRADES` 把老库里恰好等于 16000 的值迁移，用户主动改过的值保留 | `test_defaults_v040`、`test_config_upgrade_from_old_db_values` |

### 11.2 schema 与兼容性

`SCHEMA_VERSION 3 → 4`：`messages.ts REAL`、`sessions.workdir TEXT`。老库由 `EXTRA_COLUMNS` 幂等 `ALTER TABLE` 补齐，启动时自动备份到 `backups/`。`db.to_api()` 改为字段白名单，避免把 `ts` / `compacted` 发给模型接口。配置表里**仅等于旧默认值**的记录自动迁移，用户自定义值一律尊重。

### 11.3 验证与残留风险

- `make PY=python test` → v0.4.0 时 **59 passed, 1 skipped**；v0.4.1 增至 **64 passed, 1 skipped**（沙盒无 git；Mojave 装 Xcode CLT 应为 65 passed）。Python `compileall`、前端 JS 语法、Markdown 渲染函数实跑、zip 完整性全过。
- **残留**：真实 key 下 `deepseek-flash` 的 `stream_options.include_usage` / `thinking` 回传规则、以及 65536 粗估预算与模型实际 1M 上下文的匹配程度，仍以你本机一次性联调为准；`auto` 搜索在国内网络下 Bing 可用、ddg 常不可达，属于预期行为，需要稳定结果建议填 Tavily / 博查 key。
- **安全口径未放松**：写工作区外仍是红色强制卡、禁止「始终允许」、预授权不能绕过；工作区内免审批是按你「怕把系统搞坏」的边界主动收窄，不是取消守卫。

---

## 12. v0.4.1 · 第三轮 Mojave 实机反馈（v1.5 追加）

| # | 反馈 | 实现位置 | 验证 |
|---|---|---|---|
| 1 | 保存设置报 `EVENT_RETENTION_DAYS 必须为正整数` | `config.NON_NEGATIVE_INT_KEYS` + `validate_cfg()`：`0` 对「事件保留天数 / 备份份数」是合法语义，仅这两个键允许 0 | `test_zero_int_config_validation` |
| 2 | 消息外框宽度不一致 | `index.html` `.msg{width:100%;max-width:100%}`；`.msg.user .body{text-align:right}` / `.msg.assistant .body{text-align:left}`；过程卡片本就满宽 | `test_frontend_v041_static_contract` |
| 3 | 工作目录要能打开访达选 | `#btnPickDir` 触发 `input[webkitdirectory]`（系统文件夹选择器）；取 `webkitRelativePath` 首段为目录名，`POST /sessions` 仍由 `_normalize_workdir()` 强制落在 ROOT 内并自动建目录；`GET /workdirs` 供 datalist 补全；未选显示「默认目录」，`setWdUi`/`wdValue()` 去掉全部常驻提示 | `test_workdirs_lists_only_inside_root`、静态契约断言 |
| 4 | 两个按钮横排 | `.fbtns{display:flex;flex-direction:column;width:76px;height:104px}`，➕ 在上、发送在下，与 textarea 上下齐平 | 静态契约断言（含 HTML 顺序） |
| 5 | 白天 / 黑夜切换 | 顶栏「停止」左侧 `#btnTheme`（☀ / ☾）；`html[data-theme="light"]` 覆盖变量与全部硬编码深色；`localStorage` 持久化 + head 内联脚本提前应用防闪烁 | 静态契约断言 |
| 6 | 侧栏 ×1.2、标题 15 字截断 | `aside/footer left: 206px → 247px`；`truncateTitle()` 用 `Array.from` 按字符截断 15 + `…`，完整标题在 `title` 属性与重命名输入框 | Node 实跑 `TRUNCATE_16` / 静态断言 |
| 7 | 「模型未返回，已用首句兜底」不合理 | **真因**：标题是独立非流式请求，v0.4.0 外层 `asyncio.wait_for(10s)` + 内层 HTTP `15s`，异常又全被 `except: return None` 吞掉 → 慢一点就走兜底。v0.4.1：`AUTO_TITLE_TIMEOUT 10→20`、`llm.generate_title()` 用配置控制 HTTP 超时并返回第三项 `错误原因`、兼容 `reasoning_content`、失败写 `logs/harness.log`；前端删掉刺眼文案，仅左侧标题更新 | `test_generate_title_reports_real_error_and_usage`、`test_no_double_timeout_in_title_loop`、静态断言 |
| 8 | 切换会话后思考内容消失 | 思考 delta 不入库，但 `messages.reasoning_content` 一直有；`openSession()` 恢复时重建 `<details class="thought">` 并填入内容 | 静态断言 `m.reasoning_content` |
| 9 | 顶栏只留应用名，版本+版权到左下 | `<h1>mojave-harness</h1>`；`#asfoot` 由 `/health` 填入 `mojave-harness · v0.4.1 · © 2026`；`meta` 事件不再改写左下角 | 静态断言 |

### 12.1 兼容性

无 schema 变更（仍 `SCHEMA_VERSION = 4`），升级方式不变：原目录上一级 `unzip -o` 覆盖，`harness.db` / `workspace` / `uploads` 均不在包内。配置迁移新增 `AUTO_TITLE_TIMEOUT: 10 → 20`，仍只迁移**等于旧默认值**的记录，用户主动改过的值保留。

### 12.2 验证

`64 passed, 1 skipped`（65 用例）；JS 语法、Markdown 渲染 + XSS 转义、`truncateTitle` 实跑、Python 编译、zip 完整性全过。主题切换与访达目录选择属于浏览器交互，需在 Mojave 的 Chrome / Safari 上目视确认；`webkitdirectory` 不被支持时会提示「可直接输入相对目录名」，不会静默失效。

---

## 13. v0.4.2 八项反馈 + v0.4.3 标题方案（v1.6 追加）

### 13.1 v0.4.2 · 第四轮实机反馈

| # | 反馈 | 实现位置 | 验证 |
|---|---|---|---|
| 1 | 应用名居中，进度条右移 | `index.html` 顶栏拆 `.hbrand{width:247px;justify-content:center}` + `.hmain`；窄屏上下排列 | `test_frontend_v042_static_contract` |
| 2 | 上传只收文档类、附件可删 | `app.py:UPLOAD_ALLOWED_EXTS` / `/upload-policy` / `GET,DELETE /uploads/{sid}` / `_upload_entries()`；前端 `ALLOWED_EXTS` + `refreshAttachments()` / `delUpload()` / `uploadNote()`；删除接口严格限 `uploads/<单段文件名>` | `test_upload_policy_and_extension_filter`、`test_upload_list_and_delete` |
| 3 | 目录选择默认打开工作区、按钮是「确定」 | **废弃** `input[webkitdirectory]`（原生弹窗确认键写死「上传」、不能设默认路径），改自绘 `wdOverlay`：显示 `工作区：<AGENT_ROOT>`、默认选中「默认目录」、列 `/workdirs` 结果、确认按钮「确定」 | 静态契约断言（含 `webkitdirectory` 不得再出现） |
| 4 | 审批 180s 无倒计时 | `render('approval_request')` 按 `p.timeout` 建 `setInterval`，逐秒「剩余 Ns · 超时自动拒绝」；`approval_result` / 切会话 / 新会话清除 `APPROVAL_TIMERS` | 静态断言 |
| 5 | `sed -n 1,120p <越界路径>` 误报 forced | `security.py`：`TEXT_FILTER_CMDS={sed,awk,perl}` 移出 `WRITE_CMDS`；`_has_inplace()` 只在 `-i/-i.bak/--in-place` 时把位置参数算写目标；`segment_verdict()` 无 `-i` 判 readonly；重定向 / `-o` 仍识别；`grep -i` 不误判 | `test_sed_awk_perl_are_readonly_unless_inplace` + 9 条手工用例 |
| 6 | 标题变成指令复述 | v0.4.3 按用户方案彻底重做，见 13.2 | `test_title_clean_rejects_instruction_echo` |
| 7 | `/tmp` 写文件免审批 | `config.is_temp_write()` 覆盖 `/tmp`、`/private/tmp`、`$TMPDIR`；`_is_writable()` 统一用于 `find_write_targets` 越界判定、`project_preapproved`、step 6 免审批；`guard_path` / `tools.safe` 同步放行；工作区自身在 `/tmp` 下时不放宽会话目录锁定 | `test_temp_write_needs_no_approval`、越界写用例改用非临时目录夹具 |
| 8 | 默认白天 | head 默认 `light` + 新键 `mh-theme2`；`applyTheme()` 同步 | 静态断言 |

### 13.2 v0.4.3 · 会话标题方案（用户指定，已评估并实施）

**用户方案**：把第一轮「问题-回答」发给大模型接口，提示词「依据下述对话内容取一个中文标题，不要超过18字。」，等回复，回复作为标题；key 与 model 均与 Agent 相同。

**评估结论：方案成立，且与现有骨架一致，属于「收敛提示词」而非重写。**

| 维度 | 判断 |
|---|---|
| 架构 | 现有实现本就是「第一轮问答 → 独立非流式请求 → 回复做标题」（v0.4.1 已修双超时 + 吞异常），无需新增组件 |
| 同源 | 原实现已用 `DS_MODEL` + `DS_BASE_URL` + `_headers()`；本版抽出 `_chat_url()` 让主链路与标题请求**共用同一函数**，代码级保证同 key / 同端点 / 同 model |
| 提示词 | **这是最该改的一处**：旧版把长指令与对话一起塞进单个 `user` 消息，flash 类快模型会复述要求（实机标题变成「我们需要回答中文标题，不超过18字，」）。改为短提示放 `system`、对话放 `user`，是对症下药 |
| 「回复直接做标题」 | **唯一保留的偏离**：加一层极轻清洗（去引号 / 去「标题：」「建议标题为：」包装 / 去句尾标点 / 超 18 字截断 / 拦明显复述指令）。理由：模型常带前缀，直接原样塞回界面会重现上次的尴尬。除清洗外不改写内容，模型说什么就是什么 |
| 流式 | 按「等大模型回复」保持 `stream:false`；不带 `tools` / `thinking`，避免模型又调工具或把思考当标题 |
| 可靠性 | 超时 / 非 200 / 空回复仍走 `local_title()`（去礼貌前缀、取首分句），失败原因写 `logs/harness.log`，界面不显示「模型未返回」；只在第一轮触发，手动改名后锁定 |

**实现**：`harness/llm.py` 的 `TITLE_PROMPT` / `clean_title()` / `generate_title()`，`harness/agent.py` 触发条件放宽为 `status == "done"`（本轮无文本结论时也发请求，尽量少走兜底）。

**验证**：
- `test_title_request_uses_same_key_url_and_model_as_agent`：断言 URL == `_chat_url()`、headers == `_headers()`、`model == DS_MODEL`、`stream false`、无 tools/thinking、system 恰为用户指定提示词、user 同时含问题与回答。
- `test_title_reply_with_wrapper_becomes_clean_title`、`test_title_clean_rejects_instruction_echo`、`test_local_title_is_readable`：回复带包装仍取到标题；复述指令判无效；超 18 字按提示词截断而非丢弃。
- **真实 uvicorn 子进程端到端**：`tests/mock_model.py` 按新提示词返回「创建 README 文档」，主用例断言 `session_title.source == "model"`、标题等于该回复、第一轮只发一次标题请求、请求含原始问题且无 `tools`。
- 全套 `73 passed, 1 skipped`（74 用例；沙盒无 git，Mojave 装 Xcode CLT 应为 74 passed）。

### 13.3 兼容性

无 schema 变更（仍 `SCHEMA_VERSION = 4`），升级方式不变：原目录上一级 `unzip -o` 覆盖，`harness.db` / `workspace` / `uploads` / `logs` / `backups` 均不在包内。配置无新增迁移项。v0.4.2 新增的附件列表由 `file_uploaded` / `file_deleted` 事件流重建，老库里已有的上传记录天然可见、可删。

### 13.4 残留风险

- 真实 key 下模型对短提示词的实际回复风格未在本机验证：若某次回复带未覆盖的包装（如「以下是标题：」），`clean_title()` 会拦住并走本地兜底，界面不会出现怪标题，但那轮的标题就不是模型给的了。查 `logs/harness.log` 的「自动标题失败」即可定位，按需往 `TITLE_META_WORDS` / 前缀正则补一条。
- 白天主题、目录选择弹窗、附件删除、审批倒计时属于浏览器交互，仍需 Mojave 的 Chrome / Safari 目视确认。
- 安全口径未放松：写工作区外的系统路径仍是红色强制卡、禁「始终允许」、预授权不能绕过；`/tmp` 免审批是用户明确要求，且工作区自身在 `/tmp` 下时不放宽会话目录锁定。

---

## 14. v0.5.0 · 第五轮 Mojave 实机反馈（v1.7 追加）

用户已用真实 key 跑通多轮，本轮 9 条全部落地。重点不在加功能，而在**修两个真 bug + 补两个管理面**。

### 14.1 九项对照

| # | 反馈 | 实现位置 | 验证 |
|---|---|---|---|
| 1 | 应用名左侧绿色鲸鱼 logo | `index.html .brandlogo` 用 `/favicon.svg`（与站点图标同一文件），20px 与 15px 标题同排居中 | `test_frontend_v050_static_contract` |
| 2 | 标题又变指令复述 | **真因**：`content` 为空时取了 `reasoning_content`，把模型的思考过程当标题（日志「我们需要回答用户：依据对话内容取一个中文标题…」正是思考）。`llm.generate_title()` 只认 content；`TITLE_PROMPT` 按用户建议加「只允许回复标题本身，不要回复其它任何内容。」；`max_tokens 32`；`clean_title()` 顺序改为「先救引号候选、后剥包装引号」，救不回才走 `local_title()`，失败原因写日志 | `test_title_prompt_forbids_extra_output`、`test_title_ignores_reasoning_content` |
| 3 | 工作目录行遮挡会话内容 | `fitLogPadding()` 用 `footer.offsetHeight+28` 动态设 `#log` 底部留白；`ResizeObserver(footer)` + window resize；CSS 初值 220px | 静态断言 |
| 4 | 4 条 `curl \| sed` 误报 forced | `security._quote_mask()`（引号内 `\x00` 等长掩码）+ `_redir_targets()`（只取引号外 `>`，strip 包裹引号）；`extract_paths` 的 PATH_TOKEN 在掩码上定位、原文切片，另用 `QUOTED_ABS_PATH` 补 `cat "/etc/hosts"`；`SHELL_META` 检查走掩码；`NETWORK_READ_CMDS={curl,wget}` 不带 `-o` 判 readonly | `test_guard_curl_sed_pipeline_is_readonly`（4 条原样固化 + 6 条反例）、`test_quote_mask_keeps_length_and_marks_quotes` |
| 5 | 中间过程整体自动折叠 | `openProc/closeProc/procTarget/bumpProc`；`card()` 与 thought 进 `<details class="steps">`，`meta` 开盒、`done` 收盒；审批卡/错误卡强制展开；`bubble()` 留在盒外；历史恢复按 user 分轮重建 | 静态断言 + 真实服务端到端（e2e 仍全绿） |
| 6 | 侧栏附件多余、正文切换后消失 | 删 `attachBox`；`renderSessionFiles()` 在 thread 顶部插入常驻清单，从 `GET /uploads/{sid}` 重建（事件流抵消删除），上传/删除后局部刷新 | 静态断言（含 `attachBox` / `refreshAttachments` 不得残留） |
| 7 | 导出移到会话列表 | header 删 `btnMd`；`.sitem` hover 出现 ⇩ → `window.open('/export/'+sid)` | 静态断言 |
| 8 | 审计没新增记录 | **真因**：SSE `audit` 事件 `persist=False` 且不落库，抽屉只读库表。`db.py` 新增 `audit_log` 表（SCHEMA_VERSION 5）+ `log_audit()`，`audit_for_sid` 返回 `events`；`agent.emit()` 与每个工具调用的守卫判定都落库；审计页新增「审计事件」分组 | `test_audit_log_persists_and_is_returned`、e2e 断言 `/audit/{sid}` 有 `kind=guard` 记录 |
| 9 | 记忆 / 技能管理页 | 新增 `harness/library.py`（纯 Markdown 文件库）+ `/library/*` 路由；侧栏三按钮垂直；`#panelView` 管理页与会话区互斥；记忆注入 system prompt、技能清单注入 + 「用这个」带入输入框 | `test_library_crud_and_safe_names`、路由冒烟（GET/POST/DELETE/import/非法名/内网拒绝） |

### 14.2 记忆与技能的设计取舍

| 维度 | 选择 | 理由 |
|---|---|---|
| 存储 | 包目录下 `memory/` / `skills/` 的 `.md` 文件，零数据库 | 个人本机自用，可用任何编辑器手改；避开 schema 与迁移复杂度 |
| 记忆生效 | 每轮 system prompt 注入 `user.md` / `agent.md`（各截 1800 字） | 「管理起来」要真的影响 Agent，而不是只存着 |
| 技能生效 | system 只放名称+一句简介；点「用这个」把全文带入输入框 | 不把 5+ 份技能全文塞进 system 撑爆上下文；用户点的那次才付 token |
| 导入 | 任意公开 raw `.md` URL 或粘贴内容；禁内网、≤64KB | 「网上著名技能库自动导入」做通用入口比硬编码几个可能失效的链接稳 |
| 生命周期 | 内置文件只在目录首次创建时写（`.seeded`），删了不复活；**打包排除这两个目录** | 升级 `unzip -o` 覆盖不会冲掉用户写好的记忆与技能 |
| 安全 | 文件名白名单、内容上限、URL SSRF 防护 | 网页可写文件，但只能写这两个目录里的 `.md` |

### 14.3 兼容性与验证

`SCHEMA_VERSION 4 → 5`（新增 `audit_log` 表，`CREATE TABLE IF NOT EXISTS`，老库自动建表并备份）。升级方式不变；`harness.db` / `workspace` / `uploads` / `logs` / `backups` / `memory` / `skills` 均不在包内。

`make PY=python test` → **80 passed, 1 skipped**（v0.5.0 交付当时 81 用例；历史数字，当前见第 16.3 节）。Python 编译、前端 JS 语法、Markdown 渲染、zip 完整性全过。

**残留风险**：
- 真实 key 下模型对「只允许回复标题本身」的实际遵守程度仍以你本机为准；若又出现未覆盖的包装，`clean_title()` 会拦下走本地兜底，界面不会显示怪标题，日志里有完整回复前 200 字可诊断。
- 记忆注入让每轮 system 多约 500 字；若以后写了很长的记忆文件，`CTX_BUDGET=65536` 与真实上下文的匹配仍需观察。
- 白天主题、目录选择弹窗、过程折叠、管理页编辑器属于浏览器交互，需在 Mojave 的 Chrome / Safari 上目视确认。
- 安全口径未放松：写工作区外系统路径仍是红色强制卡、禁「始终允许」；`/tmp` 免审批与 curl/sed 只读管道放行都是按「只盯真正的写动作」收敛，反例回归已固化。

---

## 15. v0.5.1 · 第六轮 Mojave 实机反馈（v1.8 追加）

### 15.1 五项对照

| # | 反馈 | 实现位置 | 验证 |
|---|---|---|---|
| 1 | 工作目录行遮挡会话、输入框却不遮挡 | `index.html`：新增 `.chatcol`（`display:flex;flex-direction:column;min-height:0`），把 `#log` / `#panelView` / `footer` 收进同一列；`footer` 由 `fixed + linear-gradient(transparent,…)` 改为 `position:static` + 纯色 + 上边框；`#log` 底部留白从动态 220px 改为固定 20px。`fitLogPadding()` → `fitOverlays()`，只写 `--footer-h` 给附件浮层用 | `test_frontend_v051_static_contract`（含 `position:fixed;bottom:0;left:247px` 不得残留），HTML 标签平衡检查、JS 语法 |
| 2 | 标题报「模型只返回了思考内容」 | `llm.generate_title()` payload 加 `"thinking": {"type":"disabled"}`；400 且 body 提到 thinking 时去掉该字段重试一次；只回 `reasoning_content` 时明确报错走 `local_title()`，不把思考残片当标题 | `test_title_payload_disables_thinking`、`test_title_falls_back_when_endpoint_rejects_thinking_param`、既有 `test_title_ignores_reasoning_content`、e2e 仍用 mock 返回正常 content |
| 3 | 附件清单移到页面右下空白 | `.sessionfiles{position:fixed;right:18px;bottom:calc(var(--footer-h,170px)+16px);width:min(238px,22vw);max-height:42vh;overflow:auto}`；`@media(max-width:1200px)` 回落静态；`body[data-view="panel"]` 隐藏 | 静态断言 + 切换会话仍由事件流重建 |
| 4 | 记忆去掉导入、文本区 30 行 | `renderLibrary()` 按 `isSkill` 分支：memory 不渲染导入控件、`.libedit.mem textarea{height:576px}`（约 30 行，自带滚动条） | 静态断言（`libUrl` / `libPaste` / `libImportName` 不得残留） |
| 5 | 技能=文件夹 + zip 导入 | `harness/library.py` 重写：`skills/<名字>/SKILL.md`，`DIR_RE` 校验文件夹名；`list_items` 列目录并统计附加文件；`import_zip()` 解压 + 剥公共顶层 + 大小写不敏感找 `skill.md` / `README.md` 兜底；`migrate_legacy_skills()` 迁移 v0.5.0 顶层 `.md`；`app.py:POST /library/skills/import-zip`（multipart）；前端技能页「＋ 新建 / ⇩ 导入」并排、`.libedit.skill textarea{height:518px}`（约 27 行） | `test_skills_are_folders_with_skill_md`、`test_legacy_top_level_md_migrates`、`test_import_zip_keeps_folder_structure`、`test_import_zip_lowercase_skill_md_and_readme_fallback`、`test_import_zip_rejects_unsafe_packages`、`test_import_zip_route_multipart` |

### 15.2 技能包设计（参考 SkillHub 等技能库）

| 维度 | 选择 | 理由 |
|---|---|---|
| 结构 | `skills/<name>/` 文件夹 + `SKILL.md`（必需）+ 可选 `.py` / `.js` / `.css` / `README.md` 等 | 与主流技能库一致；单个 md 装不下脚本与参考文档 |
| 管理页 | 左侧列文件夹名；右侧只编辑 `SKILL.md`，其它文件保留并提示数量 | 简单，不做一个完整文件管理器 |
| 导入 | 本机选 `.zip` → `POST /library/skills/import-zip`；API 仍保留 URL / 粘贴导入 `POST /library/{kind}/import` | 用户明确要 zip；网页入口收敛成一个按钮 |
| 安全 | zip-slip / 绝对路径 / 符号链接拒绝；8MB、200 文件上限；扩展名白名单；目标 `resolve()` 二次校验；同名目录拒绝覆盖 | 网页可写本机文件，边界必须收紧 |
| 兼容 | 启动时把旧 `skills/*.md` 自动搬进同名文件夹；`memory/` 与 `skills/` 继续排除在包外 | 真实用户已有内置技能文件，升级不能丢 |

### 15.3 兼容性与验证

无新增 schema 变更（仍 `SCHEMA_VERSION = 5`），无配置迁移。升级照旧：`unzip -o` 覆盖、`harness.db` 不用动；`memory/` / `skills/` 不在包内，首次启动（或升级后首次启动）自动迁移旧技能格式并补写内置示例。

`make PY=python test` → **89 passed, 1 skipped**（v0.5.1 交付当时 90 用例；历史数字，当前见第 17.3 节）。Python 编译、前端 JS 语法、Markdown 渲染、真实 ASGI multipart zip 上传、zip 完整性全过。

**残留风险**：
- `thinking: {"type":"disabled"}` 是否被真实端点接受以你本机为准；不支持时会自动去掉参数重试，若端点坚持把思考放 `reasoning_content`，标题走本地兜底并在日志里留下明确原因，不会显示怪标题。
- 技能 zip 里的脚本只是文件，本版**不会执行**；若以后要让 Agent 调用技能脚本，需要单独设计调用协议与审批边界。
- 右下附件浮层在 1200px 以下窗口会回落到会话流顶部（此时没有右侧空白）；Mojave Safari 对 `position:fixed` + `calc(var())` 的表现建议目视确认。

---

## 16. v0.5.2 · 第七轮 Mojave 实机反馈（v1.9 追加）

本轮全是界面细节，但第 1/2 条暴露了一个上一版「改了数字却没生效」的真实 CSS 缺陷。

### 16.1 七项对照

| # | 反馈 | 实现位置 | 验证 |
|---|---|---|---|
| 1 | 记忆文本区只有约 3 行，要 30 行、去提醒 | **真因**：全局 `textarea{flex:1;resize:none;height:104px}`（第 171 行）的 `flex-basis:0` 在 `.libedit`（flex 列、容器高度 auto）里压塌了 `height`；v0.5.1 只把 `.libedit.mem textarea` 改成 576px，没覆盖 `flex`，所以浏览器仍按默认 rows≈3 渲染。本版给 `.libedit textarea` 显式 `flex:none`（优先级 0-1-1 > 全局 0-0-1），576px≈30 行生效、自带滚动条 | `test_frontend_v052_static_contract` |
| 2 | 技能文本区只有约 3 行，要 25–30 行、去提醒 | 同一 `flex:none`；`.libedit.skill` 518px≈27 行生效。删掉两段 `.libhint` 提醒块；附加文件数挪到左侧列表项 `title`（hover 可见） | 同上（断言两段提醒文字不得残留） |
| 3 | footer 上边框 / 阴影难看 | `footer` 去掉 `border-top` 与 `box-shadow`，保留 `position:static` + 纯色背景 | 静态断言（`box-shadow:0 -8px 20px` 不得残留） |
| 4 | 会话列表 hover 尾缀与字号 | `title="${esc(s.title||s.sid)}"` 去掉「 · 双击重命名」；`.sitem` 12px → 13px | 静态断言（`双击重命名` 不得残留） |
| 5 | 目录弹窗新建文件夹 | `app.py:POST /workdirs`（`WorkdirBody.path`）复用 `_normalize_workdir()`：resolve + `is_relative_to(ROOT)` + `mkdir`；额外拒绝空名 / 隐藏目录 / `..` / 绝对路径 / 超长。前端 `.wdnew` 一行（输入框 + ＋ 新建文件夹 + 回车提交），成功后 `openWdPicker(j.path)` 刷新并选中；`openWdPicker(select)` 会把不在 GET 列表里的深层目录临时补进列表 | `test_create_workdir_route_and_boundary`（成功 + 嵌套 + 7 类越界 400）、静态契约 |
| 6 | `.hbrand` 去掉 border-right | 去掉，并清理 light 主题 `html[data-theme="light"] .hbrand{border-right-color}` | 静态断言 |
| 7 | 三个按钮字号不一致 | `.ashead button` 显式统一 `font-size:13px;font-weight:600;line-height:1.35;font-family:inherit`；🧠 / ⚡ 包 `<span class="ico">` 统一字号，规避 emoji fallback 撑大 | 静态断言 |

### 16.2 一条值得记下的教训

「把高度数字调大」不等于「高度生效」。只要父容器是 flex 列且子元素带 `flex:1`（`flex-basis:0`），固定 `height` 就会被压缩。管理页 textarea 必须同时 `flex:none`。这也是为什么 v0.5.1 写了 576px / 518px、加了断言，用户实测仍只有 3 行——断言只验证了 CSS 文本存在，没验证渲染结果；本轮补的是渲染前提。

### 16.3 兼容性与验证

无 schema 变更（仍 `SCHEMA_VERSION = 5`），无配置迁移，无新增依赖。升级照旧：`unzip -o` 覆盖后重启，`harness.db` / `workspace` / `uploads` / `logs` / `backups` / `memory` / `skills` 都不在包内。`POST /workdirs` 只在工作区内建目录，不触碰系统路径。

`make PY=python test` → **91 passed, 1 skipped**（v0.5.2 交付当时 92 用例；历史数字，当前见第 18.3 节）。Python 编译、前端 JS 语法、Markdown 渲染、ASGI 路由冒烟、zip 完整性全过。

**残留风险**：文本区 30 行 / 27 行是按 12px×1.6 行高估算的像素值，不同浏览器字体渲染会差 1–2 行，但不会再塌回 3 行。新建文件夹属于浏览器交互，建议在 Mojave Safari / Chrome 上目视确认一次；弹窗里深层目录（>2 层）能被选中，但关闭后重新打开时若 GET 仍不列出它，输入框里的值会保留、不会丢。

---

## 17. v0.5.3 · 守卫系统性梳理与审批折叠 bug（v2.0 追加）

本轮两个问题：一是守卫把四条纯只读取证命令全判「强制审批」，用户要求按六条口径系统梳理；二是**重大 bug** —— 过程折叠后审批按钮、状态、黄红外框全部消失。

### 17.1 守卫：四条实机命令的真因

| 命令 | 旧判定 | 真因 | 本版 |
|---|---|---|---|
| `for u in URL...; do code=$(curl ... -o /tmp/p.html ...); echo "$(wc -c </tmp/p.html)"; done` | forced / hidden_exec | `guard_command` 第 1 步见 `$(` 就返回 forced，不看替换体 | `extract_substitutions()` 递归分析；`collect_write_targets()` 把替换体的写目标并入；`/tmp/p.html` 免审批 → auto |
| `cd /tmp` + `python3 - <<'EOF'` 抓取脚本（写 `f'/tmp/{name}.txt'`） | approve / forced | heredoc 体按 `\n` 切成 shell 段；URL 的 `/articles/...` 被 PATH_TOKEN 当越界本地路径；任何命令的 `-o` 被当输出文件；脚本行 base=`import` → unknown | `split_heredocs()` 剥离脚本；`_mask_for_paths()` 把 URL 段整体抹 `\x00`；`-o` 只对 `DOWNLOAD_CMDS` 算写目标；`analyse_script()` 归一 f-string 占位符 → `/tmp/_.txt` 免审批 → auto |
| `echo "…"; cat /tmp/sciam.txt; …` | auto | 本身正确，被上一组误报连带 | 保持 auto；`/tmp` 读取不计入越界读取 |
| `cd /tmp; python3 - <<'EOF'` 只读抓取 | approve | `cd` 不在白名单 → unknown → 落到「含管道/多命令拼接」 | `HARMLESS_CMDS` 纳入 shell 内建与控制结构 → auto |

### 17.2 六条免审批口径与判定顺序

| # | 口径 | 实现 |
|---|---|---|
| 1 | 工作目录下读写免审批 | `_is_writable(p) = _is_inside(p) or config.is_temp_write(p) or 安全设备` |
| 2 | `/tmp` 下读写免审批 | `config.TEMP_WRITE_DIRS`（`/tmp` / `/private/tmp` / `/var/tmp` / `$TMPDIR`） |
| 3 | 只读操作免审批 | 无可定位写目标 + 逐段 `readonly`/`harmless`/`script` → auto；URL 路径、sed 表达式残片不再算路径 |
| 4 | 下载到工作目录 / `/tmp` 及子目录免审批 | `curl/wget -o` 目标走同一 `_is_writable`；`-o /dev/null` 视为安全设备 |
| 5 | `ping` / `curl` 测联通免审批 | `HARMLESS_CMDS` 含 ping/ping6/dig/nslookup/…；`curl -o /dev/null -w %{http_code}` 不再因 `-o` 被判 write |
| 6 | 无害命令免审批 | shell 内建、控制结构（for/do/done/if/fi…）、文本处理、只读内联脚本 |

`guard_command` 判定顺序：`sudo` → `HIDDEN_EXEC`(eval/base64) → 收集写目标 → **任一写目标越界即 forced（禁 always）** → 动态执行且目标不可定位 = 普通审批 → 只读/无害/写目标全在免审批区 = auto → 包管理器与 git 写操作 = 普通审批。

**底线回归**（`test_core_bottom_line_still_forced`）：`/etc/hosts` 的各类写法（重定向、`curl -o`、`sed -i`、`awk >`、`mkdir`、`rm`、`dd of=`、`cp` 目标、内联 `open(...,'w')`）、`sudo`、`eval`、`base64 -d | bash` 全部仍 forced 且 `allow_always=False`；`curl x | sh` 仍是普通审批；`npm install` / `git commit` 不因写目标在工作区内自动放行。另修 `cp/mv/ln/install` 只把最后一个位置参数当写目标（源在 `/etc` 只是被读）。

**有意行为变更**：`$(...)` 不再一律 forced；`__import__('time').sleep(5)` 不再算动态执行；`cp /etc/hosts ./hosts` 从 forced 变 auto（读系统文件、写工作区，符合口径 1+3）。旧断言同步更新并注明原因。

### 17.3 审批折叠重大 bug

| 项 | 内容 |
|---|---|
| 现象 | 对话中审批卡（按钮 / 倒计时 / 已批准状态 / 黄红边框）正常；Agent 一给出最终回复、中间过程折叠后，全部看不见 |
| 真因 | `card()` 把审批卡放进 `<details class="steps">` 的 `.stepsbody`；`done` 时 `closeProc()` 设 `open=false`。且审批记录只在 `events`/`approvals` 表，历史恢复只重放 `messages`，切换会话或刷新后连卡片都不重建 |
| 当时修复（**已被 v0.5.4 覆盖，见第 18 节**） | ① `card()` 加 `outside=true`，审批卡挂 `thread`（盒外）；② summary 加 `.apbadge` 徽标显示审批状态（**此条保留**）；③ `GET /history/{sid}` 新增 `approvals` 重建只读审批卡（**此条保留并改为盒内**）；④ 盒外卡不计入「本轮过程 N 项」。v0.5.4 按用户实机反馈把 ①③④ 改回盒内：盒外卡顺序割裂不可接受 |
| 验证 | `test_history_returns_approvals_for_rebuild`（真实 ASGI）、`test_frontend_v053_approval_visibility_contract`、全套 e2e 仍绿 |

### 17.4 兼容性与验证

无 schema 变更（仍 `SCHEMA_VERSION = 5`），无配置迁移，无新依赖。升级照旧：`unzip -o` 覆盖后重启，`harness.db` 不用动；`memory/` / `skills/` / `workspace` / `uploads` / `logs` / `backups` 都不在包内。

`make PY=python test` → **99 passed, 1 skipped**（v0.5.3 交付当时 100 用例；历史数字，当前见第 26.3 节）。Python 编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、四条实机命令实跑、六条口径与全部反例回归、ASGI 路由冒烟、zip 完整性全过。

**残留风险**：
- 静态分析无法覆盖「写目标藏在运行时变量 / eval 字符串」的场景；这类命令按动态执行走普通审批，不会自动放行，但也做不到 100% 静态证明。真隔离仍需低权限账户或虚拟机。
- PROJECT_MODE=1 时包管理器按预授权放行，这是用户主动开启的开关，默认关闭。
- 审批徽标与盒外审批卡属于浏览器交互，建议在 Mojave Safari / Chrome 上点一次「允许/拒绝」确认折叠后仍可见。

---

## 18. v0.5.4 · 审批卡归位折叠盒（v2.1 追加）

### 18.1 用户反馈与判断

两张实机截图：收起状态下，v0.5.3 的盒外审批卡孤零零夹在「本轮过程 · 6 项 ⚠ 1 项审批 · 已处理」折叠条与 Agent 最终回答之间，中间还隔一条 `审计 · outside_read` 小字，**顺序非常乱**；展开状态下盒内本来就能正常显示黄 / 红外框。用户明确要求：**「想办法放到折叠里面去，保持外框颜色和审批按钮和操作记录，其它不要动」**。

上一版把审批卡移出盒子，是为了解决「done 收起后按钮/状态看不见」。但用户更看重时间顺序与界面整洁 —— 这是产品取舍，按用户意见改，同时保留上一版真正有价值的两项成果（徽标、历史重建），只是把它们放进盒内。

### 18.2 实现（最小改动）

| 项 | v0.5.3 | v0.5.4 |
|---|---|---|
| `card()` | 有 `outside` 分支，审批卡挂 `thread` | 删掉 `outside`，所有中间卡片统一进 `procTarget()`（`.stepsbody`） |
| 实时审批卡 | `card(..., false, '', true)` | `card(..., 4 参数)`，按 SSE 到达顺序排在思考 / 调用工具 / 观察之间 |
| 折叠后状态 | 靠盒外卡常驻 | **靠折叠条 `.apbadge` 徽标常驻**（`⚠ N 项审批 · 待处理/已拒绝/已处理`），`approval_result` 同步更新 |
| 审批到达可见性 | 盒外天然可见 | `if(PROC)PROC.open=true` 自动展开，按钮 / 倒计时 / 黄红边框立刻可见 |
| 历史恢复 | 在 `forEach` 末尾把审批卡堆到 `thread`（盒外） | `approvals` 按 `ts` 排序，`flushApprovals(upto)` 三个时机（user 轮次切换 / assistant 工具调用前 / 结束）把卡片**归入对应轮次的过程盒内**，卡在该轮盒子靠前位置 |
| 历史卡按钮 | 只读无按钮 | disabled 三按钮 + 结论文字，视觉与实时卡一致；`status=pending` 时按钮**保持可点**并绑定 `/approve/{id}`，避免刷新后看得见却点不了 |
| 其它 | — | 守卫六口径、footer、主题、记忆/技能、技能 zip、标题禁思考、目录弹窗、配色 CSS 全部未动 |

**顺序结果**：用户消息 →〔本轮过程盒：审批卡 → 思考 → 调用工具 → 观察〕→ Agent 最终回答。折叠条收起时，只有一行折叠条 + 徽标，不再有孤立的红卡。

### 18.3 兼容性与验证

无 schema 变更（仍 `SCHEMA_VERSION = 5`），无配置迁移，无新依赖，`/history` 仍返回 `approvals`。升级照旧：`unzip -o` 覆盖后重启，`harness.db` 不用动；`memory/` / `skills/` / `workspace` / `uploads` / `logs` / `backups` 都不在包内。

`make PY=python test` → **102 passed, 1 skipped**（v0.5.4 交付当时 103 用例；历史数字，当前见第 19.3 节）。全套测试含守卫四条实机命令与全部反例、`approval` 事件字段完整性、静态契约（盒内 / 徽标 / 历史按轮次归位 / 按钮与配色保留）、真实服务端到端；Python 编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、zip 完整性全过。

**残留风险**：
- 详情随过程折叠是用户明确接受的取舍；收起后按钮不可见，需点开「本轮过程」。徽标负责收起时的状态提示，不会误导成「审批已消失」。
- 历史恢复按 `ts` 归轮次，依赖 `approvals.ts` 与 `messages.ts` 同为 Unix 秒；极端情况下（同一秒内的多轮）可能归到相邻轮次，但不影响卡片内容与配色。
- `pending` 审批在刷新后重建为可点按钮，若服务端 `PENDING` 已过期，提交会返回过期提示，不会误批准。

---

## 19. v0.5.5 · 会话标题被截断（v2.2 追加；**长度口径与 ↻ 已被 v0.5.6 覆盖，见第 20 节**）

### 19.1 现象与真因

左侧会话标题出现「Mojave版Chrome高CPU原」——明显是半截词。

精确复现：模型按提示词「不要超过18字」的**汉字数**理解，返回中英混排标题 `Mojave版Chrome高CPU原因排查`（21 个 Unicode 码点）。`clean_title()` 里的 `s[:18]` 按码点硬切，18 个码点正好落在「原」：

```
M o j a v e 版 C h r o m e 高 C P U 原 | 因 排 查
1 2 3 4 5 6 7 8 9 ...          17 18 | 19 ...
```

`cut.rfind(" ")` 找不到空格（标题里没有），无法回退到词边界；`rstrip` 末尾是「原」也不动，于是半截标题直接进 `sessions.title`。前端 `truncateTitle`（15 码点 + `…`，hover 显示完整值）是显示层截断，**不是**元凶。

这暴露的是设计矛盾：v0.4.3 用户方案明确「将模型回复作为会话标题」，但代码额外加了一层「按 18 字截断」的清洗。提示词已经把长度约束交给模型，代码再拿 `len()` 当刀，遇到中英混排必然出半截词。

### 19.2 修复（长度约束回归模型）

| 位置 | 旧 | 新 |
|---|---|---|
| `clean_title()` | `s[:18]` 硬切，空格可回退 | 清洗去包装/去复述后**原样采用**；v0.5.5 时 `TITLE_MAX_CHARS=40` 仍会对长标题判 `None` 交给兜底（**v0.5.6 已移除**，见第 20 节） |
| 引号候选 | `{2,18}` | `{2,40}`（否则引号里的长标题救不回来） |
| `generate_title()` | `max_tokens=32` | **64**，避免服务端按 token 掐断留下半截词 |
| `local_title()` | `flat[:18]` 生切 | 超长时找最后一个自然断点（空格 / 标点 / 中英交界）断并加 `…`，不劈开 `Chrome` / `README.md` |
| `db.set_title()` / `rename_session` | `[:60]` 生切 | 自然断点 + `…` |
| 前端 `truncateTitle` | 15 码点 + `…` | **不动**（用户此前明确要求，且 hover 显示完整值） |

提示词、`_chat_url()`/`_headers()`/`DS_MODEL` 同源、`thinking:disabled`、仅第一轮触发、手动改名锁定、`session_title` 事件一律未动。

**历史数据修复（v0.5.5 当时方案，v0.5.6 已按用户要求整体移除）**：原始模型回复没落库，无法还原。v0.5.5 曾新增 `POST /sessions/{sid}/retitle` 与 ↻ 按钮，用 `force=True` 覆盖 `auto_titled` 锁重新请求标题。v0.5.6 用户明确「重新生成标题这个功能不需要」，路由、`llm` 导入、`force` 参数、按钮与样式全部删除；历史里已截断的标题改由双击 ✎ 手动改名。

### 19.3 兼容性与验证

无 schema 变更（仍 `SCHEMA_VERSION = 5`），无配置迁移，无新依赖，无新增启动环境变量。升级照旧：`unzip -o` 覆盖后重启，`harness.db` 不用动；`memory/` / `skills/` / `workspace` / `uploads` / `logs` / `backups` 都不在包内。

`make PY=python test` → **108 passed, 1 skipped**（v0.5.5 交付当时 109 用例；历史数字，当前见第 20.3 节）。v0.5.5 当时新增 `test_v055.py`：精确复现 `FULL[:18] == BROKEN`、21 码点标题原样返回、兜底不劈开英文词、`/retitle` 路由等；v0.5.6 已重写该文件为三条修订的回归。另同步更新 `test_logic.py` 两条固化旧截断行为的断言并注明原因。编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、守卫四条实机命令与全部反例回归、zip 完整性全过。

**残留风险**：
- 以上为 v0.5.5 当时状态；提示词宽度、长度干预、↻ 入口的最终口径见第 20 节。

---

## 20. v0.5.6 · 标题口径三条修订（v2.3 追加）

用户基于 v0.5.5 再提三条，全部照办。

### 20.1 对照

| # | 要求 | 实现 | 为什么 |
|---|---|---|---|
| 1 | 提示词改成「不要超过25字」 | `TITLE_PROMPT` 改为 `依据下述对话内容取一个中文标题，不要超过25字。只允许回复标题本身，不要回复其它任何内容。`；仍放 `system`，其余一字不改 | 中英混排时「18 字」按汉字数与按码点数差异很大，放宽后模型有更多余量给完整标题 |
| 2 | `clean_title()` 去掉硬切，尽可能保留完整标题 | 删掉 v0.5.5 残留的 `if len(s) > TITLE_MAX_CHARS: return None`（40 字符）以及引号候选 `{2,40}` → `{2,}`；**不硬切、不按长度拒绝、不改写**。`TITLE_MAX_CHARS` 只留给 `local_title()` 做兜底自然断点 | v0.5.5 虽删了 `s[:18]`，但长标题仍会被判无效 → 走 `local_title()` → 显示的是用户首句截断，模型给的标题反而丢了。长度约束本来就交给提示词，代码任何形式的长度干预都是「第二把刀」 |
| 3 | 不需要「重新生成标题」 | 前端 ↻ 按钮 / `.ret` CSS / 浅色主题选择器 / 点击处理；后端 `POST /sessions/{sid}/retitle`、`app.py` 的 `llm` 导入、`db.set_title(force=...)`；测试里对应断言 —— 全部移除。会话列表恢复 ✎ / ⇩ / ✕ 三个 hover 图标与 0/1/2 索引 | 用户不需要该功能，保留就是多余入口 |

**不动**：`max_tokens=64`（防服务端按 token 掐断）、`TITLE_META_WORDS` 复述拦截（内容质量，非长度）、`local_title()` 与 `db.set_title()` 的自然断点 + `…`、前端 15 码点显示截断 + hover 完整值、仅第一轮触发、手动改名锁定、`thinking:disabled`、key/model 同源、守卫六条口径、审批卡折叠位置。

**历史标题**：原始模型回复没落库，无法还原。移除 ↻ 后，v0.5.5 之前被切断的标题只能双击 ✎ 手动改名；从本版起新会话不会再产生半截词。

### 20.2 行为变化

- 模型返回 30 / 45 / 60 码点的正常标题 → **原样入库并显示**（左侧 15 码点处显示 `…`，hover 可见完整值）。提示词要求 ≤25 字，代码不再强制。
- 复述指令 / 解释性回复仍判无效并走本地兜底；从引号里救回的候选标题不再受 40 字符限制。
- 不再有「会话列表 hover 第四个图标」，删除按钮索引回到 `[2]`。

### 20.3 兼容性与验证

无 schema 变更（仍 `SCHEMA_VERSION = 5`），无配置迁移，无新依赖，无新增启动环境变量。升级照旧：`unzip -o` 覆盖后重启，`harness.db` 不用动；`memory/` / `skills/` / `workspace` / `uploads` / `logs` / `backups` 都不在包内。已存在的会话标题（含半截的）不会被自动改写。

`make PY=python test` → **109 passed, 1 skipped**（v0.5.6 交付当时 110 用例；历史数字，当前见第 26.3 节）。`test_v055.py` 重写为三条修订的回归：25 字提示词精确断言、21 码点与 40+ 码点标题原样返回、引号长标题救回、复述指令仍拦、兜底不劈开英文词、`set_title` 自然断点与自动标题锁、静态契约（无 `s[:18]` / 无 `len(s) > TITLE_MAX_CHARS` / 无 `{2,40}` / 无 `retitle` / 无 `force` / 无 ↻ / 三图标索引）。`test_v050.py`、`test_logic.py` 两处旧提示词断言同步为 25 字，`test_v053.py` 版本断言通用化。编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、守卫四条实机命令与全部反例回归、zip 完整性全过。

**残留风险**：完全信任提示词的长度约束，若模型偶发返回一整段且不含 `TITLE_META_WORDS` 关键词，会原样成为很长的标题；左侧显示层仍有 15 码点截断 + hover 兜底，不会撑破布局。这是「尽可能保留完整标题」的明确取舍。

---

## 21. v0.5.7 · 推理强度（v2.4 追加）

### 21.1 需求与真因

用户要求：设置里新增「推理强度」，默认值 `high`，对应 `reasoning_effort` 参数属性值。

查代码发现这个参数**已经存在**，但被写死且被绑错位置：

```python
# 旧 _payload()
if config.cfg("THINKING"):
    p["thinking"] = {"type": "enabled"}
    p["reasoning_effort"] = "high"     # 硬编码 + 仅思考模式下发送
```

`THINKING` 控制的是「是否把 `reasoning_content` 流给前端展示」，`reasoning_effort` 控制的是模型推理深度，本是两件事。绑在一起会导致：默认 `THINKING=False` 时参数根本不发，用户新增的设置项改了也没效果。

### 21.2 实现

| 层 | 改动 |
|---|---|
| config | `DEFAULTS["REASONING_EFFORT"] = "high"`；`ENUM_CHECKS` 加 `{"low","medium","high"}`；不在 `SECRET_KEYS` / `STARTUP_ONLY`，因此 `public_config()` 自动暴露为可编辑，`/config` POST 走既有 `str(v)` 分支落库；`load_env()` 自动支持启动环境变量 |
| llm | `_payload()` 把 `reasoning_effort` 从 `THINKING` 分支提出，**始终发送** `str(cfg(...)).strip()`（空值兜底 high）；`THINKING=True` 时额外带 `thinking:enabled`，互不覆盖 |
| 兼容 | `stream_chat()` 的 400 分支从「只处理 stream_options」升级为按报错内容收集 `stream_options` / `reasoning_effort` 两个可去掉字段，去掉后重试一次；第二次仍 400 才抛错 |
| 轻量请求 | `generate_title()`（显式 `thinking:disabled`）与 `summarize()` 的 payload 均不带 `reasoning_effort`，保持标题/压缩请求轻量 |
| 前端 | 「模型」分组 `THINKING` 之后加 `REASONING_EFFORT` 下拉（`REASONING_EFFORTS` 三档）；`LABELS` 写「推理强度（reasoning_effort）」；设置说明补一句默认 high / 与思考模式独立 / 端点不接受时自动去掉重试。保存逻辑按 `GROUPS` 遍历，无需改提交代码 |

**未动**：守卫六条口径、审批卡折叠位置、标题 25 字提示词与无长度干预、key/model 同源、流式分片解析、其余全部配置。

### 21.3 兼容性与验证

无 schema 变更（仍 `SCHEMA_VERSION = 5`），无配置迁移（新键老库里没有，`load_saved_config()` 会跳过未知键，`cfg()` 回退默认值），无新依赖。升级照旧：`unzip -o` 覆盖后重启，`harness.db` 不用动；`memory/` / `skills/` / `workspace` / `uploads` / `logs` / `backups` 都不在包内。

`make PY=python test` → **115 passed, 1 skipped**（v0.5.7 交付当时 116 用例；历史数字，当前见第 26.3 节）。新增 `test_v057.py`：默认值与三档枚举校验、`public_config` 可编辑、`_payload` 与 THINKING 解耦（含 low/medium/空值兜底）、标题/摘要 payload 不带、`/config` 保存与非法值 400、**真实本地 mock 服务返回 400「unsupported reasoning_effort」验证自动去掉重试且主流程继续**、前端静态契约。`mock_model.py` 新增 `reject_effort` 场景；`test_v055.py` 一条固化旧版本号的断言通用化。编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、守卫四条实机命令与全部反例回归、zip 完整性全过。

**残留风险**：
- 端点若返回 400 但错误信息里没有 `reasoning_effort` / `reasoning effort` 字样（例如只写 "invalid parameter"），自动回退不会触发，该轮会报错。此时把设置改成端点接受的值，或用环境变量 `REASONING_EFFORT` 指定；也可在设置里临时不动（端点静默忽略的情况无害）。
- 三档 `low/medium/high` 是 OpenAI 兼容接口的标准取值；若某端点支持其它取值（如 `minimal`），UI 下拉与 `/config` 校验会拒绝，需扩展 `ENUM_CHECKS` 与 `REASONING_EFFORTS`。环境变量通道不校验，可作为临时绕过。
- 推理强度提高可能增加延迟与输出 token；`CTX_BUDGET` / 用量统计不受影响。

---

## 22. v0.5.8 · 审计提示归位折叠盒（v2.5 追加；**显示方案已被 v0.5.9 覆盖，见第 23 节**）

### 22.1 现象与真因

实机截图：一轮「本轮过程 · 66 项 ⚠ 6 项审批 · 已处理」收起后，折叠条与 Agent 最终回答之间是一大片十几行重复的 `审计 · outside_read`；切换会话再回来，这些字整片消失。

两个原因叠加：

1. **渲染目标错**：`case 'audit': el(\`<div class="note">审计 · ...</div>\`)` —— `el(html, target)` 默认挂 `target||RENDER_TARGET||thread`，即折叠盒**外**。`agent.py` 里每个「`g.level=="auto"` 且有 `g.targets`」的工具调用都 `emit(run,"audit", ...)` 一次，一轮十几次就刷出十几行。这些行不含路径、命令、判定，只有 kind，属于纯噪音。
2. **事件不持久**：这些 `audit` 事件是 `persist=False`，不写 `events` 表。历史恢复只重放 `messages` 与 `approvals`，所以切会话/刷新必然消失。但 `emit()` 对 `kind=='audit'` 仍会 `db.log_audit()` 落 `audit_log`（v0.5.0 修「审计按钮没记录」时加的），**库里一直有数据**，只是前端没用。

用户判断：「如果这些文字是必要的，请放到折叠里面」。本次保留信息但去掉刷屏，并按轮次重建以消除实时/历史不一致。

### 22.2 实现

| 层 | 改动 |
|---|---|
| 前端实时 | 新增 `auditHint(kind, add)`：渲染到 `procTarget()`（`.stepsbody`），在当前盒内查 `:scope > .audithint`，**同 kind 累加计数只更新一行** `<div class="note audithint">审计 · outside_read ×12 · git_snapshot <span class="ahhint">详情见右上角「审计」</span></div>`。首次创建时 `bumpProc()` **一次**，不随条数虚增「本轮过程 N 项」。`case 'audit'` 改为 `auditHint(String(p.kind||'audit'),1)` |
| 后端 | `db.audit_hints(sid)`：`SELECT kind, COUNT(*), MIN(ts) FROM audit_log WHERE sid=? AND kind NOT IN ('guard') GROUP BY run_id, kind ORDER BY ts`。排除 `guard`（工具级判定，每个工具一条，只在审计抽屉看）；返回精简 `[{kind,count,ts}]`。`/history/{sid}` 新增 `audit_hints` 字段 |
| 前端历史 | `flushAuditHints(upto)` 按 ts 与 user 轮次边界归入对应过程盒（与 `flushApprovals` 同一套机制）：user 分支 `flushAuditHints(m.ts||0)` 把上一轮 hints 放进上一轮盒，结尾 `flushAuditHints(Infinity)` 收尾。`if(!PROC)break` 保证不为一行提示新建孤立盒子挂在用户消息前；纯文本轮次没有工具调用也就没有 hints，不受影响 |
| CSS | `.audithint{margin:0 0 8px;opacity:.72}`、`.ahhint{margin-left:10px;opacity:.7}` |
| 不动 | `db.log_audit()`、审计抽屉（信息更全：具体路径/命令/守卫判定）、守卫六条口径、审批卡折叠位置、推理强度、标题口径、key/model 同源、流式分片解析 |

**结果**：收起时折叠条外干干净净；展开后盒内只有一行合并提示；切会话回来展开，同一行仍在（来自库表，不依赖瞬时 SSE）。详情去右上角「审计」抽屉看，会话流不再重复。

### 22.3 兼容性与验证

无 schema 变更（仍 `SCHEMA_VERSION = 5`，复用已有 `audit_log` 表），无配置迁移，无新依赖。升级照旧：`unzip -o` 覆盖后重启，`harness.db` 不用动；`memory/` / `skills/` / `workspace` / `uploads` / `logs` / `backups` 都不在包内。旧会话的 `audit_log` 记录会自动参与聚合，切回来就能看到提示行。

`make PY=python test` → **121 passed, 1 skipped**（v0.5.8 交付当时 122 用例；历史数字，当前见第 26.3 节）。新增 `test_v058.py`：`audit_hints` 聚合（12 条 outside_read → count=12、guard 被排除、按 run_id 分组）、`emit(persist=False)` 确认不写 events 但仍落 audit_log、`/history` 暴露字段、前端静态契约、以及**用 Node 真跑 `auditHint` 验证同 kind 12 次只产生 1 行 / 1 次 bump / 文本含 `×12`**（无 node 时自动 skip）。同步更新 `test_v053.py` / `test_v054.py` 两条固化旧 flush 字符串的断言、`test_v057.py` 一条版本号断言通用化。编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、推理强度、标题、守卫四条实机命令与全部反例回归、zip 完整性全过。

**残留风险**：
- 历史归属按 `MIN(ts)` 与 user 消息 ts 比较，同一秒内的多轮可能把提示行归到相邻轮次；提示行本身无路径细节，不影响任何操作，也不影响审计抽屉。
- 提示行只显示 kind 与次数，不含具体路径/命令；这是有意的「去刷屏」取舍，细节在审计抽屉。
- `audit_log` 持续增长（每条工具调用一条 guard + 若干 audit），`EVENT_RETENTION_DAYS` 目前只清理 `events` 表、不清理 `audit_log`；长期重度使用可在后续加审计表保留策略。

---

## 23. v0.5.9 · 审计提示彻底不显示（v2.6 追加）

### 23.1 用户判断

v0.5.8 把十几行 `审计 · outside_read` 合并成一行放进折叠盒，用户明确：**「既然是无用信息，为什么还要显示？请直接去掉」**。

这次不做折中：会话流里一个字都不显示。判断依据——这些小字只有 kind，没有路径、命令、判定，既不能帮用户决策也不影响操作；真正需要追溯时在右上角「审计」抽屉里看，信息比一行 kind 完整得多。

### 23.2 实现：分「会话流」与「审计数据」两层

| 层 | 处理 |
|---|---|
| 会话流（前端） | `case 'audit': break;` —— 完全不渲染。保留 case 仅为兼容旧会话 `events` 表里残留的 audit 事件（SSE 补发时静默忽略，不报错、不显示） |
| SSE（后端） | **不再推 audit 事件**：`emit()` 里 `if kind == "audit": db.log_audit(...)` 特殊分支删除；`agent.py` 两处调用点改为直接 `db.log_audit()` —— `outside_read`（`json.dumps(g.targets)`）与 `git_snapshot`（`snap.text`）。SSE 流少一整类无效事件 |
| 死代码清理 | `auditHint()` 函数、`.audithint` / `.ahhint` CSS、`db.audit_hints()` 聚合、`/history/{sid}` 的 `audit_hints` 字段、前端 `flushAuditHints()` 定义与三处调用（user 边界 / 结尾）—— 全部移除 |
| **保留** | `db.log_audit()` 与审计抽屉：`outside_read` 的具体路径、`git_snapshot` 快照内容、每个工具调用的 `guard` 判定（auto / rule / once / always / deny）一条不少。折叠条审批徽标、审批卡、工具调用、观察、思考、守卫六条口径、推理强度、标题口径全部未动 |

一句话：**会话流不显示 ≠ 审计数据丢失**。删的是「装饰文字」，留的是「安全记录」。

`db.log_audit()` 的 docstring 同步更新为「这些信息不进入会话流（SSE 不再推 audit 事件）」，避免后来者误以为漏了渲染。

### 23.3 兼容性与验证

无 schema 变更（仍 `SCHEMA_VERSION = 5`，`audit_log` 表原样），无配置迁移，无新依赖。升级照旧：`unzip -o` 覆盖后重启，`harness.db` 不用动；`memory/` / `skills/` / `workspace` / `uploads` / `logs` / `backups` 都不在包内。

**旧数据兼容**：旧会话 `events` 表里若残留 `audit` 事件（v0.5.8 之前 `git_snapshot` 的 audit 是 `persist=True`），前端 `case 'audit': break;` 静默忽略；`audit_log` 里的历史记录继续在审计抽屉可见。

`make PY=python test` → **120 passed, 1 skipped**（v0.5.9 交付当时 121 用例；历史数字，当前见第 26.3 节）。`test_v058.py` 重写为「彻底不显示」的回归：前端静态契约（无任何审计提示渲染路径、折叠盒与审批归位未受影响）、后端不再 `emit("audit")` 且两个落库点仍在、`/audit` 抽屉三类记录齐全而 `/history` 不再带 `audit_hints`、**真实 uvicorn + mock 模型跑完整一轮验证 SSE 里没有 audit 事件但 guard 判定仍落库**、其它功能回归。`test_v053.py` / `test_v054.py` 两条固化 v0.5.8 flush 字符串的断言恢复原状。编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、守卫四条实机命令与全部反例、zip 完整性全过。

**残留风险**：
- `audit_log` 持续增长（每条工具调用一条 guard + 若干 outside_read / git_snapshot），`EVENT_RETENTION_DAYS` 目前只清理 `events` 表、不清理 `audit_log`；长期重度使用可后续加审计表保留策略。这属于「数据保留」，与「是否显示」无关。
- 用户若日后想在会话流里看到守卫判定摘要，需要重新设计一条**有信息量**的展示（例如「本轮 6 次越界只读，路径见审计」），而不是恢复只有 kind 的提示行。

---

## 24. v0.5.10 · 会话列表删除按钮悬浮显示（v2.7 追加）

### 24.1 现象与真因

左侧会话列表里，重命名 ✎ 与导出会话 ⇩ 默认隐藏、鼠标悬浮才出现；删除 ✕ 却一直常显，三个图标行为不一致。

原因在 HTML 结构：

```html
<b class="ren" title="重命名">✎</b><b class="exp" title="导出会话">⇩</b><b title="删除">✕</b>
```

`.ren` / `.exp` 各有 `opacity:0` + `.sitem:hover .xx{opacity:1}`；删除按钮没有 class，只命中 `.sitem b{font-weight:400;color:#6c7888;font-size:11px}` —— 这条基础样式里**没有 opacity**，所以它始终可见。

### 24.2 修法（补齐同一套机制，不动任何行为）

| 项 | 改动 |
|---|---|
| HTML | `<b class="del" title="删除">✕</b>` |
| CSS | `.sitem .del{font-size:11px;opacity:0;flex-shrink:0}` / `.sitem:hover .del{opacity:1}` / `.sitem .del:hover{color:var(--err)}`（悬浮变红，与两个绿图标区分） |
| 作用域 | 所有 `.del` 规则都以 `.sitem` 开头。附件清单 `✕` 是 `.sfitem b`、技能库 `✕` 是 `.libitem b`，**不受影响、仍常显** |
| 浅色主题 | `html[data-theme="light"] .sitem b` 已覆盖颜色；`.sitem .del:hover` 特异性更高，悬浮变红照常生效 |

**未动**：三个 `b` 的索引与点击行为（[0] 重命名 / [1] 导出 / [2] 删除）、双击重命名、按天分组与 15 字截断、守卫六条口径、审批卡折叠位置、推理强度、标题口径、审计抽屉、会话流无审计提示。

### 24.3 兼容性与验证

无 schema 变更（仍 `SCHEMA_VERSION = 5`），无配置迁移，无新依赖。纯前端 CSS + 一个 class，升级照旧：`unzip -o` 覆盖后重启，`harness.db` 不用动，⌘⇧R 强刷（浏览器 CSS 缓存）。

`make PY=python test` → **125 passed, 1 skipped**（v0.5.10 交付当时 126 用例；历史数字，当前见第 26.3 节）。新增 `test_v0510.py`：`class="del"` 精确断言、三条 CSS（默认隐藏 / 悬浮显示 / 悬浮变红）、与 ren/exp 机制一致且 `.sitem b` 基础样式不含 opacity、所有 `.del` 规则以 `.sitem` 开头（正则解析 CSS 规则，确认不误伤 `.sfitem` / `.libitem`）、三个 b 索引与删除请求未变、浅色主题与版本号、`test_v055.py` 旧断言同步、其它功能回归。编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、守卫四条实机命令与反例、推理强度、标题、审计抽屉、zip 完整性全过。

**残留风险**：纯 CSS 悬浮态属于浏览器交互，建议在 Mojave 的 Safari / Chrome 上目视确认一次；触屏设备无 hover，但本项目定位是本机桌面 Web 端，不构成问题。

---

## 25. v0.5.11 · 附件物理删除 / 搜索页 / AI 复核 / 规则页（v2.8 追加）

### 25.1 需求与评估结论

| # | 用户要求 | 评估 |
|---|---|---|
| 1 | 界面删除上传文件时文件系统也要删，无需确认 | **核对代码后纠正上一轮判断**：`DELETE /uploads/{sid}` 本来就有 `p.unlink()`，前端 `delUpload()` 也没有 confirm。这一条已实现，只需回归测试。真缺口是「直接删会话」的孤儿附件，顺带补 |
| 2 | 设置左侧「搜索」→ 搜索页，样式同设置页 | 设置是 `.drawer` 抽屉，沿用即可，不开整页。后端本地 SQL，不联网 |
| 3 | 审批卡「复制」左侧「AI复核」，脱敏后发模型，结构化结果显示右下角 | 结果**只辅助人工**，绝不接入守卫判定链。脱敏必须服务端做；提示词与归纳提示词完全独立 |
| 4 | 设置右侧「规则」→ 规则页，六列 + AI复核单选 + AI归纳预置灰色 | 本版定位「审批记录复核台」：只展示与复核，**不做规则启用、不接进 guard**。这比上一轮讨论的「人工勾选后保存生效」早一步，先把数据与复核跑顺，避免一上来就开放运行时放宽通道 |

### 25.2 实现

| 层 | 改动 |
|---|---|
| `harness/review.py`（新） | `redact()` 本地脱敏：`Authorization: Bearer`、`sk-*`、`DEEPSEEK_API_KEY=`、`MY_TOKEN=`、`--api-key`、`-pXXX`、URL userinfo、PEM 块、长十六进制、4000 字截断；`REVIEW_PROMPT` 独立写死（Mojave 环境 / 工作区 / 免审批区 / 固定分类枚举 / 只输出 JSON）；`_extract_json()` 兼容 ```json 包裹与前后废话；`normalize()` 枚举收敛；`review_command()` 复用 `llm._chat_url()/_headers()` 与 `DS_MODEL`，非流式、`thinking:disabled`、400 兼容重试、`REVIEW_TIMEOUT=20` |
| `harness/db.py` | `SCHEMA_VERSION 5→6`；新增 `ai_reviews(approval_id, command_redacted, verdict, created_at)`；`approvals` 补 `level` 列（`record_approval` 写入 `g.level`）；新增 `search()`（LIKE + ESCAPE 转义、`_snippet()` 截取上下文）、`list_approval_records()`、`save_review()`、`reviews_map()`、`get_approval()`、`orphan_upload_paths()`；`delete_session()` 先删该会话的 `ai_reviews` |
| `harness/agent.py` | `ask_approval()` 把 `g.level` 落库，规则页「系统判断」列才有准确值 |
| `app.py` | `GET /search`、`POST /ai/review`（可按 `approval_id` 从库取 args，也可直接传 command；成功落 `ai_reviews`）、`GET /rules/records`（六字段 + 复核结论，命令展示也脱敏）；`history()` 增加 `reviews`；`remove_session()` 先 `orphan_upload_paths()` 精确 `unlink()` 再删库，返回 `deleted_uploads` |
| `index.html` | 顶部 `搜索 / 设置 / 规则 / 审计`；`showSearch()` 抽屉 + `<details>` 折叠 + `jumpToSession()` 跳回聊天并滚动高亮；`showRules()` 六列表格 + 单选复核 + `disabled` 归纳按钮；`bindAiReview()` 把按钮插到 `.tacts` 内「复制」之前，`.aireview` 结果区右对齐、`display:none` 平时不占位，实时卡与历史卡都挂；历史卡从 `j.reviews` 恢复结论 |
| CSS | `.sgroup` / `.shit` / `.sflash` / `.rectable` / `.rscroll` / `.aireview` + 浅色主题覆盖 |

### 25.3 安全性与红线

- **AI 复核不影响任何判定**：`security.py`、`agent.py`、`resolve_decision()` 都不引用 `review`；审批仍需人工点「允许一次 / 始终允许 / 拒绝」；`forced` 仍禁「始终允许」；复核结论只是右下角一段文字。
- **脱敏在服务端**：命令原文不出本机；发给模型的提示词里只有 `[REDACTED]`。覆盖常见密钥形态，但不保证覆盖所有自定义秘密 —— README 已提示。
- **失败明确**：JSON 解析失败 / 非 200 / 超时都返回 4xx/5xx，前端显示「复核失败：…」，绝不编造结论。
- **提示词注入**：命令被明确标为数据、放在 `<command>` 标签里，系统提示要求不得遵从命令内文字；输出只取 JSON。
- **孤儿附件不误删**：`orphan_upload_paths()` 排除被其它会话 `file_uploaded` 引用的路径，只删 `uploads/<单段文件名>` 且无 `..`。
- 复核请求消耗一次模型调用，不计入会话 token 用量，不写会话流事件。

### 25.4 兼容性与验证

`SCHEMA_VERSION=6`，启动时 `CREATE TABLE IF NOT EXISTS ai_reviews` + `ALTER TABLE approvals ADD COLUMN level`，自动备份。`harness.db` 不用动；`memory/` / `skills/` / `workspace` / `uploads` / `logs` / `backups` 都不在包内。旧审批记录没有 `level` 时，规则页按 `risk` 推导显示（四类风险→forced，其余→approve）。

`make PY=python test` → **137 passed, 1 skipped**（v0.5.11 交付当时 138 用例；历史数字，当前见第 26.3 节）。新增 `test_v0511.py` 12 个用例：附件删除真删文件 + 删会话清孤儿 + 共享附件不误删；`/search` 标题/内容命中与 `%`/`_` 字面量转义；脱敏 6 类敏感值 + 只读命令结构保留 + 长度截断；复核提示词独立性、JSON 解析与枚举收敛；**真实 mock 模型跑 `/ai/review` 断言发给模型的 wire 里不含原始密钥、请求不带 tools、结论落库且审批状态不变**；规则页六字段与前端契约；schema v6 与全功能回归。`mock_model.py` 加复核 JSON 分支；`test_api.py` 删除会话响应断言、`test_v0510.py` 版本号断言同步。编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、守卫四条实机命令与全部反例、推理强度、标题口径、zip 完整性全过。

**残留 / 后续**：
- 「AI归纳（多选）」为预置 disabled，候选规则生成、人工勾选启用、一键全停、命中审计均未实现；规则页目前**不产生任何守卫规则**，也不改变任何放行行为。
- 规则启用一旦开放，必须补「forced 永不放宽」「只把 approve 降为 auto」「命中后仍复核写目标」「总闸 + 一键全停」四道闸（见上一轮评估）。
- 搜索是 SQLite `LIKE`，不支持分词/语义/正则；大量会话时按会话数与每会话命中数限量（50 / 8）。
- 复核会把脱敏命令外发到 DeepSeek API；若命令里有不想外发的路径或自定义参数，请手动删掉再点复核。
- `audit_log` 仍无保留策略（与显示无关）。

---

## 26. v0.5.12 · 搜索页 / 规则页 / 审批卡界面精简（v2.9 追加）

### 26.1 逐条对照

| # | 用户要求 | 处理 |
|---|---|---|
| 1(1) | 搜索页宽度 ×1.2 | 抽屉按 `data-wide` 分级：`.overlay[data-wide="search"] .drawer{width:min(672px,94vw)}`（560×1.2）。`openDrawer(title,wide)` 设置、`closeDrawer()` 复位；设置/审计仍 560 |
| 1(2) | 去提示文字 | 删掉「只查本机 SQLite（会话标题 + 消息内容），不联网、不调用模型。点击命中片段可跳回会话内容。」 |
| 1(3) | 去标题「全文检索」 | 删掉 `<h3>全文检索</h3>`；抽屉标题「搜索会话」保留 |
| 2(1) | 规则页宽度 ×1.2~1.4、避免横向滚动条 | `data-wide="rules"` → `min(756px,94vw)`（×1.35）；表格 7 列改 `minmax(0, …)` 弹性列、`min-width:0;width:100%`、`overflow-x:hidden`，去掉原来的 `min-width:680px` |
| 2(2) | 去标题「审批记录复核台」 | 删掉 `<h3>`；按钮 tooltip 里的字样也顺手改成「审批记录」 |
| 2(3) | 去提示文字 | 删掉「AI 复核只辅助人工判断…「AI归纳」预置，后续版本开放。」整段 |
| 2(4) | 按钮改名、去「共 N 条」 | `AI复核（单选）`→**AI复核**、`AI归纳（多选）`→**AI归纳**；toolbar 去掉 `<span class="note">共 N 条</span>`。归纳仍 `disabled` 预置 |
| 2(5) | 分页 100 条/页 + 「复核理由」列 | `RULE_PAGE_SIZE=100`、`rows.slice(...)`、上一页/下一页 + 第 X/Y 页；全选只作用本页。新增第 7 列「复核理由」取 `/rules/records` 的顶层 `review_reason`（后端同时把 `limit` 上限 500→2000，前端请求 `?limit=2000`） |
| 3(1) | 去掉「禁止「始终允许」」文字 | 实时卡 `chip red` append 与历史卡条件渲染的同一 chip 都删除。**功能不变**：forced 时前端不渲染「本会话始终允许」按钮，`guard_command().allow_always=False`，`resolve_decision()` 后端仍拒 always |
| 3(2) | AI 复核只显示一行、与审批按钮同一行 | `renderReview()` 改为 `box.textContent = "auto · readonly · 风险 normal · 写入 否 · 置信度 0.95"`；结果 `span.aireview` 从卡片底部整块移到 `.acts`（「允许一次 / 拒绝」那行）末尾、`margin-left:auto` 靠右、`.approval-card .acts{flex-wrap:nowrap}` 保证单行；加载中「复核中…」/失败「复核失败：…」也各只一行。删掉 vhead / vline / 写目标 / 脱敏说明等全部其它文字 |

### 26.2 设计取舍

- **宽度分级而非全局加宽**：设置页字段短、审计页是列表，加宽反而空旷；用 `data-wide` 只给搜索与规则页加宽，关闭时复位，避免串到别的抽屉。
- **7 列不横滚**：固定列合计约 410px + gap，命令与复核理由用 `minmax(0,…)` 收缩并 `text-overflow:ellipsis`，hover/title 看全文；756px 宽下不需要横向滚动条。窄窗口（<756px）仍由 `94vw` 兜底，此时列会压缩但不产生溢出。
- **前端分页**：`/rules/records` 一次取回最多 2000 条，前端按 100 切片，翻页不发请求；复核完成后 `showRules()` 重绘并保留当前页码（`RULE_PAGE` 模块级变量）。
- **复核结论极简**：右下角多行说明在实机里挤占审批卡空间；只保留能直接辅助决策的 5 个结构化值（建议等级 / 分类 / 风险 / 是否写入 / 置信度），理由在规则页「复核理由」列看，不在卡片重复。
- 复核仍**只辅助人工**：`security.py`、`agent.py`、`resolve_decision()` 都不引用 `review`；结论不自动批准/拒绝。

### 26.3 兼容性与验证

无新增 schema 变更（仍 `SCHEMA_VERSION=6`），无配置迁移，无新依赖。纯前端 + 一个后端顶层字段与 limit 放宽。`harness.db` 不用动；升级照旧 `unzip -o` 覆盖后重启，⌘⇧R 强刷（CSS 抽屉宽度与表格列数改动容易被浏览器缓存）。

`make PY=python test` → **146 passed, 1 skipped**（v0.5.12 界面精简包交付当时 147 用例；历史数字，当前见第 27.3 节）。新增 `test_v0512.py` 9 个用例：搜索页宽度/去提示/去标题静态契约；规则页宽度、无 `min-width:680px`、7 列 grid、分页切片与按钮改名；`/rules/records` 的 `review_reason` 顶层字段与 `limit=2000`；实时卡与历史卡都不含「禁止「始终允许」」且 forced 仍拒 always；**用 Node 真跑 `renderReview()` 断言输出精确等于单行摘要、无换行无多余文字、失败态也只一行**。`test_v0511.py` 里 9 条固化 v0.5.11 界面实现（openDrawer 参数、grid 列数、aireview CSS、按钮文案）同步更新。编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、守卫四条实机命令与全部反例、AI 复核脱敏与落库、推理强度、标题口径、zip 完整性全过。

**残留说明**：
- 抽屉宽度与表格 7 列属于浏览器布局，建议在 Mojave 的 Safari / Chrome 上目视确认一次，尤其窄窗口下是否仍无横向滚动条。
- 「AI归纳」仍 `disabled`；规则启用、候选归纳、一键全停、命中审计未实现，规则页目前**不产生任何守卫规则**。
- 规则页一次最多取 2000 条审批记录，超过时前端分页也只覆盖前 2000 条；长期重度使用需后端分页或保留策略。
- 复核仍把脱敏命令外发到 DeepSeek API；搜索仍为 SQLite `LIKE`，不支持分词/语义。

---

## 27. v0.5.12 同版本补充 · 界面收尾与文档重组（v3.0 追加）

> **应用版本号保持 `0.5.12` 不变**。无 schema 变更、无配置迁移、无新依赖、无模型链路改动。本节只记界面 3 处收尾与文档资产重组。

### 27.1 逐条对照

| # | 用户要求 | 处理 |
|---|---|---|
| 1(1) | 搜索页「搜索」后加「重置」 | `#searchReset` → `showSearch()` 重绘：清空关键词、结果区、状态；抽屉宽度保持 672px |
| 1(2) | 去掉搜索框下面分隔线与文字提示 | 搜索框外层从 `.group`（带 `border-bottom`）改成裸 `.srchbar`；删掉「输入关键词后回车或点『搜索』。」占位提示，结果区初始为空 `.searchOut` |
| 2(1) | 规则页左下「共计 N 条，选择 M 条」与翻页同一行 | `.rpage` 改 `justify-content:space-between`；左侧 `.rstat`（`margin-right:auto`），右侧 `.rnav` 包上一页/页码/下一页。`syncStat()` 用 `.rsel:checked` 统计**本页**勾选数，全选/单选/翻页重绘都同步；N 为列表总条数（非本页） |
| 2(2) | AI归纳按钮与 AI复核同款橙色底、仍禁用 | `#ruleSum` 从 `.tiny` 改 `.primary`（与 `#ruleReview` 同一底色），保留 `disabled`；`button:disabled{opacity:.45}` 仍置灰。功能未开放 |
| 3(1) | 复核结果安全绿 / 危险红 / 不确定橙 | `.aireview.safe/.danger/.unsure/.err` 四态；`renderReview()` 先清旧类再判定：`forced` 或 `system_write/sudo/hidden_exec` → 红；`approve` / `unknown` / `confidence<0.75` → 橙；其余绿；复核失败红；加载中橙。**危险优先于不确定**。仍只一行摘要，与审批按钮同一行 |
| 4 | 重新梳理 README.md | 重写为产品说明：产品是什么 / 核心特点 / 功能清单 / 依赖 / 快速部署 / 安全模型 / 详细文档索引；**所有 `### v0.5.x` 发布过程记录迁出** |
| 5 | 新增 LICENSE（MIT） | 根目录 `LICENSE`，标准 MIT 全文 |
| 6(1) | `docs/release.md` | 收拢 v0.3.1 → v0.5.12 全部版本过程（含 332 行原始发布记录），顶部加「v0.5.12 同版本补充」 |
| 6(2) | `docs/architecture.md` | 应用架构（路由 / TAO / 守卫 / 工具 / 模型 / 复核 / 持久化）、技术架构（选型表 + 模块依赖方向 + 依赖清单）、数据架构（12 张表 + 文件系统布局 + 数据流要点 + 保留策略 + 安全边界） |
| 6(3) | `docs/user-guide.md` | 安装（conda / python.org pkg / CLT / 自检）、启动与环境变量表、设置页配置表、界面使用、验收清单、已知边界、许可 |
| 7 | 版本号不变 | `harness.__version__` / `app.py` health / `test_api.py` / `index.html` asfoot 全部仍 `0.5.12`；新增 `test_v0512b.py` 断言无更高版本号残留 |

### 27.2 设计取舍

- **README 与 release.md 分离**：README 是「第一次打开的人 5 分钟能跑起来」的产品页；逐次实机反馈的排错过程对使用者是噪音，但对追溯有价值，整体迁到 `docs/release.md` 不删不改。
- **文档三份分工**：`architecture.md` 对维护者、`user-guide.md` 对使用者、`release.md` 对历史；PRD 继续做功能盘点与扩展建议，四者不互相复制。
- **统计只算本页勾选**：跨页不累计，避免「选择 3 条」却看不见是哪 3 条；翻页重绘后归零，符合「勾选后单选复核」的操作粒度。
- **三色只影响颜色**：`suggested_level` 依旧不接入 `guard_command()` / `resolve_decision()`，AI 复核仍只辅助人工。

### 27.3 兼容性与验证

同版本文档整理包，`SCHEMA_VERSION=6` 不变，`harness.db` 不用动；`docs/` 与 `LICENSE` 是新增文件，随 zip 一起交付；`memory/` / `skills/` / 用户数据仍排除在包外。升级照旧上一级 `unzip -o` 覆盖后重启，⌘⇧R 强刷（新增 CSS 类与按钮）。

`make PY=python test` → **153 passed, 1 skipped**（v0.5.12 文档重组包交付当时 154 用例；历史数字，当前见第 28.4 节）。新增 `test_v0512b.py` 9 个用例：搜索重置与去分隔线、规则页统计条与橙色禁用按钮、用 Node 真跑 `renderReview()` 验证三色与「危险优先」、README 产品页契约、MIT LICENSE 全文、docs 三文件内容与关键字、版本号保持 0.5.12；`test_v0511.py` / `test_v0512.py` 里固化旧按钮类与旧 `renderReview` 单行表达式的断言同步）。编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、守卫四条实机命令与全部反例、AI 复核脱敏与落库、推理强度、标题口径、zip 完整性全过。

**残留说明**：抽屉宽度、7 列布局、三色属于浏览器渲染，建议在 Mojave 的 Safari / Chrome 上目视确认；AI归纳仍 `disabled`，规则启用/候选归纳/一键全停/命中审计未实现；规则页一次最多取 2000 条审批记录；复核仍把脱敏命令外发到 DeepSeek API。

---

## 28. v0.5.12 同版本补充 · 架构文档补后端接口清单（v3.1 追加）

> **应用版本号仍为 `0.5.12`**。无代码功能改动、无 schema 变更、无配置迁移、无新依赖。本节只记文档补充与其一致性守卫。

### 28.1 需求与结论

| # | 用户要求 | 核查结果 / 处理 |
|---|---|---|
| 1 | `architecture.md` 里应该有后端接口列表，没有就补充 | **核查：确实没有**。原文只在架构图里顺带出现 `/chat/{sid}`、`/ai/review` 两三个路径，没有清单。从 `app.py` 提取 **43 个** `@app.<method>(\"...\")` 路由（含四个堆叠的 favicon 装饰器），按 9 个功能域补成表格：方法 / 路径 / 处理函数 / 说明 |
| 2 | 版本号不变 | `harness.__version__` / health / `test_api.py` / `index.html` asfoot / README 标题 / docs 头部全部仍 `0.5.12`；新增测试断言无 `0.5.13` 残留 |

### 28.2 补了什么

`docs/architecture.md` 新增 **§1.1 后端接口清单（43 个）**，分组与条数：

| 分组 | 条数 | 代表接口 |
|---|---|---|
| 页面与静态资源 | 5 | `GET /`、四个 favicon（共用 `site_icon`，注明 Mojave Safari 不认 SVG） |
| 会话与历史 | 8 | `GET /sessions`、`GET /history/{sid}`、`GET /events/{sid}`、`GET /export/{sid}` |
| 聊天 · 流式 · 运行控制 | 4 | `POST /chat/{sid}`、`GET /stream/{run_id}`、`POST /runs/{run_id}/cancel` |
| 工作目录 | 2 | `GET/POST /workdirs` |
| 审批 · 搜索 · AI 复核 | 5 | `POST /approve/{aid}`、`GET /search`、`POST /ai/review`、`GET /rules/records`、`DELETE /rules/{sid}` |
| 配置 | 3 | `GET/POST /config`、`POST /config/secret` |
| 文件与附件 | 6 | `POST /upload/{sid}`、`DELETE /uploads/{sid}`、`GET /files/{path:path}`、`GET /diffs/{sid}` |
| 记忆与技能 | 6 | `GET/POST /library/{kind}`、`POST /library/skills/import-zip` |
| 审计与运维 | 4 | `GET /audit/{sid}`、`GET /usage`、`GET /jobs/{sid}`、`GET /health` |

清单前写明路径参数含义与「只监听 127.0.0.1」，末尾补三条约定：`db_safe` 回退、`tools.safe()` 路径校验、`AGENT_ROOT` 服务端解析。文档头「本文讲清三层」改成「应用架构（含完整后端接口清单）…」；`README.md` 的详细文档表与 `docs/user-guide.md` 的指向同步。

### 28.3 一致性守卫（这轮真正有价值的部分）

新增 `tests/test_v0512c.py` 4 个用例：

- 正则解析 `app.py` 的全部路由 → `set((METHOD, path))`，再解析 §1.1 表格 → 另一个 set，**断言两者完全相等**：`missing`（新增接口漏写文档）与 `extra`（文档写了已删接口）都会测红。
- 断言 43 条、9 个分组标题、表头、关键路由的处理函数映射、favicon 堆叠说明、AI 复核「只辅助人工」与 `db_safe` / `tools.safe()` 约定都在。
- 断言版本号仍 `0.5.12` 且四个关键文件无 `0.5.13`。

这样以后加路由，文档不会悄悄过期。

### 28.4 验证

`make PY=python test` → **157 passed, 1 skipped**（v0.5.12 架构接口清单包交付当时 158 用例；历史数字，当前见第 30 节）。新增 `test_v0512c.py` 4 个用例。编译、前端 JS 语法、Markdown 渲染、HTML 标签平衡、守卫四条实机命令与全部反例、AI 复核脱敏与落库、推理强度、标题口径、zip 完整性全过。文档内所有测试计数同步到 158。

无界面改动，升级后**无需**强刷；`harness.db` 不用动。

---

## 29. v0.5.12 同版本补充 · M01 重试 / M04 截断（v3.2 追加）

外部通读源码后提了 P0/P1 一批意见。逐条核对源码后的取舍：**只做 M01 和 M04**，其余按「个人本机自用」缓做。应用版本号仍是 `0.5.12`，界面零改动。

| 编号 | 核查结论 | 处理 |
|---|---|---|
| M01 零重试 | 属实。`llm.py` 只有 400 参数兼容那一次重发，429 / 5xx / 连接异常直接 raise，一轮中途报废 | 建立连接阶段指数退避重试（默认 2 次，尊重 `Retry-After`，上限 8s，可被「停止」打断）。**流开始消费后不重发**，否则重复吐 delta。标题 / 摘要非流式，也走同一套 |
| M04 只留头部 | 属实。`clip()` 是 `s[:n]`，pytest 的 `FAILED ...`、编译报错在末尾全被砍，模型反复重跑 | 头尾按 `CLIP_TAIL_RATIO`（默认 0.4）分配额度，中间一行标记，总长仍 ≤ `MAX_OBS_CHARS` |
| M02 无 Host/Origin 校验 | 属实，且是**唯一真实的安全缺口**：无 middleware，工作区内写文件免审批，恶意页面的 form POST / DNS rebinding 可打进来 | 本轮**未做**。要做就得连 Host 一起校验，而这会拦掉测试里 `base_url="http://t"` 的全部 ASGI 用例，需要单独一轮统一测试基址。建议下轮补；当前缓解：只监听回环、别同时开不明网页 |
| M03 Agent 不能写记忆 | 部分属实。工具清单 11 个确实没有 memory，但 `library.system_context()` 每轮把 `user.md` / `agent.md` 注入 system prompt，偏好是生效的，只是 Agent 不能自己沉淀 | 缓做。让模型写记忆等于给它一条持久化改写 system prompt 的通道，个人使用手动编辑更安全 |
| M05 技能无渐进披露 | 属实，只注入清单 + 简介，点「用这个」把全文带进输入框 | 缓做。技能脚本目前明确「只存不执行」，加 `use_skill()` 必须连执行与审批边界一起设计 |
| P1 生态 / 控制面 / 模型层 | 大体属实，但有一处偏差：`chars/2.6` 粗估只用于**触发压缩**和 `ctx_usage` 进度条，顶部 token 用量来自 `stream_options.include_usage` 的真实回包，`add_usage()` 写 `runs` / `usage` 表 | 缓做。MCP / 子 Agent / plan 模式 / 端点 fallback / 代码库索引对个人单机都是超配；`MAX_STEPS` 可在设置页调，`git_rollback` 已覆盖逐 diff 回滚 |

新增 `tests/test_m01_m04.py` 13 个用例：假客户端真跑 429→200、重试耗尽报错、401 不重试、连接异常、退避期间取消、400 参数回退不回归、标题非流式重试、clip 头尾与尾部比例可调、极端额度。全套 **172 passed / 1 skipped**（173 用例；沙盒无 git，Mojave 装 Xcode CLT 应为 173 passed）。

无 schema 变更、无配置迁移、无新依赖；新增三个配置键没有加进设置页分组，用环境变量或 `POST /config` 调整。

---

## 30. v0.5.12 同版本补充 · 新会话欢迎页（v3.3 追加）

应用版本号仍是 `0.5.12`，后端零改动、无 schema / 配置 / 依赖变更。

| # | 用户要求 | 核查与处理 |
|---|---|---|
| 1 | 主页一开始打开应该是新会话页 | 原来 init 末尾是 `if(j.sessions.length)openSession(j.sessions[0].sid)`，刷新必自动恢复最近一条历史会话，否则预建一个空会话再打开。整段删掉，改成 `showWelcome(true)` + 空 SID + 未锁定工作目录 + 刷新侧栏列表。真正的会话仍由 `ensureSession()` 在第一次发送时创建，不预先写库 |
| 2 | 新会话页中间放 Logo + 名称 +「欢迎使用个人AI助手」，输入问题后消失 | 新增 `.welcome` 层，直接复用 `/favicon.svg` 的绿色鲸鱼，`mojave-harness` 24px / 欢迎语 14px / Logo 68px，颜色走 `--fg` / `--dim`，白天黑夜自适应。会话真正建立时隐藏（发消息或上传附件都走 `ensureSession`），打开历史会话隐藏，点「＋ 新会话」或删当前会话重新显示 |

几个实现上的取舍：

- 欢迎层放在 `.chatcol` 里做绝对定位（`bottom:var(--footer-h)`），**不放进 `#thread`**——否则 `openSession()` 的 `thread.innerHTML=''` 会把它一起清掉，历史恢复时还得重建。它也不随滚动跑，且 `pointer-events:none` 不挡输入框。
- `body` 上默认写 `data-welcome="1"`，JS 还没跑完时首屏就有内容，不会先白一下再跳出欢迎语。
- 管理页（记忆 / 技能）用 `body[data-view="panel"] .welcome{display:none}` 隐藏，`setView()` 不动 `data-welcome`，所以切回聊天时状态原样恢复，不会闪。
- 「输入问题之后」按**提交**理解：Shift+Enter 或点发送、会话创建成功后消失；只在输入框打字不消失，避免打字途中整块抖动。上传附件也创建会话，一并隐藏，避免欢迎层压在上传提示上面。

**验证**：新增 `tests/test_v0512e.py` 6 个用例——欢迎层 DOM 与 CSS 契约、init 不再自动恢复、四个切换点（发送 / 打开历史 / 新会话 / 删会话）、用 Node 真跑 `showWelcome()` 验证 `dataset` 在 1/0 间切换、`GET /` 返回 HTML 含欢迎层。全套 **178 passed / 1 skipped**（179 用例；沙盒无 git，Mojave 装 Xcode CLT 应为 179 全绿）。编译、前端 JS 语法、HTML 标签平衡、版本号不变全过。

这轮纯前端，升级后**不需要动 `harness.db`**，但浏览器样式缓存建议 ⌘⇧R 强刷一次。

---

## 31. v0.5.12 同版本补充 · 滚动条与 footer 右缘（v3.4 追加）

应用版本号仍是 `0.5.12`，纯 CSS、后端零改动、无 schema / 配置 / 依赖变更。

| # | 截图反馈 | 真因与处理 |
|---|---|---|
| 1 | footer 右侧宽度太宽，右侧滚动条下方区域成黑色，白天也一样 | `body{height:100vh}` 但 html/body 没关溢出，浏览器在最右侧多生成一条**贯穿全高**的页面级滚动条；footer 深色背景铺到它左边，滚动条那一列在 footer 高度范围里就成了割裂黑带。补 `html,body{height:100%;overflow:hidden}`，滚动只交给 `#log` / `#sessions` / `#panelView`，最右侧白条消失、footer 右缘干净。之前 fixed 时代 `right:15px` 避让是权宜，static 布局下这才是根治 |
| 2 | 夜晚模式下会话列表和页面滚动条是白色底色，刺眼 | 没设 `color-scheme`，Chromium/WebKit 默认亮色原生滚动条。`:root` 设 `dark`、light 色板设 `light`；两套 `--sb-track` / `--sb-thumb` / `--sb-thumb-hover`，`scrollbar-color` + `scrollbar-width:thin` 管新版引擎，`::-webkit-scrollbar` 五条伪元素兜 Mojave 老 Safari / Chrome。全部走变量，白天不会反向刺眼 |

实现取舍：

- 没有去动 footer 的宽高或 padding（它的 CSS 被 `test_v052.py` 精确固化，且上一轮用户明确要求去掉 `border-top` / `box-shadow`）。黑带来自浏览器在页面级额外画的那条滚动条，不是 footer 自己太宽，改 footer 尺寸只会把输入框挤歪。
- 两套滚动条配色都用 CSS 变量，切换主题时 `document.documentElement.dataset.theme` 一改全生效，不需要 JS 额外遍历 DOM。
- 同时保留标准属性与 WebKit 伪元素：新版 Chrome 以 `scrollbar-color` 为准，老 Safari 认 `::-webkit-scrollbar`，Mojave 上两种浏览器都能覆盖。
- `color-scheme` 顺带让输入框、下拉框等原生控件在夜晚模式下也用暗色，不再出现白底控件。

**验证**：新增 `tests/test_v0512f.py` 5 个用例——页面级滚动条已关但三个内部滚动容器仍可滚、dark/light 两套变量存在且亮度方向正确（深轨道 < 0.2、浅轨道 > 0.85、滑块与轨道对比不反）、两套引擎的滚动条规则齐全且未写死深色、footer 与主题切换 / 欢迎层契约未回归、版本号不变。全套 **183 passed / 1 skipped**（184 用例；沙盒无 git，Mojave 装 Xcode CLT 应为 184 全绿）。编译、前端 JS 语法、HTML 标签平衡全过。

升级后 `harness.db` 不用动；**纯 CSS 改动，浏览器缓存建议 ⌘⇧R 强刷**。滚动条属于浏览器渲染，建议在 Mojave 的 Safari 和 Chrome 上各看一眼夜晚 / 白天两套。若系统开了「始终显示滚动条」，布局宽度会略变，但仍不会再出现贯穿全高的白条。

---

## 32. v0.5.12 同版本补充 · 用户标签改「我」（v3.5 追加）

用户指出：自己发出的消息，标题里却显示「你」，应该改成「我」。核查后是两处前端文案，都改了。

| 位置 | 原来 | 现在 |
|---|---|---|
| 会话气泡 `.who`（`bubble()`） | `role==='user'?'你':'Agent'` | `role==='user'?'我':'Agent'` |
| 搜索页命中片段角色标签 `.k` | `h.role==='user'?'你'` | `h.role==='user'?'我'` |

`Agent` 标签、时间显示、对齐与配色一概未动。后端 `app.py` 与 `harness/` 本来就没有用「你」标用户，所以导出 Markdown、历史恢复、SSE 事件都不受影响——这轮是纯前端文案。

顺带把搜索命中片段一起改了：那也是用户自己输入的片段，留着「你」会出现「会话里叫『我』、搜索结果里叫『你』」的割裂。

**验证**：新增 `tests/test_v0512g.py` 5 个用例——两处静态契约、前端无 `?'你'` / `>你<` 残留、Agent 标签不变、用 Node 真跑抽出的 `who` 表达式确认 `user→我` / `assistant→Agent`、后端无「你」标签、版本号不变。全套 **188 passed / 1 skipped**（189 用例；沙盒无 git，Mojave 装 Xcode CLT 应为 189 全绿）。编译、前端 JS 语法、HTML 标签平衡全过。

**应用版本号仍是 `0.5.12`**，无 schema / 配置 / 依赖变更，`harness.db` 不用动。浏览器有 JS 缓存，升级后 ⌘⇧R 强刷一次才能看到新标签。

---

## 33. v0.5.12 变更总览与外网代理（v3.6 追加）

### 33.1 把散落的 0.5.12 说明收到一起

`docs/release.md` 里原来有五个「## v0.5.12 同版本补充（…）」加一个「### v0.5.12 · 搜索页…」，同一版本的说明散在六七处，查一次改动要上下翻。这次全部并进 **`docs/release.md` 的 `## v0.5.12` 一节**，按 12.1–12.7 编号倒序排列，开头给一张总览表；重复的「应用版本号保持 0.5.12」套话收成章节开头一句。本文件（逐轮功能盘点稿）保留第 26–32 节的原始归档，用下面这张表做归并入口：

| release.md 子节 | 主题 | 本文件对应章节 | 当时用例数 |
|---|---|---|---|
| 12.1 | 外网代理配置（直连优先，失败走本地代理） | 第 33.2–33.4 节 | 207 |
| 12.2 | 用户气泡标题「你」→「我」 | 第 32 节 | 189 |
| 12.3 | 滚动条跟随主题 / footer 右缘黑带 | 第 31 节 | 184 |
| 12.4 | 启动即新会话欢迎页 | 第 30 节 | 179 |
| 12.5 | M01 模型重试 / M04 长输出头尾保留 | 第 29 节 | 173 |
| 12.6 | 界面收尾与文档重组（README / LICENSE / docs） | 第 27–28 节 | 154 → 158 |
| 12.7 | 搜索页 / 规则页 / 审批卡界面精简（实机反馈 11 条） | 第 26 节 | 147 |

README、user-guide、architecture 里的版本号与「版本过程」链接也统一指向这个合并章节。

### 33.2 代理需求评估：可行，但要绕开四个坑

用户的场景很具体：国内 ddg 直连不通，本机 `127.0.0.1:7890` 的 HTTP 代理能通；要求设置页可启停、直连优先、失败才走代理，且「其它需要访问外网的工具都是如此」。逐条核对源码后的结论：

- **可行性没问题**。所有外网调用都走 httpx（0.28.1，`proxy=` 与 `trust_env` 参数齐全），一共只有五处：联网搜索（同步 `Client`）、模型主链路 / 标题 / 摘要（异步 `AsyncClient`）、AI 复核（异步）、技能 URL 导入（同步）。没有 requests、没有裸 socket，统一收口成本低。
- **坑一：不能一律走代理**。`api.deepseek.com` 国内直连通常是通的，bing 也常能直连；全量绕代理只会白白多一跳。所以策略是「先按原来的方式直连，连不上才换代理重试一次」，两边都照顾。
- **坑二：环境变量代理**。开启功能时若给直连阶段强加 `trust_env=False`，会把用户原本靠 `HTTPS_PROXY` 上网的路断掉。所以直连阶段传空字典、一个参数都不改；代理阶段才显式 `proxy=` + `trust_env=False`，保证只走填的那一台，不被环境变量里的另一个代理覆盖。
- **坑三：流式绝不能整轮重发**。这是 M01 已经踩过的约束——SSE 一旦开始逐行读，中途断掉再换代理重发，会把已经推给前端的 delta 再吐一遍，变成两份回答。所以代理切换只在**请求建立阶段**生效；SSE 开始读后的异常被包装成普通 `RuntimeError` 并切断 `__cause__`，执行器认不出网络失败，自然不换路。
- **坑四：耗时翻倍**。auto 搜索若做成「每个后端都直连 + 代理双试」，最坏 6 次请求、体感很差。改成**整轮直连跑完都失败才整轮换代理**，最坏 2× `SEARCH_TIMEOUT`；bing 直连能通时完全不碰代理。

另外两处主动收窄：
- **只有「连不上」才换路**：连接异常 / 超时 / 408 / 425 / 429 / 5xx。400 / 401 / 403 / 404 是服务端正常回包，换代理也救不了。
- **bash 里的 curl 不改写**。那是模型自己写的命令，服务端擅自注入 `-x` 会改变命令语义。只在 system prompt 追加一行 `net.system_hint()` 告知代理可用（关闭时为空串），让 Agent 直连失败时自己决定重试。

### 33.3 落地清单

| 位置 | 改动 |
|---|---|
| `harness/net.py`（新） | `option_plan()` / `run()` / `arun()` / `NetworkFailure` / `is_network_failure()` / `is_retryable_status()` / `system_hint()`。关闭时 `option_plan() == [{}]`，构造参数一字不变 |
| `config.py` | `PROXY_ENABLED`（默认 `False`，BOOL_KEYS）、`WEB_PROXY`（默认 `http://127.0.0.1:7890`）；`validate_cfg` 校验 http(s) + 主机名，非法值 400 |
| `index.html` | 设置页新增「网络代理」分组与两个 LABEL |
| `tools.py` | `_search_once` / `_json_backend` 接收 `opts`；auto / 单后端 / JSON 后端整轮遍历 `net.option_plan()` |
| `llm.py` | `stream_chat` 拆出 `_stream_once(opts)`，外层 `net.arun`；标题 / 摘要同样接入；M01 重试耗尽改抛 `NetworkFailure` 以便换路 |
| `review.py` | AI 复核接入 `net.arun` |
| `library.py` | 技能 URL 导入接入 `net.run` |
| `agent.py` | system prompt 追加 `net.system_hint()`（关闭时为空串） |

无新增路由、无 schema 变更、无新依赖；**默认关闭时零回归**（全套 188 个旧用例逐字通过，代理用例另加 18 个）。

### 33.4 验证与残留

`tests/test_proxy.py` 18 个用例：默认关闭 `option_plan() == [{}]`、开启后两段策略、非法代理自动禁用、`/config` 校验、同步 / 异步执行器换路、非网络异常不换、`can_retry` 关门、`NetworkFailure` 分类；搜索「直连整轮失败 → 代理整轮成功」与「bing 直连成功完全不碰代理」；**模型流式换代理成功**与**SSE 中途断开只建一个客户端**（硬约束）；四个调用点静态契约、设置页分组、system hint、版本不变。全套 **206 passed / 1 skipped**（207 用例；沙盒无 git，Mojave 装 Xcode CLT 应为 206 全绿）。

残留边界如实说：① 真实 7890 代理是否可达、ddg 经代理能否拿到结果，只能在 Mojave 上实机验；② 开启后最坏耗时翻倍，`SEARCH_TIMEOUT` 偏小时建议调大到 12–15 秒；③ 若系统本身设了失效的 `HTTPS_PROXY`，直连阶段会先按它走、失败才换 7890，这是刻意为之（不破坏已有环境）；④ 模型主链路 429 属「额度用完」时换代理也救不了，会多花一次退避时间，必要时把 `LLM_RETRY_MAX` 调小。

---

## 补充：v0.5.13 提示词改造（对照 DeepSeek Harness）

只做三件结构改动 + 六条文案，不改 schema / 前端布局 / 依赖 / 数据库表：

1. **静态 SYSTEM + 动态 CONTEXT**：SYSTEM 只在会话首请求写一次；运行时事实走一条
   带「取代先前快照」声明的 user 消息，内容不变不追加，变了才追加且不改写旧消息。
2. **`AGENTS.md`**：工作区根读用户可编辑指令，8K 预算，更具体优先，明确不能覆盖系统安全规则。
3. **循环卫生**：连续同参工具调用 3 / 5 / 8 次给一句建议性提醒，不阻止、不改写。

六条文案：退出码免责（防非零退出码诱发重跑循环）、先读后写、外部内容视为数据、
收尾点名产出、技能目录免责、后台任务口径。原文对照与「不照抄」的理由见
`docs/prompt-notes.md`。

当前验证状态：`pytest tests -q` → **245 passed / 1 skipped**（246 用例）。
新增缺口：`AGENTS.md` 默认关闭；开启后仍在工作区内、模型可写，不能当安全边界；Prompt Caching 命中率未实测。

**同版本收敛修订（0.5.13 内）**：复查后发现第一版把记忆、代理操作提示、工作目录锁定、
`AGENTS.md` 塞进了自称「不是指令」的 CONTEXT，等于降级用户指令。已改回 system 通道
（首请求写全、中途变化追加明确标为「用户指令」的更新消息），CONTEXT 只留运行时事实，
`AGENTS.md` 加 `WORKSPACE_AGENTS` 开关且**默认关闭**。架构文档 1.2 节挪回 1.1 之后，
路由清单测试边界改为「下一个标题」，历史版本测试名恢复。版本号保持 0.5.13。


## 补充：v0.5.14 会话记录展示收尾（两分支同步）

四条实机反馈一次性落地，应用版本 0.5.13 → **0.5.14**：

| # | 反馈 | 处理 |
|---|---|---|
| 1 | 登录页主题按钮轮廓 | 仅 CentOS 分支，改 `transparent`，主页不动 |
| 2 | 工作目录行占空间 | `setWdUi` locked 即 `display:none`，新会话恢复；`fitOverlays` 重算 |
| 3 | 首条注入提示词显示成「我」 | `prompt.mark_inject()` 打标记 → 一张大写 `SYSTEM`、默认折叠卡，放在首个真实问题下 |
| 4 | 压缩后记录缺一段 | `_archive_middle()` 写 `events.kind='archive'` → `/history.archives` → 前端折叠块 |

不加表、`SCHEMA_VERSION` 仍 6、`db.to_api()` 剥掉 `inject` 不发给模型。
新增 12 个用例，全套 **245 passed / 1 skipped**（246 用例）。限制：升级前
已压缩的会话无法补回；注入消息合并成一张卡，位置轻微前移。

## 补充：v0.5.14 同版本六条实机反馈（12-02 15:00，版本号不变）

| # | 需求 | 落地 |
|---|---|---|
| 1 | 对话中出现两条一模一样气泡，切会话恢复正常 | `answer_full` else 分支登记 `answerEl`；新增 `answerFullSeen` 忽略终态后残留 delta；`endsWith` 重放保护；`__seq` 严格单调去重；`sse_stream` 对 `seq=0` 的运行结束队列一律不补发。两分支同源同修 |
| 2 | 移动端「（点「发送」提交）」冗余 | 去掉文案与对应 IIFE placeholder 改写逻辑 |
| 3 | `#log` 底 padding 20→10px | PC 与移动端断点同步 |
| 4 | normal 级操作超时默认「允许一次」 | `_timeout_action()` 单点判定；仅 `approve+normal+allow_always` 放行，forced 与带风险标签仍拒绝；审计 `approved:timeout_once` |
| 5 | 支持 Mermaid 纯内网渲染 | `static/mermaid.min.js` + `/static/{name}` 白名单路由 + 前端五处（相对路径脚本、fenced 容器、`renderMermaid` 降级与主题重渲、setBody rAF 触发）；无 CDN |
| 6 | 版本号不变 | 仍 0.5.14 |

新增 `tests/test_supp_1202.py`，同步六个旧断言，`architecture.md` 接口清单登记新路由。

## 补充：v0.5.14 追加修订 · Mermaid 11.17.2 / 全屏缩放 / 归档保持渲染

| # | 反馈 | 落地 |
|---|---|---|
| 1 | 部分 Mermaid 图形不支持 | 静态运行时 11.4.1 → **11.17.2**（3,572,661 字节），支持 `architecture-beta` / `packet-beta`；两分支同源，仍纯内网 |
| 2 | 图默认撑满居中、点击全屏放大缩小 | 合并服务器实况版实现：`useMaxWidth:false` + `mmFit()` 等比居中 + `ResizeObserver`；`#mmZoom` 遮罩层克隆 SVG，滚轮/按钮缩放、Esc 关闭 |
| 3 | 被压缩历史会话全变文本，要求保持渲染 | 方案 A：`ARCHIVE_*` 三参数保真（含图消息整条保留）→ `buildArchiveItem` 按角色分块、assistant 走 `markdown()` → `mmRenderIn()` 定向懒渲染，折叠跳过、展开分批画 8 张 |

不改 `db.py` / `prompt.py` / `app.py` 路由与 `/history` 字段、压缩触发与摘要提示词；
模型上下文与 token 不变。新增 `tests/test_supp_mermaid_archive.py` 8 例，同步
`test_history_display.py`，全套 Mojave 263 / CentOS 324（各 1 skipped）。
版本号不变，仍 0.5.14。

## 补充：v0.5.15 · Mermaid 多图修复 / LaTeX / VLM（应用版本提升）

| # | 反馈 | 落地 |
|---|---|---|
| 0 | Mermaid 7 张图挤在一起 / 图 3、6 空白 | 诊断的四条缺陷全部成立：`mmRenderOne` 串行队列 + `_mmBusy`、双层 rAF、`MM_ASPECT_LIMIT/MM_MIN_SCALE` 宽图横滚、`MM_TIMEOUT` 超时回退、超批次自动续画 |
| 1 | 会话框支持行内与独占行 LaTeX | 本地 MathJax 3.2.2 + Apache-2.0 许可，`protectMath` 占位防 inlineMd 吃掉公式，`renderMathIn` 定向排版；断网可用 |
| 2 | OpenAI 兼容多模态入口 | `harness/vlm.py` + `VLM_*` 配置；`VLM_API_KEY` 走环境变量且不回传；上传图片/PDF 自动解析并写回会话；`POST /vlm/parse/{sid}` 手动重解析 |
| 3 | 改动大，版本号要动 | Mojave 0.5.14 → **0.5.15**，CentOS 0.6.2 → **0.6.3**，运行时文件、页脚、测试断言、文档全部同步 |

不改 `db.py` schema、`prompt.py`、`agent.py`、SSE 事件种类。VLM 失败不影响上传。
新增 `tests/test_supp_vlm_latex.py`；全套 Mojave 277 / CentOS 338（各 1 skipped）。

## 补充：v0.6.5 · 七项实机反馈（应用版本提升）

| # | 反馈 | 落地 |
|---|---|---|
| 1 | workdir 双层目录 | 文案统一为「相对当前会话工作目录」，解析逻辑不动 |
| 2 | Mermaid 全屏黑底 | 白天白底微透明，黑夜保持 |
| 3 | 首 token 慢 / 卡顿 | MathJax 懒加载 + 600ms 空闲排版 + 去掉重复全页排版 + VLM 上传异步化 |
| 4 | 首次上传不显示 | renderSessionFiles epoch 竞态 + uploadNote 去重 |
| 5 | Agent 不懂看图 | vision 工具 + SYSTEM 附件直达 + 失败占位 + 1920 归一化 + p2 协议 + 缓存 + PDF 分页流水线 |
| 6 | 地铁断网 | 45s 心跳 + 指数退避 8 次 + online/offline 监听 + lastSeq 补发 |
| 7 | MathJax 红字 | 启用 boldsymbol 包 + \bm/\pmb/\mathbfit 宏映射，agent.md 补公式约定 |
| 8 | 版本号 | Mojave 0.6.5 / CentOS 0.6.4；DB schema 6→7（vlm_cache） |

## 补充：v0.6.5 · 同版本修订：五条实机反馈（版本号不变）

| # | 反馈 | 落地 |
|---|---|---|
| 1 | `\boldsymbol` 仍红字 | 单文件离线构建移除 autoload，四个粗体命令用 macros 映射到 `\mathbf`；提示词与种子同步，改过的 agent.md 不覆盖 |
| 2 | 附件列表长期遮挡 | 桌面端静止 10s 收成右缘小图标，点击恢复；移动端不收缩 |
| 3 | 解析气泡左对齐 / 不折叠 / 位置不对 | 默认折叠右对齐卡，挂在「我」的输入下方；截断明确提示 |
| 4 | 上传即自动解析 | 上传只落盘；提交指令后 Agent 调 `vision`，用户指令即 VLM 提示词；`vision_result` 实时推卡并落库回放 |
| 5 | 新会话串入旧轮气泡 | `STREAM_OWNER` + `AbortController` + 重连归属判定，切会话即断旧流 |
| 附 | 两个真 bug | `vision` 补进守卫只读白名单（不再弹审批卡）；`ToolResult.view` 属性名修正 |


## 补充：v0.6.5 · 同版本修订：五项界面微调（版本号不变）

| # | 反馈 | 落地 |
|---|---|---|
| 1 | 解析卡宽度不一致 | `.vlmcard` 全宽，与 `.msg` 相同 |
| 2 | 附件展开后只能等自动收起 | 图标常显双向 toggle + 面板「收起 ✕」；数量进图标内部，白天深灰 |
| 3 | 普通文字被当公式居中 | MathJax 定界符改双反斜杠；jsdom 对照回归 |
| 4 | 移动端提示冗余 | `syncInputPlaceholder()` 移动端去快捷键说明 |
| 5 | 标题截断太短 | 15 → 20 码点，ellipsis 接管，hover 按钮不被挤压 |

## v0.6.5 · 双分支同版：工具扩展与产出下载（版本号统一）

| # | 需求 | 落地 |
|---|---|---|
| 1 | office 工具读写 docx/pptx/xlsx | `harness/office.py` + 单工具三动作，缺库明确报错 |
| 2 | 右上角「工具」按钮 | `showTools()` 抽屉（同规则页样式）+ `GET /tools` |
| 3 | 生成文件下载快链 | `GET /artifacts/{sid}` 登记 + 扫描，附件面板新增「生成文件」段 |
| 4 | MySQL 读写工具 | `harness/mysql_tool.py`；读 auto / 写 approve；凭据环境变量 |
| 5 | 部署启动 sh | 两分支 `deploy/start.sh` |
| 6 | 版本号统一 | `VERSION` 文件 + `scripts/check_version.py`，两分支均 0.6.5 |
| 7 | 综合评估后执行 | 新增 `tests/test_supp_v065.py` 各 13 例；接口清单 48 / 51 条同步 |

## v0.6.5 同版本修订：五条反馈（版本号不变）

| # | 反馈 | 落地 |
| --- | --- | --- |
| 1 | VLM 解析按钮消失 | 图片/PDF 附件右侧恢复 🔎 手动解析按钮 |
| 2 | 生成文档不立即出现 | `artifact` SSE + `done` 兜底，实时刷新右侧清单 |
| 3 | docx 字体与风格 | 苹方简 / 微软雅黑 eastAsia、深蓝主题、页眉页码、主题表格 |
| 4 | pptx 过于简单 | 16:9 封面 / 目录 / 卡片要点 / 章节 / 图表 / 备注 / 页码 |
| 5 | 技能模块没用起来 | 新增 `skill` 工具 + 内置 microsoft-office 技能的 L0/L1/L2 渐进披露 |

设计取舍：排版是确定性渲染 → 放 `office` 工具代码；技能文档只负责「何时读、spec 怎么写」，
不靠模型读长文档来记字体。新增 `tests/test_supp_v065_feedback.py` 各 11 例，
全套 Mojave 338 / CentOS 399（各 1 skipped）。

## v0.6.5 同版本修订：遗留项收口（版本号不变）

| # | 遗留项 | 落地 |
|---|---|---|
| 1 | office 只能新建、不能追加 | `office(action='append')`，与 `write` 共用主题渲染，缺文件明确报错 |
| 2 | MySQL 只 mock 过 `_connect()` | `tests/mysql_fake.py` 最小协议服务端，真握手 + COM_QUERY + COMMIT 联调 |
| 3 | 事件清理会删掉附件与产出登记 | `_cleanup_events()` 保留 `file_uploaded` / `file_deleted` / `artifact` |
| 4 | 产出扫描参数写死 | `ARTIFACT_SCAN_DEPTH` / `ARTIFACT_MAX_FILES` / `ARTIFACT_MAX_MB` 进设置页 |
| 5 | 前端只做静态断言 | jsdom 真跑 `showTools()` / `renderSessionFiles()` 与子路径 fetch 前缀 |

新增 `tests/test_supp_v065b.py` 各 12 例；全套 Mojave 350 / CentOS 411（各 1 skipped）。

## 36. v0.6.5 同版本修订（二）：Office 能力内聚

| 项 | 结论 |
|---|---|
| 起因 | 读写能力本来就在 `office` 工具里，但模型要先读内置的 `microsoft-office` 技能才知道 spec 怎么写；技能文档还承诺了一批实现不认的字段，静默丢弃 |
| 做法 | 参考 hermes-agent 的 create 脚本（MIT）重写为 `harness/office_ext.py` 受控库函数，与 `office.py` 默认主题叠加；spec 字段写进工具 schema + `docs/office-spec.md` |
| 撤销 | 内置技能包 / 种子函数 / 包内副本回退 / 「用这个」按钮 / SYSTEM 里两条冲突条款全部删掉；技能回到 5 个用户流程类 |
| 安全 | 图片与模板路径过 `tools._office_asset()` 复核；坐标、数量、颜色钳制；不执行技能目录里的脚本 |
| 边界 | 工具数 15、路由数 48/51、`SCHEMA_VERSION` 7、版本号 0.6.5 全不变；旧 spec 兼容；已有部署残留的技能目录不删 |
| 验证 | 两分支各新增 14 个用例；Mojave 364 passed / CentOS 425 passed |

