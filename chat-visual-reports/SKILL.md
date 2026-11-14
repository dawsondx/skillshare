---
name: chat-visual-reports
description: 当用户上传群聊 Excel/JSON/JSONL、微信群/社群聊天记录表、消息列表 xlsx/json/jsonl，并希望生成视觉日报、周报、月报、SBTI 风格成员画像海报、Top10、关键词、金句、头像/emoji 装饰和可下载 PNG 时使用。本技能以用户上传的消息数据文件为入口，优先使用图像生成模型；没有生图模型时用 HTML/CSS 海报截图导出 PNG；不依赖任何聊天客户端 API、桌面端端口或本地令牌配置。使用方式：/chat-visual-reports [文件路径] -m|-w|-e
---

# 群聊视觉报告

## 交付目标

把用户上传的群聊消息数据文件（Excel、JSON 或 JSONL），整理成可分享的视觉海报资产。最终交付必须包含可下载 PNG，而不只是提示词或 HTML。

**命令格式**：`/chat-visual-reports [文件路径] -m|-w|-e`

| 参数 | 输出类型 | 预清洗模式 | 说明 |
|------|---------|-----------|------|
| `-m` | 社群月报 | `knowledge-balanced` | 月度周期，展示主线、高光判断、带走方法、发酵线索 |
| `-w` | 社群周报 | `balanced` | 周度周期，连续7天，展示本周主线和成员贡献榜 |
| `-e` | 精华观点摘录 | `knowledge` | 只保留知识观点/经验分享/行动建议，不含闲聊 |

优先级：

1. 有图像生成模型时，优先生成插画型/视觉海报；如果有真实头像或头像图片字段，必须把头像作为参考或明确的视觉特征输入。
2. 没有图像生成模型时，生成高质量 HTML/CSS 海报并截图为 PNG。
3. 如果没有头像字段，使用按类型生成的身份徽章、群聊行为和关键词做装饰，并明确输出模式为 `html-identity-badge` 或 `image-model-trait-linked`，不得伪称真实头像。

## 输入约定

输入可以是 `.xlsx`、`.json` 或 `.jsonl`。无论来源格式是什么，第一步都要归一化成 `raw/messages.json`、`raw/members.json` 和 `raw/source-summary.json`；第二步必须预清洗成 `raw/messages.cleaned.json`、`raw/members.cleaned.json` 和 `raw/preclean-summary.json`。后续数据分析和视觉渲染默认读取 cleaned 文件，原始 raw 文件只用于追溯和复查。

- 必需：`时间`、`内容`，以及任一发送者字段：`发送者昵称`、`发送者`、`发送者身份`、`昵称`、`群昵称`。
- 推荐：`序号`、`消息类型`、`发送者微信ID`、`发送者备注`。
- 可选图片字段：`头像`、`头像路径`、`头像URL`、`头像链接`、`图片`、`图片路径`、`avatar`、`avatarUrl`。

JSON 可以是消息数组，也可以是包含 `messages`、`messageList`、`records`、`items`、`list`、`rows`、`data`、`chatRecords`、`msgs`、`msgList` 等字段的对象；JSONL 支持一行一条消息，也支持一行一个包含 `messages`、`members`、`senders`、`groupMembers` 或 `avatars` 的片段。WeFlow/arkme JSON 常见结构是顶层 `session`、`senders`、`messages`、`groupMembers`；消息只有 `senderID` 时，必须用 `senders` 反查 `wxid`、展示名和头像。解析时必须保留真实头像 URL/路径，不得把缺失头像当作真实头像。

主题提炼默认使用 `--profile default`。Profile 只能作为识别规则库和视觉风格配置，不得作为最终文案库；`allowDirectOutput` 默认必须为 `false`。

## 标准流程

**步骤 1~3：解析文件**（所有输出类型通用）

1. 确认群名、统计周期、时区和运行 slug；相对日期必须转成 Asia/Shanghai 的绝对日期或月份。
2. 初始化运行目录并创建 raw 子目录。
3. 解析上传文件。Excel 使用 parse-chat-excel.ps1，JSON/JSONL 使用 parse-chat-json.mjs。

