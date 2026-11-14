#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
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
    .replace(/\[(图片|表情包|链接|文件|视频|语音)\]/g, " ")
    .replace(/\[[^\]]{1,8}\]/g, " ")
    .replace(/@所有人/g, "")
    .replace(/@[^\s，。！？:：]{1,24}/g, "")
    .replace(/[“”"]/g, "")
    .replace(/哈哈+/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function normalizedToken(value) {
  return clean(value).replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "").toLowerCase();
}

function splitSentences(value) {
  return stripNoise(value)
    .replace(/\s*(\d+[、.．])\s*/g, "。")
    .split(/[。！？!?；;｜|]/)
    .map((item) => clean(item).replace(/^[，,、：:]+|[，,、：:]+$/g, ""))
    .filter((item) => item.length >= 4 && !/^[-—_]+$/.test(item));
}

function isBadText(value) {
  const text = clean(value);
  if (/招聘|岗位|base在|简历|内推|公司：|高级数据运营工程师|数据治理|数据运营管理\([A-Z0-9]+\)|[A-Z]\d{5}|\d{8}/i.test(text)) return true;
  if (/法律咨询|每周五下午|律师事务所何律师|免费咨询|联系电话/i.test(text)) return true;
  return !text
    || /@所有人|腾讯会议|会议密码|点击链接|加入会议|一起学|希望拓展|哪位同学|哪位高手|提前谢啦|夸克|网盘|提取码|教程合集|课程合集|资料合集|直播回放|直播哦|z-library|1lib\.sk|z-lib\.sk|\.pdf\b|\.epub\b|\.zip\b|当前微信版本不支持展示该内容/i.test(text)
    || /有树友.*告诉.*在哪里|加餐训练在哪里/.test(text)
    || /^《[^》]{2,40}》?$/.test(text)
    || /复制打开抖音|作品】|jcN:|M@w\.Sy/i.test(text);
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

function scoreSentence(sentence, terms, groupProfile) {
  const text = clean(sentence);
  let score = Math.min(text.length, 80);
  if (text.length >= 10 && text.length <= 52) score += 28;
  if (/我觉得|我认为|应该|需要|可以|不能|关键|本质|因为|所以|发现|意识到|建议|解释|案例|模型|方法|工具|行动|复盘|数据|场景|需求|用户|设计|学习/.test(text)) score += 26;
  if (/[？?]$/.test(text)) score += 8;
  for (const term of terms) {
    if (text.toLowerCase().includes(clean(term).toLowerCase())) score += 18;
  }
  for (const entity of groupProfile?.topicSignals?.uniqueEntities || []) {
    if (text.includes(entity.term)) score += 20;
  }
  if (/哈哈|旺柴|捂脸|呲牙|偷笑|尴尬/.test(text)) score -= 18;
  if (text.length > 88) score -= 18;
  if (isBadText(text)) score -= 100;
  return score;
}

const genericTerms = new Set([
  "思考", "案例", "模型", "方法", "学习", "工具", "数据", "产品", "需求", "行为", "那么",
  "成长", "问题", "观点", "内容", "讨论", "复盘", "认知", "行动", "输出", "输入", "训练"
]);

function meaningfulTerms(terms) {
  const seen = new Set();
  const out = [];
  for (const term of terms || []) {
    const text = clean(term);
    const normalized = normalizedToken(text);
    if (!text || seen.has(normalized)) continue;
    if (/恭喜|是怎|我这次|你已经|这个案例|有树友|不够典型|确实|告诉|训练在哪里|加入会议|一起学|希望拓展|哪位同学|哪位高手|提前谢啦|我是律师|法律咨询/.test(text)) continue;
    seen.add(normalized);
    if (genericTerms.has(text) && out.length > 0) continue;
    out.push(text);
  }
  return out;
}

function pickTerm(terms, fallback = "本期议题") {
  const items = meaningfulTerms(terms);
  return items.find((term) => !genericTerms.has(term)) || items[0] || fallback;
}

function groupContextText(groupProfile, groupName = "") {
  const unique = (groupProfile?.topicSignals?.uniqueEntities || groupProfile?.uniqueEntities || [])
    .map((item) => clean(item?.term || item))
    .filter(Boolean)
    .join(" ");
  return `${groupName || ""} ${groupProfile?.groupType || ""} ${groupProfile?.domain || ""} ${unique}`;
}

function isFinanceTaxAuditAiContext(groupProfile, groupName = "") {
  return /财会|财税|税|审计|审|会计|财务|CPA|注会|AI/i.test(groupContextText(groupProfile, groupName));
}

function hasFinanceTaxAuditAiCue(value) {
  const text = clean(value);
  return /AI|ChatGPT|GPT|OpenAI|DeepSeek|Claude|Gemini|豆包|机器人|自动化|智能体|财税|税务|纳税|增值税|退税|申报|财务|会计|审计|注会|CPA|准则|内控|内部控制|风险评估|重大错报|金融资产|套期|发票|报税|所得税|成本核算|换汇成本|财报|企业|报表|数据敏感性|DRG|资产|负债|所有者权益|利润|收入|货币|财富/i.test(text);
}

function isFinanceTaxAuditAiOffTopic(value, groupProfile, groupName = "") {
  if (!isFinanceTaxAuditAiContext(groupProfile, groupName)) return false;
  const text = clean(value);
  if (!text) return true;
  if (hasFinanceTaxAuditAiCue(text)) return false;
  return true;
}

function isTemplateSummary(summary, groupProfile) {
  const text = clean(summary);
  const hook = clean(groupProfile?.coverHookHint).replace(/[。.]$/g, "");
  return /贡献了一条围绕|清晰判断|可复用的数据分析经验/.test(text)
    || (hook && text.includes(hook.slice(0, 10)));
}

function improveSummaryFromEvidence(summary, source, person, terms, groupProfile) {
  if (!isTemplateSummary(summary, groupProfile)) return summary;
  const base = removeFirstPerson(source).replace(/[。！？?]$/g, "");
  const term = pickTerm(terms, groupProfile?.topicSignals?.uniqueEntities?.[0]?.term || "本期讨论");
  const name = clean(person.name) || "这位成员";

  if (/python|import|代码|开发|工程|vscode|opencode|skill/i.test(base)) {
    return `${name}把代码与工具链里的阻塞点说得很直接，提醒讨论回到真实使用成本。`;
  }
  if (/dax|power\s*bi|pbi|excel|tableau|power\s*query|sql|透视表|度量值|数据模型/i.test(base)) {
    return `${name}围绕 ${term} 补充了实操判断，把问题落到公式、模型和报表场景里。`;
  }
  if (/财税|税务|增值税|退税|纳税|申报|会计|审计|注会|CPA|套期|金融资产|风险评估|内部控制/i.test(base)) {
    return `${name}把财税审计问题落到准则口径和风险判断上，提醒讨论保留依据。`;
  }
  if (/学习|经验|消化|适应|新公司|流程/i.test(base)) {
    return `${name}把学习节奏和经验差异讲清楚，提醒复杂知识要分层消化。`;
  }
  if (/价格|成本|产品|电池|手机|项目/i.test(base)) {
    return `${name}从成本、产品和项目体验切入，给讨论补上现实约束。`;
  }
  if (/AI|AIGC|Claude|Gemini|DeepSeek|模型|自动化|agent/i.test(base)) {
    return `${name}把 AI 工具讨论放回具体场景，关注效果、边界和落地成本。`;
  }
  return `${name}围绕「${term}」给出具体判断，让讨论从泛聊回到可执行问题。`;
}

function candidateSentences(messages, terms, groupProfile, groupName = "") {
  const candidates = [];
  for (const message of messages || []) {
    const parts = splitSentences(message.content);
    for (const part of parts.length ? parts : [stripNoise(message.content)]) {
      if (isBadText(part) || part.length < 4) continue;
      if (isFinanceTaxAuditAiOffTopic(part, groupProfile, groupName)) continue;
      candidates.push({
        text: part,
        score: scoreSentence(part, terms, groupProfile),
        time: clean(message.time),
        senderName: clean(message.senderName),
        senderId: clean(message.senderId)
      });
    }
  }
  return candidates.sort((a, b) => b.score - a.score);
}

function removeFirstPerson(value) {
  return clean(value)
    .replace(/^(今日思考|我的理解是|我对此的理解是|简单说就是|我用四个字概括了一下[，,]?那就是|那就是)[:：]\s*/g, "")
    .replace(/^我想问一下[，,]?\s*/g, "追问")
    .replace(/^想问一下[，,]?\s*/g, "追问")
    .replace(/^我(觉得|感觉|认为|发现|意识到|主要|又回顾了下)[，,]?\s*/g, "")
    .replace(/^对啦[，,]?\s*/g, "")
    .trim();
}

function inferVerb(sentence, groupProfile) {
  const text = clean(sentence);
  if (/财税|税务|增值税|退税|纳税|申报|会计|审计|注会|CPA|套期|金融资产|风险评估|内部控制/i.test(text)) return "把财税审计问题落到准则、口径和风险判断";
  if (/需求|场景/.test(text)) return "把需求放回具体场景里校准";
  if (/案例|真实|数据/.test(text)) return "用案例和真实数据校准判断";
  if (/模型|认知|原理/.test(text)) return "从模型里拆出可复用的认知线索";
  if (/工具|AI|提示词|自动化/.test(text)) return "把工具使用落到可验证的动作";
  if (/设计|版式|配色|海报/.test(text)) return "把审美反馈翻译成设计修改点";
  if (/项目|进度|上线|需求|bug|测试/.test(text)) return "把项目沟通压成可推进的问题";
  if (/用户|运营|增长|转化/.test(text)) return "把用户反馈转成下一步运营判断";
  if (/学习|阅读|写作|复盘/.test(text)) return "把学习过程整理成可复盘方法";
  return groupProfile?.coverHookHint?.replace(/[。.]$/g, "") || "把讨论提炼成可复用判断";
}

function makeSummary(sentence, person, terms, groupProfile) {
  const base = removeFirstPerson(sentence);
  const term = pickTerm(terms, groupProfile?.topicSignals?.uniqueEntities?.[0]?.term || "本期议题");
  const context = groupContextText(groupProfile);
  if (/场景.*需求.*行为|需求.*行为.*场景/.test(base)) {
    return "把需求拆成场景、需求和行为三层，帮助问题归因更清楚。";
  }
  if (/转换因果|抽象.*判断|不知道怎么判/.test(base)) {
    return "追问因果转换里的抽象判断，让训练问题更可拆解。";
  }
  if (/不够典型|真实纳税数据|纳税人/.test(base)) {
    return "用纳税案例追问模型是否补齐真实数据。";
  }
  if (/潜在需求.*怎么|潜在需求.*得出来/.test(base)) {
    return "追问潜在需求的推导依据，推动需求判断更严谨。";
  }
  if (/需求被触发|沉寂状态|触发状态/.test(base)) {
    return "指出需求从沉寂到触发的状态变化，让需求判断更具体。";
  }
  if (/影响行为|抽象.*案例|案例.*优化/.test(base)) {
    return "从案例中抽象“影响行为”模型，补上行为机制这一层。";
  }
  if (/模型树工具|复制粘贴|存量/.test(base) && /模型树|树友/.test(context)) {
    return "追问模型树工具的操作细节，把学习场景落到真实使用里。";
  }
  if (/加入模型树|很高兴加入|认识/.test(base) && /模型树|树友/.test(context)) {
    return "用加入反馈接住社群氛围，为模型树学习线补上互动侧面。";
  }
  if (/[？?]$/.test(sentence) || /^追问/.test(base)) {
    return short(`${person.name}追问「${base.replace(/[？?]$/g, "")}」，让讨论回到更具体的判断。`, 54);
  }
  if (/案例|真实|数据/.test(base)) {
    return short(term.includes("案例")
      ? `用${term}校准判断，把讨论落到真实数据和具体场景。`
      : `用${term}相关案例校准判断，把讨论落到真实数据和具体场景。`, 54);
  }
  if (/财税|税务|增值税|退税|纳税|申报|会计|审计|注会|CPA|套期|金融资产|风险评估|内部控制/i.test(base)) {
    return short(`${person.name}围绕${term}补充准则口径、审计风险和实务判断。`, 54);
  }
  if (/模型|认知|原理/.test(base)) {
    return short(`从${term}里拆出认知线索，提醒大家先理解机制再做判断。`, 54);
  }
  if (/工具|AI|提示词|自动化/.test(base)) {
    return short(`围绕${term}补充工具使用经验，把想法推进到可测试动作。`, 54);
  }
  if (/需求|场景|行为/.test(base)) {
    return short(term.includes("需求")
      ? `围绕${term}追问触发条件和行为场景，帮助讨论从现象走向判断。`
      : `抓住${term}背后的需求和行为场景，帮助讨论从现象走向判断。`, 54);
  }
  const verb = inferVerb(base, groupProfile);
  return short(`${verb}，贡献了一条围绕「${term}」的清晰判断。`, 54);
}

function makeQuote(sentence, summary, terms, groupProfile) {
  const text = removeFirstPerson(sentence)
    .replace(/^追问/, "")
    .replace(/[，,]\s*$/, "")
    .replace(/[。！？!?]$/g, "");
  const term = pickTerm(terms, groupProfile?.topicSignals?.uniqueEntities?.[0]?.term || "判断");
  if (/模型树工具|复制粘贴|存量/.test(text)) return "工具细节，也要放进真实使用里验证。";
  if (/加入模型树|很高兴加入|认识/.test(text)) return "一群人学习，会打开更多思路。";
  if (text.length >= 8 && text.length <= 32 && textSimilarity(text, summary) < 0.62) {
    return /[。！？!?]$/.test(text) ? text : `${text}。`;
  }
  const patterns = [
    [/案例.*真实|真实.*案例|数据/, "先补真实数据，再判断模型是否典型。"],
    [/财税|税务|增值税|退税|纳税|申报/, "先对齐财税口径，再判断处理路径。"],
    [/审计|风险评估|内部控制|重大错报|注会|CPA/i, "审计要先识别风险，再寻找证据。"],
    [/会计|套期|金融资产|确认和计量/, "准则要放进具体业务里判断。"],
    [/影响行为|行为/, "模型要从行为里长出来。"],
    [/需求|场景/, "需求一进场景，判断才会变清楚。"],
    [/工具|AI|自动化/, "工具好不好，要放进真实动作里试。"],
    [/模型|认知|原理/, "先看清机制，再谈方法。"],
    [/复盘|记录|长期/, "记录不是结尾，是下一次行动的起点。"],
    [/设计|版式|配色/, "好看的前提，是信息先站稳。"],
    [/用户|增长|转化/, "用户反馈，是下一轮动作的入口。"]
  ];
  for (const [pattern, quote] of patterns) {
    if (pattern.test(text) && textSimilarity(quote, summary) < 0.72) return quote;
  }
  let quote = short(text, 30);
  if (quote.length < 8 || textSimilarity(quote, summary) >= 0.72) {
    quote = `先把${term}说清楚，再推进下一步。`;
  }
  if (!/[。！？!?]$/.test(quote)) quote = `${quote}。`;
  if (textSimilarity(quote, summary) >= 0.72) {
    quote = `让${term}回到真实场景里验证。`;
  }
  return short(quote, 34);
}

function groupMessagesBySender(messages) {
  const grouped = new Map();
  for (const message of messages || []) {
    const keys = [message.senderId, message.senderName, message.senderRemark].map(clean).filter(Boolean);
    for (const key of keys) {
      if (!grouped.has(key)) grouped.set(key, []);
      grouped.get(key).push(message);
    }
  }
  return grouped;
}

function pickMessagesForPerson(grouped, person) {
  const byId = grouped.get(clean(person.id));
  if (byId?.length) return byId;
  return grouped.get(clean(person.name)) || [];
}

const personaPath = arg("persona");
const messagesPath = arg("messages");
const groupProfilePath = arg("group-profile", personaPath ? path.join(path.dirname(personaPath), "group-profile.json") : "");
const out = arg("out", personaPath);

if (!personaPath || !messagesPath || !out) {
  console.error("用法：node enrich-sbti-cards.mjs --persona persona-data.json --messages raw/messages.cleaned.json --group-profile group-profile.json --out persona-data.json");
  process.exit(2);
}

const persona = readJson(personaPath, {});
const messages = readJson(messagesPath, []);
const groupProfile = readJson(groupProfilePath, null);
const grouped = groupMessagesBySender(messages);
const uniqueTerms = (groupProfile?.topicSignals?.uniqueEntities || []).map((item) => item.term);
const fingerprint = sourceFingerprint(messages, persona, groupProfile);
const changed = [];

persona.people = (persona.people || []).map((person) => {
  const personMessages = pickMessagesForPerson(grouped, person);
  const terms = [
    ...(person.terms || []).map((item) => clean(item.term)).filter(Boolean),
    ...uniqueTerms
  ].filter(Boolean);
  const rankedTerms = meaningfulTerms(terms);
  const candidates = candidateSentences(personMessages, terms, groupProfile, persona.groupName);
  const summarySource = candidates[0]?.text || person.description || person.quote || "";
  let quoteSource = candidates.find((item) => textSimilarity(item.text, summarySource) < 0.66)?.text || candidates[1]?.text || person.quote || summarySource;
  let cardSummary = makeSummary(summarySource, person, rankedTerms, groupProfile);
  cardSummary = improveSummaryFromEvidence(cardSummary, summarySource, person, rankedTerms, groupProfile);
  let goldenQuote = makeQuote(quoteSource, cardSummary, rankedTerms, groupProfile);

  if (textSimilarity(cardSummary, goldenQuote) >= 0.72) {
    quoteSource = candidates.find((item) => textSimilarity(item.text, cardSummary) < 0.55)?.text || quoteSource;
    goldenQuote = makeQuote(quoteSource, cardSummary, rankedTerms.slice(1), groupProfile);
  }
  if (textSimilarity(cardSummary, goldenQuote) >= 0.72) {
    const term = pickTerm(rankedTerms, "判断");
    goldenQuote = `让${term}回到真实场景里验证。`;
  }

  changed.push({
    rank: person.rank,
    name: person.name,
    summaryChanged: clean(person.description) !== cardSummary,
    quoteChanged: clean(person.quote) !== goldenQuote
  });

  return {
    ...person,
    originalDescription: person.originalDescription || person.description,
    originalQuote: person.originalQuote || person.quote,
    description: cardSummary,
    quote: goldenQuote,
    enrichment: {
      mode: "semantic-enriched",
      cardSummary,
      goldenQuote,
      summarySource: short(summarySource, 100),
      quoteSource: short(quoteSource, 100),
      summarySourceTime: clean(candidates[0]?.time),
      quoteSourceTime: clean(candidates.find((item) => item.text === quoteSource)?.time || candidates[1]?.time || candidates[0]?.time),
      similarity: Number(textSimilarity(cardSummary, goldenQuote).toFixed(3)),
      groupType: groupProfile?.groupType || "",
      uniqueEntities: uniqueTerms.slice(0, 5)
    }
  };
});

persona.groupProfile = groupProfile ? {
  groupType: groupProfile.groupType,
  domain: groupProfile.domain,
  tone: groupProfile.tone,
  uniqueEntities: groupProfile.topicSignals?.uniqueEntities?.slice(0, 8) || [],
  reportFocus: groupProfile.reportFocus || [],
  sbtiFocus: groupProfile.sbtiFocus || []
} : persona.groupProfile;
persona.enrichment = {
  ...(persona.enrichment || {}),
  sbtiCards: {
    mode: "semantic-enriched",
    generatedAt: new Date().toISOString(),
    sourceMessages: messagesPath,
    sourceFingerprint: fingerprint,
    sourceMessageCount: messages.length,
    groupProfile: groupProfilePath || "",
    changed
  }
};

writeJson(out, persona);
console.log(JSON.stringify({
  ok: true,
  out,
  people: persona.people.length,
  groupType: persona.groupProfile?.groupType || "",
  changed: changed.filter((item) => item.summaryChanged || item.quoteChanged).length
}, null, 2));
