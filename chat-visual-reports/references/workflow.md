# 群聊视觉报告工作流

## 目录结构

每次运行使用一个独立目录，路径为`{附件所在目录}/chat-visual-reports/{run-slug}/`：

```text
{附件目录}/chat-visual-reports/kaopu-weekly-0301-0307/
├── chat-visual-reports-manifest.json
├── raw/
│   ├── messages.json
│   ├── messages.cleaned.json
│   ├── members.json
│   ├── members.cleaned.json
│   ├── preclean-summary.json
│   └── source-summary.json
├── avatar-reference/
│   ├── embedded/
│   ├── cache/
│   ├── sbti-avatar-assets.json
│   ├── community-avatar-assets.json
│   └── top10-avatar-reference.json
├── html/
│   └── poster.html
├── llm-review/
│   ├── community-llm-refinement-pack.json
│   ├── community-llm-refinement-prompt.md
│   ├── response.json
│   └── llm-refinement-run.json
├── output/
│   └── final.png
├── image-prompt.md
└── persona-data.json
```

## 运行步骤

1. 初始化目录：

```powershell
node .codex\skills\chat-visual-reports\scripts\init-run.mjs `
  --group "群名" `
  --period "2026-04" `
  --slug "202604-group-sbti" `
  --source "C:\path\chat.xlsx"
```

2. 解析上传文件。月份统计时用左闭右开日期区间。

Excel 输入：

```powershell
powershell -ExecutionPolicy Bypass -File .codex\skills\chat-visual-reports\scripts\parse-chat-excel.ps1 `
  -Xlsx "C:\path\chat.xlsx" `
  -OutDir "chat-visual-reports\202604-group-sbti\raw" `
  -GroupName "群名" `
  -StartDate "2026-04-01" `
  -EndDate "2026-05-01"
```

JSON/JSONL 输入：

```powershell
node .codex\skills\chat-visual-reports\scripts\parse-chat-json.mjs `
  --json "C:\path\chat.jsonl" `
  --out-dir "output\chat-visual-reports\202604-group-sbti\raw" `
  --group "群名" `
  --start-date "2026-04-01" `
  --end-date "2026-05-01"
```

ChatLab JSONL 可以是一行一条消息，也可以是一行一个包含 `messages`、`members`、`senders`、`groupMembers` 或 `avatars` 的片段；解析脚本会先把 JSONL 归并成标准消息数组再继续处理。

WeFlow/arkme JSON 如果包含 `senders`、`groupMembers`、`avatars`、`senderID`、`senderAvatarKey`，解析脚本会把成员头像 URL/路径归一化到 `raw/messages.json`、`raw/members.json` 和 `avatar-reference/*.json`，预清洗脚本会继续写入 `raw/messages.cleaned.json` 和 `raw/members.cleaned.json`，后续 SBTI、日报、周报、月报的 HTML 和生图提示词都必须沿用这些头像。

周报/一周社群图也用左闭右开区间。用户说“一周”时，先确定连续 7 天范围，再解析完整一周，不要只取最新一天：

```powershell
powershell -ExecutionPolicy Bypass -File .codex\skills\chat-visual-reports\scripts\parse-chat-excel.ps1 `
  -Xlsx "C:\path\chat.xlsx" `
  -OutDir "output\chat-visual-reports\20260424-0430-group-weekly\raw" `
  -GroupName "群名" `
  -StartDate "2026-04-24" `
  -EndDate "2026-05-01"
