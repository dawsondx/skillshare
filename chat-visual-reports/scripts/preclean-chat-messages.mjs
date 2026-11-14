#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { loadTopicProfile } from "./topic-profile.mjs";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function hasArg(name) {
  return process.argv.includes(`--${name}`);
}

function boolArg(name, fallback = true) {
  const value = arg(name, String(fallback));
  return !/^(false|0|no|off)$/i.test(String(value));
}

function readJson(file, fallback = null) {
  if (!file || !fs.existsSync(file)) return fallback;
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function writeJson(file, data) {
  if (!file) return;
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, `${JSON.stringify(data, null, 2)}\n`, "utf8");
}

function clean(value) {
  return String(value ?? "")
    .replace(/\uFEFF/g, "")
    .replace(/\uFFFD/g, "")
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, "")
    .replace(/[\u200B-\u200F\u202A-\u202E\u2060]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function compactWhitespace(value) {
  return clean(value).replace(/[　]+/g, " ").replace(/\s+/g, " ").trim();
}

function normalizedToken(value) {
  return clean(value).replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "").toLowerCase();
}

function stripQuotedArtifacts(value) {
  return clean(value)
    .replace(/\s*\[引用 [^\]]+\]\]?/g, " ")
    .replace(/\s*\[转发[^\]]*\]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function normalizeContent(value) {
  return compactWhitespace(value)
    .replace(/https?:\/\/\S+/gi, "[链接]")
    .replace(/www\.\S+/gi, "[链接]")
    .replace(/<[^>]{1,120}>/g, " ")
    .replace(/\[(图片|表情包|视频|文件|语音|链接|动画表情)\]/g, " ")
    .replace(/\s*\[引用 [^\]]+\]\]?/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function signalText(value) {
  return normalizeContent(value)
    .replace(/\[[^\]]{1,12}\]/g, " ")
    .replace(/@\S+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function truncateContent(value, maxLength) {
  const text = compactWhitespace(value);
  if (!maxLength || text.length <= maxLength) return { text, truncated: false };
  const headLength = Math.max(80, Math.floor(maxLength * 0.72));
  const tailLength = Math.max(40, maxLength - headLength - 8);
  return {
    text: `${text.slice(0, headLength)} …… ${text.slice(-tailLength)}`,
    truncated: true
  };
}

function looksLikeSystemMessage(message, groupName) {
  const sender = normalizedToken(message.senderName || message.senderRemark || message.senderRole);
  const group = normalizedToken(groupName);
  const content = clean(message.content);
  const type = clean(message.messageType);
  if (group && sender === group) return true;
  if (/系统消息|群通知|群公告/.test(type)) return true;
  if (/拍了拍|撤回了一条消息|加入群聊|退出群聊|移出群聊|修改群名|修改群聊名称|邀请.+加入|被.+移出|已通过朋友验证|开启了朋友验证|群公告/.test(content)) return true;
  if (/^\[系统消息\]/.test(content)) return true;
  return false;
}

function looksLikeMediaMessage(message) {
  const type = clean(message.messageType);
  const content = clean(message.content);
  const withoutQuote = stripQuotedArtifacts(content);
  const withoutMedia = withoutQuote
    .replace(/\[(图片|表情包|视频|文件|语音|链接|动画表情)(：[^\]]*)?\]/g, " ")
    .replace(/https?:\/\/\S+/gi, " ")
    .trim();
  const mediaType = /图片|动画表情|表情包|视频|文件|语音|位置|名片/.test(type);
  const mediaPlaceholder = /^\[(图片|表情包|视频|文件|语音|链接|动画表情)(：[^\]]*)?\]$/.test(content);
  return mediaPlaceholder || (mediaType && !withoutMedia);
}

function looksLikeForwardArtifact(message) {
  const text = clean(message.content);
  const type = clean(message.messageType);
  if (/转发的聊天记录|合并转发|聊天记录/.test(type)) return true;
  if (/^\[转发的聊天记录\]/.test(text)) return true;
  if (/^群聊的聊天记录(?:\[引用|\s|$)/.test(text)) return true;
  if (/聊天记录 .+?:/.test(text) && text.length > 160) return true;
  return false;
}

function numberedListCount(value) {
  const text = clean(value);
  const matches = text.match(/(?:^|\s)(?:\d{1,3}|[一二三四五六七八九十]{1,3})[.、)]\s*/g);
  return matches ? matches.length : 0;
}

