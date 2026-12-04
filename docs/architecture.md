# mojave-harness 架构笔记

应用版本 0.6.5。这份文档是给自己看的：记代码现在长什么样、数据放在哪、改一处会影响什么。对得上的是 `app.py` 和 `harness/` 下的 18 个模块（含 `__init__.py`；v0.6.5 新增 `office` / `office_ext` / `mysql_tool` / `skill_tool`），接口清单和表结构都从源码抄的，改了代码记得回头改这里。

运行环境固定：macOS 10.14 Mojave、Python 3.12、单机个人使用、只监听 `127.0.0.1:8765`。不做鉴权，不做多用户。第 1 节含完整后端接口清单，第 3 节是全部表结构和两张数据图。

图用 Mermaid 写，VS Code / Typora / GitHub 能直接渲染，纯文本读也不影响。

## 1. 应用架构

浏览器是单文件 `index.html`，原生 JS 用 `fetch` 发消息、用 `ReadableStream` 读 SSE，没有 Node 也没有构建步骤。后端一个 Python 进程，uvicorn 起 FastAPI，48 个路由都在 `app.py`。一轮对话由 `agent.py` 的 TAO 循环驱动：调模型 → 解析分片 `tool_calls` → 过守卫 → 执行工具 → 观察结果回填 `messages` → 再调模型，直到没有工具调用为止。

### 1.1 后端接口清单（48 个）

和 `app.py` 的 `@app.<method>("...")` 一一对应，含四个堆叠装饰器共用一个处理函数的 favicon 路由。路径参数：`{sid}` 会话 ID、`{run_id}` 轮次 ID、`{aid}` 审批 ID、`{kind}` 为 `memory` 或 `skills`。全部只走回环地址。

`tests/test_v0512c.py` 会解析源码和这张表做集合比对，加接口忘了登记会测红。

#### 页面与静态资源（6）

站点图标四个路由共用同一处理函数；Mojave Safari 不认 SVG favicon，ICO/PNG 是兜底。

| 方法 | 路径 | 处理函数 | 说明 |
|---|---|---|---|
| `GET` | `/` | `index` | 返回单文件前端 `index.html` |
| `GET` | `/favicon.svg` | `site_icon` | 绿色鲸鱼 SVG（含明暗自适应） |
| `GET` | `/favicon.ico` | `site_icon` | 多尺寸 ICO（16/32/48/64） |
| `GET` | `/favicon-32.png` | `site_icon` | 32px PNG |
| `GET` | `/apple-touch-icon.png` | `site_icon` | iOS 触摸图标 |
| `GET` | `/static/{name}` | `static_asset` | 本地 mermaid 11.17.2 与 MathJax 3.2.2 运行时（白名单，纯内网不打 CDN） |

#### 会话与历史（8）

所有会话数据落 SQLite；`events.seq` 兼作 SSE `id:` 与补发游标。

| 方法 | 路径 | 处理函数 | 说明 |
|---|---|---|---|
| `GET` | `/sessions` | `get_sessions` | 会话列表（创建时间倒排） |
| `POST` | `/sessions` | `new_session` | 新建会话，可指定工作区内的子目录 |
| `DELETE` | `/sessions/{sid}` | `remove_session` | 删除会话：10 张表 + 孤儿附件清理（物理删除） |
| `POST` | `/sessions/{sid}/title` | `rename_session` | 手动重命名；改过之后自动标题不再覆盖 |
| `GET` | `/history/{sid}` | `history` | 恢复消息（注入项带 `inject` 标记）/ 审批 / `reviews` / `archives` / `vision_results` / 用量 / 工作目录 |
| `GET` | `/events/{sid}` | `events` | 按 `since` 增量补发 SSE 事件（断线续看） |
| `GET` | `/status/{sid}` | `status` | 当前是否在运行、最后事件序号 |
| `GET` | `/export/{sid}` | `export_md` | 导出该会话为 Markdown |

#### 聊天 · 流式 · 运行控制（4）

一次 `POST /chat` 起一个后台 run，结果通过两层 SSE 推送。

| 方法 | 路径 | 处理函数 | 说明 |
|---|---|---|---|
| `POST` | `/chat/{sid}` | `chat` | 发起一轮 TAO；立即返回，事件由下游流推送 |
| `GET` | `/stream/{run_id}` | `stream` | 本轮 SSE 事件流（`text/event-stream`） |
| `GET` | `/runs/{run_id}` | `run_detail` | 运行轮次状态 / 步数 / 错误 |
| `POST` | `/runs/{run_id}/cancel` | `cancel` | 取消本轮并杀当前 bash 进程组 |

#### 工作目录（2）

目录选择弹窗的数据源；路径一律经 `_normalize_workdir()` 锁在工作区内。

| 方法 | 路径 | 处理函数 | 说明 |
|---|---|---|---|
| `GET` | `/workdirs` | `workdirs` | 列工作区内的子目录（只列 2 层） |
| `POST` | `/workdirs` | `create_workdir` | 在所选目录下新建文件夹，支持 `a/b/c` 嵌套 |

#### 审批 · 搜索 · AI 复核（5）

AI 复核结果**只辅助人工**，不接入守卫判定链、不改审批状态。

| 方法 | 路径 | 处理函数 | 说明 |
|---|---|---|---|
| `POST` | `/approve/{aid}` | `approve` | 人工审批：`once` / `always` / `deny`；超时或已处理返回错误 |
| `GET` | `/search` | `search` | 本地全文检索会话标题 + 消息内容（`LIKE ... ESCAPE`） |
| `POST` | `/ai/review` | `ai_review` | 命令脱敏 → 同 key/model 结构化复核 → 落 `ai_reviews` |
| `GET` | `/rules/records` | `rules_records` | 规则页：跨会话审批记录 + 系统判断 + 人工审批 + 复核理由 |
| `DELETE` | `/rules/{sid}` | `clear_rules` | 清除该会话的「始终允许」放行规则 |

