# 交付前检查

## 触发检查

用户提出以下任务时应使用本技能：

- “用我上传的群聊 Excel/JSON/JSONL 做本月成员画像海报”
- “用群聊 Excel/JSON/JSONL 做一周社群日报/周报图”
- “从消息列表 xlsx/json 里生成 Top10、关键词、金句”
- “微信群聊天记录做 SBTI 风格海报”
- “没有生图模型就用 HTML 做图并导出 PNG”

## 数据检查

- 已确认群名和绝对统计周期，例如 `2026-04-01` 到 `2026-05-01`。
- `raw/messages.json` 存在，且消息数大于 0。
- `raw/messages.cleaned.json`、`raw/members.cleaned.json`、`raw/preclean-summary.json` 存在；后续画像、日报、周报、月报默认读取 cleaned 文件，而不是把完整 raw 消息直接送入生成链路。
- `preclean-summary.json` 必须记录原始消息数、保留消息数、系统事件/媒体/低信号/重复/接龙长列表/转发聊天记录等移除数量、超长截断数量，以及清洗前后的头像数量。
- `preclean-summary.json` 必须记录 `cleaningMode.requested`、`cleaningMode.effective`、`contentFocus.effective`、`tagCounts.source/kept` 和 `focusCounts.source/kept`。清洗模式不能固定为“只保留知识”：SBTI 应使用 `persona` 或 `balanced`，日报/周报应使用 `balanced`，月报优先使用 `knowledge-balanced`；用户明确要求“只保留知识”时才使用 `knowledge` 或 `strict`。用户显式要求重点方向时，允许通过 `--focus persona,community`、`--focus knowledge,action` 等组合改变有效清洗模式，但必须在 summary 和后续数据 JSON 中保留 `contentFocus` 记录。
- `raw/messages.cleaned.json` 中每条消息应带有 `contentTags` 和 `contentCategory`，后续报告可按 `知识观点`、`问题求助`、`经验分享`、`行动建议`、`共识总结`、`社群互动`、`成员风格线索` 取数，避免把成员画像需要的表达风格误删。
- 预清洗不能丢失真实头像映射：cleaned 消息中仍保留 `avatarPath`、`avatarUrl`、`avatarSource`、`avatarKey`；cleaned 成员表仍保留成员头像字段，哪怕部分成员消息被清掉。
- 如果输入是 JSON/JSONL，必须已通过 `parse-chat-json.mjs` 归一化；ChatLab JSONL 的逐行消息、逐行成员/头像片段，以及 WeFlow/Arkme 的 `senders`、`groupMembers`、`avatars`、`senderID`、`senderAvatarKey` 必须被映射到标准消息和成员头像字段。
- Top10 从本次上传文件过滤后的消息重新计数，不使用外部累计成员数。
- Top10 不包含群名本身、拍一拍、撤回、入群退群等系统事件发送者。
- 日报/周报必须使用用户要求的完整日期范围；如果用户说“一周”，统计周期必须是连续 7 天日期范围，例如 `2026-04-24` 到 `2026-04-30`，不能只取最新一天。
- 社群日报/周报使用 `community-report-data.json`，至少包含：群名、统计周期、有效消息数、活跃成员数、主线摘要、关键词、金句和活跃成员榜。讨论节奏可以保留在数据文件中供分析使用，但默认不进入海报。
- 社群月报使用 `community-monthly`，统计周期必须是完整月份；默认使用 `knowledge-balanced`，筛掉低价值闲聊但保留能解释共识、判断和典型问题的表达。用户要求只保留知识讨论时，必须开启媒体过滤和低信号过滤，图片、表情包、纯闲聊、系统事件不进入主视觉统计。
- 必须存在 `group-profile.json`，并记录 `groupType`、`domain`、`topicSignals.uniqueEntities`、`reportFocus` 和 `sbtiFocus`。不同群的报告必须先通过群画像决定叙事重点，而不是只换群名复用同一套“学习/方法/复盘”模板。
- 群画像实体必须从当前 `raw/messages.cleaned.json` 或群名中提取。`topicSignals.uniqueEntities`、后续主线、SBTI 卡片和报告关键词不得使用 profile 默认词、其他群专有词或上一次运行目录的实体来“补足差异化”。
- SBTI 必须在渲染前运行 `enrich-sbti-cards.mjs`；`persona-data.json` 中每个 Top 成员都应有 `enrichment.mode = semantic-enriched`，且 `description` 和 `quote` 语义不同。`persona-data.json.enrichment.sbtiCards` 必须写入 `sourceFingerprint` 和 `sourceMessageCount`；每张卡片必须记录 `summarySourceTime` 或 `quoteSourceTime`，并能在当前 `raw/messages.cleaned.json` 中找到同一成员、同一分钟的来源锚点。
- 社群日报/周报/月报必须在渲染前运行 `enrich-community-report.mjs`；`community-report-data.json` 应有 `enrichment.mode = group-profile-enriched`、`reportInsights`、`reportLanes`、`reportDigest`，并且主线、关键词或精华概述至少命中一个本群专属实体。Top1/Top2/Top3 必须有 `coreSummary`，且不能以省略号结尾；卡片红框主文案必须有 `coreQuote`，用 8-38 字精炼金句承载成员判断，不能三个人复用同一句式或同一结论。
- 社群报告的观点摘录、精华概述和成员短句必须从本次 `raw/messages.cleaned.json`、群名或 `group-profile.json` 中可追溯提炼；不得把其他群的领域词当兜底模板写入画面。若报告出现 `Excel`、`Power BI`、`DAX`、`Tableau` 等当前群原文和群画像都没有的专有词，视为串群污染，必须失败并重新生成。
- 社群报告增强后必须在 `community-report-data.json.enrichment` 写入 `sourceFingerprint` 和 `sourceMessageCount`；验收时重新读取当前 `raw/messages.cleaned.json` 计算指纹。指纹不一致时直接失败，说明增强结果可能复用了其他群或其他运行目录的数据。
- 如果使用 LLM 精修审核，推荐先运行 `run-llm-refinement.mjs --llm-mode manual` 生成当前运行目录的证据包和提示词；LLM 响应在通过 `apply-llm-refinement.mjs` 或编排脚本内部 apply 步骤之前一律视为不可信，不得直接手工复制进 `persona-data.json`、`community-report-data.json`、HTML 或生图提示词。`--llm-mode auto` 预留给外部模型自动调用，但证据包包含群聊内容，启用前必须由用户明确确认外发目标和 API 配置。
- LLM 响应必须是严格 JSON，并携带当前 `sourceFingerprint`。`apply-llm-refinement.mjs` 只能应用白名单字段：社群报告允许改 `mainTopic.title/summary`、`coverHook`、`reportDigest[].body`、`reportInsights[].body`、`reportLanes[].items[].text`、`contributors[].coreSummary/coreQuote`；SBTI 允许改 `people[].description/quote`。任何试图修改群名、姓名、排名、发言数、占比、头像、关键词计数、来源时间或新增跨群专有词的响应都必须失败。
- LLM 精修应用后必须写入 `enrichment.llmRefinement` 和 `llm-review/llm-refinement-run.json`，并重新运行对应 `review-community-report.mjs --min-score 10` 或 `review-sbti-poster.mjs --min-score 10`。如果复审低于 10 分，必须回到证据包或本地增强脚本修正，不能把 LLM 结果当作免检通道。
- 生图提示词与 HTML 使用同一份已验收数据。只要 `review-community-report.mjs` 或 `review-sbti-poster.mjs` 的内容正确性低于 10 分，不得生成或交付生图提示词；提示词里也不得出现当前群原文没有的跨群专有词。
- `source-summary.json` 记录了来源类型、消息数组路径或表头行、字段映射、总行数、过滤后消息数；`preclean-summary.json` 记录二次清洗后的统计，二者不要互相覆盖。
- 如果使用头像，`avatar-reference/top10-avatar-reference.json` 中每个人都有 `avatarStatus`。
- 如果 JSON/Excel 携带头像，SBTI 的 `top10-avatar-reference.json` 和社群报告的 `daily-avatar-reference.json` 必须保留 Top10 对应头像 URL/路径；HTML 必须进入 `html-avatar-linked`，生图提示词必须进入 `image-model-avatar-conditioned`。
- 头像必须经过资产预检。HTML 渲染前应生成 `avatar-reference/sbti-avatar-assets.json` 或 `avatar-reference/community-avatar-assets.json`，并把远程头像缓存到 `avatar-reference/cache/`；HTTP 200 但内容是“暂时无法查看”、灰色占位图、空白图、破图、无法解码图或异常小图，都必须标记为 `invalid`，不得当作真实头像。
- 默认头像策略为 `--avatar-policy auto`：只要 JSON/Excel 或 Top 成员数据里携带头像 URL/路径，渲染和生图提示词生成都必须先让 Top 成员真实头像全部通过预检；只要有成员头像缺失或无效，就停止交付并列出需要补图的成员。用户明确不愿补图时，才允许使用 `--avatar-policy fallback` 生成身份徽章兜底版本；最终回复必须说明哪些成员使用了徽章。
- 头像、头像框和身份徽章不得出现黑色/近黑色粗边框、白花黑边或悼念式视觉联想；HTML 和生图提示词都必须使用暖纸、浅金、身份色细描边和柔和投影来处理头像。

