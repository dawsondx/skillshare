#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const skillDir = path.resolve(scriptDir, "..");
const profileDir = path.join(skillDir, "profiles");

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function readJson(file, fallback = null) {
  if (!file || !fs.existsSync(file)) return fallback;
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function clean(value) {
  return String(value ?? "").replace(/\uFFFD/g, "").replace(/\s+/g, " ").trim();
}

function listJsonFiles(dir) {
  if (!fs.existsSync(dir)) return [];
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...listJsonFiles(full));
    else if (entry.isFile() && entry.name.endsWith(".json")) out.push(full);
  }
  return out;
}

function collectProfileDirectOutputStrings() {
  const ruleSets = ["topicRules", "essenceRules", "coverHooks", "quoteRules", "corePointRules", "personSummaryRules"];
  const fields = ["title", "summary", "method", "tool", "text", "quote"];
  const values = [];
  for (const file of listJsonFiles(profileDir)) {
    const profile = readJson(file, {});
    for (const ruleSet of ruleSets) {
      for (const rule of profile[ruleSet] || []) {
        for (const field of fields) {
          const text = clean(rule[field]);
          if (text.length >= 8) values.push({ file: path.relative(skillDir, file), text });
        }
      }
    }
  }
  return values;
}

function normalizedToken(value) {
  return String(value ?? "").replace(/\s+/g, " ").trim().replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "").toLowerCase();
}

function textSimilarity(a, b) {
  const left = normalizedToken(a);
  const right = normalizedToken(b);
  if (!left || !right) return 0;
  if (left === right) return 1;
  const grams = (text) => {
    const set = new Set();
    for (let index = 0; index < text.length - 1; index += 1) set.add(text.slice(index, index + 2));
    return set;
  };
  const aSet = grams(left);
  const bSet = grams(right);
  if (!aSet.size || !bSet.size) return 0;
  const intersection = [...aSet].filter((item) => bSet.has(item)).length;
  return intersection / Math.min(aSet.size, bSet.size);
}

function sourceFingerprint(messages, persona, groupProfile) {
  const payload = {
    groupName: persona.groupName || "",
    period: persona.period || "",
    groupType: groupProfile?.groupType || "",
    messageCount: messages.length,
    messages: (messages || []).map((message) => [
      message.time || "",
      message.senderName || "",
      message.senderId || "",
      message.content || ""
    ])
  };
  return crypto.createHash("sha256").update(JSON.stringify(payload)).digest("hex");
}

function checkPng(file) {
  if (!file || !fs.existsSync(file)) return { ok: false, reason: "PNG 不存在" };
  const buffer = fs.readFileSync(file);
  if (buffer.length < 33) return { ok: false, reason: "PNG 文件过小" };
  if (buffer.subarray(0, 8).toString("hex") !== "89504e470d0a1a0a") return { ok: false, reason: "不是 PNG 格式" };
  return {
    ok: true,
    bytes: buffer.length,
    width: buffer.readUInt32BE(16),
    height: buffer.readUInt32BE(20)
  };
}

function scoreFromChecks(checks) {
  return Math.max(0, 10 - checks.filter((item) => !item.ok).length);
}

function pack(name, checks) {
  return { name, score: scoreFromChecks(checks), checks };
}

function cssRule(html, selector) {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = html.match(new RegExp(`${escaped}\\s*\\{([\\s\\S]*?)\\}`, "m"));
  return match ? match[1] : "";
}