#### 配置（4）

`/config` 自动落库、重启保留；密钥走单独通道，绝不回传到前端。

| 方法 | 路径 | 处理函数 | 说明 |
|---|---|---|---|
| `GET` | `/config` | `get_config` | 读取可编辑配置（`public_config()` 不含密钥） |
| `POST` | `/config` | `set_config` | 校验并保存配置，返回逐键结果 |
| `POST` | `/config/secret` | `set_secret` | 单独设置 `DEEPSEEK_API_KEY` 等密钥 |
| `GET` | `/tools` | `tool_list` | 工具页：工具说明 / 参数 / 守卫分级 / 依赖状态 |

#### 文件与附件（9）

上传走扩展名白名单；删除附件 / 删会话都会真删磁盘文件。

| 方法 | 路径 | 处理函数 | 说明 |
|---|---|---|---|
| `GET` | `/upload-policy` | `upload_policy` | 前端上传白名单与大小限制 |
| `POST` | `/upload/{sid}` | `upload` | 上传附件到 `<workdir>/uploads/` |
| `POST` | `/vlm/parse/{sid}` | `vlm_parse_upload` | 手动重新解析已上传的图片 / PDF（VLM） |
| `GET` | `/vlm/result/{sid}` | `vlm_result` | 查询自动解析结果（历史链路遗留；新链路结果走 SSE `vision_result`） |
| `GET` | `/uploads/{sid}` | `list_uploads` | 从事件流重建本会话当前附件清单 |
| `DELETE` | `/uploads/{sid}` | `delete_upload` | 删除附件（数据库事件 + 磁盘 `unlink()`） |
| `GET` | `/files/{path:path}` | `download` | 下载工作区内文件；`tools.safe()` 校验路径 |
| `GET` | `/diffs/{sid}` | `diffs` | 文件变更 diff 列表 |
| `GET` | `/artifacts/{sid}` | `list_artifacts` | 产出文件清单（登记 + 工作区扫描），返回带前缀的下载 URL |

#### 记忆与技能（6）

都是纯 Markdown 文件夹，零数据库；`skills/` 可带脚本与参考文档。

| 方法 | 路径 | 处理函数 | 说明 |
|---|---|---|---|
| `GET` | `/library/{kind}` | `library_list` | 列记忆 / 技能条目（`kind=memory|skills`） |
| `GET` | `/library/{kind}/{name}` | `library_get` | 读取某条目的 `SKILL.md` / `.md` 内容 |
| `POST` | `/library/{kind}` | `library_put` | 新建或保存条目 |
| `POST` | `/library/{kind}/import` | `library_import` | 从公开 raw URL 或粘贴内容导入 .md |
| `POST` | `/library/skills/import-zip` | `library_import_zip` | 导入技能 zip（拦 zip-slip / 符号链接 / 8MB / 200 文件） |
| `DELETE` | `/library/{kind}/{name}` | `library_delete` | 删除条目 |

#### 审计与运维（4）

审计抽屉、顶部用量、后台任务、健康检查。

| 方法 | 路径 | 处理函数 | 说明 |
|---|---|---|---|
| `GET` | `/audit/{sid}` | `audit` | 审计事件 / 放行规则 / 审批 / 轮次 / 任务 / diff |
| `GET` | `/usage` | `usage` | 全局 token 用量与费用 |
| `GET` | `/jobs/{sid}` | `jobs` | 后台任务状态与退出码 |
| `GET` | `/health` | `health` | 健康检查与版本号 |

约定：所有写操作都经过 `db_safe`（磁盘失败自动带数据回退内存库）；文件类接口统一走 `tools.safe()`；`AGENT_ROOT` 与会话工作目录在服务端解析，前端传不了绝对路径。

---

### 1.2 提示词分层（v0.5.13）

借鉴 DeepSeek Harness 的一条做法：**静态规则与动态事实分开，追加而不改写**。
关键是两个通道的角色不能混，system 里放指令，CONTEXT 里只放事实。

- **system = 指令**。会话首请求一次性写进 `msgs[0]`：`agent.SYSTEM` 核心规则 +
  用户长期记忆（`user.md` / `agent.md` 与技能索引）+ 代理操作提示 + 会话工作目录锁定 +
  工作区 `AGENTS.md`（若开启）。之后不再改写 `msgs[0]`，保住 KV cache 前缀。
  中途用户改了记忆或设置，就**追加**一条明确标注「这是用户给你的新指令」的更新消息，
  绝不回头改旧消息，也绝不把偏好降级成自称「不是指令」的运行时事实。
- **CONTEXT = 事实**。一条带固定前缀的 user 角色快照（`harness/prompt.py`），只列应用名、
  模型名、工作区根、相对工作目录、Shell、运行模式、命令隔离、代理开关、超时/步数/预算。
  开头声明「本快照取代先前的运行时上下文快照」；内容不变不追加，变了才追加一条新的。
  `sid` / `run_id` 每轮都变，刻意排除；绝对路径、祈使句、操作建议一律不放——
  那会跟 SYSTEM 的「路径一律相对当前会话工作目录」打架。
- **`AGENTS.md`**：`WORKSPACE_AGENTS` **默认关闭**。开启后从工作区根（以及更具体的会话目录）
  读用户可编辑指令，8K 预算，超预算先丢宽泛文件、再截断最具体那份并写出可见通知。
  它是用户指令，走 system 通道；因为文件在工作区内、模型写工作区免审批，**它不是安全边界**。
- **循环提醒**：`RepeatTracker` 对连续完全相同的工具调用在 3 / 5 / 8 次给一句**建议**，
  不阻止、不改写调用；`job` 的轮询动作列入 restart，避免把合理的等待当成死循环。