function looksLikeLongChain(message) {
  const text = clean(message.content);
  if (!text) return false;
  const count = numberedListCount(text);
  if (/^#?接龙(?:\s|[:：]|$)|群接龙|参与接龙|报名接龙/.test(text)) return true;
  if (count >= 8 && text.length > 120) return true;
  if (count >= 5 && /报名|打卡|名单|接龙|付款|统计/.test(text)) return true;
  return false;
}

const lowSignalReplies = /^(收到|好的|好嘞|可以|是的|对的|嗯|嗯嗯|啊|哦|噢|哈|哈哈+|嘿嘿+|牛+|强|赞|辛苦了|谢谢|感谢|早安|午安|晚安|ok|OK|1|11|111|123|666|6|有|没有|不是|对|不对|行|好|在|来了|已阅|了解|同意|确实|没错|可以的)$/i;
const lowSignalSocial = /(群聊的聊天记录|扫二维码|二维码|付款|收款|哪里付|哪里付款|怎么付|已报名|坐等|好久没看到|看到.+身影|这里[，,。\s]*扫|发一下链接|链接发一下|拉我|进群|加群|报个名|接一下|收到请回复)/;
const topicProfile = loadTopicProfile(arg("profile", "default"));
const knowledgePattern = topicProfile.knowledgePattern;

const cleaningModes = new Set(["auto", "balanced", "knowledge", "knowledge-balanced", "persona", "community", "strict"]);

function normalizeCleaningMode(value) {
  const raw = clean(value || "auto").toLowerCase().replace(/_/g, "-").replace(/\s+/g, "-");
  const aliases = new Map([
    ["knowledgeonly", "knowledge"],
    ["knowledge-only", "knowledge"],
    ["knowledgebalanced", "knowledge-balanced"],
    ["knowledge-balance", "knowledge-balanced"],
    ["monthly", "knowledge-balanced"],
    ["sbti", "persona"],
    ["member", "persona"],
    ["members", "persona"],
    ["daily", "balanced"],
    ["weekly", "balanced"],
    ["report", "balanced"]
  ]);
  const mode = aliases.get(raw) || raw;
  return cleaningModes.has(mode) ? mode : "auto";
}

function inferAutoCleaningMode(reportType) {
  const type = clean(reportType).toLowerCase();
  if (/sbti|persona|member|画像|成员/.test(type)) return "persona";
  if (/monthly|month|月报|月度/.test(type)) return "knowledge-balanced";
  if (/daily|weekly|日报|周报|week|day/.test(type)) return "balanced";
  return "balanced";
}

const focusProfiles = {
  balanced: {
    label: "综合呈现",
    minScore: 0.7,
    weights: {
      知识观点: 1.2,
      问题求助: 1.05,
      经验分享: 1.15,
      行动建议: 1.1,
      共识总结: 1.15,
      社群互动: 0.95,
      成员风格线索: 0.95,
      待判定内容: 0.45
    }
  },
  persona: {
    label: "成员风格",
    minScore: 1,
    weights: {
      成员风格线索: 2.4,
      经验分享: 1.45,
      问题求助: 1.25,
      知识观点: 1.15,
      社群互动: 1.1,
      行动建议: 1,
      共识总结: 0.95,
      待判定内容: 0.35
    }
  },
  knowledge: {
    label: "知识精华",
    minScore: 1,
    weights: {
      知识观点: 2.4,
      问题求助: 1.65,
      经验分享: 1.8,
      行动建议: 1.55,
      共识总结: 1.7,
      成员风格线索: 0.45,
      社群互动: 0.3,
      待判定内容: 0.25
    }
  },
  community: {
    label: "社群氛围",
    minScore: 1,
    weights: {
      社群互动: 2.2,
      成员风格线索: 1.45,
      共识总结: 1.25,
      经验分享: 1.1,
      问题求助: 1,
      行动建议: 0.9,
      知识观点: 0.75,
      待判定内容: 0.35
    }
  },
  action: {
    label: "行动复盘",
    minScore: 1,
    weights: {
      行动建议: 2.35,
      共识总结: 1.75,
      经验分享: 1.45,
      问题求助: 1.25,
      知识观点: 1.2,
      成员风格线索: 0.55,
      社群互动: 0.45,
      待判定内容: 0.25
    }
  }
};

function normalizeFocusToken(value) {
  const raw = clean(value).toLowerCase().replace(/[_\s-]+/g, "");
  const aliases = new Map([
    ["综合", "balanced"],
    ["综合呈现", "balanced"],
    ["平衡", "balanced"],
    ["balanced", "balanced"],
    ["balance", "balanced"],
    ["成员", "persona"],
    ["成员风格", "persona"],
    ["个人风格", "persona"],
    ["画像", "persona"],
    ["persona", "persona"],
    ["person", "persona"],
    ["member", "persona"],
    ["知识", "knowledge"],
    ["知识精华", "knowledge"],
    ["知识讨论", "knowledge"],
    ["方法论", "knowledge"],
    ["knowledge", "knowledge"],
    ["社群", "community"],
    ["社群氛围", "community"],
    ["氛围", "community"],
    ["社群能量", "community"],
    ["community", "community"],
    ["行动", "action"],
    ["行动复盘", "action"],
    ["下一步", "action"],
    ["待办", "action"],
    ["action", "action"]
  ]);
  return aliases.get(raw) || (focusProfiles[raw] ? raw : "");
}

function defaultFocusForMode(mode, reportType) {
  if (mode === "persona") return ["persona"];
  if (mode === "community") return ["community"];
  if (mode === "knowledge" || mode === "strict") return ["knowledge"];
  if (mode === "knowledge-balanced") return ["knowledge", "action"];
  const type = clean(reportType).toLowerCase();
  if (/sbti|persona|member|画像|成员/.test(type)) return ["persona", "community"];
  return ["balanced"];
}

function parseFocusList(value, fallback) {
  const raw = clean(value);
  const tokens = raw
    ? raw.split(/[,+，、/|；;\s]+/).map(normalizeFocusToken).filter(Boolean)
    : fallback;
  const unique = [];
  for (const token of tokens) {
    if (!unique.includes(token)) unique.push(token);
  }
  return unique.length > 0 ? unique.slice(0, 4) : ["balanced"];
}

function inferCleaningModeForFocus(focusList, defaultMode) {
  if (!focusList.length) return defaultMode;
  const hasPersona = focusList.includes("persona");
  const hasCommunity = focusList.includes("community");
  const hasKnowledge = focusList.includes("knowledge");
  const hasAction = focusList.includes("action");
  if (hasPersona && !hasKnowledge && !hasAction) return "persona";
  if (hasCommunity && !hasKnowledge && !hasAction) return "community";
  if ((hasKnowledge || hasAction) && !hasPersona && !hasCommunity) {
    return defaultMode === "balanced" ? "knowledge-balanced" : defaultMode;
  }
  return "balanced";
}

function focusConfigFor(focusList, explicit) {
  const weights = {};
  let minScore = explicit ? 1 : 0;
  for (const focus of focusList) {
    const profile = focusProfiles[focus] || focusProfiles.balanced;
    minScore = Math.max(minScore, profile.minScore || 0);
    for (const [tag, weight] of Object.entries(profile.weights)) {
      weights[tag] = (weights[tag] || 0) + weight;
    }
  }
  return {
    requested: explicit ? focusList : [],
    effective: focusList,
    labels: focusList.map((focus) => focusProfiles[focus]?.label || focus),
    explicit,
    minScore,
    weights
  };
}

function scoreFocus(tags, focusConfig) {
  const matched = [];
  let score = 0;
  for (const tag of tags) {
    const weight = Number(focusConfig.weights[tag] || 0);
    if (weight > 0) {
      matched.push(tag);
      score += weight;
    }
  }
  return {
    score: Number(score.toFixed(2)),
    matched,
    primary: matched[0] || ""
  };
}

function shouldDropByFocus(tags, focusConfig) {
  if (!focusConfig.explicit) return false;
  const focus = scoreFocus(tags, focusConfig);
  return focus.score < focusConfig.minScore;
}

function looksLikeLowSignal(message) {
  const text = signalText(message.content);
  if (!text) return true;
  if (lowSignalReplies.test(text)) return true;
  if (lowSignalSocial.test(text) && !knowledgePattern.test(text)) return true;
  if (/^\d+$/.test(text)) return true;
  if (/^[A-Z0-9-]{10,}$/i.test(text) && !/[\p{Script=Han}]/u.test(text)) return true;
  if (/^\[链接\]$/.test(text)) return true;
  if (!/[\p{Script=Han}A-Za-z0-9]/u.test(text)) return true;
  if (text.length <= 2) return true;
  if (text.length <= 6 && !/[？?]/.test(text) && !knowledgePattern.test(text)) return true;
  if (/^@\S+\s*$/.test(text)) return true;
  return false;
}

function isKnowledgeDiscussion(message) {
  const text = signalText(message.content);
  if (looksLikeLowSignal(message)) return false;
  if (knowledgePattern.test(text)) return true;
  if (/[？?]/.test(text) && text.length >= 10) return true;
  if (text.length >= 28 && /(因为|所以|本质|理解|比如|发现|建议|需要|应该|如何|为什么|怎么|可以|适合|解决|训练|实践|体验|感悟|判断|关键|核心|路径|结构)/.test(text)) return true;
  return false;
}

function semanticTagsFor(message) {
  const text = signalText(message.content);
  const tags = new Set();
  if (!text) {
    tags.add("闲聊噪声");
    return [...tags];
  }
  const knowledge = isKnowledgeDiscussion(message);
  if (knowledge) tags.add("知识观点");
  if (/[？?]|请问|求问|有没有|怎么|如何|为什么|哪里|哪种|谁知道|能不能/.test(text) && text.length >= 8) tags.add("问题求助");
  if (/(经验|踩坑|案例|实践|项目|复盘|总结|发现|之前|我自己|我们|实际|落地|试过|体验|感悟)/.test(text) && text.length >= 14) tags.add("经验分享");
  if (/(建议|可以|需要|应该|最好|试试|方案|路径|步骤|行动|落地|解决|关注|优先|拆成|改成)/.test(text) && text.length >= 12) tags.add("行动建议");
  if (/(共识|结论|本质|核心|关键|判断|所以|因此|沉淀|主线|重点|原则|方向)/.test(text) && text.length >= 12) tags.add("共识总结");
  if (/(@|谢谢|感谢|辛苦|欢迎|哈哈|赞|牛|认同|同意|补充|接着|回应|回复|交流|讨论|分享)/.test(text) && text.length >= 8) tags.add("社群互动");
  if (/(我觉得|我认为|我的|我会|感觉|偏好|习惯|风格|脑洞|笑死|哈哈|可能|其实|认真|反思|想法|观点)/.test(text) && text.length >= 10) tags.add("成员风格线索");
  if (looksLikeLowSignal(message) && tags.size === 0) tags.add("闲聊噪声");
  if (tags.size === 0) tags.add(text.length >= 18 ? "待判定内容" : "闲聊噪声");
  return [...tags];
}

function primaryTag(tags) {
  const priority = ["知识观点", "问题求助", "经验分享", "行动建议", "共识总结", "成员风格线索", "社群互动", "待判定内容", "闲聊噪声"];
  return priority.find((tag) => tags.includes(tag)) || tags[0] || "待判定内容";
}

function incrementTagCounts(counts, tags) {
  for (const tag of tags) counts[tag] = (counts[tag] || 0) + 1;
}

function hasKnowledgeValue(tags) {
  return tags.some((tag) => ["知识观点", "问题求助", "经验分享", "行动建议", "共识总结"].includes(tag));
}

function keepLowSignalForMode(message, tags, mode) {
  const text = signalText(message.content);
  if (lowSignalReplies.test(text)) return false;
  if (mode === "knowledge" || mode === "strict") return false;
  if (hasKnowledgeValue(tags)) return true;
  if ((mode === "persona" || mode === "community" || mode === "balanced") && tags.some((tag) => ["成员风格线索", "社群互动"].includes(tag)) && text.length >= 12) return true;
  return false;
}

function shouldDropByCleaningMode(message, tags, mode) {
  if (tags.length === 1 && tags[0] === "闲聊噪声") return true;
  if (mode === "knowledge" || mode === "strict") return !hasKnowledgeValue(tags);
  if (mode === "knowledge-balanced") {
    if (hasKnowledgeValue(tags)) return false;
    const text = signalText(message.content);
    return !(tags.includes("成员风格线索") && text.length >= 24 && /(观点|判断|建议|经验|复盘|总结|方法|问题|方案|项目|工具|模型|数据)/.test(text));
  }
  return false;
}

function duplicateKey(message) {
  const text = signalText(message.content)
    .replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "")
    .toLowerCase();
  if (text.length < 8) return "";
  return text.slice(0, 500);
}

