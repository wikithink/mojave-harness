# 文档布局约定（打包规范）

从 v0.6.5 同版本修订（五）起适用，两分支（mojave-harness / centos-harness）一致。

## 规则

1. **位置**：除 `README.md` 外，所有 Markdown 文档一律放在 `docs/` 下。
   根目录不再新增 `.md` 说明文件；`deploy/README.md` 这类子目录里的 `README.md` 属于例外。
2. **命名**：新增 md 文档**不要用中文命名**。用小写英文 + 连字符的 kebab-case，
   例如 `docs/vlm-card-timing-and-labels.md`。文档**正文可以用中文**，约束只针对文件名。
3. **守门**：`_pack.py` 在打包前扫描待打包文件、生成 zip 后再校验一次包内路径，
   发现根目录非 README 的 md 或中文文件名就直接报错、拒绝出包。
   `tests/test_doc_layout.py` 把同样的规则纳入两分支全套回归，日常跑测试也能拦住。

## 现有 docs/ 文档

| 文件 | 内容 |
|---|---|
| `README.md` | 产品总览、特点、依赖、快速部署（唯一允许放根目录的 md） |
| `docs/release.md` | 从原型到 v0.6.5 的全部发布与开发记录 |
| `docs/architecture.md` | 应用 / 技术 / 数据架构、接口清单、模块依赖 |
| `docs/user-guide.md` | 环境变量与设置项、安装、界面使用、验收清单 |
| `docs/prompt-notes.md` | 提示词原文对照与取舍 |
| `docs/office-spec.md` | Office 工具 spec 契约 |
| `docs/prd-summary.md` | 功能点盘点与逐版本实现对照（原 `简版PRD.md`） |
| `docs/five-feedback-changes.md` | 五条实机反馈改造说明（原 `五条反馈改造说明.md`） |
| `docs/office-capability-notes.md` | Office 能力内聚说明（原 `Office能力内聚说明.md`） |
| `docs/attachment-ghost-files.md` | 附件清单幽灵文件修复说明 |
| `docs/vlm-card-timing-and-labels.md` | 解析卡时间与标签清洗说明 |
| `docs/third-party-notices.md` | 上游 MIT 许可全文与署名（原根目录 `THIRD_PARTY_NOTICES.md`） |
| `docs/doc-layout.md` | 本文件 |

## 迁移记录（修订五）

| 原路径 | 现路径 |
|---|---|
| `简版PRD.md` | `docs/prd-summary.md` |
| `五条反馈改造说明.md` | `docs/five-feedback-changes.md` |
| `Office能力内聚说明.md` | `docs/office-capability-notes.md` |
| `THIRD_PARTY_NOTICES.md` | `docs/third-party-notices.md` |
| `附件清单幽灵文件修复说明.md` | `docs/attachment-ghost-files.md` |
| `解析卡时间与标签清洗说明.md` | `docs/vlm-card-timing-and-labels.md` |

`README.md`、`docs/*.md` 内所有旧路径引用已同步更新；测试里读文件的路径与打包清单断言也一并改掉。
应用代码、路由、依赖、schema、版本号全不变，`harness.db` 不用动。

## 以后新增文档怎么做

在 `docs/` 下建一个 ASCII 名文件，需要时在 `README.md` 的文档表格里加一行，
然后正常跑 `python3 _pack.py`：守门通过才会生成 zip。
若手滑在根目录建了中文名 md，打包会直接失败并提示应放的位置，不会悄悄带出去。