没有引入注册表、段 order、变量插值或插件生命周期：11 个工具的单文件应用上那套是过度工程。
对照原文与取舍见 [`docs/prompt-notes.md`](prompt-notes.md)。

---

## 2. 技术架构

### 2.1 技术架构图

```mermaid
flowchart TB
    subgraph BROWSER["浏览器"]
        UI["index.html<br/>原生 JS · fetch + ReadableStream<br/>Markdown 渲染 / 折叠 / 主题"]
    end

    subgraph PROC["Python 3.12 单进程 · 127.0.0.1:8765"]
        UV["uvicorn --loop asyncio --http h11"]
        APP["app.py<br/>48 路由 · StreamingResponse"]
        AG["agent.py<br/>TAO 循环 · 取消 · MAX_STEPS"]
        LM["llm.py<br/>httpx 上游 SSE · 标题 · 摘要"]
        SE["security.py<br/>守卫：引号掩蔽 / heredoc / 白名单 / 路径语义"]
        TO["tools.py<br/>bash · 文件 · git · job · glob/grep · web_search"]
        RV["review.py<br/>脱敏 + AI 复核"]
        DB["db.py<br/>SQLite 13 张表 · DB_LOCK · db_safe"]
        CF["config.py<br/>环境变量 + config 表"]
        LB["library.py<br/>memory/ · skills/"]
    end

    subgraph OUTSIDE["进程外"]
        DS["DeepSeek API<br/>OpenAI 兼容 · stream / 非流式"]
        SH["/bin/zsh -c<br/>子进程 · AGENT_PATH 注入"]
        FS["AGENT_ROOT<br/>工作区 · uploads · snapshots"]
        SQL[("harness.db<br/>backups/ · logs/")]
    end

    UI -->|"POST /chat · SSE /stream"| UV
    UV --> APP
    APP --> AG
    APP --> RV
    APP --> DB
    APP --> CF
    APP --> LB
    AG --> LM
    AG --> SE
    AG --> TO
    AG --> DB
    LM -->|"HTTPS · 流式 / 非流式"| DS
    RV -->|"非流式 · 已脱敏"| DS
    RV --> DB
    SE --> DB
    TO --> SH
    TO --> FS
    TO --> DB
    LB --> FS
    DB --> SQL
```

读图时留意两条独立的模型请求：主对话走 `llm.py`，自动标题和上下文压缩也走它，但都是非流式、不带 tools；AI 复核走 `review.py`，同样非流式，且请求体里的命令先过 `redact()`。复核结果只写 `ai_reviews`，不回流到 `agent.py` 或 `security.py`。

### 2.2 选型

| 层 | 用的东西 | 为什么 |
|---|---|---|
| 运行时 | CPython 3.12.6+，python.org pkg 或 conda `py312` | 3.12.6 起官方 Intel 部署目标提到 10.13，覆盖 10.14；conda 自带 CA，省掉 `Install Certificates.command` |
| Web | FastAPI + uvicorn `--loop asyncio --http h11` | 纯 Python wheel；避开 uvloop / httptools 在旧系统上编译 |
| HTTP 客户端 | `httpx.AsyncClient` | 上游 SSE、400 参数兼容重试、超时控制 |
| 参数校验 | pydantic v2 | 请求体模型 |
| 上传 | python-multipart | `UploadFile`，配扩展名白名单和大小限制 |
| 前端 | 单文件 `index.html` | 零构建链；Markdown 渲染时做 XSS 转义 |
| 图标 | SVG + ICO + PNG | Mojave Safari 不渲染 SVG favicon，必须给栅格兜底 |
| shell | `/bin/zsh -c` | 绕开 10.14 冻结在 3.2 的 bash；shim 目录靠 `AGENT_PATH` 注入 |
| 隔离（可选） | `sandbox-exec`（Seatbelt） | 默认关，开了 `brew install` 之类会被拦 |
| 测试 | pytest + 本地 mock 模型 + 真实 uvicorn 子进程 | ASGITransport 会把整个 SSE 缓冲掉，测不到运行中状态，所以端到端用真进程 |

依赖就五个：`fastapi`、`uvicorn`、`httpx`、`pydantic`、`python-multipart`（见 `requirements.txt`）。`pytest` 只在开发时装。`scripts/make_favicon.py` 单独要 `cairosvg` + `Pillow`，服务本身不依赖。

### 2.3 模块依赖

单向，`app.py` 在最上：

```
app.py → agent, config, db, library, review, security, tools
agent  → config, db, library, llm, security, tools
llm    → config, tools, httpx
review → config, db, llm, httpx
security → config, db
tools  → config, db, security
db     → config
```

没有循环引用。`library.py` 只碰 `memory/` 和 `skills/` 两个目录，不进数据库。

### 2.4 两层 SSE

上游 `llm.py` 用 httpx 逐行读 `data:`，`tool_calls.arguments` 是分片到达的，按 `index` 缓冲、拼完整再 `json.loads`。下游 `app.py` 用 `StreamingResponse` 逐事件 flush，响应头带 `Cache-Control: no-cache` 和 `X-Accel-Buffering: no`。`events.seq` 同时是 SSE 的 `id:`，断线后 `/events/{sid}?since=` 从这里续。

逐字 delta 不逐条入库，否则每个 token 一次 commit，在 Mojave 的机械盘上会明显拖慢。每个 Step 落一条 `answer_full`，补发时覆盖半截文本而不是重复追加。