function messageKeys(message) {
  return [
    clean(message.senderId),
    clean(message.senderName),
    clean(message.senderRemark)
  ].filter(Boolean);
}

function compactMessage(message, content, tags = [], focus = null) {
  const out = {};
  for (const key of [
    "row",
    "sequence",
    "time",
    "timeRaw",
    "senderName",
    "senderId",
    "senderRemark",
    "senderRole",
    "messageType",
    "avatarText",
    "avatarPath",
    "avatarUrl",
    "avatarSource",
    "avatarKey"
  ]) {
    if (message[key] !== undefined) out[key] = typeof message[key] === "string" ? clean(message[key]) : message[key];
  }
  out.content = content;
  out.contentTags = tags;
  out.contentCategory = primaryTag(tags);
  if (focus) out.contentFocus = focus;
  return out;
}

function compactMember(member, rawCounts, cleanedCounts) {
  const out = {};
  for (const key of ["id", "name", "remark", "role", "avatarPath", "avatarUrl", "avatarSource"]) {
    if (member[key] !== undefined) out[key] = typeof member[key] === "string" ? clean(member[key]) : member[key];
  }
  const keys = [
    clean(member.id),
    clean(member.name),
    clean(member.remark)
  ].filter(Boolean);
  let rawMessageCount = 0;
  let cleanedMessageCount = 0;
  for (const key of keys) {
    rawMessageCount = Math.max(rawMessageCount, rawCounts.get(key) || 0);
    cleanedMessageCount = Math.max(cleanedMessageCount, cleanedCounts.get(key) || 0);
  }
  out.messageCount = Number(member.messageCount || rawMessageCount || 0);
  out.cleanedMessageCount = cleanedMessageCount;
  return out;
}

