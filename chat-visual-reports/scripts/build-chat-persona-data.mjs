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
  return String(value ?? "").replace(/\s+/g, " ").replace(/\uFFFD/g, "").trim();
}

function short(value, max) {
  const text = clean(value);
  return text.length > max ? `${text.slice(0, Math.max(0, max - 1))}…` : text;
}

function isMeaningfulText(value) {
  const text = clean(value);
  if (text.length < 2) return false;
  if (/^\[[^\]]+\]$/.test(text)) return false;
  if (/^https?:\/\//i.test(text)) return false;
  if (/转发的聊天记录|撤回了一条消息/.test(text)) return false;
  return true;
}

const stopWords = new Set([
  "这个", "那个", "就是", "还是", "可以", "不是", "没有", "现在", "感觉", "最近", "一下", "一个",
  "什么", "我们", "他们", "今天", "明天", "昨天", "时候", "哈哈", "老师", "大家", "群里", "问题",
  "所有人", "直播", "回放", "会议", "引用", "图片", "表情包", "表情", "文件", "链接", "拍了拍", "撤回", "聊天记录", "消息",
  "其他消息", "出来了", "出来", "握手", "旺柴", "强", "憨笑", "呲牙", "捂脸", "偷笑", "尴尬", "内容", "大家可以看看", "告诉大家",
  "网盘", "夸克", "夸克网盘", "夸克网盘链接", "百度网盘", "提取码", "腾讯会议", "会议密码", "点击链接", "点击链接直接加入",
  "奸笑", "教程合集", "课程合集", "资料合集", "加入会议", "一起学", "哪位同学", "哪位高手", "提前谢啦", "并希望拓展财务方",
  "随便", "友们", "朋友们", "看看", "这个就相当于", "一个没屏的台", "机吗", "的作品",
  "title", "des", "desc", "action", "type", "showtype", "messageaction", "soundtype", "messageext", "mediatagname",
  "http", "https", "com", "www", "the", "and", "for", "you", "with", "from", "this", "that"
]);

const topicProfile = loadTopicProfile(arg("profile", "default"));
const seedKeywords = topicProfile.keywords;