`net.py` 是所有外网请求的统一入口，只有两个配置：`PROXY_ENABLED`（默认关）和 `WEB_PROXY`（默认 `http://127.0.0.1:7890`）。关闭时 `option_plan()` 返回 `[{}]`，调用方构造 httpx 客户端的参数一字不变；开启时返回 `[{}, {"proxy": 地址, "trust_env": False}]`，即先直连、连不上再用本地代理把整轮请求重跑一次。只有连接异常 / 超时 / 408 / 425 / 429 / 5xx 才换路，400 / 401 / 403 / 404 不换。覆盖联网搜索（整轮换路，不是每个后端双试）、模型主链路、标题、摘要、AI 复核、技能 URL 导入。bash 里的 `curl` 属模型自写命令，服务端不改写，只在 system prompt 追加一句 `net.system_hint()` 告知代理可用。

`llm.py` 对 408 / 425 / 429 / 5xx 和连接类异常做指数退避重试（默认 2 次，尊重 `Retry-After`，退避可被「停止」打断）。重试只在**请求建立阶段**：流一旦开始逐行读，中途断掉就报错结束本轮，不整轮重发——重发会把已经推给前端的 delta 再吐一遍。标题和摘要是非流式请求，重试安全，也走同一套。重试不推 SSE 事件，只写日志。

`tools.clip()` 对长输出头尾都留（尾部比例 `CLIP_TAIL_RATIO` 默认 0.4），中间用一行标记说明省略。pytest 的 `FAILED ...`、编译报错都在末尾，只留头部会逼着模型反复重跑同一条命令。

---

## 3. 数据架构

### 3.1 数据架构图（表关系）

```mermaid
erDiagram
    SESSIONS ||--o{ MESSAGES : "sid"
    SESSIONS ||--o{ EVENTS : "sid"
    SESSIONS ||--o{ APPROVALS : "sid"
    SESSIONS ||--o{ APPROVAL_RULES : "sid"
    SESSIONS ||--o{ RUNS : "sid"
    SESSIONS ||--o{ USAGE : "sid"
    SESSIONS ||--o{ JOBS : "sid"
    SESSIONS ||--o{ DIFFS : "sid"
    SESSIONS ||--o{ AUDIT_LOG : "sid"
    APPROVALS ||--o| AI_REVIEWS : "approval_id"
    RUNS ||--o{ USAGE : "run_id"
    RUNS ||--o{ DIFFS : "run_id"

    SESSIONS {
        TEXT sid PK
        TEXT title
        TEXT workdir
    }
    MESSAGES {
        TEXT sid PK
        INTEGER seq PK
        TEXT role
        TEXT tool_calls
    }
    EVENTS {
        TEXT sid PK
        INTEGER seq PK
        TEXT kind
        TEXT payload
    }
    APPROVALS {
        TEXT id PK
        TEXT sid
        TEXT status
        TEXT level
    }
    APPROVAL_RULES {
        TEXT sid PK
        TEXT rule_key PK
        REAL expires_at
    }
    RUNS {
        TEXT run_id PK
        TEXT sid
        TEXT status
        INTEGER total_tokens
    }
    USAGE {
        INTEGER id PK
        TEXT sid
        TEXT run_id
    }
    JOBS {
        TEXT job_id PK
        TEXT sid
        TEXT status
    }
    DIFFS {
        INTEGER id PK
        TEXT sid
        TEXT run_id
    }
    AUDIT_LOG {
        INTEGER id PK
        TEXT sid
        TEXT kind
    }
    AI_REVIEWS {
        TEXT approval_id PK
        TEXT verdict
    }
    SCHEMA_META {
        INTEGER version
    }
    CONFIG {
        TEXT key PK
        TEXT value
    }
```

`SCHEMA_META` 和 `CONFIG` 是全局表，不带 `sid`，跟谁都不连。`AI_REVIEWS` 没有 `sid` 列，靠 `approval_id` 挂到 `approvals`；删会话时要先按子查询把它删掉，再删 `approvals`。

### 3.2 数据架构图（流向）

```mermaid
flowchart LR
    A["发消息 POST /chat/{sid}"] --> B["agent.py 起 run"]
    B --> C["llm.py 上游 SSE"]
    C --> D{"有 tool_calls?"}
    D -->|"是"| E["security.guard_command"]
    E -->|"auto"| F["tools.py 执行<br/>观察回填 messages"]
    E -->|"approve / forced"| G["写 approvals<br/>SSE 推审批卡"]
    G --> H["浏览器点按钮<br/>POST /approve/{aid}"]
    H --> F
    F --> B
    D -->|"否"| I["最终回答"]
    B --> J["events 逐事件<br/>seq = SSE id"]
    J --> K["下游 /stream/{run_id}"]
    K --> L["断线 GET /events?since<br/>重放 events"]
    B --> M["messages / runs / usage / diffs"]
    G -.->|"可选"| N["POST /ai/review<br/>→ ai_reviews"]
    N -.->|"只读展示，不改状态"| G
    M --> O[("harness.db")]
    O -->|"启动时 copy2"| P["backups/harness-*.db"]
    A --> Q["DELETE /sessions/{sid}<br/>10 表 + ai_reviews + 孤儿附件"]
```

虚线那条是 AI 复核：结论写进 `ai_reviews` 就结束了，不会回写 `approvals.status`，也不会改守卫判定。这是有意为之，别把它接进主链。

### 3.3 库文件、备份与迁移

单文件 SQLite，默认 `harness.db`，可以用 `HARNESS_DB` 指到包外。`DB_LOCK = threading.RLock()` 串行化写。`db_safe` 在磁盘写失败时带现有数据回退内存库，终端会打警告，重启后会话丢失。

每次进程启动、`harness.db` 导入时先 `shutil.copy2` 出一份 `backups/harness-YYYYmmdd-HHMMSS.db`，保留最近 `BACKUP_KEEP`（默认 7）份。顺序很重要：**备份在任何建表和迁移之前**，所以每份快照是上一次进程结束时的完整库。