function incrementCounts(map, message) {
  for (const key of messageKeys(message)) map.set(key, (map.get(key) || 0) + 1);
}

function addSample(samples, reason, message) {
  if (!samples[reason]) samples[reason] = [];
  if (samples[reason].length >= 5) return;
  samples[reason].push({
    time: clean(message.time),
    senderName: clean(message.senderName || message.senderRemark || "未知成员"),
    content: clean(message.content).slice(0, 80)
  });
}

const messagesPath = arg("messages");
const membersPath = arg("members");
const outMessages = arg("out-messages", messagesPath ? path.join(path.dirname(messagesPath), "messages.cleaned.json") : "");
const outMembers = arg("out-members", membersPath ? path.join(path.dirname(membersPath), "members.cleaned.json") : "");
const summaryPath = arg("summary", messagesPath ? path.join(path.dirname(messagesPath), "preclean-summary.json") : "");
const group = arg("group", "群聊");
const excludeMedia = boolArg("exclude-media", true);
const dropLowSignal = boolArg("drop-low-signal", true);
const dedupe = boolArg("dedupe", true);
const dropChain = boolArg("drop-chain", true);
const legacyKnowledgeOnly = boolArg("knowledge-only", false);
const keepAllMembers = boolArg("keep-all-members", true);
const maxContentLength = Number(arg("max-content-length", "600"));
const reportType = arg("report-type", arg("task", ""));
const requestedCleaningMode = normalizeCleaningMode(
  hasArg("cleaning-mode") ? arg("cleaning-mode") : legacyKnowledgeOnly ? "knowledge" : "auto"
);
const focusExplicit = hasArg("focus") || hasArg("content-focus");
const defaultCleaningMode = inferAutoCleaningMode(reportType);
const defaultFocus = defaultFocusForMode(requestedCleaningMode === "auto" ? defaultCleaningMode : requestedCleaningMode, reportType);
const focusList = parseFocusList(arg("focus", arg("content-focus", "")), defaultFocus);
const effectiveCleaningMode = requestedCleaningMode === "auto"
  ? (focusExplicit ? inferCleaningModeForFocus(focusList, defaultCleaningMode) : defaultCleaningMode)
  : requestedCleaningMode;