function countOccurrences(haystack, needle) {
  if (!needle) return 0;
  return (haystack.match(new RegExp(needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi")) || []).length;
}

function normalizedToken(value) {
  return clean(value).replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "").toLowerCase();
}

function isNoiseKeyword(value) {
  const text = clean(value).toLowerCase();
  return /z-library|z-lib|1lib|lib\.sk|\.sk\b|\.pdf\b|\.epub\b|\.zip\b|\.docx?\b|\.xlsx?\b|\bpdf\b|\bepub\b|\bzip\b|腾讯会议|会议密码|点击链接|加入会议|一起学|希望拓展|哪位同学|哪位高手|提前谢啦|夸克|网盘|提取码|教程合集|课程合集|资料合集|直播|回放|所有人/.test(text);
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

function isFinanceTaxAuditAiGroup(groupName) {
  return /财会|财税|税|审计|审|会计|财务|CPA|注会|AI/i.test(clean(groupName));
}

function hasFinanceTaxAuditAiCue(value) {
  const text = clean(value);
  return /AI|ChatGPT|GPT|OpenAI|DeepSeek|Claude|Gemini|豆包|机器人|自动化|智能体|财税|税务|纳税|增值税|退税|申报|财务|会计|审计|注会|CPA|准则|内控|内部控制|风险评估|重大错报|金融资产|套期|发票|报税|所得税|成本核算|换汇成本|财报|企业|报表|数据敏感性|DRG|资产|负债|所有者权益|利润|收入|货币|财富/i.test(text);
}

function isFinanceTaxAuditAiOffTopic(value) {
  const text = clean(value);
  if (!text) return true;
  if (hasFinanceTaxAuditAiCue(text)) return false;
  return true;
}

const personaCleaningModes = new Set(["auto", "balanced", "knowledge", "knowledge-balanced", "persona", "community", "strict"]);

function normalizeCleaningMode(value) {
  const raw = clean(value || "auto").toLowerCase().replace(/_/g, "-").replace(/\s+/g, "-");
  const aliases = new Map([
    ["knowledgeonly", "knowledge"],
    ["knowledge-only", "knowledge"],
    ["knowledgebalanced", "knowledge-balanced"],
    ["knowledge-balance", "knowledge-balanced"],
    ["sbti", "persona"],
    ["member", "persona"],
    ["members", "persona"]
  ]);
  const mode = aliases.get(raw) || raw;
  return personaCleaningModes.has(mode) ? mode : "auto";
}

function explicitPrecleanMode(summary) {
  const mode = clean(summary?.cleaningMode?.effective || summary?.options?.effectiveCleaningMode);
  const requested = clean(summary?.cleaningMode?.requested || summary?.options?.cleaningMode);
  const explicitFocus = Boolean(summary?.contentFocus?.explicit || summary?.options?.contentFocusExplicit);
  if (!mode || mode === "auto") return "";
  if (explicitFocus || (requested && requested !== "auto")) return mode;
  return "";
}

function tagsFor(message) {
  if (Array.isArray(message.contentTags) && message.contentTags.length > 0) return message.contentTags.map(clean).filter(Boolean);
  const text = clean(message.content);
  const tags = new Set();
  if (/(知识|观点|建议|应该|需要|解决|方法|工具|模型|数据|案例|实践|复盘|总结|为什么|如何|怎么|项目|经验)/.test(text)) tags.add("知识观点");
  if (/[？?]|请问|求问|有没有|怎么|如何|为什么/.test(text)) tags.add("问题求助");
  if (/(我觉得|我认为|我的|我会|感觉|习惯|风格|脑洞|可能|其实|想法|观点)/.test(text) && text.length >= 10) tags.add("成员风格线索");
  if (/(@|谢谢|感谢|辛苦|欢迎|哈哈|赞|牛|补充|回应|讨论|分享)/.test(text) && text.length >= 8) tags.add("社群互动");
  if (tags.size === 0) tags.add(text.length >= 18 ? "待判定内容" : "闲聊噪声");
  return [...tags];
}

function hasKnowledgeValue(tags) {
  return tags.some((tag) => ["知识观点", "问题求助", "经验分享", "行动建议", "共识总结"].includes(tag));
}

function keepForPersonaMode(message, group, mode) {
  if (looksLikeSystemMessage(message, group)) return false;
  if (isLowValueNotice(message.content) || isLowSignalSnippet(message.content)) return false;
  if (isFinanceTaxAuditAiGroup(group) && isFinanceTaxAuditAiOffTopic(message.content)) return false;
  const tags = tagsFor(message);
  if (mode === "knowledge" || mode === "strict") return hasKnowledgeValue(tags);
  if (mode === "knowledge-balanced") return hasKnowledgeValue(tags) || tags.includes("成员风格线索");
  if (mode === "persona") return !tags.includes("闲聊噪声") || tags.length > 1;
  return true;
}

function keywords(texts, limit = 6, excludedTokens = new Set()) {
  const all = clean(texts.join(" "));
  const items = [];
  for (const term of seedKeywords) {
    const normalized = normalizedToken(term);
    if (excludedTokens.has(normalized) || isNoiseKeyword(term)) continue;
    const count = countOccurrences(all, term);
    if (count > 0) items.push({ term, count });
  }
  const freq = new Map();
  for (const match of all.matchAll(/[\p{Script=Han}]{2,6}|[A-Za-z][A-Za-z0-9.-]{1,24}/gu)) {
    const token = match[0].trim();
    const normalized = normalizedToken(token);
    if (stopWords.has(token) || stopWords.has(token.toLowerCase()) || excludedTokens.has(normalized) || /^\d+$/.test(token) || isNoiseKeyword(token)) continue;
    freq.set(token, (freq.get(token) || 0) + 1);
  }
  for (const [term, count] of [...freq.entries()].sort((a, b) => b[1] - a[1])) {
    if (!items.some((item) => item.term.toLowerCase() === term.toLowerCase())) items.push({ term, count });
    if (items.length >= limit * 2) break;
  }
  return items.sort((a, b) => b.count - a.count).slice(0, limit);
}

function displayText(value) {
  return clean(value)
    .replace(/@所有人/g, "")
    .replace(/@[\p{Script=Han}A-Za-z0-9_.·\-－—～~（）()【】\[\]]{1,24}/gu, "")
    .replace(/\[[^\]]{1,8}\]/g, "")
    .replace(/https?:\/\/\S+/gi, "")
    .replace(/\b\d{1,2}\/\d{1,2}\s+[A-Za-z0-9:/@._-]+/g, "")
    .replace(/\b[A-Za-z0-9]{1,8}:\/\s*[A-Za-z0-9.@_-]+/g, "")
    .replace(/^#+\s*/g, "")
    .replace(/[-*]\s*\[\s*\]\s*/g, "")
    .replace(/[“”"]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function isLowValueNotice(value) {
  const text = clean(value);
  if (!text) return true;
  return /@所有人|腾讯会议|会议密码|点击链接|添加至会议列表|复制该信息|夸克|网盘|提取码|教程合集|课程合集|资料合集|直播回放|直播哦|准备上课|提前看看|大家重点看|财务离职流程|流程（精品）|今晚\d{1,2}点|今晚\d{1,2}[:：]/i.test(text)
    || /当前微信版本不支持展示该内容|升级至最新版本|z-library|1lib\.sk|z-lib\.sk|\.pdf\b|\.epub\b|\.zip\b|\.docx?\b|\.xlsx?\b/i.test(text)
    || /传神文案：.*作者乃|百万阅读量微信文章|写作是门手艺\s*\(|刘军强.*z-lib/i.test(text);
}

function isLowSignalSnippet(value) {
  const text = clean(value);
  if (isLowValueNotice(text)) return true;
  if (/^《[^》]{2,40}》?$/.test(text)) return true;
  if (/^(准备上课了|大家早点休息|不好意思|你的反馈很重要|下周你们想读什么书)/.test(text)) return true;
  if (/^(发给我|推荐大家|点击链接|先将之前的文件|这张图的下面那个|不需要管理这四个文件)/.test(text)) return true;
  return false;
}

function splitSentences(text) {
  const normalized = displayText(text)
    .replace(/\s*(\d+[、.．])\s*/g, "。")
    .replace(/\s*(入门|中阶|进阶|第[一二三四五六七八九十零]+层)[:：]/g, "。$1：");
  return normalized
    .split(/[。！？!?；;｜|]/)
    .map((item) => clean(item).replace(/^[，,、：:]+|[，,、：:]+$/g, ""))
    .filter((item) => item.length >= 3 && !/^[-—_]+$/.test(item));
}

function compactLine(text, max = 42) {
  const value = displayText(text)
    .replace(/^比如[，,]\s*/, "")
    .replace(/^简单说就是/, "")
    .replace(/我觉得/g, "")
    .replace(/我感觉/g, "")
    .replace(/\s+/g, " ")
    .trim();
  return short(value, max);
}

function polishedQuote(text) {
  const value = displayText(text)
    .replace(/^(今日思考|我的理解是|我对此的理解是|简单说就是)[:：]\s*/g, "")
    .trim();
  const profileRule = matchProfileRule(topicProfile.quoteRules, value);
  if (profileRule?.quote || profileRule?.summary) return profileRule.quote || profileRule.summary;
  const rules = topicProfile.name === "model-tree" ? [
    [/终身记录.*复利|成长.*复利|模型树、行动图、日记路.*终身记录/, "终身记录让成长进入复利回路。"],
    [/AI要求.*实现.*体验找问题|让AI帮我实现/, "我提需求，AI 实现，我体验后再让它修问题。"],
    [/解决自身问题.*建立|自身问题需求出发/, "从自身问题出发，建立自己的学习系统。"],
    [/核心围绕两件事.*认知.*能量/, "每天核心围绕两件事：认知和能量。"],
    [/模型树是一个有清晰路径的积累游戏/, "模型树是一个有清晰路径的积累游戏。"],
    [/完整性.*行动机制|完整单元.*反馈/, "完整行动会产生反馈，动力来自完成欲。"],
    [/浙江人的模型.*张雪的模型|各自有各自的优势/, "不同模型各有优势，要结合起来才能干大事。"],
    [/亲戚是学校的老师|学习有多糟糕/, "学习支持要看长期系统，而不是短期判断。"],
    [/教育是复杂系统|坚持长期主义.*复利/, "教育是复杂系统，坚持长期主义也是复利。"],
    [/模型树链接.*学期|学生群/, "把模型树按学期发送，形成持续复盘单元。"],
    [/做100个|封装成成品/, "做 100 个项目，训练 AI 一步步封装成品。"],
    [/做事习惯|风格给克隆/, "把做事习惯和表达风格克隆下来。"],
    [/节点的输入和输出|任何事情都能这样划分/, "搞清每个节点的输入和输出，东西自然能做出来。"],
    [/输入和输出.*可复用|笔记也是记录/, "学习就是输入和输出，记录是为了复用。"],
    [/拆盲盒.*封装盲盒|先拆盲盒/, "先拆盲盒，再封装盲盒。"],
    [/自动化完成工作.*认知|刻意强化第二种/, "要刻意强化：让 AI 帮我思考，补足认知。"],
    [/AI思考的确实比我透彻|跟AI对话.*新想法/, "和 AI 对话，也会冒出新的想法。"],
    [/双向增强/, "双向增强，互相补足。"],
    [/入门.*多用.*中阶.*进阶/, "入门先用起来，中阶拆掉 AI 盲盒，进阶提升认知。"],
    [/不保证最便宜.*模型.*真实/, "不保证最便宜，只保证模型真实。"],
    [/没屏的台机/, "这个就像一个没屏的台机吗？"],
    [/专门买个玩AI|专门买个.*AI/, "可以专门买个设备来玩 AI。"],
    [/不用电脑玩\s*AI|不用电脑玩AI/, "不用电脑玩 AI，都用手机吗？"],
    [/用好\s*AI.*底层|用好AI.*底层/, "用好 AI 的底层原理是什么？"],
    [/python.*还没学/i, "Python 还没学。"],
    [/人文.*艺术/, "充满了人文和艺术。"],
    [/感悟.*深刻/, "感悟这么深刻嘛。"],
    [/显示器.*键盘.*鼠标|对显示器没特殊要求/, "接显示器、键盘和鼠标就可以。"]
  ] : [];
  for (const [pattern, result] of rules) {
    if (pattern.test(value)) return result;
  }
  const sentence = splitSentences(value)
    .sort((a, b) => Math.abs(22 - a.length) - Math.abs(22 - b.length))[0] || value;
  return compactLine(sentence, 34);
}

function chooseQuote(messages, terms) {
  const termList = terms.map((item) => item.term);
  const candidates = [];
  for (const message of messages) {
    const text = displayText(message.content).replace(/\[引用 .+$/g, "").trim();
    if (!isMeaningfulText(text) || text.length < 4 || isLowSignalSnippet(message.content) || isLowSignalSnippet(text)) continue;
    if (/复制打开抖音|作品】|jcN:|M@w\.Sy/i.test(text)) continue;
    const parts = splitSentences(text);
    const snippets = parts.length ? parts : [text];
    for (const snippet of snippets) {
      if (isLowSignalSnippet(snippet)) continue;
      let score = Math.min(snippet.length, 56);
      if (snippet.length >= 10 && snippet.length <= 42) score += 24;
      if (/我主要|我觉得|我感觉|建议|关键|简单说|入门|中阶|进阶|需要|应该|保证|原理|输入|输出|认知|真实|能力|训练|项目|工具|模型|AI/i.test(snippet)) score += 24;
      if (/[？?]$/.test(snippet)) score += 8;
      for (const term of termList) {
        if (snippet.toLowerCase().includes(term.toLowerCase())) score += 18;
      }
      if (/https?:\/\//i.test(snippet)) score -= 60;
      if (/^@|@所有人|直播|会议|会议密码|点击链接|夸克|网盘|提取码|教程合集|课程合集|资料合集|文件|pdf|epub|zip|z-library|回放/i.test(snippet)) score -= 80;
      if (snippet.length > 70) score -= 16;
      candidates.push({ text: snippet, score });
    }
  }
  candidates.sort((a, b) => b.score - a.score);
  return candidates[0] ? polishedQuote(candidates[0].text) : "本期参与了讨论，但可引用文本较少。";
}

function polishCorePoint(text, type) {
  const raw = displayText(text)
    .replace(/^(今日思考|我的理解是|我对此的理解是|简单说就是)[:：]\s*/g, "")
    .replace(/^我用四个字概括了一下[，,]?那就是[:：]\s*/g, "")
    .replace(/^那就是[:：]\s*/g, "")
    .trim();
  const profileRule = matchProfileRule(topicProfile.corePointRules, raw);
  if (profileRule?.summary) return profileRule.summary;
  const rules = topicProfile.name === "model-tree" ? [
    [/模型树、行动图、日记路.*终身记录|终身记录.*复利|成长.*复利/, "把模型树、行动图和日记路放进终身记录，强调成长依靠长期复利。"],
    [/模型树是一个有清晰路径的积累游戏/, "把模型树看成有清晰路径的积累游戏，提醒行动可以慢但不能断。"],
    [/进度条|进度可视化|AI要求.*体验找问题|让AI帮我实现/, "用 AI 做阅读进度工具，按提需求、体验、修问题的方式迭代。"],
    [/定位地图|大致方向.*犯错.*纠正/, "用“定位地图”解释成长路径：先有方向，再在调整中找到位置。"],
    [/解决自身问题.*建立|自身问题需求出发/, "把模型树理解为从自身问题出发建立的学习系统。"],
    [/核心围绕两件事.*认知.*能量/, "把日常训练收束到认知和能量两条主线。"],
    [/教育是复杂系统|学习有多糟/, "从学习经历谈教育复杂性，提醒长期支持比短期判断更重要。"],
    [/浙江人的模型.*张雪的模型|各自有各自的优势/, "比较不同模型的优势，提醒方法要按场景取舍。"],
    [/完整性.*行动机制/, "用完整性模型看行动机制，提醒每次行动都要形成闭环。"],
    [/可以慢.*不能断/, "提醒行动可以慢但不能断，持续推进比一时速度更重要。"],
    [/模型树链接.*学期|学生群/, "设想把模型树按学期发送到学生群，做成持续复盘的学习单元。"]
  ] : [];
  for (const [pattern, summary] of rules) {
    if (pattern.test(raw)) return summary;
  }
  const sentence = splitSentences(raw)
    .filter((item) => !isLowSignalSnippet(item))
    .sort((a, b) => Math.abs(34 - a.length) - Math.abs(34 - b.length))[0] || raw;
  if (!sentence) return "";
  const question = sentence
    .replace(/^我想问一下[，,]?\s*/, "")
    .replace(/^想问一下[，,]?\s*/, "")
    .replace(/[？?]$/g, "");
  if (/[？?]$/.test(sentence) || /^我想问/.test(sentence)) {
    return short(`追问${question}，推动概念边界更清楚。`, 48);
  }
  return short(/[。！？!?]$/.test(sentence) ? sentence : `${sentence}。`, 48);
}

function chooseCorePoint(messages, terms, type) {
  const termList = terms.map((item) => item.term);
  const candidates = [];
  for (const message of messages) {
    const text = displayText(message.content).trim();
    if (!isMeaningfulText(text) || isLowSignalSnippet(message.content) || isLowSignalSnippet(text)) continue;
    const snippets = splitSentences(text);
    for (const snippet of snippets.length ? snippets : [text]) {
      if (isLowSignalSnippet(snippet) || snippet.length < 5) continue;
      let score = Math.min(snippet.length, 64);
      if (snippet.length >= 10 && snippet.length <= 58) score += 20;
      if (topicProfile.insightPattern.test(snippet)) score += 32;
      if (/我觉得|我感觉|我认为|应该|需要|可以|不能|就是|是一个|在于|为了|提醒|建议/.test(snippet)) score += 14;
      for (const term of termList) {
        if (snippet.toLowerCase().includes(term.toLowerCase())) score += 12;
      }
      if (/哈哈|旺柴|捂脸|呲牙|偷笑/.test(snippet)) score -= 18;
      if (snippet.length > 90) score -= 18;
      candidates.push({ text: snippet, score });
    }
  }
  candidates.sort((a, b) => b.score - a.score);
  return candidates[0] ? polishCorePoint(candidates[0].text, type) : "";
}

function summarizePerson(messages, terms, type) {
  const all = messages.map((message) => displayText(message.content)).join(" ");
  const profileRule = matchProfileRule(topicProfile.personSummaryRules, all);
  if (profileRule?.summary) return profileRule.summary;
  const rules = topicProfile.name === "model-tree" ? [
    {
      pattern: /模型树、行动图、日记路.*终身记录|终身记录.*复利|成长.*复利/,
      summary: "把模型树、行动图和日记路放进终身记录，强调成长依靠长期复利。"
    },
    {
      pattern: /模型树是一个有清晰路径的积累游戏/,
      summary: "把模型树看成有清晰路径的积累游戏，提醒行动可以慢但不能断。"
    },
    {
      pattern: /进度条|进度可视化|AI要求.*体验找问题|让AI帮我实现/,
      summary: "用 AI 做阅读进度工具，按提需求、体验、修问题的方式迭代。"
    },
    {
      pattern: /定位地图|大致方向.*犯错.*纠正/,
      summary: "用“定位地图”解释成长路径：先有方向，再在调整中找到位置。"
    },
    {
      pattern: /解决自身问题.*建立|自身问题需求出发/,
      summary: "把模型树理解为从自身问题出发建立的学习系统。"
    },
    {
      pattern: /核心围绕两件事.*认知.*能量/,
      summary: "把日常训练收束到认知和能量两条主线。"
    },
    {
      pattern: /教育是复杂系统|学习有多糟/,
      summary: "从学习经历谈教育复杂性，提醒长期支持比短期判断更重要。"
    },
    {
      pattern: /浙江人的模型.*张雪的模型|各自有各自的优势/,
      summary: "比较不同模型的优势，提醒方法要按场景取舍。"
    },
    {
      pattern: /完整性.*行动机制/,
      summary: "用完整性模型看行动机制，提醒每次行动都要形成闭环。"
    },
    {
      pattern: /可以慢.*不能断/,
      summary: "提醒行动可以慢但不能断，持续推进比一时速度更重要。"
    },
    {
      pattern: /模型树链接.*学期|学生群/,
      summary: "设想把模型树按学期发送到学生群，做成持续复盘的学习单元。"
    },
    {
      pattern: /做100个|封装成成品|做事习惯|节点的输入和输出|拆盲盒|封装盲盒/,
      summary: "把 AI 项目拆成节点、输入和输出，训练 AI 代办并逐步封装成品。"
    },
    {
      pattern: /自动化完成工作|帮助我思考|认知|第一性|思维训练|AI盲盒/,
      summary: "把 AI 使用分成自动化和认知增强两条线，强调用对话训练第一性原理。"
    },
    {
      pattern: /没屏的台机|外接屏|显示器|键盘鼠标|笔记本|小巧方便|苹果的主机/,
      summary: "围绕小主机、外接屏和设备选择连续追问，让“玩 AI”的硬件场景更具体。"
    },
    {
      pattern: /中转|模型绝对真实|deepseek|马斯克|记忆注册|用量大的别来/,
      summary: "分享模型中转和 DeepSeek 观察，把工具推荐落到真实可用与稳定性判断。"
    },
    {
      pattern: /手机.*AI|电脑玩AI|聊天记录获取|不用电脑玩/,
      summary: "追问聊天记录获取和手机玩 AI 的入口，补齐工具使用的设备视角。"
    },
    {
      pattern: /底层的原理|用好AI|用好 AI/,
      summary: "把讨论拉回“用好 AI 的底层原理”，追问工具背后的方法。"
    },
    {
      pattern: /人文.*艺术/,
      summary: "用人文和艺术视角回应讨论，为技术话题补上审美注脚。"
    },
    {
      pattern: /python.*还没学/i,
      summary: "以 Python 学习进度回应工具实践线，提醒学习路径仍需补课。"
    },
    {
      pattern: /感悟.*深刻/,
      summary: "用简短反馈接住讨论深度，让观点获得即时共鸣。"
    }
  ] : [];
  for (const rule of rules) {
    if (rule.pattern.test(all)) return rule.summary;
  }
  const core = chooseCorePoint(messages, terms, type);
  if (core) return core;
  const topic = terms.slice(0, 3).map((item) => item.term).filter(Boolean).join("、");
  if (messages.length <= 2) {
    const quote = chooseQuote(messages, terms);
    return quote && quote !== "本期参与了讨论，但可引用文本较少。"
      ? `以“${short(quote.replace(/[。！？!?]$/g, ""), 18)}”补位，为讨论提供一个清晰侧面。`
      : `以短反馈参与 ${topic || type.name} 讨论，补足社群互动侧面。`;
  }
  return "补充具体案例和判断，帮助本期讨论沉淀为可复盘材料。";
}

function buildPersonInsight(messages, terms, type) {
  return {
    summary: summarizePerson(messages, terms, type),
    quote: chooseQuote(messages, terms)
  };
}

function chooseQuoteLegacy(messages, terms) {
  const termList = terms.map((item) => item.term);
  const candidates = [];
  for (const message of messages) {
    const text = clean(message.content).replace(/\[引用 .+$/g, "").trim();
    if (!isMeaningfulText(text) || text.length < 4) continue;
    let score = Math.min(text.length, 80);
    for (const term of termList) {
      if (text.toLowerCase().includes(term.toLowerCase())) score += 18;
    }
    if (/https?:\/\//i.test(text)) score -= 40;
    if (text.length > 90) score -= 10;
    candidates.push({ text, score });
  }
  candidates.sort((a, b) => b.score - a.score);
  return candidates[0] ? short(candidates[0].text, 46) : "本期参与了讨论，但可引用文本较少。";
}

function pickType(terms, count) {
  const values = terms.map((item) => clean(item.term));
  const profileScored = scoreProfileRules(topicProfile.personaTypeRules, values.join(" "));
  if (profileScored[0]?.score > 0) {
    const type = profileScored[0].rule;
    return {
      code: type.code,
      name: type.name,
      color: type.color,
      emoji: type.emoji
    };
  }
  const has = (pattern) => values.some((term) => pattern.test(term));
  const exact = (value) => values.some((term) => term.toLowerCase() === value.toLowerCase());
  const score = {
    visual: values.filter((term) => /设计|图片|视频|生图|视觉|海报/.test(term) || term === "PS").length,
    meta: values.filter((term) => /智能体|提示词|模型|自动化|agent|skill|AI|GPT|deepseek|Gemini/i.test(term)).length,
    builder: values.filter((term) => /开发|代码|程序|接口|小程序|工程/.test(term)).length,
    sage: values.filter((term) => /复盘|总结|方法|学习|案例|课程|技术|不懂/.test(term)).length,
    biz: values.filter((term) => /营销|商业|成交|用户|增长|变现|项目/.test(term)).length
  };
  if (score.visual >= 2 && score.visual >= score.meta) return { code: "VISUAL", name: "视觉导演", color: "#E85D3F", emoji: "🎨" };
  if (score.builder >= 1) return { code: "BUILDER", name: "原型建造者", color: "#2563EB", emoji: "🛠️" };
  if (score.sage >= 2 && score.sage >= score.meta) return { code: "SAGE", name: "方法提炼者", color: "#65A30D", emoji: "📚" };
  if (score.biz >= 2 && score.biz >= score.meta) return { code: "BIZ", name: "增长观察员", color: "#DB2777", emoji: "📈" };
  if (score.meta >= 1 || has(/智能体|提示词|模型|自动化|agent|skill/i) || exact("AI")) return { code: "META", name: "智能体建筑师", color: "#7C3AED", emoji: "🧠" };
  if (count <= 5) return { code: "SPARK", name: "闪光补位者", color: "#D97706", emoji: "✨" };
  return { code: "RADAR", name: "趋势雷达", color: "#0F766E", emoji: "📡" };
}

const messagesPath = arg("messages");
const membersPath = arg("members");
const precleanSummaryPath = arg("preclean-summary", messagesPath ? path.join(path.dirname(messagesPath), "preclean-summary.json") : "");
const out = arg("out");
const group = arg("group", "群聊");
const period = arg("period", "");
const limit = Number(arg("limit", "10"));

if (!messagesPath || !out) {
  console.error("用法：node build-chat-persona-data.mjs --messages raw/messages.cleaned.json --out persona-data.json [--members raw/members.cleaned.json] [--preclean-summary raw/preclean-summary.json] [--group 群名] [--period YYYY-MM] [--cleaning-mode auto|persona|balanced|knowledge|knowledge-balanced|community|strict] [--profile default|model-tree]");
  process.exit(2);
}

const messages = readJson(messagesPath, []);
const precleanSummary = readJson(precleanSummaryPath, null);
const requestedCleaningMode = normalizeCleaningMode(
  hasArg("cleaning-mode") ? arg("cleaning-mode") : "auto"
);
const effectiveCleaningMode = requestedCleaningMode === "auto"
  ? (explicitPrecleanMode(precleanSummary) || "persona")
  : requestedCleaningMode;
const personaMessages = messages.filter((message) => keepForPersonaMode(message, group, effectiveCleaningMode));
const members = readJson(membersPath, []);
const memberByKey = new Map();
for (const member of members || []) {
  for (const key of [member.id, member.name, member.remark].map(clean).filter(Boolean)) {
    if (!memberByKey.has(key)) memberByKey.set(key, member);
  }
}

const grouped = new Map();
for (const message of personaMessages) {
  const name = clean(message.senderName || message.senderRemark || message.senderRole || "未知成员");
  const id = clean(message.senderId);
  const key = id || name;
  if (!grouped.has(key)) {
    grouped.set(key, {
      key,
      id,
      name,
      messages: [],
      avatarPath: clean(message.avatarPath),
      avatarUrl: clean(message.avatarUrl),
      avatarSource: clean(message.avatarSource)
    });
  }
  const row = grouped.get(key);
  row.messages.push(message);
  if (!row.avatarPath && message.avatarPath) row.avatarPath = clean(message.avatarPath);
  if (!row.avatarUrl && message.avatarUrl) row.avatarUrl = clean(message.avatarUrl);
  if (!row.avatarSource && message.avatarSource) row.avatarSource = clean(message.avatarSource);
}

const totalMessages = personaMessages.length;
const excludedSystemMessages = messages.length - personaMessages.length;
const excludedTokens = new Set();
const normalizedGroup = normalizedToken(group);
if (normalizedGroup) excludedTokens.add(normalizedGroup);
for (const part of clean(group).split(/[|｜·~～\s（）()【】\[\]、，,]/).filter(Boolean)) {
  const normalized = normalizedToken(part);
  if (normalized && normalized.length >= 2) excludedTokens.add(normalized);
}
for (const person of grouped.values()) {
  const normalizedName = normalizedToken(person.name);
  if (normalizedName) excludedTokens.add(normalizedName);
  for (const part of clean(person.name).split(/[|｜·~～\s（）()【】\[\]、，,]/).filter(Boolean)) {
    const normalized = normalizedToken(part);
    if (normalized && normalized.length >= 2) excludedTokens.add(normalized);
  }
}
const people = [...grouped.values()]
  .sort((a, b) => b.messages.length - a.messages.length)
  .slice(0, limit)
  .map((person, index) => {
    const texts = person.messages.map((message) => clean(message.content)).filter(Boolean);
    const terms = keywords(texts, 5, excludedTokens);
    const type = pickType(terms, person.messages.length);
    const insight = buildPersonInsight(person.messages, terms, type);
    const member = memberByKey.get(person.id || person.name) || {};
    const avatarPath = clean(person.avatarPath || member.avatarPath);
    const avatarUrl = clean(person.avatarUrl || member.avatarUrl);
    const avatarSource = clean(person.avatarSource || member.avatarSource);
    const avatarStatus = avatarPath || avatarUrl ? (avatarSource === "url" ? "url" : "ok") : "missing";
    return {
      rank: index + 1,
      id: person.id,
      name: person.name,
      count: person.messages.length,
      percent: totalMessages ? Number(((person.messages.length / totalMessages) * 100).toFixed(1)) : 0,
      type,
      terms,
      quote: insight.quote,
      description: insight.summary,
      avatar: {
        status: avatarStatus,
        path: avatarPath,
        url: avatarUrl,
        source: avatarSource,
        fallbackEmoji: type.emoji,
        visualTraits: avatarPath || avatarUrl ? "使用真实头像作为身份参考，保留主色、构图和标志性符号。" : `无真实头像，使用 ${type.emoji}、姓名首字和 ${type.name} 色彩做装饰。`
      }
    };
  });

const data = {
  schemaVersion: "1.0.0",
  profile: {
    name: topicProfile.name,
    displayName: topicProfile.displayName || topicProfile.name,
    imagePositioning: topicProfile.imagePositioning,
    visualMotif: topicProfile.visualMotif,
    outputPolicy: topicProfile.outputPolicy || { allowDirectOutput: false }
  },
  groupName: group,
  period,
  sourceMessageCount: Number(precleanSummary?.sourceMessages || messages.length),
  precleanedMessageCount: messages.length,
  precleanRemovedMessages: Number(precleanSummary?.removedMessages || 0),
  precleanRemovedByReason: precleanSummary?.removedByReason || {},
  precleanCleaningMode: precleanSummary?.cleaningMode || precleanSummary?.options?.effectiveCleaningMode || null,
  precleanContentFocus: precleanSummary?.contentFocus || precleanSummary?.options?.contentFocus || null,
  precleanTagCounts: precleanSummary?.tagCounts || null,
  precleanFocusCounts: precleanSummary?.focusCounts || null,
  totalMessages,
  excludedSystemMessages,
  filterMode: {
    cleaningMode: requestedCleaningMode,
    effectiveCleaningMode,
    autoSelected: requestedCleaningMode === "auto",
    contentFocus: precleanSummary?.contentFocus || precleanSummary?.options?.contentFocus || null,
    preferredFor: "sbti-persona"
  },
  memberCount: grouped.size,
  topKeywords: keywords(personaMessages.map((message) => clean(message.content)), 10, excludedTokens),
  goldenQuotes: people.map((person) => ({ name: person.name, quote: person.quote })),
  people
};

writeJson(out, data);
const avatarOut = path.join(path.dirname(out), "avatar-reference", "top10-avatar-reference.json");
writeJson(avatarOut, people.map((person) => ({
  rank: person.rank,
  name: person.name,
  avatarStatus: person.avatar.status,
  avatarPath: person.avatar.path,
  avatarUrl: person.avatar.url,
  avatarSource: person.avatar.source,
  fallbackEmoji: person.avatar.fallbackEmoji,
  visualTraits: person.avatar.visualTraits
})));

console.log(JSON.stringify({ ok: true, out, avatarOut, people: people.length, totalMessages }, null, 2));