function hasUnsafeAvatarFrame(html) {
  const scope = [
    cssRule(html, ".portrait.card-bg"),
    cssRule(html, ".portrait.card"),
    cssRule(html, ".mark-svg .line"),
    cssRule(html, ".person-card"),
    cssRule(html, ".person-card.rank-1")
  ].join("\n");
  return /(?:border|stroke)\s*:\s*[^;]*(?:#(?:000000|000|101816|111111|111827|22160f)|\bblack\b|rgba?\(\s*(?:0|1[0-9]|2[0-9])\s*,\s*(?:0|1[0-9]|2[0-9])\s*,\s*(?:0|1[0-9]|2[0-9]))/i.test(scope);
}

const runDir = arg("run-dir");
const personaPath = arg("persona", runDir ? path.join(runDir, "persona-data.json") : "");
const htmlPath = arg("html", runDir ? path.join(runDir, "html", "poster.html") : "");
const pngPath = arg("png", runDir ? path.join(runDir, "poster.png") : "");
const out = arg("out", runDir ? path.join(runDir, "sbti-design-review.json") : "");
const minScore = Number(arg("min-score", "10"));

if (!runDir && (!personaPath || !htmlPath || !pngPath)) {
  console.error("用法：node review-sbti-poster.mjs --run-dir RUN [--min-score 10]");
  process.exit(2);
}

const persona = readJson(personaPath, {});
const groupProfile = persona.groupProfile || readJson(path.join(path.dirname(personaPath), "group-profile.json"), null);
const sourceMessages = readJson(path.join(path.dirname(personaPath), "raw", "messages.cleaned.json"), []);
const html = fs.existsSync(htmlPath) ? fs.readFileSync(htmlPath, "utf8") : "";
const png = checkPng(pngPath);
const people = Array.isArray(persona.people) ? persona.people : [];
const groupToken = normalizedToken(persona.groupName);
const groupInRank = people.filter((person) => groupToken && normalizedToken(person.name) === groupToken);
const badCardText = people.filter((person) => {
  const text = `${person.description || ""} ${person.quote || ""}`;
  return /围绕\s+[^，。]{1,24}\s+提供连续信息|@所有人|腾讯会议|点击链接入会|直播回放|直播哦|z-library|1lib\.sk|z-lib\.sk|\.pdf\b|\.epub\b|\.zip\b/i.test(text);
});
const repeatedCardText = people.filter((person) => textSimilarity(person.description, person.quote) >= 0.72);
const unEnrichedCards = people.filter((person) => person.enrichment?.mode !== "semantic-enriched");
const uniqueEntities = groupProfile?.uniqueEntities || groupProfile?.topicSignals?.uniqueEntities || [];
const avatarAssets = readJson(path.join(path.dirname(personaPath), "avatar-reference", "sbti-avatar-assets.json"), null);
const avatarRecords = Array.isArray(avatarAssets?.records) ? avatarAssets.records : [];
const coveredAvatars = avatarRecords.filter((item) => ["ok", "cached", "missing", "invalid"].includes(item.status)).length;
const cardCount = (html.match(/class="person-card/g) || []).length;
const quoteCount = (html.match(/<blockquote>/g) || []).length;
const colorCount = new Set([...html.matchAll(/#[0-9A-Fa-f]{6}\b/g)].map((item) => item[0].toUpperCase())).size;
const effectiveCleaningMode = String(persona.filterMode?.effectiveCleaningMode || "");
const focusValues = [
  ...(persona.precleanContentFocus?.effective || []),
  ...(persona.filterMode?.contentFocus?.effective || [])
].map((item) => String(item || "").toLowerCase());
const sbtiCleaningReady = ["persona", "balanced", "community"].includes(effectiveCleaningMode)
  || (effectiveCleaningMode === "knowledge-balanced" && focusValues.includes("persona"));
const sourceMessageText = [
  persona.groupName,
  ...(sourceMessages || []).map((message) => message.content || "")
].join(" ");
const sourceMessageToken = normalizedToken(sourceMessageText);
const generatedPosterText = [
  html,
  JSON.stringify({
    groupProfile,
    topKeywords: persona.topKeywords,
    people: people.map((person) => ({
      name: person.name,
      description: person.description,
      quote: person.quote,
      terms: person.terms
    }))
  })
].join(" ");
const guardedDomainTerms = [
  { label: "Excel", pattern: /\bexcel\b/i },
  { label: "Power BI", pattern: /\bpower\s*bi\b|\bpbi\b/i },
  { label: "DAX", pattern: /\bdax\b/i },
  { label: "Tableau", pattern: /\btableau\b/i },
  { label: "SQL", pattern: /\bsql\b/i },
  { label: "Python", pattern: /\bpython\b/i },
  { label: "Claude", pattern: /\bclaude\b/i },
  { label: "Gemini", pattern: /\bgemini\b/i },
  { label: "DeepSeek", pattern: /\bdeepseek\b/i },
  { label: "ChatGPT", pattern: /\bchatgpt\b/i },
  { label: "Cursor", pattern: /\bcursor\b/i },
  { label: "模型树", pattern: /模型树/ },
  { label: "行动图", pattern: /行动图/ },
  { label: "日记路", pattern: /日记路/ },
  { label: "终身记录", pattern: /终身记录/ },
  { label: "成事学", pattern: /成事学/ }
];
const leakedDomainTerms = guardedDomainTerms
  .filter((term) => term.pattern.test(generatedPosterText) && !term.pattern.test(sourceMessageText))
  .map((term) => term.label);
const uniqueEntityValues = (uniqueEntities || []).map((item) => String(item?.term || item || "").trim()).filter(Boolean);
const ungroundedUniqueEntities = uniqueEntityValues.filter((term) => {
  const token = normalizedToken(term);
  return token.length >= 2 && !sourceMessageToken.includes(token);
});
const currentSourceFingerprint = sourceFingerprint(sourceMessages, persona, groupProfile);
const sbtiFingerprint = persona.enrichment?.sbtiCards || {};
const sourceFingerprintReady = Boolean(sbtiFingerprint.sourceFingerprint)
  && sbtiFingerprint.sourceFingerprint === currentSourceFingerprint
  && Number(sbtiFingerprint.sourceMessageCount || 0) === sourceMessages.length;
const llmRefinements = [
  persona.enrichment?.llmRefinement || null,
  persona.enrichment?.sbtiCards?.llmRefinement || null
].filter(Boolean);
const llmRefinementReady = llmRefinements.every((item) => {
  return item.mode === "llm-gated-refinement"
    && item.sourceFingerprint === currentSourceFingerprint
    && (!item.sourceMessageCount || Number(item.sourceMessageCount) === sourceMessages.length)
    && Array.isArray(item.appliedFields)
    && item.appliedFields.length > 0;
});
const sourceAnchors = new Set((sourceMessages || []).flatMap((message) => {
  const minute = String(message.time || "").slice(0, 16);
  return [message.senderName, message.senderId, message.senderRemark]
    .map((value) => normalizedToken(value || ""))
    .filter(Boolean)
    .map((name) => `${name}|${minute}`);
}));
const missingCardSources = people.filter((person) => {
  const nameKeys = [person.name, person.id].map((value) => normalizedToken(value || "")).filter(Boolean);
  const times = [person.enrichment?.summarySourceTime, person.enrichment?.quoteSourceTime]
    .map((value) => String(value || "").slice(0, 16))
    .filter(Boolean);
  if (!nameKeys.length || !times.length) return true;
  return !times.some((minute) => nameKeys.some((name) => sourceAnchors.has(`${name}|${minute}`)));
});
const profileOutputLeaks = collectProfileDirectOutputStrings()
  .filter((item) => generatedPosterText.includes(item.text) && !sourceMessageText.includes(item.text))
  .map((item) => `${item.file}:${item.text.slice(0, 24)}`);
const profileOutputPolicyReady = persona.profile?.outputPolicy?.allowDirectOutput !== true;
const financeTaxAuditAiContext = /财会|财税|税|审计|审|会计|财务|CPA|注会|AI/i.test([
  persona.groupName,
  groupProfile?.groupType,
  groupProfile?.domain,
  ...uniqueEntityValues
].join(" "));
const financeTaxAuditAiOffTopicPattern = /彩礼|泡妞|小姐姐|好色|单身女性|女的|男的|老婆|越轨|电话号码|刀郎|伍佰|挪威的森林|QQ会员|中国移动手机用户|吃肉|馒头|睡不好|噪音|农村|堵车|古玩字画|海王星|啥颜色|什么颜色|还没起床|国富论|资本论|苦难|流量都跑过去了|冲动的惩罚/i;
const financeTaxAuditAiCuePattern = /AI|ChatGPT|GPT|OpenAI|DeepSeek|Claude|Gemini|豆包|机器人|自动化|智能体|财税|税务|纳税|增值税|退税|申报|财务|会计|审计|注会|CPA|准则|内控|内部控制|风险评估|重大错报|金融资产|套期|发票|报税|所得税|成本核算|财报|企业|报表|数据敏感性/i;
const financeOffTopicCards = financeTaxAuditAiContext
  ? people.filter((person) => {
    const text = `${person.description || ""} ${person.quote || ""} ${person.enrichment?.summarySource || ""} ${person.enrichment?.quoteSource || ""}`;
    return financeTaxAuditAiOffTopicPattern.test(text) && !financeTaxAuditAiCuePattern.test(text);
  })
  : [];

const contentChecks = [
  { ok: people.length > 0 && people.length <= 10, item: "SBTI 成员数为真实 TopN，且不超过 10 人" },
  { ok: sbtiCleaningReady, item: "SBTI 使用成员画像/平衡清洗策略；知识平衡模式必须显式保留 persona 焦点" },
  { ok: groupInRank.length === 0, item: "成员榜不包含群名本身" },
  { ok: people.every((person) => person.name && Number(person.count) > 0), item: "每位成员都有姓名和发言数" },
  { ok: people.every((person) => person.description && person.quote), item: "每张卡都有简介和金句" },
  { ok: badCardText.length === 0, item: "简介/金句无通知、链接、文件名和模板句" },
  { ok: Boolean(groupProfile?.groupType), item: "包含自动群画像，用于适配不同群类型" },
  { ok: uniqueEntities.length >= Math.min(3, Math.max(1, uniqueEntities.length)), item: "群画像包含本群专属实体，避免换群名模板化" },
  { ok: ungroundedUniqueEntities.length === 0, item: `群画像实体必须来自当前 cleaned 消息${ungroundedUniqueEntities.length ? `（未溯源：${ungroundedUniqueEntities.join("、")}）` : ""}` },
  { ok: unEnrichedCards.length === 0, item: "SBTI 卡片经过语义增强，而不是只用规则截断" },
  { ok: sourceFingerprintReady, item: "SBTI 增强结果的来源指纹必须匹配当前 cleaned 消息，禁止复用其他群/其他运行的数据" },
  { ok: llmRefinementReady, item: "如果使用 LLM 精修，精修记录必须来自当前 cleaned 消息并通过白名单门禁" },
  { ok: missingCardSources.length === 0, item: `每张 SBTI 卡片必须锚定当前群原始消息发送者和时间${missingCardSources.length ? `（缺失：${missingCardSources.map((person) => person.name).join("、")}）` : ""}` },
  { ok: leakedDomainTerms.length === 0, item: `SBTI 海报不得出现当前群原文没有的跨群专有词${leakedDomainTerms.length ? `（疑似串群：${leakedDomainTerms.join("、")}）` : ""}` },
  { ok: profileOutputPolicyReady, item: "profile 不能直接输出 SBTI 文案，只能作为识别规则库" },
  { ok: profileOutputLeaks.length === 0, item: `SBTI 海报不得直接泄漏 profiles 中的固定文案${profileOutputLeaks.length ? `（命中：${profileOutputLeaks.slice(0, 3).join("；")}）` : ""}` },
  { ok: financeOffTopicCards.length === 0, item: `财税审计 AI 群的 SBTI 不得高亮离题闲聊金句${financeOffTopicCards.length ? `（命中：${financeOffTopicCards.map((person) => person.name).join("、")}）` : ""}` },
  { ok: repeatedCardText.length === 0, item: "成员卡上方总结和底部金句不重复同一句话" },
  { ok: (persona.topKeywords || []).length >= Math.min(5, Math.max(1, people.length)), item: "关键词足够支撑画像" }
];

const avatarChecks = [
  { ok: html.includes("<img") || html.includes("mark-svg"), item: "真实头像或身份徽章至少一种可显示" },
  { ok: !hasUnsafeAvatarFrame(html), item: "头像和身份徽章没有黑色悼念式边框" },
  { ok: !avatarAssets || coveredAvatars === Number(avatarAssets.total || avatarRecords.length), item: "头像资产都有真实头像或身份徽章方案" },
  { ok: !avatarAssets?.strict || avatarAssets.ok, item: "严格头像模式下所有真实头像通过" }
];

const designChecks = [
  { ok: html.includes("width: 2400px") && html.includes("height: 1440px"), item: "固定 2400x1440 横版画布" },
  { ok: html.includes("headline") && html.includes("insight-text") && html.includes("footer-slogan"), item: "有标题、本期观察和底部收束" },
  { ok: html.includes("card-grid") && cardCount === people.length, item: "成员卡片数量与数据一致" },
  { ok: quoteCount === people.length, item: "每张成员卡都有金句区" },
  { ok: html.includes("rank-1") && html.includes("hero-ribbon"), item: "Top1 有明确主贡献者视觉锚点" },
  { ok: colorCount >= 6 && colorCount <= 60, item: "配色有层级但不过度堆色" },
  { ok: !/输出模式|数据来源|如何使用|placeholder|占位/.test(html), item: "画面不出现制作元信息或占位说明" },
  { ok: !/orb|blob|bokeh/i.test(html), item: "没有通用光斑/泡泡装饰" }
];

const layoutChecks = [
  { ok: html.includes(".headline") && html.includes(".insight-strip") && html.includes(".card-grid") && html.includes("footer"), item: "整张海报按刊头、观察条、卡片网格和底部收束组织" },
  { ok: /\.card-grid\s*\{[\s\S]*grid-template-columns:\s*repeat\(10,\s*1fr\)/m.test(html), item: "成员区采用横版网格版式" },
  { ok: /padding:\s*(30|42)px 56px (24|34)px/.test(html), item: "画布页边距统一，保留呼吸感" },
  { ok: !/position:\s*fixed/.test(html), item: "版式不依赖固定定位硬贴边" },
  { ok: png.ok && png.width === 2400 && png.height === 1440, item: "PNG 尺寸正确" },
  { ok: png.ok && png.bytes > 180000, item: "PNG 不是空白或异常小图" }
];

const review = {
  ok: false,
  requiredScore: minScore,
  generatedAt: new Date().toISOString(),
  files: { persona: personaPath, html: htmlPath, png: pngPath },
  scores: [
    pack("内容正确性", contentChecks),
    pack("头像正确性", avatarChecks),
    pack("设计美观度", designChecks),
    pack("版式验收", layoutChecks)
  ]
};
review.ok = review.scores.every((item) => item.score >= minScore);
review.overallScore = Math.min(...review.scores.map((item) => item.score));
review.reflection = review.ok
  ? "SBTI 海报达到当前验收标准，可以放行。"
  : "存在低于 10 分的项目，必须回到 SBTI 渲染脚本、CSS 或数据提炼流程修正后重新生成。";

if (out) {
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, `${JSON.stringify(review, null, 2)}\n`, "utf8");
}

console.log(JSON.stringify(review, null, 2));
process.exit(review.ok ? 0 : 1);