## 视觉检查

- 最终交付是 PNG，不只交付 HTML、Markdown 或提示词。
- 如果浏览器无法把 HTML 截图成 PNG，已运行 `render-basic-png.ps1` 或改走生图路径产出 PNG。
- PNG 截图必须检查边缘正确性：右边和下边不能出现浏览器多截出来的黑边、空白带或页面背景色。`review-community-report.mjs` 会抽样右侧/底部像素，黑边占比异常时直接失败。
- 生图路径必须说明输出模式：
  - `image-model-avatar-conditioned`
  - `image-model-trait-linked`
- HTML 路径必须说明输出模式：
  - `html-avatar-linked`
  - `html-identity-badge`
  - `html-emoji-decorated`，仅旧版降级使用
- HTML 海报必须有分享型封面感：强刊头、判断型封面钩子、主题脉络母题、Top3 层级、非单调配色和清晰成员榜；不能只是普通卡片墙。
- 真实头像缺失时，不得生成随机真人头像并称为头像关联。
- 海报中至少包含：群名、统计周期、Top10、每人发言数、SBTI/角色标签、关键词、金句。
- SBTI HTML 默认必须是 2400x1440 横版人物贡献榜；顶部元信息栏下方必须放置独立“本周/本月观察”横条，内容是一句基于聊天记录的积极判断；主体使用 5 列 x 2 行成员卡片网格和底部一句话收束；带有纸张底纹、星标、排名角标、书本/咖啡/笔记/绿植等克制修饰。Top1 必须有主贡献者标识或更强边框/阴影等主角层级，不能只靠数字角标区分。少于 10 人时标题显示真实 TopN，不得虚构成员，也不得把“本期观察”塞进最后一个成员格。
- SBTI 横版左右页边距必须不小于 56px，观察条和卡片网格必须左边缘对齐；观察条必须是暖纸浅底或低饱和浅色，不得使用深棕/红橙大色块；右上角不得出现额外状态徽章、数据来源、输出模式或“参与/上榜人数”说明。
- SBTI 成员卡默认采用全图头像/图片背景和底部暖纸半透明蒙板；第二行卡片、底部口号和底部装饰之间必须有清晰亲密关系：不能相交，不能压线，也不能留下明显无语义大空带。底部口号必须锚定海报根画布，禁止用 `position: fixed` 造成截图视口偏移。
- 社群日报/周报/月报海报至少包含：群名、完整日期范围或月份、有效讨论、活跃成员、主力贡献、头号热词、本期主线、关键词热力、活跃成员、观点摘录和精华概述。`文本观点数`、`图片/表情数` 不作为刊头主统计指标。
- 统计数字必须去重：有效讨论总数、成员数和主力贡献占比只放在统计区或必要的首屏指标里，不能在主线卡、底部精华和成员核心内容中反复出现。月报默认要求有效讨论总数在可见 HTML 中不超过 1 次。
- 底部必须是“精华概述”，包含 `关键共识`、`可复用方法`、`后续观察` 三块；底部内容不能出现有效讨论数、成员数、百分比或关键词次数，也不能只是复读顶部主线。第三栏必须是“值得继续观察的内容线索”，不能写成 `下一步行动`、`下周关注`、`社群能量`，也不能替群安排下个月讨论方向。
- 社群日报/周报海报默认不得出现制作元信息：`输出模式`、`数据来源`、下载提示、工具说明、脚本标记。输出模式和来源可以写入 manifest、review 和最终回复，但不放进画面。
- 刊头和本期主线卡片不得重复同一主线标题；刊头写封面定位和总览，主线卡片写具体议题。
- 中文小字不能明显溢出卡片；头像、姓名、类型和观点摘录不能互相遮挡；头像不得被拉伸变形。全图背景允许无拉伸裁切，但签名、二维码、截图、文字标识等关键信息型头像不能被裁掉主体，必须支持 `contain` 或等价兜底。
- 头像区域不能被深墨或黑色粗线框住；深色只可作为刊头、正文对比或普通信息分隔，不得形成黑框人物头像。
- SBTI 成员卡片内部必须符合“全图头像/图片背景 + 底部暖纸半透明蒙板”的结构；蒙板内按“姓名/数据 -> 角色标签 -> 消息总结 -> 底部金句”的顺序组织。上方总结要来自该成员原始消息的核心观点提炼，底部金句要放在蒙板末尾，不能把关键词拼接句、`围绕某某提供连续信息` 模板句当总结，也不能把原文粗暴截断后留下省略号和空白。
- SBTI 成员卡上方总结和底部金句不能高度相似：总结用第三人称概括“这个人贡献了什么判断/方法/问题”，金句用可传播短句表达“这条判断可以怎么被记住”。如果两块来自同一句原文，必须由增强脚本重写其中一块。
- SBTI 金句必须过滤 `@所有人`、直播/会议提醒、课程通知、电子书文件名、资料下载标题、纯链接和转发占位；这些内容可以进入运行日志或原始数据，但不得进入成员卡片。
- Top2/Top3 成员短句有空间时必须尽量显示完整，不要在文案阶段过早加 `...` 后留下明显空白；默认允许 3 行展示，只有真的超出卡片时才用 CSS 行截断。
- 观点摘录区必须便于扫读，默认是由 `reportLanes` 生成的动态双轨结构，轨道名称要跟随本群主题变化；每条显示提炼后的短观点并保留来源，不能用一条过重主金句抢走重心，也不能把多条长引语堆成段落墙。日报/周报使用 2 行 2 列共 4 条短观点；月报必须使用 3 行 2 列共 6 条短观点索引，标题为“月度观点摘录”，正文压缩到最多两行。
- 观点摘录每一条都要能从当前群的一条消息或主题实体推出；如果只能靠固定行业模板补句，就宁可使用该条消息的精炼金句，也不能引入当前群没有讨论过的工具、产品、课程或行业名。
- 观点摘录每一条必须带 `sourceName` 和 `sourceTime`，且能在当前 `raw/messages.cleaned.json` 中找到同一发送者、同一分钟的消息。找不到来源锚点时视为未溯源，不得交付。