```

3. 预清洗消息。默认剔除系统事件、纯媒体、接龙长列表、转发聊天记录、重复消息、纯寒暄和低信号短句，并把超长正文截断；原始文件仍保留在 `raw/messages.json`。主题提炼默认使用 `--profile default`，模型树社群可用 `--profile model-tree`。清洗不要一刀切固定“只保留知识”，而是先给消息打标签，再按用途选择策略。

```powershell
node .codex\skills\chat-visual-reports\scripts\preclean-chat-messages.mjs `
  --messages "output\chat-visual-reports\202604-group-sbti\raw\messages.json" `
  --members "output\chat-visual-reports\202604-group-sbti\raw\members.json" `
  --out-messages "output\chat-visual-reports\202604-group-sbti\raw\messages.cleaned.json" `
  --out-members "output\chat-visual-reports\202604-group-sbti\raw\members.cleaned.json" `
  --summary "output\chat-visual-reports\202604-group-sbti\raw\preclean-summary.json" `
  --group "群名" `
  --cleaning-mode auto `
  --report-type sbti `
  --profile default
```

可选清洗模式：

- `auto`：默认；配合 `--report-type sbti` 时走 `persona`，配合 `community-daily/community-weekly` 时走 `balanced`，配合 `community-monthly` 时走 `knowledge-balanced`。未传 `--report-type` 时按 `balanced` 处理。
- `knowledge`：只保留知识观点、问题求助、经验分享、行动建议、共识总结。
- `knowledge-balanced`：月报推荐；筛掉大部分闲聊，但保留能解释共识和判断的成员表达。
- `persona`：SBTI 推荐；保留个人表达风格、代表性提问、经验和观点。
- `community`：偏社群氛围；保留互动、回应和组织讨论线索。
- `balanced`：日报/周报推荐；知识、主线、互动语境平衡。
- `strict`：极窄知识过滤，仅在用户明确要求“非常干净”时使用。

可选内容重点 `--focus` 用来表达用户希望报告突出什么，它不是简单并集，而是按语义标签加权筛选：

- `balanced`：综合呈现，适合默认日报/周报。
- `persona`：成员风格，优先保留个人表达、稳定观点和代表性互动。
- `knowledge`：知识精华，优先保留知识点、方法论、经验、问题和共识。
- `community`：社群氛围，优先保留回应、组织讨论、鼓励和共创语境。
- `action`：行动复盘，优先保留建议、下一步、路径、待办和实践闭环。

可以组合，例如 `--focus persona,community` 用于 SBTI 成员画像，`--focus knowledge,action` 用于强调可复用方法和下一步的月报。显式 `--cleaning-mode` 优先控制硬过滤；当 `--cleaning-mode auto` 且用户显式传入 `--focus` 时，脚本会自动选择更合适的有效清洗模式，并把 `contentFocus`、`focusCounts` 写入 `preclean-summary.json`。

如果用户要求“筛掉无关知识讨论”“只保留知识讨论”，在预清洗命令追加：

```powershell
--cleaning-mode knowledge
```

`--knowledge-only true` 仍保留兼容，等价于 `--cleaning-mode knowledge`。`preclean-summary.json` 必须写入 `cleaningMode`、`tagCounts.source` 和 `tagCounts.kept`，方便验收是否过度清洗。

4. 生成自动群画像。不同群不能只换群名复用同一套总结；先把 cleaned 消息压缩成 `group-profile.json`，识别群类型、本群专属实体、报告关注点和 SBTI 卡片提炼方向：

```powershell
node .codex\skills\chat-visual-reports\scripts\build-group-profile.mjs `
  --messages "output\chat-visual-reports\202604-group-sbti\raw\messages.cleaned.json" `
  --members "output\chat-visual-reports\202604-group-sbti\raw\members.cleaned.json" `
  --out "output\chat-visual-reports\202604-group-sbti\group-profile.json" `
  --group "群名" `
  --period "2026-04" `
  --profile default
```

5. 生成基础画像数据：

```powershell
node .codex\skills\chat-visual-reports\scripts\build-chat-persona-data.mjs `
  --messages "output\chat-visual-reports\202604-group-sbti\raw\messages.cleaned.json" `
  --members "output\chat-visual-reports\202604-group-sbti\raw\members.cleaned.json" `
  --out "output\chat-visual-reports\202604-group-sbti\persona-data.json" `
  --group "群名" `
  --period "2026-04" `
  --cleaning-mode persona `
  --profile default