`SCHEMA_VERSION = 6`。`db_init()` 先 `executescript(SCHEMA)` 建表，再按 `PRAGMA table_info` 逐列补老库缺的字段，然后建索引、写事务探测（`_probe` 表），最后把运行中的 run 标记成 cancelled、pending 审批改成 `denied:restart`、running 的 job 改成 lost。

### 3.4 表结构

13 张表，字段、主键、索引逐张列出。先说几个口径，免得看表时误会：

- SQLite 是动态类型，建表语句里的 `TEXT` / `INTEGER` / `REAL` 就是声明类型，**不写长度，也不强制长度**。真正限制在应用层：观察输出截到 `MAX_OBS_CHARS`、标题左侧显示 20 字截断、上传限 8MB、复核命令截到 4000 字。所以下表「类型/长度」一列填的是声明类型。
- 「主键」列标了的就是主键；SQLite 会自动为主键建索引，所以「索引」列里不再重复写「主键索引」。复合主键 `(sid, seq)` 只有 `sid` 前缀能用上索引。
- 全库只有一个显式索引：`idx_audit_sid ON audit_log(sid, id DESC)`。
- 时间字段都是 `REAL`，存 Unix 秒（浮点）；布尔用 `INTEGER 0/1`。
- `approvals.level` 不在建表语句里，是 `EXTRA_COLUMNS` 后来补的列。老库升级时 `ALTER TABLE` 加上，新库由建表语句直接带出——查代码时别以为漏了。

#### schema_meta（迁移版本）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| version | INTEGER | 否 | 无 | 当前 schema 版本 | 只有一行；`db_init()` 取 `MAX(version)`，小于 6 就清空重写。没有主键，靠单行约定 |

#### sessions（会话）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| sid | TEXT | 是 | 主键 | 会话 ID | 前端生成，形如 `v512-xxxxxxxx`；删会话时作为所有子表的关联键 |
| title | TEXT | 否 | 无 | 会话标题 | 第一轮结束后自动取；失败时用首句兜底。左侧显示超 20 字截断加省略号 |
| created_at | REAL | 否 | 无 | 创建时间 | 列表按它倒排、按天分组；重命名不改这个字段，所以顺序不变 |
| updated_at | REAL | 否 | 无 | 更新时间 | 每轮结束更新 |
| title_manual | INTEGER | 否 | 无 | 是否手动改过标题 | 默认 0；置 1 后自动标题永久不再覆盖，包括重新请求标题 |
| auto_titled | INTEGER | 否 | 无 | 是否已生成过自动标题 | 默认 0；成功或走兜底都置位，避免每轮重复发请求 |
| workdir | TEXT | 否 | 无 | 会话工作目录 | 相对当前会话工作目录的子目录，空串表示根目录。首条消息后锁定，中途不可改 |

后三列由 `EXTRA_COLUMNS` 补进老库。

#### messages（对话主存）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| sid | TEXT | 是（联合） | 联合主键前缀 | 会话 ID | 与 seq 组成 `(sid, seq)` |
| seq | INTEGER | 是（联合） | 联合主键 | 消息序号 | 从 0 递增；`save_messages()` 整会话重写 |
| role | TEXT | 否 | 无 | 角色 | `system` / `user` / `assistant` / `tool` |
| content | TEXT | 否 | 无 | 正文 | 最终回答与用户问题；压缩摘要也放这里 |
| tool_calls | TEXT | 否 | 无 | 工具调用 JSON | 存 JSON 字符串。流式下 `arguments` 分片按 index 拼完才入库；`row_to_msg()` 负责反序列化 |
| tool_call_id | TEXT | 否 | 无 | 工具结果关联 ID | `role=tool` 时填，对应 assistant 的 `tool_calls[].id` |
| name | TEXT | 否 | 无 | 工具名 | `role=tool` 时的函数名 |
| reasoning_content | TEXT | 否 | 无 | 思考过程 | 开思考模式时单独存，前端折叠显示；切会话回来由 `/history` 重建 |
| compacted | INTEGER | 否 | 无 | 是否为压缩摘要 | 默认 0；置 1 表示这行是上下文压缩生成的结构化 `system` 消息 |
| ts | REAL | 否 | 无 | 消息时间戳 | 默认 0；精确到秒，显示在标题行里。补列加进老库 |

压缩切分时会回退边界，保证 `assistant(tool_calls)` 和紧随其后的 `tool` 结果不被拆散。

#### events（SSE 事件流）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| sid | TEXT | 是（联合） | 联合主键前缀 | 会话 ID | 与 seq 组成 `(sid, seq)` |
| seq | INTEGER | 是（联合） | 联合主键 | 事件序号 | 同时是 SSE 的 `id:` 和 `/events?since=` 的补发游标 |
| kind | TEXT | 否 | 无 | 事件类型 | `answer` / `answer_full` / `thought` / `tool_call` / `observation` / `approval` / `approval_result` / `done` 等。`audit` 只落库不推 SSE；`archive` 是压缩时归档的早期消息，同样只落库、由 `/history` 取回折叠展示，不进实时会话流；`vision_result` 是用户下指令后由 `vision` 工具识别附件的结果，实时推 SSE、同时落库供 `/history` 回放，前端渲染成默认折叠的附属卡 |
| payload | TEXT | 否 | 无 | 事件内容 JSON | 前端按 `\n\n` 切帧后按 kind 分派；`archive` 的 payload 含 `mode / dropped / summary / messages`，单条正文超过 4000 字会掐头去尾 |
| ts | REAL | 否 | 无 | 事件时间 | 历史恢复按它把审批归到对应轮次 |