const contentFocus = focusConfigFor(focusList, focusExplicit);
const knowledgeOnly = legacyKnowledgeOnly || effectiveCleaningMode === "knowledge" || effectiveCleaningMode === "strict";

if (!messagesPath || !outMessages) {
  console.error("用法：node preclean-chat-messages.mjs --messages raw/messages.json --members raw/members.json --out-messages raw/messages.cleaned.json --out-members raw/members.cleaned.json --summary raw/preclean-summary.json [--group 群名] [--cleaning-mode auto|balanced|knowledge|knowledge-balanced|persona|community|strict] [--focus balanced|persona|knowledge|community|action] [--knowledge-only true] [--profile default|model-tree]");
  process.exit(2);
}

const sourceMessages = readJson(messagesPath, []);
const sourceMembers = readJson(membersPath, []);
if (!Array.isArray(sourceMessages)) {
  console.error(`消息文件不是数组：${messagesPath}`);
  process.exit(2);
}

const removed = {
  empty: 0,
  system: 0,
  media: 0,
  longChain: 0,
  forwardArtifact: 0,
  lowSignal: 0,
  nonKnowledge: 0,
  focusMismatch: 0,
  duplicate: 0
};
const samples = {};
const seen = new Set();
const rawCounts = new Map();
const cleanedCounts = new Map();
const cleanedMessages = [];
const sourceTagCounts = {};
const keptTagCounts = {};
const sourceFocusCounts = {};
const keptFocusCounts = {};
let truncated = 0;