```

周报/日报生成社群报告数据：

```powershell
node .codex\skills\chat-visual-reports\scripts\build-community-daily-data.mjs `
  --messages "output\chat-visual-reports\20260424-0430-group-weekly\raw\messages.cleaned.json" `
  --members "output\chat-visual-reports\20260424-0430-group-weekly\raw\members.cleaned.json" `
  --out "output\chat-visual-reports\20260424-0430-group-weekly\community-report-data.json" `
  --group "群名" `
  --period "2026-04-24 至 2026-04-30" `
  --date "2026-04-24 至 2026-04-30" `
  --report-type "community-weekly" `
  --cleaning-mode auto `
  --limit 8 `
  --profile default
```

6. 内容增强。基础数据负责统计，大模型/语义增强步骤负责把内容写得像“这个群自己的报告”。没有接入外部大模型时，也必须运行本地语义增强脚本；如果后续接入 LLM，可让 LLM 产出同字段再覆盖。

SBTI 成员卡增强：上方 `description` 写第三人称观点总结，底部 `quote` 写提炼金句，两者不能复述同一句原文。

```powershell
node .codex\skills\chat-visual-reports\scripts\enrich-sbti-cards.mjs `
  --persona "output\chat-visual-reports\202604-group-sbti\persona-data.json" `
  --messages "output\chat-visual-reports\202604-group-sbti\raw\messages.cleaned.json" `
  --group-profile "output\chat-visual-reports\202604-group-sbti\group-profile.json" `
  --out "output\chat-visual-reports\202604-group-sbti\persona-data.json"
```

社群报告增强：把 `mainTopic`、`coverHook`、`essenceSummary`、`goldenQuotes` 和 `topKeywords` 绑定到 `group-profile.json` 的群类型和本群专属实体，避免不同群输出雷同。

```powershell
node .codex\skills\chat-visual-reports\scripts\enrich-community-report.mjs `
  --data "output\chat-visual-reports\20260424-0430-group-weekly\community-report-data.json" `
  --messages "output\chat-visual-reports\20260424-0430-group-weekly\raw\messages.cleaned.json" `
  --group-profile "output\chat-visual-reports\20260424-0430-group-weekly\group-profile.json" `
  --out "output\chat-visual-reports\20260424-0430-group-weekly\community-report-data.json"
```

可选 LLM 精修审核：LLM 只负责提高文案可读性和差异化，不负责生成事实。必须先生成证据包，再让 LLM 返回严格 JSON，最后通过本地白名单门禁应用；未通过门禁的 LLM 输出不得进入 HTML 或生图提示词。推荐使用 `run-llm-refinement.mjs` 作为统一入口，它会记录 `llm-review/llm-refinement-run.json`，并在 HTML/PNG 已存在时自动执行对应 review。

社群报告：

```powershell
node .codex\skills\chat-visual-reports\scripts\run-llm-refinement.mjs `
  --run-dir "output\chat-visual-reports\20260424-0430-group-weekly" `
  --type community `
  --llm-mode manual

# 将 llm-review\community-llm-refinement-prompt.md 交给 LLM，
# 把严格 JSON 响应保存为 llm-review\response.json。

node .codex\skills\chat-visual-reports\scripts\run-llm-refinement.mjs `
  --run-dir "output\chat-visual-reports\20260424-0430-group-weekly" `
  --type community `
  --llm-mode manual `
  --response "output\chat-visual-reports\20260424-0430-group-weekly\llm-review\response.json"
```

SBTI：

```powershell
node .codex\skills\chat-visual-reports\scripts\run-llm-refinement.mjs `
  --run-dir "output\chat-visual-reports\202604-group-sbti" `
  --type sbti `
  --llm-mode manual

# 将 llm-review\sbti-llm-refinement-prompt.md 交给 LLM，
# 把严格 JSON 响应保存为 llm-review\response.json。

node .codex\skills\chat-visual-reports\scripts\run-llm-refinement.mjs `
  --run-dir "output\chat-visual-reports\202604-group-sbti" `
  --type sbti `
  --llm-mode manual `
  --response "output\chat-visual-reports\202604-group-sbti\llm-review\response.json"