#### approvals（审批记录）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| id | TEXT | 是 | 主键 | 审批 ID | 前端卡片 id `ap-<id>`；也是 `ai_reviews.approval_id` 的外键 |
| sid | TEXT | 否 | 无 | 会话 ID | 删会话时按它清 |
| tool | TEXT | 否 | 无 | 工具名 | 通常是 `bash`，也可能是文件工具 |
| args | TEXT | 否 | 无 | 工具参数 JSON | 命令原文在这里；规则页展示前先脱敏 |
| reason | TEXT | 否 | 无 | 守卫给出的理由 | 例如「工作区外/系统写入」 |
| status | TEXT | 否 | 无 | 审批状态 | `pending` / `approved:once` / `approved:always` / `denied:*` / `timeout`；重启时残留 pending 一律改 `denied:restart` |
| ts | REAL | 否 | 无 | 发生时间 | 规则页「时间」列 |
| scope | TEXT | 否 | 无 | 放行范围 | `once` / `always`；补列 |
| risk | TEXT | 否 | 无 | 风险标签 | `normal` / `outside_read` / `outside_write` / `system_write` / `sudo` / `hidden_exec`；补列 |
| run_id | TEXT | 否 | 无 | 所属轮次 | 补列，DDL 里也有一份定义 |
| level | TEXT | 否 | 无 | 系统判断 | `auto` / `approve` / `forced`；**只在补列里**，规则页「系统判断」列取它 |

`scope`、`risk`、`level`、`run_id` 四列由 `EXTRA_COLUMNS` 补进老库；其中 `run_id` 建表语句里也写了，两处不冲突。

#### approval_rules（本会话始终允许）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| sid | TEXT | 是（联合） | 联合主键前缀 | 会话 ID | 规则是会话级的，删会话连带删除 |
| rule_key | TEXT | 是（联合） | 联合主键 | 匹配键 | 工具名 + 命令首 token + workdir 之类；`is_always()` 每次实时查表 |
| scope | TEXT | 否 | 无 | 范围标记 | 目前固定 `always` |
| created_at | REAL | 否 | 无 | 创建时间 | 点「本会话始终允许」时写 |
| expires_at | REAL | 否 | 无 | 过期时间 | 默认 TTL 1 天；过期规则不再放行 |

这张表只记人工点按钮产生的放行规则。规则页目前只展示审批记录，不往这里写规则。

#### runs（运行轮次）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| run_id | TEXT | 是 | 主键 | 轮次 ID | `/stream/{run_id}` 与取消接口都用它 |
| sid | TEXT | 否 | 无 | 会话 ID | 删会话时清 |
| status | TEXT | 否 | 无 | 轮次状态 | `queued` / `running` / `done` / `cancelled` / `error`；重启时前两种改 `cancelled` |
| started_at | REAL | 否 | 无 | 开始时间 | |
| ended_at | REAL | 否 | 无 | 结束时间 | 取消也写 |
| steps | INTEGER | 否 | 无 | 已走步数 | 默认 0；上限 `MAX_STEPS` |
| inp | TEXT | 否 | 无 | 本轮输入 | 默认空串 |
| inp_tokens | INTEGER | 否 | 无 | 输入 token | 默认 0；粗估或 `stream_options.include_usage` 的真实值 |
| out_tokens | INTEGER | 否 | 无 | 输出 token | 默认 0 |
| total_tokens | INTEGER | 否 | 无 | 合计 token | 默认 0；顶部用量显示它 |
| cost | REAL | 否 | 无 | 估算费用 | 默认 0；按设置页单价算 |
| model | TEXT | 否 | 无 | 本轮模型 | 默认空串 |
| idempotency_key | TEXT | 否 | 无 | 幂等键 | 防重复发起 |
| last_error | TEXT | 否 | 无 | 失败原因 | 取消时写「服务重启」 |

#### usage（逐次模型调用明细）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| id | INTEGER | 是 | 主键 + AUTOINCREMENT | 自增 ID | |
| sid | TEXT | 否 | 无 | 会话 ID | 删会话时清 |
| run_id | TEXT | 否 | 无 | 轮次 ID | 关联 `runs`；一轮可能多次调用（标题、摘要另算） |
| model | TEXT | 否 | 无 | 模型名 | |
| in_tokens | INTEGER | 否 | 无 | 输入 token | |
| out_tokens | INTEGER | 否 | 无 | 输出 token | |
| ts | REAL | 否 | 无 | 调用时间 | |

`runs` 是本轮汇总，`usage` 是明细，别拿两者对账对得太死：自动标题和压缩摘要会单独记。

#### jobs（后台任务）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| job_id | TEXT | 是 | 主键 | 任务 ID | |
| sid | TEXT | 否 | 无 | 会话 ID | 删会话时清 |
| command | TEXT | 否 | 无 | 命令 | `npm install`、dev server、watch 之类 |
| workdir | TEXT | 否 | 无 | 工作目录 | 相对当前会话工作目录 |
| status | TEXT | 否 | 无 | 任务状态 | `running` / `done` / `lost` / `failed`；重启时 running 改 `lost` |
| pid | INTEGER | 否 | 无 | 进程组 ID | 取消时 `killpg` 用 |
| started_at | REAL | 否 | 无 | 开始时间 | |
| ended_at | REAL | 否 | 无 | 结束时间 | |
| exit_code | INTEGER | 否 | 无 | 退出码 | |
| log_path | TEXT | 否 | 无 | 独立日志路径 | 不塞进 SSE |

#### diffs（文件变更）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| id | INTEGER | 是 | 主键 + AUTOINCREMENT | 自增 ID | |
| sid | TEXT | 否 | 无 | 会话 ID | |
| run_id | TEXT | 否 | 无 | 轮次 ID | 关联 `runs` |
| path | TEXT | 否 | 无 | 文件相对路径 | 前端下载时用 |
| diff_text | TEXT | 否 | 无 | diff 全文 | 写文件 / 编辑后生成 |
| ts | REAL | 否 | 无 | 生成时间 | |