## 10 分自检

生成社群日报/周报图后必须运行：

```powershell
node .codex\skills\chat-visual-reports\scripts\review-community-report.mjs `
  --run-dir "chat-visual-reports\kaopu-weekly-0301-0307" `
  --min-score 10
```

生成 SBTI HTML 海报后必须运行：

```powershell
node .codex\skills\chat-visual-reports\scripts\review-sbti-poster.mjs `
  --run-dir "chat-visual-reports\kaopu-weekly-0301-0307" `
  --min-score 10
```

自检每项满分 10 分，任何一项低于 10 分都不能交付，必须回到数据脚本、HTML/CSS 或本验收清单修正后重新生成。

- 内容正确性 10 分：统计周期是完整日期范围；cleaned 消息数大于 0；成员榜不含群名和系统事件；关键词、金句、主线、时间线都来自预清洗后的上传消息。
- 差异化内容 10 分：存在 `group-profile.json`；群画像至少提取 3 个本群专属实体；SBTI 卡片和社群报告都经过增强脚本；主线、关键词或讨论沉淀必须出现本群专属实体，不能只剩通用词；关键词必须按出现次数降序渲染。
- 设计美观度 10 分：社群报告固定 1600x2400 海报画布，SBTI 固定 2400x1440 横版画布；有强刊头、判断型封面钩子、主题脉络母题、主线叙事、活跃成员层级、动态观点摘录和精华概述；无头像时使用身份徽章，不用单调首字圆；没有说明书式文案、输出模式、数据来源、渐变球、光斑和普通后台卡片墙。
- 配色要求 10 分：必须有深墨封面、暖纸阅读底、珊瑚/青绿/金黄/蓝色等受控强调色；不是全米色/灰色，也不是紫蓝渐变模板；成员身份色要参与徽章、排行或关键词热力。
- 版式验收 10 分：必须采用主网格版式；刊头标题和指标块不能贴近下边界；主线区不能是大面积空白；默认不展示讨论节奏；Top3 必须有主次宽度，Top1 必须有主角身份；Top1/Top2/Top3 核心内容必须完整显示，不得用 CSS 截断；底部榜单和观点摘录区高度要平衡；月报观点摘录必须是 3x2 短观点索引，不能退回 2x2；尾部必须用精华概述收束，不能留下无意义空白带，主网格剩余高度不应超过 80px。
- 设计五原则 10 分：对齐、对比、重复、亲密、留白都必须有可检查的 CSS/结构证据。默认使用 12 列网格；统一 24px 以上 gutter；同类组件重复同一边框、阴影、字号和类型色；语义相关内容必须成组。
- 肉眼复检：打开或查看最终 PNG，确认刊头有足够内部留白，统计数字没有在多个模块重复，信号区没有溢出到 Top3，Top3 红框文案是精炼金句且彼此不雷同，右边/下边没有截图黑边，观点摘录署名不被挤成竖排，关键词热力条和数字没有互相压住，尾部有精华概述且内容来自群内讨论，画面没有输出模式/数据来源等制作信息。只要肉眼低于 10 分，即使脚本通过也要继续修。