```

`run-llm-refinement.mjs` 支持 `--llm-mode off|manual|auto`。当前安全默认是 `manual`：只生成证据包、等待用户把 LLM 严格 JSON 响应放回本地，再自动 apply 和 review；`off` 会跳过 LLM；`auto` 预留给外部模型自动调用，但证据包包含群聊内容，启用前必须由用户明确确认外发目标和 API 配置，不得默认开启。

底层 `apply-llm-refinement.mjs` 会校验 `sourceFingerprint`、当前 cleaned 消息锚点、跨群专有词和字段白名单：社群报告只允许改 `mainTopic.title/summary`、`coverHook`、`reportDigest[].body`、`reportInsights[].body`、`reportLanes[].items[].text`、`contributors[].coreSummary/coreQuote`；SBTI 只允许改 `people[].description/quote`。数字、姓名、排名、发言数、占比、头像、关键词和来源时间都不能由 LLM 修改。应用后必须重新运行对应 `review-community-report.mjs` 或 `review-sbti-poster.mjs`；如果编排脚本返回 `pending-render`，表示需先渲染 HTML/PNG，再做满分复审。

7. 选择输出路径：

- 有图像生成模型：生成 `image-prompt.md`，随提示词附头像图或头像参考清单。
- 没有图像生成模型：生成 HTML 海报并截图为 PNG；如果浏览器截图失败，运行 `render-basic-png.ps1` 生成确定性 PNG 兜底。

社群日报/周报生图提示词命令：

```powershell
node .codex\skills\chat-visual-reports\scripts\build-image-community-report-prompt.mjs `
  --data "output\chat-visual-reports\20260424-0430-group-weekly\community-report-data.json" `
  --out "output\chat-visual-reports\20260424-0430-group-weekly\image-prompt.md"
```

HTML 路径命令：

```powershell
node .codex\skills\chat-visual-reports\scripts\render-html-sbti-poster.mjs `
  --persona "output\chat-visual-reports\202604-group-sbti\persona-data.json" `
  --out "output\chat-visual-reports\202604-group-sbti\html\poster.html" `
  --png "output\chat-visual-reports\202604-group-sbti\poster.png"
```

头像策略默认是 `--avatar-policy auto`：只要数据里有头像 URL/路径，就会先要求 Top 成员真实头像全部通过预检后再生成。也可以显式使用严格头像模式：

```powershell
node .codex\skills\chat-visual-reports\scripts\render-html-sbti-poster.mjs `
  --persona "output\chat-visual-reports\202604-group-sbti\persona-data.json" `
  --out "output\chat-visual-reports\202604-group-sbti\html\poster.html" `
  --png "output\chat-visual-reports\202604-group-sbti\poster.png" `
  --avatar-policy strict
```

严格模式会下载/导出头像到 `avatar-reference/cache/`，并写入 `avatar-reference/sbti-avatar-assets.json`。如果出现缺失、占位图、无法解码或异常小图，脚本会停止并列出需要补图的成员；先让用户补头像文件或头像字段。只有用户明确不想补图时，才追加 `--avatar-policy fallback`，让无效头像自动降级为身份徽章。

社群日报/周报 HTML 路径命令：

```powershell
node .codex\skills\chat-visual-reports\scripts\render-html-community-report.mjs `
  --data "output\chat-visual-reports\20260424-0430-group-weekly\community-report-data.json" `
  --out "output\chat-visual-reports\20260424-0430-group-weekly\html\community-weekly.html" `
  --png "output\chat-visual-reports\20260424-0430-group-weekly\community-weekly.png"
```

社群日报/周报/月报也支持同样的头像策略；默认 `auto`，显式严格使用 `--avatar-policy strict`，失败名单写入 `avatar-reference/community-avatar-assets.json`。

浏览器截图失败时的 PNG 兜底：

```powershell
powershell -ExecutionPolicy Bypass -File .codex\skills\chat-visual-reports\scripts\render-basic-png.ps1 `
  -Persona "output\chat-visual-reports\202604-group-sbti\persona-data.json" `
  -Out "output\chat-visual-reports\202604-group-sbti\poster.png"
