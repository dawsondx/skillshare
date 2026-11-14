#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { loadTopicProfile, matchProfileRule, scoreProfileRules } from "./topic-profile.mjs";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function hasArg(name) {
  return process.argv.includes(`--${name}`);
}

function readJson(file, fallback = null) {
  if (!file || !fs.existsSync(file)) return fallback;
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function writeJson(file, data) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, `${JSON.stringify(data, null, 2)}\n`, "utf8");
}

function clean(value) {
  return String(value ?? "").replace(/\uFFFD/g, "").replace(/\s+/g, " ").trim();
}

function short(value, max) {
  const text = clean(value);
  return text.length > max ? `${text.slice(0, Math.max(0, max - 1))}…` : text;
}

function stripNoise(value) {
  return clean(value)
    .replace(/https?:\/\/\S+/gi, "")
    .replace(/\[引用 [^\]]+\]/g, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/\[(图片|表情包|链接|文件|视频|语音)\]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function normalizedToken(value) {
  return clean(value).replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "").toLowerCase();
}

function looksLikeSystemMessage(message, groupName) {
  const sender = normalizedToken(message.senderName || message.senderRemark || message.senderRole);
  const group = normalizedToken(groupName);
  const content = clean(message.content);
  if (group && sender === group) return true;
  if (/^(机器人|bot|robot|系统|通知|system)$/i.test(clean(message.senderName || message.senderRemark || message.senderRole))) return true;
  if (/拍了拍|撤回了一条消息|加入群聊|退出群聊|移出群聊|修改群名|邀请.+加入|被.+移出/.test(content)) return true;
  if (/^\[系统消息\]/.test(content)) return true;
  return false;
}

function looksLikeMediaMessage(message) {
  const type = clean(message.messageType);
  const content = clean(message.content);
  return /图片|动画表情|表情包|视频|文件|语音/.test(type)
    || /^\[(图片|表情包|视频|文件|语音)\]$/.test(content)
    || /\[(图片|表情包|视频|文件|语音)\]/.test(content);
}

function isFinanceTaxAuditAiGroup(groupName) {
  return /财会|财税|税|审计|审|会计|财务|CPA|注会|AI/i.test(clean(groupName));
}

function hasFinanceTaxAuditAiCue(value) {
  const text = stripNoise(value);
  return /AI|ChatGPT|GPT|OpenAI|DeepSeek|Claude|Gemini|豆包|机器人|自动化|智能体|财税|税务|纳税|增值税|退税|申报|财务|会计|审计|注会|CPA|准则|内控|内部控制|风险评估|重大错报|金融资产|套期|发票|报税|所得税|成本核算|换汇成本|财报|企业|报表|数据敏感性|DRG|医保|挂号费|回扣|资产|负债|所有者权益|利润|收入|货币|财富|股东|出资|诉讼|工资|社保/i.test(text);
}

function isFinanceTaxAuditAiOffTopic(value, groupName) {
  if (!isFinanceTaxAuditAiGroup(groupName)) return false;
  const text = stripNoise(value);
  if (!text) return true;
  return !hasFinanceTaxAuditAiCue(text);
}

const stopWords = new Set([
  "这个", "那个", "就是", "还是", "可以", "不是", "没有", "现在", "感觉", "最近", "一下", "一个",
  "什么", "我们", "他们", "今天", "明天", "昨天", "时候", "哈哈", "老师", "大家", "群里", "问题",
  "引用", "图片", "表情包", "表情", "文件", "链接", "拍了拍", "撤回", "聊天记录", "消息",
  "其他消息", "文本消息", "出来了", "出来", "握手", "旺柴", "呲牙", "捂脸", "偷笑", "尴尬", "内容", "真的", "假的", "是不是",
  "大家可以看看", "告诉大家",
  "网盘", "夸克", "夸克网盘", "夸克网盘链接", "百度网盘", "提取码", "腾讯会议", "会议", "会议密码",
  "点击链接", "点击链接直接加入", "直播", "回放", "奸笑", "教程合集", "课程合集", "资料合集",
  "加入会议", "一起学", "哪位同学", "哪位高手", "提前谢啦", "并希望拓展财务方", "借此向各位学习", "法律业务", "面法律业务",
  "title", "des", "desc", "action", "type", "showtype", "messageaction", "soundtype", "messageext", "mediatagname",
  "http", "https", "com", "www", "wiki", "from", "copylink", "the", "and", "for", "you", "with", "that"
]);