#### config（运行时配置）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| key | TEXT | 是 | 主键 | 配置键 | 如 `DS_MODEL`、`CTX_BUDGET`、`REASONING_EFFORT` |
| value | TEXT | 否 | 无 | 配置值 | 一律以 TEXT 存，读写时按 `config.SPECS` 转类型；密钥不进这张表的公开读取结果 |

`public_config()` 过滤掉密钥再回前端。老库里存的旧默认值会在迁移时更新（16K→64K、标题超时 10→20），用户主动改过的值保留。

#### audit_log（审计）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| id | INTEGER | 是 | 主键 + AUTOINCREMENT | 自增 ID | 唯一显式索引 `idx_audit_sid(sid, id DESC)` 按它倒排 |
| sid | TEXT | 否 | 索引（联合） | 会话 ID | `idx_audit_sid` 的第一列 |
| kind | TEXT | 否 | 无 | 记录类型 | `guard`（每次工具调用的守卫判定）、`outside_read`、`git_snapshot` 等 |
| text | TEXT | 否 | 无 | 明细 | 具体路径、命令、判定结果 |
| run_id | TEXT | 否 | 无 | 轮次 ID | 默认空串 |
| ts | REAL | 否 | 无 | 时间 | |

会话流里不显示这张表的任何内容（v0.5.9 把提示行删了），完整信息只在右上角审计抽屉看。它和 `ai_reviews` 都没有保留策略，长期重度使用会一直涨。

#### ai_reviews（AI 复核结论）

| 字段名称 | 类型/长度 | 主键 | 索引 | 注释 | 说明 |
|---|---|---|---|---|---|
| approval_id | TEXT | 是 | 主键 | 审批 ID | 关联 `approvals.id`，一对一；没有 sid 列 |
| command_redacted | TEXT | 否 | 无 | 脱敏后的命令 | 覆盖 Bearer、`sk-*`、环境变量赋值、URL userinfo、PEM 等 |
| verdict | TEXT | 否 | 无 | 结构化结论 JSON | `category` / `is_write` / `write_targets` / `risk` / `suggested_level` / `reason` / `confidence` |
| created_at | REAL | 否 | 无 | 复核时间 | |

只读展示，不参与 `guard_command()`、`resolve_decision()`，也不改 `approvals.status`。切会话回来由 `/history` 的 `reviews` 字段恢复卡片右下角那一行。

### 3.5 文件系统（不在库里）

```
<AGENT_ROOT>/                 # 启动时指定，工作区根
  <会话 workdir>/             # 会话工作目录，默认即根目录，首条消息后锁定
    uploads/                  # 上传附件；删附件 / 删会话都真删磁盘文件
    .harness_snapshots/       # git 快照
    <Agent 写的项目文件>.md / .py / …
memory/                       # user.md / agent.md，每轮注入 system prompt（包外，升级不覆盖）
skills/<技能名>/SKILL.md      # 技能文件夹，可带 .py/.js/样式/参考文档；支持 zip 导入
logs/harness.log              # 轮转日志（2MB ×5）
backups/harness-*.db          # 启动快照
favicon.* / index.html        # 静态资源
docs/                         # 发布记录 / 架构笔记 / 用户指南
LICENSE                       # MIT
```

`memory/` 和 `skills/` 刻意排除在发布包外：首次启动写入内置示例，之后删了不复活，升级不会冲掉自己写的内容。技能 zip 里的脚本目前只是存着，不执行。

### 3.6 写入路径与删除

一轮对话的落库顺序大致是：写 `runs` → 逐事件写 `events` → 每个 Step 写 `messages` 和 `usage` → 工具改文件写 `diffs` → 守卫判定写 `audit_log` → 结束汇总回 `runs`。自动标题另发一次非流式请求，成功后只改 `sessions.title` 和两个标志位。

删会话是物理删除，没有回收站：`delete_session()` 先按子查询删 `ai_reviews`，再按 sid 清 10 张表（`sessions, messages, events, approvals, approval_rules, audit_log, runs, usage, jobs, diffs`），最后按上传/删除事件算出孤儿附件路径精确 `unlink()`，并排除被其它会话引用的路径。`schema_meta` 和 `config` 不动。误删想捞回来，只能去 `backups/` 找**早于删除时间**的那份快照——所以发现删错了先别反复重启，7 份轮转会慢慢淘汰旧备份。

`EVENT_RETENTION_DAYS` 只清 `events` 表，设 0 表示不清理。

---

## 4. 安全边界

守卫是静态分析：引号掩蔽、heredoc 剥离、命令替换体递归、token 白名单，加 `Path.resolve()` 判路径归属。它不是完整 shell parser，也不是 Python AST。写目标藏在运行时变量或 `eval` 拼出来的字符串里，静态证明不了，这类按普通审批处理，不会自动放行。

`safe()` 只约束 Python 侧文件工具。一旦在红色强制卡上点「允许一次」，那条 bash 就以当前用户权限执行——审批是界面层的东西，不是 OS 沙箱。真要隔离，用低权限账户、虚拟机，或者开 `SANDBOX_MODE=seatbelt`。服务端密钥不进子进程环境；AI 复核外发前先本地脱敏，但脱敏覆盖的是常见密钥形态，命令里有不想外发的路径还是手动删掉再点。

---

### v0.6.5 新增模块

`harness/office.py` 负责 docx/pptx/xlsx 的读写与 spec 校验，
`harness/mysql_tool.py` 负责 MySQL 连接、只读 SQL 分级与结果格式化。
两者都只依赖 `tools.safe()` 做路径边界校验，不碰守卫判定链；
守卫分级登记在 `security.guard()` 与 `security.TOOL_POLICY`。