```

8. 复制最终 PNG：

```powershell
powershell -ExecutionPolicy Bypass -File .codex\skills\chat-visual-reports\scripts\copy-generated-image.ps1 `
  -Source "output\chat-visual-reports\202604-group-sbti\poster.png" `
  -RunDir "output\chat-visual-reports\202604-group-sbti" `
  -Name "群名-2026-04-SBTI成员画像.png"
```

9. 校验：

```powershell
node .codex\skills\chat-visual-reports\scripts\validate-run.mjs `
  --run-dir "output\chat-visual-reports\202604-group-sbti" `
  --require-output true
```

社群日报/周报在 `validate-run.mjs` 前先做 10 分自检：

```powershell
node .codex\skills\chat-visual-reports\scripts\review-community-report.mjs `
  --run-dir "output\chat-visual-reports\20260424-0430-group-weekly" `
  --min-score 10
```

## 输入字段识别

Excel 解析脚本会自动寻找表头行，表头通常在前 20 行内。JSON/JSONL 解析脚本会自动寻找消息数组，支持根数组、逐行 JSONL 消息，也支持 `messages`、`messageList`、`records`、`items`、`list`、`rows`、`data`、`chatRecords`、`msgs`、`msgList` 等容器。字段别名：

- 时间：`时间`、`发送时间`、`消息时间`、`date`、`datetime`
- 发送者：`发送者昵称`、`发送者`、`发送人`、`昵称`、`群昵称`、`发送者身份`
- 内容：`内容`、`消息内容`、`文本`、`正文`、`message`、`text`
- 消息类型：`消息类型`、`类型`、`type`
- 头像：`头像`、`头像路径`、`头像URL`、`头像链接`、`图片`、`图片路径`、`avatar`、`avatarUrl`
- WeFlow/Arkme JSON 头像：`senders[].avatar`、`groupMembers[].avatar`、顶层 `avatars` 字典、消息里的 `senderAvatarKey` 或 `senderID`
- ChatLab JSONL 头像：逐行消息里的 `sender.avatar`、`user.avatarUrl`、`avatar`、`avatarUrl`，或单独成员/头像行里的 `members`、`senders`、`avatars`

如果只有 `发送者身份`，先把它当作展示名；如果后续发现该列只是“群主/成员”等角色，再人工指定发送者列或补充成员映射。

## 路径选择

图像生成路径适合：用户明确要“更像海报/插画/头像画像”、有头像参考、需要更强视觉冲击。

HTML 路径适合：没有生图工具、中文信息必须精确、需要可复查的排版、需要快速迭代。HTML 输出必须像信息图海报，不要做成后台报表或普通网页。

## 头像规则

- 头像字段是本地路径：确认文件存在后使用。
- 头像字段是 URL：在提示词中列出 URL；HTML 可直接引用，但最终截图前要确认能加载。
- Excel 内嵌图片：解析脚本会尝试按单元格锚点导出；导出失败时要说明“未提取到内嵌头像”。
- 无头像：使用 emoji、姓名首字、类型颜色和关键词，不要用随机真人脸。
- 头像和身份徽章的外框只能使用暖纸、浅金或身份色细描边和柔和投影；不得使用黑色/近黑色粗边框、白花黑边或悼念式构图，避免遗照/讣告联想。

## 常见异常

- 表头识别失败：打开 `source-summary.json` 看前几行字段，必要时手动把 Excel 整理成标准列。
- 消息数为 0：检查日期区间，尤其是月份结束日期应为下月 1 日。
- PNG 没生成：先确认 `poster.html` 可打开；如果浏览器截图失败，换用手动截图或图像生成路径。
- 中文乱码：PowerShell 脚本保持带 BOM 的 UTF-8；JSON/HTML 使用 UTF-8。