const topicProfile = loadTopicProfile(arg("profile", "default"));
const seedKeywords = topicProfile.keywords;
const typeRules = topicProfile.memberTypeRules || [];
const accentPalette = ["#237C6C", "#D65A31", "#365B9D", "#D4A72C", "#7A4E86", "#237C6C", "#D65A31", "#365B9D"];

function countOccurrences(haystack, needle) {
  if (!needle) return 0;
  return (haystack.match(new RegExp(needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi")) || []).length;
}

function makeExcludedTokens(group, people) {
  const tokens = new Set();
  const add = (value) => {
    const text = clean(value);
    const normalized = normalizedToken(text);
    if (normalized && normalized.length >= 2) tokens.add(normalized);
    for (const part of text.split(/[|｜·~～\s（）()【】\[\]、，,]/).filter(Boolean)) {
      const item = normalizedToken(part);
      if (item && item.length >= 2) tokens.add(item);
    }
  };
  add(group);
  for (const person of people) add(person.name);
  return tokens;
}

function isKeywordNoise(value) {
  const text = clean(value);
  if (!text) return true;
  return /夸克|网盘|提取码|腾讯会议|会议密码|点击链接|加入会议|一起学|希望拓展|哪位同学|哪位高手|提前谢啦|借此向各位学习|法律业务|直播|回放|教程合集|课程合集|资料合集|奸笑|捂脸|旺柴|呲牙|偷笑|破涕为笑/i.test(text)
    || /^(链接|文件|图片|视频|语音|会议|哈哈+|笑哭)$/.test(text);
}

function keywords(texts, limit = 8, excludedTokens = new Set()) {
  const all = stripNoise(texts.join(" "));
  const items = [];
  for (const term of seedKeywords) {
    const normalized = normalizedToken(term);
    if (excludedTokens.has(normalized) || isKeywordNoise(term)) continue;
    const count = countOccurrences(all, term);
    if (count > 0) items.push({ term, count });
  }
  const freq = new Map();
  for (const match of all.matchAll(/[\p{Script=Han}]{2,6}|[A-Za-z][A-Za-z0-9.-]{1,24}/gu)) {
    const token = match[0].trim();
    const normalized = normalizedToken(token);
    if (!normalized || excludedTokens.has(normalized) || stopWords.has(token) || stopWords.has(token.toLowerCase()) || isKeywordNoise(token) || /^\d+$/.test(token)) continue;
    if (/^[a-f0-9]{8,}$/i.test(token)) continue;
    freq.set(token, (freq.get(token) || 0) + 1);
  }
  for (const [term, count] of [...freq.entries()].sort((a, b) => b[1] - a[1])) {
    if (!items.some((item) => item.term.toLowerCase() === term.toLowerCase())) items.push({ term, count });
    if (items.length >= limit * 2) break;
  }
  return items.sort((a, b) => b.count - a.count || a.term.localeCompare(b.term, "zh-Hans-CN")).slice(0, limit);
}

function isMeaningfulText(value) {
  const text = stripNoise(value);
  if (text.length < 4) return false;
  if (/^\[[^\]]+\]$/.test(text)) return false;
  if (/^(嗯|啊|哈|66|真的假的)$/.test(text)) return false;
  return true;
}

function looksLikeLowSignalChat(value) {
  const text = stripNoise(value);
  if (!text) return true;
  if (/^(收到|好的|好嘞|可以|是的|对的|嗯嗯|哈哈+|嘿嘿+|牛+|牛波一|辛苦了|谢谢|感谢|早安|晚安|早点睡|1|123|666|ok)$/i.test(text)) return true;
  if (text.length <= 6 && /^[\p{Script=Han}A-Za-z0-9\s]+$/u.test(text)) return true;
  return false;
}

function isKnowledgeDiscussion(message) {
  const text = stripNoise(message.content);
  if (!isMeaningfulText(text) || looksLikeLowSignalChat(text)) return false;
  if (topicProfile.knowledgePattern.test(text)) return true;
  if (/[？?]/.test(text) && text.length >= 12) return true;
  if (text.length >= 32 && /(因为|所以|本质|理解|比如|发现|建议|需要|应该|如何|为什么|怎么|可以|适合|解决|训练|实践|体验|感悟)/.test(text)) return true;
  return false;
}

const reportCleaningModes = new Set(["auto", "balanced", "knowledge", "knowledge-balanced", "persona", "community", "strict"]);

function normalizeCleaningMode(value) {
  const raw = clean(value || "auto").toLowerCase().replace(/_/g, "-").replace(/\s+/g, "-");
  const aliases = new Map([
    ["knowledgeonly", "knowledge"],
    ["knowledge-only", "knowledge"],
    ["knowledgebalanced", "knowledge-balanced"],
    ["knowledge-balance", "knowledge-balanced"],
    ["month", "knowledge-balanced"],
    ["monthly", "knowledge-balanced"],
    ["day", "balanced"],
    ["daily", "balanced"],
    ["week", "balanced"],
    ["weekly", "balanced"]
  ]);
  const mode = aliases.get(raw) || raw;
  return reportCleaningModes.has(mode) ? mode : "auto";
}

function defaultCleaningModeForReport(reportType) {
  const type = clean(reportType).toLowerCase();
  if (/monthly|月/.test(type)) return "knowledge-balanced";
  if (/daily|weekly|日报|周报/.test(type)) return "balanced";
  return "balanced";
}

function explicitPrecleanMode(summary) {
  const mode = clean(summary?.cleaningMode?.effective || summary?.options?.effectiveCleaningMode);
  const requested = clean(summary?.cleaningMode?.requested || summary?.options?.cleaningMode);
  const explicitFocus = Boolean(summary?.contentFocus?.explicit || summary?.options?.contentFocusExplicit);
  if (!mode || mode === "auto") return "";
  if (explicitFocus || (requested && requested !== "auto")) return mode;
  return "";
}

function semanticTagsFor(message) {
  if (Array.isArray(message.contentTags) && message.contentTags.length > 0) return message.contentTags.map(clean).filter(Boolean);
  const text = stripNoise(message.content);
  const tags = new Set();
  if (!text) return ["闲聊噪声"];
  if (isKnowledgeDiscussion(message)) tags.add("知识观点");
  if (/[？?]|请问|求问|有没有|怎么|如何|为什么|哪里|哪种|谁知道|能不能/.test(text) && text.length >= 8) tags.add("问题求助");
  if (/(经验|踩坑|案例|实践|项目|复盘|总结|发现|之前|我自己|我们|实际|落地|试过|体验|感悟)/.test(text) && text.length >= 14) tags.add("经验分享");
  if (/(建议|可以|需要|应该|最好|试试|方案|路径|步骤|行动|落地|解决|关注|优先|拆成|改成)/.test(text) && text.length >= 12) tags.add("行动建议");
  if (/(共识|结论|本质|核心|关键|判断|所以|因此|沉淀|主线|重点|原则|方向)/.test(text) && text.length >= 12) tags.add("共识总结");
  if (/(@|谢谢|感谢|辛苦|欢迎|哈哈|赞|牛|认同|同意|补充|接着|回应|回复|交流|讨论|分享)/.test(text) && text.length >= 8) tags.add("社群互动");
  if (/(我觉得|我认为|我的|我会|感觉|偏好|习惯|风格|脑洞|笑死|哈哈|可能|其实|认真|反思|想法|观点)/.test(text) && text.length >= 10) tags.add("成员风格线索");
  if (looksLikeLowSignalChat(text) && tags.size === 0) tags.add("闲聊噪声");
  if (tags.size === 0) tags.add(text.length >= 18 ? "待判定内容" : "闲聊噪声");
  return [...tags];
}

function hasKnowledgeValue(tags) {
  return tags.some((tag) => ["知识观点", "问题求助", "经验分享", "行动建议", "共识总结"].includes(tag));
}

function shouldDropByCleaningMode(message, tags, mode) {
  if (tags.length === 1 && tags[0] === "闲聊噪声") return true;
  if (mode === "knowledge" || mode === "strict") return !hasKnowledgeValue(tags);
  if (mode === "knowledge-balanced") {
    if (hasKnowledgeValue(tags)) return false;
    const text = stripNoise(message.content);
    return !(tags.includes("成员风格线索") && text.length >= 24 && /(观点|判断|建议|经验|复盘|总结|方法|问题|方案|项目|工具|模型|数据)/.test(text));
  }
  return false;
}

function chooseQuotes(messages, terms, limit = 4) {
  const termList = terms.map((item) => item.term.toLowerCase());
  const candidates = [];
  for (const message of messages) {
    const text = stripNoise(message.content);
    if (!isMeaningfulText(text)) continue;
    if (/转发的聊天记录|腾讯会议|会议密码|点击链接|@所有人|【昵称】|#腾讯会议|夸克|网盘|提取码|教程合集|课程合集|资料合集/.test(text)) continue;
    if (text.length > 180) continue;
    let score = Math.min(text.length, 110);
    for (const term of termList) {
      if (text.toLowerCase().includes(term)) score += 16;
    }
    if (topicProfile.knowledgePattern.test(text)) score += 18;
    if (/^[一二三四五六七八九十]、|^\d+[.、]/.test(text)) score -= 35;
    if (text.length > 88) score -= 18;
    if (clean(message.content).includes("http")) score -= 12;
    if (topicProfile.quoteBoostPattern.test(text)) score += 14;
    candidates.push({ name: clean(message.senderName || "未知成员"), quote: short(text, 54), score, time: clean(message.time) });
  }
  const picked = [];
  const speakerCount = new Map();
  for (const item of candidates
    .sort((a, b) => b.score - a.score)
    .filter((item, index, array) => array.findIndex((other) => other.quote === item.quote) === index)) {
    const count = speakerCount.get(item.name) || 0;
    if (count >= 2) continue;
    picked.push(item);
    speakerCount.set(item.name, count + 1);
    if (picked.length >= limit) break;
  }
  return picked.map(({ name, quote, time }) => ({ name, quote, time }));
}

function pickMemberType(texts, count) {
  const all = stripNoise(texts.join(" "));
  const scored = scoreProfileRules(typeRules, all);
  if (scored[0]?.score > 0) return scored[0].rule;
  if (count <= 1) return { code: "SPARK", name: "闪光补位者", color: "#8B5CF6", emoji: "闪光" };
  return { code: "RADAR", name: "趋势雷达", color: "#1F6F8B", emoji: "雷达" };
}

function topicFromKeywords(topKeywords, messages) {
  const terms = topKeywords.map((item) => item.term).join("、");
  const text = stripNoise(messages.map((message) => message.content).join(" "));
  const matched = matchProfileRule(topicProfile.topicRules, text);
  if (matched?.title && matched?.summary) {
    return {
      title: matched.title,
      summary: matched.summary,
      terms: topKeywords.slice(0, 5).map((item) => item.term)
    };
  }
  return {
    title: terms ? `${topKeywords[0].term}相关讨论` : "今日社群轻量讨论",
    summary: "今天消息量不大，适合整理成一张短报，保留关键观点和参与成员。",
    terms: topKeywords.slice(0, 5).map((item) => item.term)
  };
}

function essenceFromDiscussion(mainTopic, topKeywords, quotes, messages) {
  const keywordText = topKeywords.slice(0, 6).map((item) => item.term).join(" / ");
  const text = stripNoise(messages.map((message) => message.content).join(" "));
  const matched = matchProfileRule(topicProfile.essenceRules, text);
  const essence = [
    {
      title: "讨论主线",
      body: mainTopic.summary || "本期讨论形成了清晰主线，适合沉淀为社群知识卡片。"
    }
  ];

  if (matched?.method) {
    essence.push({
      title: "关键判断",
      body: matched.method
    });
  } else {
    const quote = quotes[0]?.quote;
    essence.push({
      title: "关键判断",
      body: quote ? short(quote, 58) : "把高频观点拆成可复用判断标准，避免只记录热闹。"
    });
  }

  if (matched?.tool) {
    essence.push({
      title: "复盘方向",
      body: matched.tool
    });
  } else {
    essence.push({
      title: "可带走",
      body: `高频词集中在 ${keywordText}，后续可继续追踪这些主题是否沉淀为行动。`
    });
  }

  return essence.slice(0, 3);
}

function formatClock(value) {
  const text = clean(value);
  const match = text.match(/\b(\d{2}:\d{2})/);
  return match ? match[1] : "";
}

function parseTimeValue(value) {
  if (value === undefined || value === null || value === "") return null;
  if (typeof value === "number") {
    if (value > 1e12) return new Date(value);
    if (value > 1e9) return new Date(value * 1000);
    if (value > 20000 && value < 80000) return new Date(Date.UTC(1899, 11, 30) + value * 86400000);
  }
  const text = clean(value);
  if (/^\d{13}$/.test(text)) return new Date(Number(text));
  if (/^\d{10}$/.test(text)) return new Date(Number(text) * 1000);
  const date = new Date(text.replace(/[年/]/g, "-").replace(/月/g, "-").replace(/日/g, "").replace(/\s+/, "T"));
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatDateOnly(date) {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) return "";
  const pad = (value) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function messageDateScope(items) {
  let start = null;
  let end = null;
  for (const message of items || []) {
    const date = parseTimeValue(message.time || message.timeRaw);
    if (!date) continue;
    if (!start || date < start) start = date;
    if (!end || date > end) end = date;
  }
  return {
    startDate: formatDateOnly(start),
    endDate: formatDateOnly(end)
  };
}

function numericValue(...values) {
  for (const value of values) {
    const number = Number(value);
    if (Number.isFinite(number)) return number;
  }
  return 0;
}

function timeline(messages) {
  return messages.slice(0, 6).map((message) => ({
    time: formatClock(message.time),
    name: clean(message.senderName || "未知成员"),
    content: short(stripNoise(message.content) || clean(message.messageType), 34)
  }));
}

const messagesPath = arg("messages");
const membersPath = arg("members");
const precleanSummaryPath = arg("preclean-summary", messagesPath ? path.join(path.dirname(messagesPath), "preclean-summary.json") : "");
const sourceSummaryPath = arg("source-summary", messagesPath ? path.join(path.dirname(messagesPath), "source-summary.json") : "");
const out = arg("out");
const group = arg("group", "群聊");
const date = arg("date", "");
const reportType = arg("report-type", "community-daily");
const periodLabel = arg("period", date);
const limit = Number(arg("limit", "10"));
const excludeMedia = String(arg("exclude-media", "false")).toLowerCase() === "true";
const legacyKnowledgeOnly = String(arg("knowledge-only", "false")).toLowerCase() === "true";
const quoteLimit = reportType === "community-monthly" ? 6 : 4;

if (!messagesPath || !out) {
  console.error("用法：node build-community-daily-data.mjs --messages raw/messages.cleaned.json --out daily-data.json [--members raw/members.cleaned.json] [--preclean-summary raw/preclean-summary.json] [--group 群名] [--date YYYY-MM-DD] [--profile default|model-tree]");
  process.exit(2);
}

const rawMessages = readJson(messagesPath, []);
const precleanSummary = readJson(precleanSummaryPath, null);
const sourceSummary = readJson(sourceSummaryPath, null);
const members = readJson(membersPath, []);
const requestedCleaningMode = normalizeCleaningMode(
  hasArg("cleaning-mode") ? arg("cleaning-mode") : legacyKnowledgeOnly ? "knowledge" : "auto"
);
const effectiveCleaningMode = requestedCleaningMode === "auto"
  ? (explicitPrecleanMode(precleanSummary) || defaultCleaningModeForReport(reportType))
  : requestedCleaningMode;
const filterStats = {
  system: 0,
  media: 0,
  lowSignal: 0,
  domainMismatch: 0,
  modeFiltered: 0
};
const messages = rawMessages.filter((message) => {
  if (looksLikeSystemMessage(message, group)) {
    filterStats.system += 1;
    return false;
  }
  if (excludeMedia && looksLikeMediaMessage(message)) {
    filterStats.media += 1;
    return false;
  }
  if (isKeywordNoise(message.content)) {
    filterStats.lowSignal += 1;
    return false;
  }
  if (isFinanceTaxAuditAiOffTopic(message.content, group)) {
    filterStats.domainMismatch += 1;
    return false;
  }
  if (looksLikeLowSignalChat(message.content)) {
    filterStats.lowSignal += 1;
  }
  const tags = semanticTagsFor(message);
  if (shouldDropByCleaningMode(message, tags, effectiveCleaningMode)) {
    filterStats.modeFiltered += 1;
    return false;
  }
  return true;
});
const grouped = new Map();
for (const message of messages) {
  const name = clean(message.senderName || message.senderRemark || message.senderRole || "未知成员");
  const key = clean(message.senderId) || name;
  if (!grouped.has(key)) {
    grouped.set(key, {
      key,
      id: clean(message.senderId),
      name,
      messages: [],
      avatarPath: clean(message.avatarPath),
      avatarUrl: clean(message.avatarUrl),
      avatarSource: clean(message.avatarSource)
    });
  }
  const person = grouped.get(key);
  person.messages.push(message);
  if (!person.avatarPath && message.avatarPath) person.avatarPath = clean(message.avatarPath);
  if (!person.avatarUrl && message.avatarUrl) person.avatarUrl = clean(message.avatarUrl);
  if (!person.avatarSource && message.avatarSource) person.avatarSource = clean(message.avatarSource);
}

const peopleForExclusion = [...grouped.values()].map((person) => ({ name: person.name }));
const excludedTokens = makeExcludedTokens(group, peopleForExclusion);
const topKeywords = keywords(messages.map((message) => clean(message.content)), 10, excludedTokens);
const quotes = chooseQuotes(messages, topKeywords, quoteLimit);
const memberByKey = new Map();
for (const member of members || []) {
  for (const key of [member.id, member.name, member.remark].map(clean).filter(Boolean)) {
    if (!memberByKey.has(key)) memberByKey.set(key, member);
  }
}

const contributors = [...grouped.values()]
  .sort((a, b) => b.messages.length - a.messages.length || a.name.localeCompare(b.name, "zh-Hans-CN"))
  .slice(0, limit)
  .map((person, index) => {
    const texts = person.messages.map((message) => clean(message.content));
    const type = pickMemberType(texts, person.messages.length);
    const member = memberByKey.get(person.id || person.name) || {};
    const avatarPath = clean(person.avatarPath || member.avatarPath);
    const avatarUrl = clean(person.avatarUrl || member.avatarUrl);
    return {
      rank: index + 1,
      id: person.id,
      name: person.name,
      count: person.messages.length,
      percent: messages.length ? Number(((person.messages.length / messages.length) * 100).toFixed(1)) : 0,
      type,
      accentColor: accentPalette[index % accentPalette.length],
      terms: keywords(texts, 4, excludedTokens),
      quote: chooseQuotes(person.messages, topKeywords, 1)[0]?.quote || short(stripNoise(person.messages[0]?.content), 34),
      avatar: {
        status: avatarPath || avatarUrl ? "ok" : "missing",
        path: avatarPath,
        url: avatarUrl,
        source: clean(person.avatarSource || member.avatarSource),
        visualTraits: avatarPath || avatarUrl ? "使用真实头像作为身份参考。" : `无真实头像，使用${type.name}的几何身份徽章。`
      }
    };
  });

const startTime = messages[0]?.time || "";
const endTime = messages[messages.length - 1]?.time || "";
const textCount = messages.filter((message) => isMeaningfulText(message.content)).length;
const mediaCount = messages.filter((message) => /\[(图片|表情包|视频|文件|语音)\]/.test(clean(message.content)) || /图片|动画表情|文件|视频|语音/.test(clean(message.messageType))).length;
const mainTopic = topicFromKeywords(topKeywords, messages);
const coverHook = matchProfileRule(
  topicProfile.coverHooks,
  `${mainTopic.title} ${mainTopic.summary} ${topKeywords.map((item) => item.term).join(" ")} ${messages.map((message) => stripNoise(message.content)).join(" ")}`
)?.text || "社群高频讨论正在形成可复用线索";
const leadContributor = contributors[0];
const leadKeyword = topKeywords[0];
const essenceSummary = essenceFromDiscussion(mainTopic, topKeywords, quotes, messages);
const rawMessageScope = messageDateScope(rawMessages);
const dataScope = {
  sourceStartDate: clean(sourceSummary?.sourceStartDate || rawMessageScope.startDate || sourceSummary?.startDate),
  sourceEndDate: clean(sourceSummary?.sourceEndDate || rawMessageScope.endDate || sourceSummary?.endDate),
  sourceStartTime: clean(sourceSummary?.sourceStartTime),
  sourceEndTime: clean(sourceSummary?.sourceEndTime),
  selectedStartDate: clean(sourceSummary?.selectedStartDate || sourceSummary?.startDate),
  selectedEndDate: clean(sourceSummary?.selectedEndDate || sourceSummary?.endDate),
  originalChatCount: numericValue(sourceSummary?.sourceTotalRows, sourceSummary?.totalRows, precleanSummary?.sourceMessages, rawMessages.length),
  periodChatCount: numericValue(sourceSummary?.messageCount, precleanSummary?.sourceMessages, rawMessages.length),
  cleanedMessageCount: numericValue(precleanSummary?.keptMessages, rawMessages.length),
  coreEvidenceCount: messages.length,
  skippedByDate: numericValue(sourceSummary?.skippedByDate)
};
const headlineStats = [
  {
    label: "核心证据",
    value: messages.length,
    note: "高价值消息"
  },
  {
    label: "活跃成员",
    value: grouped.size,
    note: "参与发言"
  },
  {
    label: "主力贡献",
    value: leadContributor ? `${leadContributor.percent}%` : "0%",
    note: leadContributor ? short(leadContributor.name, 8) : "暂无"
  },
  {
    label: "头号热词",
    value: leadKeyword ? leadKeyword.count : 0,
    note: leadKeyword ? short(leadKeyword.term, 8) : "暂无"
  }
];

const data = {
  schemaVersion: "1.0.0",
  reportType,
  profile: {
    name: topicProfile.name,
    displayName: topicProfile.displayName || topicProfile.name,
    imagePositioning: topicProfile.imagePositioning,
    visualMotif: topicProfile.visualMotif,
    outputPolicy: topicProfile.outputPolicy || { allowDirectOutput: false }
  },
  groupName: group,
  date,
  periodLabel,
  sourceMessageCount: Number(precleanSummary?.sourceMessages || rawMessages.length),
  precleanedMessageCount: rawMessages.length,
  precleanRemovedMessages: Number(precleanSummary?.removedMessages || 0),
  precleanRemovedByReason: precleanSummary?.removedByReason || {},
  precleanCleaningMode: precleanSummary?.cleaningMode || precleanSummary?.options?.effectiveCleaningMode || null,
  precleanContentFocus: precleanSummary?.contentFocus || precleanSummary?.options?.contentFocus || null,
  precleanTagCounts: precleanSummary?.tagCounts || null,
  precleanFocusCounts: precleanSummary?.focusCounts || null,
  totalMessages: messages.length,
  excludedSystemMessages: filterStats.system,
  excludedMediaMessages: filterStats.media,
  excludedLowSignalMessages: filterStats.lowSignal,
  excludedDomainMismatchMessages: filterStats.domainMismatch,
  excludedByCleaningMode: filterStats.modeFiltered,
  filterMode: {
    excludeMedia,
    knowledgeOnly: legacyKnowledgeOnly || effectiveCleaningMode === "knowledge" || effectiveCleaningMode === "strict",
    cleaningMode: requestedCleaningMode,
    effectiveCleaningMode,
    autoSelected: requestedCleaningMode === "auto",
    contentFocus: precleanSummary?.contentFocus || precleanSummary?.options?.contentFocus || null,
    reportType
  },
  dataScope,
  memberCount: grouped.size,
  textCount,
  mediaCount,
  headlineStats,
  activeWindow: {
    start: startTime,
    end: endTime,
    label: [formatClock(startTime), formatClock(endTime)].filter(Boolean).join(" - ")
  },
  mainTopic,
  coverHook,
  essenceSummary,
  topKeywords,
  goldenQuotes: quotes,
  contributors,
  timeline: timeline(messages),
  outputMode: contributors.some((person) => person.avatar.path || person.avatar.url) ? "html-avatar-linked" : "html-identity-badge"
};

writeJson(out, data);
const avatarOut = path.join(path.dirname(out), "avatar-reference", "daily-avatar-reference.json");
writeJson(avatarOut, contributors.map((person) => ({
  rank: person.rank,
  name: person.name,
  avatarStatus: person.avatar.status,
  avatarPath: person.avatar.path,
  avatarUrl: person.avatar.url,
  avatarSource: person.avatar.source,
  typeCode: person.type.code,
  visualTraits: person.avatar.visualTraits
})));

console.log(JSON.stringify({ ok: true, out, avatarOut, contributors: contributors.length, totalMessages: messages.length }, null, 2));