for (const message of sourceMessages) incrementCounts(rawCounts, message);

for (const message of sourceMessages) {
  const rawContent = clean(message.content);
  if (!rawContent) {
    removed.empty += 1;
    addSample(samples, "empty", message);
    continue;
  }
  if (looksLikeSystemMessage(message, group)) {
    removed.system += 1;
    addSample(samples, "system", message);
    continue;
  }
  if (excludeMedia && looksLikeMediaMessage(message)) {
    removed.media += 1;
    addSample(samples, "media", message);
    continue;
  }
  if (dropChain && looksLikeLongChain(message)) {
    removed.longChain += 1;
    addSample(samples, "longChain", message);
    continue;
  }
  if (looksLikeForwardArtifact(message)) {
    removed.forwardArtifact += 1;
    addSample(samples, "forwardArtifact", message);
    continue;
  }
  const normalized = normalizeContent(rawContent);
  const candidate = { ...message, content: normalized || rawContent };
  const tags = semanticTagsFor(candidate);
  const focus = scoreFocus(tags, contentFocus);
  incrementTagCounts(sourceTagCounts, tags);
  incrementTagCounts(sourceFocusCounts, focus.matched.length ? focus.matched : ["未命中"]);
  if (dropLowSignal && looksLikeLowSignal(candidate) && !keepLowSignalForMode(candidate, tags, effectiveCleaningMode)) {
    removed.lowSignal += 1;
    addSample(samples, "lowSignal", message);
    continue;
  }
  if (shouldDropByCleaningMode(candidate, tags, effectiveCleaningMode)) {
    removed.nonKnowledge += 1;
    addSample(samples, "nonKnowledge", message);
    continue;
  }
  if (shouldDropByFocus(tags, contentFocus)) {
    removed.focusMismatch += 1;
    addSample(samples, "focusMismatch", message);
    continue;
  }
  const key = dedupe ? duplicateKey(candidate) : "";
  if (key && seen.has(key)) {
    removed.duplicate += 1;
    addSample(samples, "duplicate", message);
    continue;
  }
  if (key) seen.add(key);
  const clipped = truncateContent(normalized || rawContent, maxContentLength);
  if (clipped.truncated) truncated += 1;
  const item = compactMessage(message, clipped.text, tags, focus);
  cleanedMessages.push(item);
  incrementTagCounts(keptTagCounts, tags);
  incrementTagCounts(keptFocusCounts, focus.matched.length ? focus.matched : ["未命中"]);
  incrementCounts(cleanedCounts, item);
}