### v0.6.5 同版本修订：技能渐进披露与 Office 排版

- `harness/office.py` 重写 write 路径：docx 平台字体（`w:rFonts` 的 eastAsia/cs）、主题标题与表格、
  页眉页码；pptx 16:9 主题封面 / 目录 / 卡片要点 / 章节页 / 图表 / 备注（`a:ea` 中文字体）；
  xlsx 表头冻结与配色。read / inspect 行为不变，旧 spec 兼容。
- `harness/skill_tool.py`：只读的三级渐进披露工具，路径白名单防穿越，不执行技能包脚本。
- `harness/office_skill/`：内置技能文档（SKILL.md + references/word|powerpoint|excel.md），
  由 `library.ensure_office_skill()` 首次启动种入 `skills/`，`.office_seeded` 后不复活、不覆盖。
- `GET /library/{kind}/{name}?file=references/word.md`：Level 2 参考文件预览，复用既有路由，
  接口清单条数不变（Mojave 48 / CentOS 51）。
- `agent.one()` 在工具结果带 `meta.artifact` 时 emit `artifact` SSE 事件；前端 `case 'artifact'`
  与 `case 'done'` 都会 `renderSessionFiles()`。
- 工具数 14 → 15；模块数 Mojave 17 / CentOS 20；`SCHEMA_VERSION` 仍为 7。

> 注：本节描述的内置技能包已在「同版本修订（二）」中撤销，以文末那一节为准。

### v0.6.5 同版本修订：遗留项收口

- `harness/office.py` 现同时承担主题排版与 `append`（`ACTIONS = read/inspect/write/append`）；
  `tools.run_office()` 对 `write` / `append` 都走 `_register_artifact()` 登记产出事件。
- `harness/db.py::_cleanup_events()` 改为 `DELETE ... AND kind NOT IN (?,?,?)`，
  保留 `file_uploaded` / `file_deleted` / `artifact` 三类状态型事件。
- `app.py::list_artifacts()` 的扫描深度 / 条数 / 单文件大小改从
  `ARTIFACT_SCAN_DEPTH` / `ARTIFACT_MAX_FILES` / `ARTIFACT_MAX_MB` 读，并做上下限钳制。
- `harness/mysql_tool.py` 不变；`tests/mysql_fake.py` 是纯测试桩（不进运行时模块数），
  用 MySQL 协议让 pymysql 走真实链路。模块数、路由数、表结构、工具数（15）均未变。


### v0.6.5 同版本修订（二）：Office 能力内聚

这一轮把「排版说明书」变成「工具自带能力」。改动前读写一直在 `office` 工具里，
但模型要先读内置的 `microsoft-office` 技能才知道 spec 怎么写，而说明书里还有不少实现不认的字段。

- 新增 `harness/office_ext.py`：参考 hermes-agent 的 `docx_create.py` / `pptx_create.py` /
  `xlsx_create.py`（MIT，Copyright 2025 Nous Research）重写成受控库函数。DOCX 补了页面尺寸、
  自定义样式、`runs` 与 numbered / code / callout / section / divider / toc / image 块；
  PPTX 补了 4:3、逐页背景、卡片式默认要点、按英寸定位的表格 / 形状 / 图片 / 图表、单页页码；
  XLSX 补了单元格样式、合并、冻结覆盖、条件格式与图表。
- `office.py` 的默认主题没有被替换，新字段全部可选：不写就仍是苹方简 / 微软雅黑 +
  深蓝封面 / 目录 / 章节 / 结束页 + 表头冻结，旧 spec 照常能用。
- 安全：spec 引用的图片经 `tools._office_asset()` 复核，必须落在会话工作目录内，
  开了 `ALLOW_OUTSIDE` 也不放行；坐标钳在 0–20 英寸，单页元素上限 20，颜色只收 6 位 hex。
- 撤销内置技能包：`harness/office_skill/` 与 `library.ensure_office_skill()` 删除，
  `skill_tool.py` 不再有包内副本回退。新装只剩 5 个用户流程类技能；已有部署里的
  `skills/microsoft-office/` 不动，仍当普通用户技能保留，不再自动创建或覆盖。
- SYSTEM 去掉「生成 Office 先 `skill(view)`」和「用这个」那两条互相打架的旧条款；
  spec 字段直接写进 `office` 工具 schema，`docs/office-spec.md` 是完整手册，
  `docs/third-party-notices.md` 放上游 MIT 署名。
- 工具数仍 15，路由数 Mojave 48 / CentOS 51，`SCHEMA_VERSION` 仍 7，版本号 0.6.5 不变。
  模块数 Mojave 18 / CentOS 21（不含包初始化）。


### v0.6.5 同版本修订（四）：解析卡时间与标签清洗

- `tools.run_vision()` 在 meta 里补 `started_at` / `finished_at`（wall clock）与 `ms`；
  `agent.one()` 把三者写进 `vision_result` 事件，`db.vision_results_for_sid()` 原样回放，
  `/vlm/parse` 与 `_attach_vlm_text()` 也补齐，前端 `attachVlmCard()` 用内部函数格式化
  「开始 / 完成 / 耗时」，缺字段时从事件 ts 与消息头里的 `xx.xs` 回推。
- `vlm.PROMPT_P2` 与 `tools.run_vision` 的输出要求不再出现方括号标签；
  `vlm.clean_labels()`（幂等）在 `parse_full()` 出口、`run_vision()`、前端卡片三处执行，
  剥掉 `[逐字]` / `[结构]` / `[存疑]`，不影响 `[-10,10]` 等真实内容。
- VLM 按钮维持原样（修订三的可见性增强已回滚）。工具数、路由数、表结构、版本号全不变。