**步骤 4~5：预清洗 + 群画像**（所有输出类型通用）

4. 预清洗消息：
   - 月报（`-m`）：`--cleaning-mode knowledge-balanced --report-type community-monthly`
   - 周报（`-w`）：`--cleaning-mode balanced --report-type community-weekly`（用户说"一周"时取连续7天）
   - 精华摘录（`-e`）：`--cleaning-mode knowledge --report-type communityessence`
5. 生成自动群画像：`build-group-profile.mjs`

**步骤 6：根据类型生成数据**

| 类型 | 脚本 | 输出文件 |
|------|------|---------|
| SBTI | `build-chat-persona-data.mjs --cleaning-mode persona` | `persona-data.json` |
| 月报（`-m`） | `build-community-daily-data.mjs` + `--cleaning-mode knowledge-balanced` | `community-report-data.json` |
| 周报（`-w`） | `build-community-daily-data.mjs` + `--cleaning-mode balanced` | `community-report-data.json` |
| 精华摘录（`-e`） | `build-community-daily-data.mjs` + `--cleaning-mode knowledge` | `essence-report-data.json` |

**步骤 7：内容增强**

- SBTI：`enrich-sbti-cards.mjs`
- 月报/周报/精华摘录：`enrich-community-report.mjs`

增强结果必须写入 `enrichment.sourceFingerprint` 和 `sourceMessageCount`，同时写入 `contentAudit.mode = "fail-closed-evidence-audit"`。

**步骤 8：头像预检**

检查 `avatar-reference/` 下的头像清单。真实头像缺失时，生成按类型区分的身份徽章，不要只用首字圆圈，也不要生成随机真人头像。头像策略默认是 `--avatar-policy auto`；只有用户明确不想补图时，才追加 `--avatar-policy fallback`。

**步骤 9：生图提示词（如有图像模型）**

- SBTI：`build-image-sbti-poster-prompt.mjs`
- 月报/周报/精华摘录：`build-image-community-report-prompt.mjs`

**步骤 10：HTML 渲染 + 截图**

| 类型 | 渲染脚本 | 画布 |
|------|---------|------|
| SBTI | `render-html-sbti-poster.mjs` | 2400x1440 横版 |
| 月报（`-m`） | `render-html-community-report.mjs` | 1600x2400 |
| 周报（`-w`） | `render-html-community-report.mjs` | 1600x2400 |
| 精华摘录（`-e`） | `render-html-community-report.mjs` | 1600x2400 或 1200x1600 竖版 |

**步骤 11：校验**

- 月报/周报/精华摘录：先运行 `review-community-report.mjs --min-score 10`，满分后再 `validate-run.mjs --require-output true`
- SBTI：先运行 `review-sbti-poster.mjs --min-score 10`，满分后再 `validate-run.mjs --require-output true`

低于 10 分时，回到 `references/acceptance-tests.md` 的反思顺序修正。

## 输出模式

- `image-model-avatar-conditioned`：图像模型收到真实头像图片或头像拼图作为参考。
- `image-model-trait-linked`：没有可附加头像图，但提示词逐人保留了头像字段、昵称、聊天行为和视觉特征。
- `html-avatar-linked`：HTML 海报直接使用真实头像路径、URL 或 Excel 内嵌图片。
- `html-identity-badge`：没有真实头像，用按类型变化的 SVG 身份徽章做装饰。
- `html-emoji-decorated`：旧版降级模式；仅在没有 SVG 能力时使用。

## 参考文件

- `references/workflow.md`：完整命令顺序、目录结构和异常处理。
- `references/acceptance-tests.md`：交付前检查项。
- `references/style-profiles.md`：生图和 HTML 两条路径的视觉规范。
- `references/avatar-portrait-template.md`：成员画像卡片字段和头像处理模板。
- `profiles/default.json`：主题提炼 profile。

## 最终回复

最终回复包含：群名、统计周期、输出类型（-m/-w/-e）、输出模式、PNG 输出路径和校验结果，以及仍需人工确认的视觉问题。