低于 10 分时的反思顺序：

1. 内容低分：先检查日期区间、预清洗摘要、系统消息过滤、群名是否进榜、关键词噪声；如果 useful 消息被误删，先查看 `tagCounts`，再把 `--cleaning-mode knowledge/strict` 放宽到 `knowledge-balanced`、`balanced` 或 `persona`。
2. 设计低分：先检查信息层级是否像海报，而不是报表；再检查头像/身份徽章是否有差异。
3. 配色低分：先减少装饰色，再补足色彩角色；不要靠更多渐变和 emoji 解决。
4. 版式低分：先删掉空白容器和制作元信息，再固定右下观点摘录轨道，最后用精华概述承接尾部留白；如果仍拥挤，再减少摘录数量或压缩榜单行。
5. 五原则低分：先恢复主网格和统一 gutter，再检查主次对比、组件重复、语义分组和留白是否一致。

## 文件检查

- 项目内 PNG 位于 `{附件目录}/chat-visual-reports/{run-slug}/output/`。
- 统一交付 PNG 位于 `{附件目录}/chat-visual-reports/{run-slug}/output/`。
- `validate-run.mjs --require-output true` 通过。
- 社群日报/周报还必须存在 `design-review.json`，且内容正确性、设计美观度、配色要求、版式验收、设计五原则均为 10 分。
- SBTI HTML 海报还必须存在 `sbti-design-review.json`，且内容正确性、头像正确性、设计美观度、版式验收均为 10 分。
- `group-profile.json` 必须存在；`validate-run.mjs` 会检查 SBTI 是否完成语义增强、社群报告是否完成群画像差异化增强。
- 如果 HTML 截图失败但已有生图 PNG，仍需把生图 PNG 复制并校验。

## 禁止项

- 不要求用户启动任何聊天客户端 API 或配置本地端口。
- 不读取、不编辑任何桌面端令牌或配置文件。
- 不把 Excel/JSON 中的占位图、空头像、缺失头像当作真实头像。
- 不在最终回复中声称“已用头像参考”，除非头像图片、URL 或可描述特征确实进入了生成链路。