const cleanedMembers = Array.isArray(sourceMembers)
  ? sourceMembers
      .map((member) => compactMember(member, rawCounts, cleanedCounts))
      .filter((member) => {
        if (keepAllMembers) return true;
        return Number(member.cleanedMessageCount || 0) > 0 || Boolean(member.avatarPath || member.avatarUrl);
      })
  : [];

const messageAvatarBefore = sourceMessages.filter((message) => clean(message.avatarPath || message.avatarUrl)).length;
const messageAvatarAfter = cleanedMessages.filter((message) => clean(message.avatarPath || message.avatarUrl)).length;
const memberAvatarBefore = Array.isArray(sourceMembers)
  ? sourceMembers.filter((member) => clean(member.avatarPath || member.avatarUrl)).length
  : 0;
const memberAvatarAfter = cleanedMembers.filter((member) => clean(member.avatarPath || member.avatarUrl)).length;
const removedTotal = Object.values(removed).reduce((sum, count) => sum + count, 0);

const summary = {
  ok: true,
  schemaVersion: "1.0.0",
  group,
  sourceMessages: sourceMessages.length,
  keptMessages: cleanedMessages.length,
  removedMessages: removedTotal,
  removedByReason: removed,
  truncatedMessages: truncated,
  sourceMembers: Array.isArray(sourceMembers) ? sourceMembers.length : 0,
  keptMembers: cleanedMembers.length,
  avatarCounts: {
    messageBefore: messageAvatarBefore,
    messageAfter: messageAvatarAfter,
    memberBefore: memberAvatarBefore,
    memberAfter: memberAvatarAfter
  },
  cleaningMode: {
    requested: requestedCleaningMode,
    effective: effectiveCleaningMode,
    autoSelected: requestedCleaningMode === "auto",
    reportType,
    legacyKnowledgeOnly
  },
  contentFocus: {
    requested: contentFocus.requested,
    effective: contentFocus.effective,
    labels: contentFocus.labels,
    explicit: contentFocus.explicit,
    minScore: contentFocus.minScore
  },
  tagCounts: {
    source: sourceTagCounts,
    kept: keptTagCounts
  },
  focusCounts: {
    source: sourceFocusCounts,
    kept: keptFocusCounts
  },
  options: {
    profile: topicProfile.name,
    excludeMedia,
    dropLowSignal,
    dedupe,
    dropChain,
    knowledgeOnly,
    cleaningMode: requestedCleaningMode,
    effectiveCleaningMode,
    contentFocus: contentFocus.effective,
    contentFocusExplicit: contentFocus.explicit,
    reportType,
    keepAllMembers,
    maxContentLength
  },
  outputs: {
    messages: path.normalize(outMessages),
    members: outMembers ? path.normalize(outMembers) : "",
    summary: summaryPath ? path.normalize(summaryPath) : ""
  },
  sampleRemoved: samples,
  createdAt: new Date().toISOString()
};

writeJson(outMessages, cleanedMessages);
if (outMembers) writeJson(outMembers, cleanedMembers);
if (summaryPath) writeJson(summaryPath, summary);

console.log(JSON.stringify({
  ok: true,
  outMessages,
  outMembers,
  summary: summaryPath,
  sourceMessages: sourceMessages.length,
  keptMessages: cleanedMessages.length,
  removedByReason: removed,
  truncatedMessages: truncated,
  avatarCounts: summary.avatarCounts,
  cleaningMode: summary.cleaningMode,
  contentFocus: summary.contentFocus,
  tagCounts: summary.tagCounts
}, null, 2));
