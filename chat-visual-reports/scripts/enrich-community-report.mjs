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

function punctuate(value) {
  const text = clean(value).replace(/[。！？!?]+$/g, "");
  return text ? `${text}。` : "";
}

function stripNoise(value) {
  return clean(value)
    .replace(/https?:\/\/\S+/gi, "")
    .replace(/\[引用 [^\]]+\]/g, "")
    .replace(/\[(图片|表情包|链接|文件|视频|语音)\]/g, " ")
    .replace(/\[[^\]]{1,16}\]/g, " ")
    .replace(/^[-*]\s*\[[^\]]+\]\s*/g, "")
    .replace(/@所有人/g, "")
    .replace(/@[^\s，。！？:：]{1,24}/g, "")
    .replace(/[“”"]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function normalizedToken(value) {
  return clean(value).replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "").toLowerCase();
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

function structuralPattern(value) {
  // Extract structural pattern: replaces specific keywords/terms with placeholder
  const text = clean(value)
    .replace(/\S+[用户学员课程资料工具方法问题项目业务]/g, "X")
    .replace(/[用户学员课程资料工具方法问题项目业务]\S+/g, "X")
    .replace(/把X+|把\S+说清楚|X才有下一步行动/g, "PATTERN")
    .replace(/X要回到X验证X/g, "PATTERN2")
    .replace(/先看X|X不是X|先把X/g, "PATTERN3");
  return text;
}

function isSameStructureTemplate(a, b, threshold = 0.7) {
  const patternA = structuralPattern(a);
  const patternB = structuralPattern(b);
  if (patternA === patternB) return true;
  // Also check if both share the same template suffix like "才有下一步行动"
  const suffixA = clean(a).replace(/^[^，,、：:]+/, "").slice(-20);
  const suffixB = clean(b).replace(/^[^，,、：:]+/, "").slice(-20);
  return suffixA === suffixB && suffixA.length > 8;
}

function sourceFingerprint(messages, data, groupProfile) {
  const payload = {
    groupName: data.groupName || "",
    period: data.periodLabel || data.date || "",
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

function textHash(value) {
  return crypto.createHash("sha256").update(clean(value)).digest("hex").slice(0, 16);
}

function messageEvidenceId(message) {
  const direct = clean(message.id || message.messageId || message.msgId || message.localId || message.seq || message.index);
  if (direct) return direct;
  return `${clean(message.time)}|${clean(message.senderName || message.sender || "")}|${textHash(message.content || "")}`;
}

function evidenceFromMessage(message) {
  if (!message) return null;
  return {
    sourceMessageIds: [messageEvidenceId(message)],
    sourceSender: clean(message.senderName || message.sender || message.name || ""),
    sourceTime: clean(message.time),
    sourceTextHash: textHash(message.content || "")
  };
}

function sourceAnchorFromEvidence(evidence) {
  return {
    sourceMessageIds: evidence?.sourceMessageIds || [],
    sourceSender: evidence?.sourceSender || "",
    sourceTime: evidence?.sourceTime || "",
    sourceTextHash: evidence?.sourceTextHash || ""
  };
}

function splitSentences(value) {
  return stripNoise(value)
    .split(/[。！？!?；;｜|]/)
    .map((item) => clean(item).replace(/^[，,、：:]+|[，,、：:]+$/g, ""))
    .filter((item) => item.length >= 4);
}

const keywordNoisePattern = /(?:夸克|网盘|提取码|腾讯会议|会议密码|点击链接|加入会议|一起学|希望拓展|哪位同学|哪位高手|提前谢啦|借此向各位学习|法律业务|我是律师|业余报考注会|点看审计|被审计单位|直播|回放|教程合集|课程合集|资料合集|奸笑|捂脸|旺柴|发呆|呲牙|偷笑|破涕为笑|表情包?|图片|链接|文件|视频|语音|哈哈+|笑哭)/i;

function isKeywordNoise(term) {
  const text = clean(term);
  return !text || keywordNoisePattern.test(text) || /^(会议|资料|课程|教程)$/.test(text);
}

function isNewCoreQuote(candidate, used, similarityThreshold = 0.56, strictStructureThreshold = 0.75) {
  if (!candidate || !candidate.trim()) return false;
  const candidateClean = clean(candidate);
  for (const other of used) {
    const otherClean = clean(other);
    if (candidateClean === otherClean) return false;
    // Check text similarity (gram-based)
    if (textSimilarity(candidateClean, otherClean) > similarityThreshold) return false;
    // Check structural pattern similarity (stricter check for core quotes)
    if (isSameStructureTemplate(candidateClean, otherClean, strictStructureThreshold)) return false;
  }
  return true;
}

function isFinanceGroup(groupProfile) {
  return groupProfile?.groupType === "财税审计AI实务群";
}

function isFinanceSuppressedKeyword(term) {
  return /^(学习|方法|流程|营销|用户|产品|项目|运营|增长|商业|方案|社群|数据|案例|行动)$/.test(clean(term));
}

const financeRelevantPattern = /财税|财务|税务|增值税|退税|纳税|申报|会计|审计|注会|CPA|套期|金融资产|风险评估|内部控制|重大错报|成本核算|换汇成本|预算|采购|高新技术企业|DRG|医院|回扣|资产|负债|所有者权益|利润|收入|货币|财富|股东|出资|诉讼|工资|社保|AI|AIGC|模型|工具|智能体|Anthropic|Claude|OpenAI|MiniMax|API|自动化/i;
const financeOffTopicPattern = /彩礼|单身|泡妞|老婆|QQ音乐|轻音少女|躺平|古玩字画|牛马|日本笑话|苏联笑话|手机用户|QQ会员/i;

function isFinanceRelevantText(value) {
  const text = clean(value);
  return financeRelevantPattern.test(text) && !financeOffTopicPattern.test(text);
}

function mergeKeywords(data, groupProfile) {
  const map = new Map();
  const add = (rawTerm, rawCount = 1, source = "", specificity = 0) => {
    const term = clean(rawTerm);
    const normalized = normalizedToken(term);
    if (!term || !normalized || isKeywordNoise(term)) return;
    if (isFinanceGroup(groupProfile) && isFinanceSuppressedKeyword(term)) return;
    if (isFinanceGroup(groupProfile) && !isFinanceRelevantText(term)) return;
    const count = Math.max(1, Number(rawCount || 1));
    const current = map.get(normalized) || { term, count: 0, source, specificity: 0 };
    current.count = Math.max(current.count, count);
    current.source = current.source || source;
    current.specificity = Math.max(current.specificity || 0, Number(specificity || 0));
    map.set(normalized, current);
  };

  for (const item of data.topKeywords || []) add(item.term, item.count, item.source || "data", item.specificity);
  for (const item of groupProfile?.topicSignals?.topTerms || []) add(item.term, item.count, item.source || "profile", item.specificity);
  for (const item of groupProfile?.topicSignals?.uniqueEntities || []) add(item.term, item.count, item.source || "unique", item.specificity);

  return [...map.values()]
    .sort((a, b) => {
      const countDiff = Number(b.count || 0) - Number(a.count || 0);
      if (countDiff) return countDiff;
      const specificDiff = Number(b.specificity || 0) - Number(a.specificity || 0);
      if (specificDiff) return specificDiff;
      return clean(a.term).localeCompare(clean(b.term), "zh-Hans-CN");
    })
    .slice(0, 14);
}

function keyEntities(groupProfile, data, keywordRecords = []) {
  const fromKeywords = keywordRecords.map((item) => item.term);
  const fromProfile = (groupProfile?.topicSignals?.uniqueEntities || []).map((item) => item.term);
  const fromData = (data.topKeywords || []).map((item) => item.term);
  const seen = new Set();
  const out = [];
  for (const term of [...fromKeywords, ...fromProfile, ...fromData]) {
    const text = clean(term);
    const normalized = normalizedToken(text);
    if (!text || isKeywordNoise(text) || seen.has(normalized)) continue;
    if (isFinanceGroup(groupProfile) && isFinanceSuppressedKeyword(text)) continue;
    seen.add(normalized);
    out.push(text);
  }
  return out;
}

function titleFor(groupType, entities, data) {
  const lead = entities[0] || data.topKeywords?.[0]?.term || "本期讨论";
  const next = entities[1] || "";
  if (groupType === "财税审计AI实务群") {
    const financeLead = entities.find((item) => /风险评估|注会|CPA|审计|财税|税务|增值税|退税|纳税|申报|会计|套期/i.test(item));
    const aiLead = entities.find((item) => /AI|AIGC|模型|智能体|Anthropic|OpenAI|Claude|DeepSeek/i.test(item));
    if (financeLead && aiLead) return `${aiLead}资讯与${financeLead}的实务判断`;
    if (/审计|风险|内部控制|注会|CPA/i.test(`${lead} ${next}`)) {
      return `${lead}里的审计学习与风险判断`;
    }
    if (/税|财税|增值税|退税|纳税|申报/.test(`${lead} ${next}`)) {
      return `${lead}里的财税实务判断`;
    }
    return next ? `${lead}与${next}的实务判断` : `${lead}里的财税审计观察`;
  }
  if (/数据|BI|分析|Excel|Power BI|Tableau/i.test(groupType || "")) {
    return next ? `${lead}与${next}的落地判断` : `${lead}里的数据实践`;
  }
  if (groupType === "学习成长群") return `${lead}里的学习复盘`;
  if (groupType === "AI工具群") return `${lead}工具线的落地判断`;
  if (groupType === "项目协作群") return `${lead}推进中的决策与阻塞`;
  if (groupType === "运营增长群") return `${lead}场景里的用户反馈`;
  if (groupType === "课程课堂群") return `${lead}学习现场的答疑与练习`;
  if (groupType === "设计创作群") return `${lead}表达与版式打磨`;
  if (groupType === "生活互助群") return `${lead}相关的互助与共鸣`;
  return `${lead}相关讨论`;
}

function summaryFor(groupProfile, entities, data, themes = []) {
  const focus = (groupProfile?.reportFocus || []).slice(0, 3).join("、");
  const lead = entities.slice(0, 4).join(" / ") || (data.topKeywords || []).slice(0, 4).map((item) => item.term).join(" / ");
  const contributors = (data.contributors || []).slice(0, 3).map((item) => item.name).filter(Boolean).join("、");
  const themeText = themes.slice(0, 3).map((item) => item.title).join("、");
  if (groupProfile?.groupType === "财税审计AI实务群") {
    return `本期讨论围绕 ${lead} 展开，重点不是罗列资料链接，而是把财税口径、审计学习和 AI 资讯放进实务判断里复盘。`;
  }
  if (/数据|BI|分析|Excel|Power BI|Tableau/i.test(groupProfile?.groupType || "")) {
    return `讨论没有停留在工具名，主线落在 ${lead}：一边验证数据、模型与代码的可用性，一边讨论价格成本、项目推进和经验差异。`;
  }
  if (groupProfile?.groupType === "项目协作群") {
    return `围绕 ${lead} 展开的讨论，重点落在${focus || "进展、阻塞和下一步动作"}，由 ${contributors || "多位成员"} 推动。`;
  }
  if (groupProfile?.groupType === "运营增长群") {
    return `本期讨论把 ${lead} 放进用户反馈和增长动作里观察，重点是从交流中提炼下一轮可测试动作。`;
  }
  if (groupProfile?.groupType === "设计创作群") {
    return `本期讨论集中在 ${lead} 的表达效果，重点是把主观审美反馈翻译成可执行的版式与配色判断。`;
  }
  if (groupProfile?.groupType === "AI工具群") {
    return `本期讨论围绕 ${lead} 的真实使用场景展开，重点是把工具体验拆成可验证的判断和下一步实验。`;
  }
  if (groupProfile?.groupType === "课程课堂群") {
    return `本期讨论围绕 ${lead} 的知识点和练习反馈展开，适合整理成课后复习索引。`;
  }
  if (groupProfile?.groupType === "生活互助群") {
    return `本期讨论围绕 ${lead} 形成互助线索，重点是把日常经验整理成彼此可带走的建议。`;
  }
  return `讨论集中在 ${lead}，主要沉淀出${themeText || focus || "高频问题、成员贡献和可复盘线索"}。`;
}

function financeQuoteFromText(text, fallback = "") {
  const source = clean(text);
  if (/金融资产|风险.*报酬|现金流量|所有权/.test(source)) return "金融资产转移要比较风险和报酬是否显著改变。";
  if (/风险评估|内部控制|重大错报|审计抽样/.test(source)) return "审计学习要回到风险识别、抽样方法和证据判断。";
  if (/增值税|退税|留抵|销项税额|进项税额|申报/.test(source)) return "税务申报要先对齐税额、留抵和申报口径。";
  if (/套期|确认和计量|会计教材|准则/.test(source)) return "会计准则要放进具体业务和计量边界里判断。";
  if (/财税/.test(source)) return "财税判断要同时看政策大势、业务位置和执行条件。";
  if (/DRG|医院|回扣|医生/.test(source)) return "医疗场景里的财务判断，要看制度变化和利益约束。";
  if (/AI|模型|工具|Anthropic|Claude|MiniMax|智能体/i.test(source)) return "AI线索要回到真实任务，先看质量、边界和稳定性。";
  return fallback;
}

function coverHookFor(groupProfile, entities) {
  const lead = entities[0] || groupProfile?.domain || "本期讨论";
  if (groupProfile?.coverHookHint) return short(groupProfile.coverHookHint, 26);
  return `把${lead}整理成可带走的判断。`;
}

function removeMetricPhrases(value, data = {}) {
  const total = Number(data.totalMessages || 0);
  const memberCount = Number(data.memberCount || 0);
  let text = clean(value)
    .replace(/本期\s*\d+\s*条有效讨论[，,、]?\s*/g, "")
    .replace(/本月\s*\d+\s*条有效讨论[，,、]?\s*/g, "")
    .replace(/\d+\s*位成员参与[，,、]?\s*/g, "")
    .replace(/主力贡献占比\s*\d+(?:\.\d+)?%[，,、。]?\s*/g, "")
    .replace(/\d+(?:\.\d+)?%/g, "");
  if (total) text = text.replace(new RegExp(`\\b${total}\\b\\s*条?`, "g"), "");
  if (memberCount) text = text.replace(new RegExp(`\\b${memberCount}\\b\\s*位?`, "g"), "");
  return text.replace(/\s+/g, " ").replace(/^[，,、。；;：:]+|[，,、；;：:]+$/g, "").trim();
}

function sentenceComplete(value, fallback, max = 58) {
  let text = removeMetricPhrases(value)
    .replace(/[“”"]/g, "")
    .replace(/\s+/g, " ")
    .trim();
  if (!text) text = fallback;
  text = text.replace(/[…。！？!?；;]+$/g, "");
  if (text.length > max) {
    const parts = text.split(/[，,、；;]/).map((item) => item.trim()).filter(Boolean);
    let next = "";
    for (const part of parts) {
      if (!next) next = part.length <= max ? part : part.slice(0, max);
      else if (`${next}，${part}`.length <= max) next = `${next}，${part}`;
      else break;
    }
    text = next || text.slice(0, max);
  }
  return punctuate(text.replace(/[…]+$/g, ""));
}

function polishQuote(value, entities, fallback, options = {}) {
  const text = stripNoise(value)
    .replace(/^(今日思考|我的理解是|我对此的理解是|简单说就是)[:：]\s*/g, "")
    .replace(/[。！？!?]$/g, "")
    .trim();
  if (!text) return fallback;
  if (/腾讯会议|会议密码|点击链接|夸克|网盘|提取码|教程合集|课程合集|资料合集|直播|回放|pdf|epub|zip|@所有人/i.test(text)) return fallback;
  const hasJudgement = /应该|需要|可以|不能|关键|本质|因为|所以|发现|意识到|建议|案例|模型|方法|工具|行动|复盘|数据|场景|需求|用户|设计|学习|经验|项目|价格|成本/.test(text);
  if (options.preserveActual) {
    const financeLine = financeQuoteFromText(text, "");
    if (financeLine) return financeLine;
    if (text.length >= 6 && text.length <= 42 && hasJudgement) return punctuate(text);
    if (text.length >= 6 && text.length <= 54 && !/营销才有判断|先看清机制|工具要放回/.test(text)) return punctuate(text);
  }
  if ((text.match(/#[0-9A-Fa-f]{3,8}/g) || []).length >= 2) {
    const lead = entities.find((term) => text.includes(term)) || "指标";
    return `${lead}相关讨论要先保证口径清晰。`;
  }
  const lead = entities.find((term) => text.includes(term)) || entities[0] || "";
  const patterns = [
    [/价格|成本|采购|低价|收费|花钱/, "价格不是单点数字，背后还有采购、规模和长期成本。"],
    [/财税|税务|增值税|退税|纳税|申报/, "财税问题要先对齐口径，再判断能不能落地。"],
    [/审计|风险评估|内部控制|重大错报|注会|CPA/i, "审计学习要回到风险识别和证据判断。"],
    [/会计|套期|金融资产|确认和计量/, "会计判断要同时看准则、场景和风险边界。"],
    [/项目|推进|流程|业务|老板|团队/, "先把业务口径说清楚，再判断能不能推进。"],
    [/案例.*真实|真实.*案例|数据/, "先补真实数据，再判断模型是否典型。"],
    [/需求|场景/, "需求一进场景，判断才会变清楚。"],
    [/模型树学习法|拼图|因果|系统思考|本质思考/, "学习要先拆因果，再走向系统和本质。"],
    [/修剪.*知识.*清晰|知识.*变清晰|学习方法太笨/, "修剪知识的过程，也是把判断变清晰的过程。"],
    [/成事学|新陈代谢|存量|流入.*流出|系统生存发展/, "理论要放进系统生长里，才算真正走通。"],
    [/终身记录|模型树.*行动图.*日记路/, "长期记录，才会把认知、行动和修心连起来。"],
    [/软件自动化|自动化/, "自动化要回到真实流程里验证价值。"],
    [/工具|AI|自动化|代码|接口/, "工具要回到真实任务里验证质量和边界。"],
    [/模型|认知|原理/, "先看清问题机制，再选择处理方法。"],
    [/复盘|记录|长期|经验/, "记录不是结尾，是下一次行动的起点。"],
    [/设计|版式|配色|报表|视觉/, "好看的前提，是信息先站稳。"],
    [/用户|增长|转化/, "用户反馈，是下一轮动作的入口。"]
  ];
  for (const [pattern, quote] of patterns) {
    if (pattern.test(text)) return quote;
  }
  if ((options.preserveActual || hasJudgement) && text.length >= 6 && text.length <= 42) return punctuate(text);
  if (options.preserveActual && text.length > 42 && text.length <= 62 && hasJudgement) return punctuate(short(text, 42));
  if (text.length <= 36) return `${text}。`;
  return lead ? `先把${lead}说清楚，再推进下一步。` : short(`${text}。`, 34);
}

function chooseObservationQuotes(messages, entities, limit, groupProfile = null) {
  const candidates = [];
  for (const message of messages || []) {
    for (const sentence of splitSentences(message.content)) {
      if (/腾讯会议|会议密码|点击链接|夸克|网盘|提取码|教程合集|课程合集|资料合集|直播|回放|pdf|epub|zip|@所有人/i.test(sentence)) continue;
      if (isFinanceGroup(groupProfile) && !isFinanceRelevantText(sentence)) continue;
      let score = Math.min(sentence.length, 70);
      if (sentence.length >= 10 && sentence.length <= 54) score += 24;
      if (/应该|需要|可以|不能|关键|本质|因为|所以|发现|意识到|建议|案例|模型|方法|工具|行动|复盘|数据|场景|需求|用户|设计|学习/.test(sentence)) score += 26;
      for (const entity of entities) {
        if (sentence.includes(entity)) score += 18;
      }
      const evidence = evidenceFromMessage(message);
      candidates.push({
        name: clean(message.senderName || "未知成员"),
        quote: polishQuote(sentence, entities, short(sentence, 34), { preserveActual: true }),
        source: short(sentence, 90),
        time: clean(message.time),
        ...sourceAnchorFromEvidence(evidence),
        score
      });
    }
  }
  const picked = [];
  for (const item of candidates.sort((a, b) => b.score - a.score)) {
    if (picked.some((other) => textSimilarity(other.quote, item.quote) > 0.72)) continue;
    picked.push(item);
    if (picked.length >= limit) break;
  }
  return picked.map(({ name, quote, source, time, sourceMessageIds, sourceSender, sourceTime, sourceTextHash }) => ({
    name,
    quote,
    source,
    time,
    sourceMessageIds,
    sourceSender,
    sourceTime,
    sourceTextHash
  }));
}

const themeDefs = [
  {
    id: "financeTax",
    title: "财税审计实务判断",
    lane: "实务线",
    label: "财税 / 审计 / 准则",
    pattern: /财税|财务|税务|增值税|出口退税|纳税|申报|会计|注会|CPA|套期|金融资产|审计|风险评估|内部控制|重大错报|高新技术企业|CFO/i
  },
  {
    id: "tools",
    title: "工具与模型落地",
    lane: "落地线",
    label: "工具 / 模型 / 代码",
    pattern: /AI|AIGC|模型|代码|skill|工具|接口|平台|Excel|Power\s*BI|DAX|Tableau|数据|报表|自动化/i
  },
  {
    id: "cost",
    title: "价格与成本边界",
    lane: "边界线",
    label: "价格 / 成本 / 服务",
    pattern: /价格|成本|低价|免费|收费|采购|接口|亏损|花钱|服务|会员|白嫖/i
  },
  {
    id: "project",
    title: "项目与协作现实",
    lane: "协作线",
    label: "项目 / 流程 / 业务",
    pattern: /项目|流程|推进|业务|老板|团队|需求|岗位|招聘|同事|协作|交付/i
  },
  {
    id: "learning",
    title: "经验与学习节奏",
    lane: "经验线",
    label: "学习 / 经验 / 能力",
    pattern: /学习|经验|能力|练习|知识|课程|理解|新手|教学|复盘|方法/i
  },
  {
    id: "design",
    title: "表达与设计判断",
    lane: "表达线",
    label: "设计 / 用户 / 视觉",
    pattern: /设计|用户|视觉|好看|版式|配色|自定义|表达|信息|展示/i
  }
];

const financeThemeIds = new Set(["financeTax", "tools", "cost"]);

function analyzeThemes(messages, keywordRecords, groupProfile = null) {
  const allowedThemeDefs = isFinanceGroup(groupProfile)
    ? themeDefs.filter((theme) => financeThemeIds.has(theme.id))
    : themeDefs;
  const scored = allowedThemeDefs.map((theme) => {
    const matchedMessages = (messages || []).filter((message) => {
      const text = stripNoise(message.content);
      if (isFinanceGroup(groupProfile) && !isFinanceRelevantText(text)) return false;
      return theme.pattern.test(text);
    });
    const terms = keywordRecords
      .filter((item) => theme.pattern.test(clean(item.term)))
      .filter((item) => !isFinanceGroup(groupProfile) || isFinanceRelevantText(item.term))
      .slice(0, 5)
      .map((item) => item.term);
    const samples = [];
    for (const message of matchedMessages.slice(0, 80)) {
      for (const sentence of splitSentences(message.content)) {
        if (!theme.pattern.test(sentence) || /腾讯会议|直播|回放|@所有人/i.test(sentence) || keywordNoisePattern.test(sentence)) continue;
        if (isFinanceGroup(groupProfile) && !isFinanceRelevantText(sentence)) continue;
        if (stripNoise(sentence).length < 8) continue;
        const evidence = evidenceFromMessage(message);
        samples.push({
          name: clean(message.senderName || "群成员"),
          time: clean(message.time),
          text: short(sentence, 64),
          ...sourceAnchorFromEvidence(evidence)
        });
      }
    }
    return {
      ...theme,
      count: matchedMessages.length,
      terms,
      samples,
      score: matchedMessages.length * 4 + terms.reduce((sum, term) => {
        const record = keywordRecords.find((item) => item.term === term);
        return sum + Number(record?.count || 1);
      }, 0)
    };
  }).filter((item) => item.score > 0);

  return scored.sort((a, b) => b.score - a.score).slice(0, 5);
}

function themeTerms(theme, keywordRecords) {
  const terms = theme?.terms?.length
    ? theme.terms
    : keywordRecords.filter((item) => theme?.pattern?.test(clean(item.term))).map((item) => item.term);
  return terms.slice(0, 3).join(" / ") || theme?.label || "本期讨论";
}

function themeBody(theme, keywordRecords, data, groupProfile = null) {
  const terms = themeTerms(theme, keywordRecords);
  if (!theme) return short(data.mainTopic?.summary || "本期讨论已完成清洗和提炼。", 64);
  if (isFinanceGroup(groupProfile) && theme.id === "tools") return `${terms} 更适合作为背景线索：先看 AI 资讯和工具边界，再回到财税审计任务里判断是否可用。`;
  if (theme.id === "tools") return `${terms} 是高频信号，讨论重点从“用什么工具”转向质量、限制和能否放进真实任务。`;
  if (theme.id === "financeTax") return `${terms} 把讨论拉回实务现场：先对齐财税口径、准则依据和审计风险，再判断能否落地。`;
  if (theme.id === "cost") return `${terms} 反复出现，大家关心的不是单纯便宜，而是接口采购、服务成本和长期可持续。`;
  if (theme.id === "project") return `${terms} 把话题拉回真实协作：项目怎么推进、业务如何说清楚、经验差异会怎样影响结果。`;
  if (theme.id === "learning") return `${terms} 提醒本期复盘要看成员基础和吸收速度，不能只留下结论而丢掉路径。`;
  if (theme.id === "design") return `${terms} 相关讨论更像可用性判断：信息先站稳，视觉和实现才有意义。`;
  return `${terms} 构成了本期可带走的讨论线索。`;
}

function buildReportInsights(themes, keywordRecords, data) {
  const selected = selectThemes(themes, keywordRecords, 3);
  while (selected.length < 3 && keywordRecords[selected.length]) {
    const item = keywordRecords[selected.length];
    selected.push({
      id: `keyword-${selected.length}`,
      title: `${item.term}信号`,
      label: item.term,
      terms: [item.term],
      count: item.count
    });
  }
  return selected.slice(0, 3).map((theme) => ({
    title: theme.title,
    body: theme.id?.startsWith("keyword-")
      ? `${theme.terms[0]} 出现 ${theme.count} 次，适合作为后续复盘的独立标签，而不是混进群名或工具分类里。`
      : themeBody(theme, keywordRecords, data, data.groupProfile),
    terms: theme.terms || []
  }));
}

function selectThemes(themes, keywordRecords, limit) {
  const selected = [];
  const add = (theme) => {
    if (theme && !selected.some((item) => item.id === theme.id)) selected.push(theme);
  };
  const byId = (id) => themes.find((theme) => theme.id === id);
  const keywordText = keywordRecords.slice(0, 10).map((item) => item.term).join(" ");

  add(themes[0]);
  if (/财税|财务|税务|增值税|出口退税|纳税|申报|会计|注会|CPA|审计|风险评估|内部控制|套期/i.test(keywordText)) add(byId("financeTax"));
  if (/价格|成本|低价|采购|收费/.test(keywordText)) add(byId("cost"));
  if (/项目|流程|业务|岗位|经验/.test(keywordText)) add(byId("project"));
  for (const theme of themes) add(theme);
  return selected.slice(0, limit);
}

function pickQuoteForTheme(theme, quotes, used) {
  for (const item of quotes || []) {
    const key = `${item.name || ""}|${item.quote || ""}`;
    const text = `${item.quote || ""} ${item.source || ""}`;
    if (used.has(key) || !theme.pattern.test(text)) continue;
    used.add(key);
    return item;
  }
  for (const sample of theme.samples || []) {
    const key = `${sample.name || ""}|${sample.text || ""}`;
    if (used.has(key)) continue;
    used.add(key);
    return {
      name: sample.name,
      quote: sample.text,
      source: sample.text,
      time: sample.time,
      sourceMessageIds: sample.sourceMessageIds || [],
      sourceSender: sample.sourceSender || sample.name || "",
      sourceTime: sample.sourceTime || sample.time || "",
      sourceTextHash: sample.sourceTextHash || ""
    };
  }
  return null;
}

function themeEntityList(theme, keywordRecords) {
  return themeTerms(theme, keywordRecords)
    .split(/\s*\/\s*/)
    .map((item) => clean(item))
    .filter(Boolean);
}

function laneTextFromQuote(theme, quote, fallbackText, keywordRecords) {
  const entities = themeEntityList(theme, keywordRecords);
  const quoteText = stripNoise(quote?.quote || "");
  const source = stripNoise(quote?.source || "");
  const sourceText = source && normalizedToken(source) !== normalizedToken(quoteText)
    ? `${quoteText} ${source}`
    : (source || quoteText);
  const sentences = splitSentences(sourceText)
    .filter((sentence) => sentence.length >= 6 && !/^\d{4}[./-]\d{1,2}[./-]\d{1,2}/.test(sentence));
  const themed = sentences.find((sentence) => theme?.pattern?.test(sentence))
    || sentences[0]
    || stripNoise(quote?.quote || "");
  const polished = polishQuote(themed, entities, "", { preserveActual: true });
  const text = removeMetricPhrases(polished || themed || "");
  if (text) return sentenceComplete(text, fallbackText, 54);
  return sentenceComplete(fallbackText, fallbackText, 54);
}

function laneItems(theme, keywordRecords, quotes, used, usedTexts, isMonthly, groupProfile = null) {
  const count = isMonthly ? 3 : 2;
  const byTheme = {
    financeTax: [
      ["财税口径", "先把税务、会计和业务口径对齐，再判断问题该怎么处理。"],
      ["审计风险", "审计学习要落在风险识别、证据判断和准则边界上。"],
      ["AI实务", "AI资讯只有回到财税审计场景里，才会变成可用线索。"]
    ],
    tools: [
      ["任务验证", "把工具放回具体任务里，先看质量、限制和稳定性。"],
      ["模型落地", "模型讨论要回到真实场景，而不是停在工具名称。"],
      ["实现边界", "工具越多，越要把调用成本、流程约束和产出标准写清楚。"]
    ],
    cost: [
      ["价格边界", "价格讨论背后是接口采购、使用规模和服务可持续。"],
      ["成本意识", "低价不等于低成本，长期维护和稳定交付也要算进去。"],
      ["选择口径", "选工具不能只看单次费用，还要比较真实使用强度。"]
    ],
    project: [
      ["项目推进", "先把项目目标、角色和上下文说清楚，再谈推进。"],
      ["流程补位", "流程不是形式，是把分散经验变成可交接动作。"],
      ["协作现实", "成员经验差异会影响交付节奏，复盘要保留具体场景。"]
    ],
    learning: [
      ["经验差异", "每个人基础不同，学习反馈要区分路径而不是只看结果。"],
      ["练习复盘", "知识点需要在真实案例里练，才会从概念变成判断。"],
      ["吸收节奏", "把问题拆小、记录过程，比一次性给答案更容易复用。"]
    ],
    design: [
      ["信息优先", "好看的前提，是指标、关系和阅读顺序先站稳。"],
      ["用户视角", "视觉对象和报表设计要先按使用者理解来组织。"],
      ["表达控制", "样式服务于判断，不应抢走数据和业务含义。"]
    ]
  };
  const financeToolSpecs = [
    ["AI资讯", "把 AI 资讯当作背景线索，先判断与财税审计任务是否有关。"],
    ["工具边界", "工具能力需要回到质量、成本和稳定性里验证。"],
    ["效率反问", "效率提升之后，还要观察焦虑、工作量和真实收益。"]
  ];
  const specs = isFinanceGroup(groupProfile) && theme.id === "tools"
    ? financeToolSpecs
    : (byTheme[theme.id] || [[theme.title, themeBody(theme, keywordRecords, {}, groupProfile)]]);
  return specs.slice(0, count).map(([tag, text]) => {
    const quote = pickQuoteForTheme(theme, quotes, used);
    let itemText = laneTextFromQuote(theme, quote, text, keywordRecords);
    if (usedTexts.some((value) => textSimilarity(value, itemText) > 0.78)) {
      itemText = sentenceComplete(text, text, 54);
    }
    if (usedTexts.some((value) => textSimilarity(value, itemText) > 0.78)) {
      itemText = sentenceComplete(`${tag}：${text}`, text, 54);
    }
    usedTexts.push(itemText);
    return {
      tag,
      text: itemText,
      sourceName: quote?.name || "聊天记录",
      sourceTime: quote?.time || "",
      quote: quote?.quote || "",
      sourceMessageIds: quote?.sourceMessageIds || [],
      sourceSender: quote?.sourceSender || quote?.name || "",
      sourceTextHash: quote?.sourceTextHash || ""
    };
  });
}

function buildReportLanes(themes, keywordRecords, quotes, data, groupProfile = null) {
  const selected = selectThemes(themes, keywordRecords, 2);
  const fallbackThemes = isFinanceGroup(groupProfile)
    ? themeDefs.filter((theme) => financeThemeIds.has(theme.id))
    : themeDefs;
  while (selected.length < 2) selected.push(fallbackThemes[selected.length % fallbackThemes.length]);
  const used = new Set();
  const usedTexts = [];
  const isMonthly = /monthly|月/.test(`${data.reportType || ""} ${data.periodLabel || data.date || ""}`);
  return selected.slice(0, 2).map((theme) => ({
    name: theme.lane || "观点线",
    label: theme.label || theme.title,
    tone: theme.id === "cost" ? "var(--coral)" : theme.id === "project" ? "var(--gold)" : theme.id === "learning" ? "var(--plum)" : theme.id === "design" ? "var(--teal)" : "var(--blue)",
    items: laneItems(theme, keywordRecords, quotes, used, usedTexts, isMonthly, groupProfile)
  }));
}

function relevantContributorTerms(person, rawQuote, entities, groupProfile = null) {
  const terms = (person.terms || []).map((item) => clean(item.term)).filter(Boolean);
  if (!isFinanceGroup(groupProfile)) return terms;
  const filtered = terms.filter((term) => isFinanceRelevantText(term));
  if (filtered.length) return filtered;
  const quote = stripNoise(rawQuote);
  const inferred = [];
  if (/DRG|医院|回扣/.test(quote)) inferred.push("医疗财务");
  if (/金融资产|风险.*报酬|现金流量|所有权/.test(quote)) inferred.push("金融资产");
  if (/风险评估|内部控制|重大错报|审计抽样/.test(quote)) inferred.push("审计风险");
  if (/增值税|退税|留抵|销项税额|进项税额|申报/.test(quote)) inferred.push("税务申报");
  if (/财税/.test(quote)) inferred.push("财税");
  if (/AI|AIGC|模型|工具|智能体|Anthropic|Claude|OpenAI|MiniMax|API|自动化/i.test(quote)) inferred.push("AI工具");
  if (inferred.length) return inferred;
  return entities.filter((term) => isFinanceRelevantText(term)).slice(0, 2);
}

function contributorTermRecords(person, rawQuote, entities, groupProfile = null) {
  if (!isFinanceGroup(groupProfile)) return person.terms || [];
  const sourceCounts = new Map((person.terms || [])
    .map((item) => [clean(item.term), Math.max(1, Number(item.count || 1))])
    .filter(([term]) => term && !isFinanceSuppressedKeyword(term) && isFinanceRelevantText(term)));
  const terms = relevantContributorTerms(person, rawQuote, entities, groupProfile)
    .filter((term) => term && !isFinanceSuppressedKeyword(term) && isFinanceRelevantText(term));
  const seen = new Set();
  const records = [];
  for (const term of terms) {
    const normalized = normalizedToken(term);
    if (!normalized || seen.has(normalized)) continue;
    seen.add(normalized);
    records.push({
      term,
      count: sourceCounts.get(term) || sourceCounts.get(term.replace(/^AI工具$/, "AI")) || 1
    });
  }
  return records.slice(0, 4);
}

function contributorEvidence(person, rawQuote, messages) {
  const targetName = normalizedToken(person.name || "");
  const targetId = normalizedToken(person.id || person.senderId || "");
  const quoteToken = normalizedToken(rawQuote || "");
  const candidates = (messages || []).filter((message) => {
    const name = normalizedToken(message.senderName || message.sender || "");
    const id = normalizedToken(message.senderId || message.id || message.wxid || "");
    return (targetId && id === targetId) || (targetName && name === targetName);
  }).map((message) => {
    const contentToken = normalizedToken(message.content || "");
    let score = 0;
    if (quoteToken && contentToken.includes(quoteToken.slice(0, Math.min(18, quoteToken.length)))) score += 40;
    score += Math.min(30, clean(message.content || "").length / 8);
    if (/应该|需要|可以|不能|关键|本质|判断|方法|工具|模型|AI|财税|审计|成本|用户|产品|项目/.test(message.content || "")) score += 12;
    return { message, score };
  }).sort((a, b) => b.score - a.score);
  return evidenceFromMessage(candidates[0]?.message || null);
}

function contributorSummary(person, rawQuote, entities = [], groupProfile = null) {
  const terms = relevantContributorTerms(person, rawQuote, entities, groupProfile);
  const termText = terms.slice(0, 2).join("、") || "本期主题";
  const joined = `${termText} ${stripNoise(rawQuote)}`;
  if (/财税|财务|税务|增值税|退税|纳税|申报|会计|审计|注会|CPA|套期|风险评估|内部控制|DRG|医院|回扣/i.test(joined)) {
    return `围绕 ${termText} 补充财税审计口径和实务判断。`;
  }
  if (/价格|成本|低价|收费|采购|花钱/.test(joined)) return `把 ${termText} 拉回成本、选择口径和可持续性。`;
  if (isFinanceGroup(groupProfile) && /AI|GPT|模型|代码|接口|工具/i.test(joined)) return `围绕 ${termText} 补充 AI 应用边界，并回到财税审计任务里验证。`;
  if (/项目|流程|业务|岗位|招聘|协作|经验/.test(joined)) return `围绕 ${termText} 补充项目推进、流程和经验判断。`;
  if (/数据|报表/i.test(joined)) return `围绕 ${termText} 补充证据、口径和判断依据。`;
  if (/AI|GPT|模型|代码|接口|工具/i.test(joined)) return `围绕 ${termText} 跟进工具能力，并提醒回到任务验证。`;
  if (/学习|课程|能力|练习|复盘/.test(joined)) return `围绕 ${termText} 补充学习路径和吸收节奏。`;
  if (isFinanceGroup(groupProfile)) return `围绕 ${termText} 补充可回到财税审计任务验证的线索。`;
  const quote = stripNoise(rawQuote);
  return quote ? `留下“${short(quote, 20)}”的现场判断。` : `围绕 ${termText} 补充了可复盘判断。`;
}

function contributorCoreSummary(person, rawQuote, entities, groupProfile = null) {
  const terms = relevantContributorTerms(person, rawQuote, entities, groupProfile);
  const termText = terms.slice(0, 2).join("、") || entities.slice(0, 2).join("、") || "本期主题";
  const joined = `${termText} ${stripNoise(rawQuote)} ${person.summary || ""}`;
  let summary = "";
  if (/模型树/.test(joined) && /行动图/.test(joined) && /日记路/.test(joined)) {
    summary = "把模型树、行动图、日记路串成认知、行动与复盘路径";
  } else if (/财税|财务|税务|增值税|退税|纳税|申报|会计|审计|注会|CPA|套期|风险评估|内部控制|DRG|医院|回扣/i.test(joined)) {
    summary = `围绕${termText}补充准则口径、风险识别和实务判断`;
  } else if (isFinanceGroup(groupProfile) && /AI|模型|代码|工具|接口/.test(joined)) {
    summary = `把${termText}作为背景线索，回到财税审计任务里验证边界`;
  } else if (/营销|需求|场景|判断/.test(joined)) {
    summary = `把${termText}放回具体场景，推动讨论从泛聊走向判断`;
  } else if (/学习|方法|经验|复盘/.test(joined)) {
    summary = `围绕${termText}补充学习路径，让经验能够被复盘`;
  } else if (/AI|模型|代码|工具|接口/.test(joined)) {
    summary = `把${termText}放进真实任务，检验质量、限制和稳定性`;
  } else if (/项目|流程|业务|协作/.test(joined)) {
    summary = `围绕${termText}拆出项目推进、流程约束和协作判断`;
  } else {
    summary = stripNoise(rawQuote) || person.summary || `围绕${termText}提供可复盘判断`;
  }
  return sentenceComplete(summary, `围绕${termText}提供可复盘判断`, 48);
}

function conciseActualLine(rawQuote) {
  const sentences = splitSentences(rawQuote)
    .filter((sentence) => sentence.length >= 6 && sentence.length <= 42)
    .filter((sentence) => !/腾讯会议|直播|回放|pdf|epub|zip|@所有人|http/i.test(sentence))
    .sort((a, b) => {
      const score = (value) => {
        let total = 0;
        if (/先|再|才|要|不要|不能|需要|应该|关键|本质|判断|方法|行动|复盘|场景|模型|学习/.test(value)) total += 20;
        if (value.length >= 10 && value.length <= 30) total += 10;
        if (/哈哈|谢谢|辛苦|收到|好的|可以的/.test(value)) total -= 20;
        return total;
      };
      return score(b) - score(a);
    });
  const picked = sentences[0] || "";
  if (!picked) return "";
  return sentenceComplete(picked, "", 34);
}

function contributorCoreQuote(person, rawQuote, entities, used = [], groupProfile = null) {
  const terms = relevantContributorTerms(person, rawQuote, entities, groupProfile);
  const termText = terms.slice(0, 2).join("、") || entities.slice(0, 2).join("、") || "问题";
  const joined = `${termText} ${stripNoise(rawQuote)} ${person.summary || ""}`;
  const candidates = [];
  const add = (value) => {
    const text = sentenceComplete(value, "", 34);
    if (!text || text.length < 8) return;
    if (/腾讯会议|直播|回放|pdf|epub|zip|@所有人|http/i.test(text)) return;
    if (candidates.some((item) => textSimilarity(item, text) > 0.72)) return;
    candidates.push(text);
  };

  const actual = conciseActualLine(rawQuote);
  if (isFinanceGroup(groupProfile)) {
    const financeLine = financeQuoteFromText(joined, "");
    if (financeLine) add(financeLine);
    if (/AI|GPT|模型|代码|工具|接口/i.test(joined)) add("AI线索要回到真实任务里验证边界");
    add(`把${termText}放回原始问题，再判断价值`);
    if (actual && isFinanceRelevantText(actual) && !/营销才有判断|先看清机制|工具要放回/.test(actual)) add(actual);
    const picked = candidates.find((line) => isNewCoreQuote(line, used, 0.56, 0.75))
      || candidates.find((line) => used.every((other) => clean(other) !== clean(line)))
      || candidates[0]
      || "";
    if (picked) used.push(picked);
    return picked;
  }
  if (/学习方法|知识|修剪|清晰|吸收|练习/.test(joined)) add("知识要在修剪中变清晰，才会变成判断");
  if (/财税|税务|增值税|退税|纳税|申报/.test(joined)) add("先对齐财税口径，再判断处理路径");
  if (/审计|风险评估|内部控制|重大错报|注会|CPA/i.test(joined)) add("审计要先识别风险，再寻找证据");
  if (/会计|套期|金融资产|确认和计量/.test(joined)) add("准则要放进具体业务里判断");
  if (/三大人生课题|认知|行动图|日记路|终身记录/.test(joined)) add("认知、行动和复盘，要放进同一条成长路径");
  if (/营销|需求|场景|空手|用户/.test(joined)) add("先把场景说清楚，再判断需求是否成立");
  if (/系统|机制|原理|方法/.test(joined)) add("先看清问题机制，再谈方法");
  if (/AI|GPT|模型|代码|工具|接口/.test(joined)) add("工具要回到真实任务里验证边界");
  if (/项目|流程|业务|协作|推进/.test(joined)) add("流程不是形式，是把经验变成动作");
  if (/成本|价格|采购|低价|收费/.test(joined)) add("低价不等于低成本，稳定交付也要算账");
  if (actual && /先|再|才|要|不要|不能|需要|应该|关键|本质|判断|方法|行动|复盘|场景|模型|学习/.test(actual)) add(actual);
  add(`把${termText}说清楚，才有下一步行动`);

  const picked = candidates.find((line) => isNewCoreQuote(line, used, 0.56, 0.75))
    || candidates.find((line) => used.every((other) => clean(other) !== clean(line)))
    || candidates[0]
    || "";
  if (picked) used.push(picked);
  return picked;
}

function digestFallback(theme, keywordRecords, kind) {
  const terms = themeTerms(theme, keywordRecords).replace(/\s*\/\s*/g, "、") || "本期话题";
  if (theme?.id === "tools") {
    if (kind === "method") return "先别急着追新工具，放回真实任务里看质量、限制和稳定性。";
    if (kind === "follow") return `${terms}还会继续发酵，重点看哪些能力真的进入日常流程。`;
    return "工具热闹只是表层，真正值得记住的是能不能解决手里的任务。";
  }
  if (theme?.id === "financeTax") {
    if (kind === "method") return "先对齐业务事实、准则口径和证据边界，再判断能不能落地。";
    if (kind === "follow") return `${terms}会继续分化，适合按真实案例持续留痕。`;
    return "财税审计判断不靠热词，靠事实、口径和风险一起校准。";
  }
  if (theme?.id === "cost") {
    if (kind === "method") return "把单次价格、使用规模和维护成本放在一起算，选择才不会失真。";
    if (kind === "follow") return `${terms}还会反复出现，关键是把隐性成本说清楚。`;
    return "便宜只是入口，稳定、规模和长期维护才是真账本。";
  }
  if (theme?.id === "project") {
    if (kind === "method") return "先把目标、角色和上下文讲清楚，再讨论推进节奏。";
    if (kind === "follow") return `${terms}值得继续看，真实阻塞往往藏在协作细节里。`;
    return "项目讨论最有价值的部分，是把模糊经验变成可交接动作。";
  }
  if (theme?.id === "learning") {
    if (kind === "method") return "把问题拆小、记录过程，比一次性给答案更容易复用。";
    if (kind === "follow") return `${terms}会继续沉淀，重点看哪些经验能变成稳定路径。`;
    return "学习讨论最值得留下的不是答案，而是形成判断的路径。";
  }
  if (theme?.id === "design") {
    if (kind === "method") return "先让信息站稳，再谈配色、版式和表达情绪。";
    if (kind === "follow") return `${terms}会继续被打磨，重点看信息层级是否更清楚。`;
    return "好看的前提，是信息顺序、视觉重点和使用场景先对齐。";
  }
  if (kind === "method") return `把${terms}拆成问题、证据和判断，才方便复用。`;
  if (kind === "follow") return `${terms}还会继续发酵，值得按真实案例持续观察。`;
  return `${terms}真正有价值的部分，是把聊天变成可带走的判断。`;
}

function badDigestSource(value) {
  const text = clean(value);
  return !text
    || /每日AI资讯|资讯一览|早报|晚报|订阅用户|宣布|发布|推出|上线|更多详情|点击链接|腾讯会议|会议密码|夸克|网盘|提取码|教程合集|课程合集|资料合集|直播|回放|pdf|epub|zip|@所有人/i.test(text)
    || /教材\s*\d+\s*页|第\s*\d+\s*[章节条款]|最后一段|上一段|下一段/.test(text)
    || /^\s*[🔥✨⭐🌟📌👉\-\d.、]+/.test(text);
}

function incompleteDigestEnding(value) {
  return /(?:需|后|和|与|及|或|的|了|是|在|为|到|把|对|从|给|让|将|被|由|但|而|并|、|，|：|:)$/.test(clean(value));
}

function digestCandidateScore(value, theme) {
  const text = stripNoise(value);
  if (badDigestSource(text)) return -120;
  let score = 0;
  if (theme?.pattern?.test(text)) score += 18;
  if (/应该|需要|可以|不能|关键|本质|因为|所以|发现|意识到|建议|案例|模型|方法|工具|行动|复盘|数据|场景|需求|用户|设计|学习|成本|风险|判断|边界|口径|稳定|质量/.test(text)) score += 28;
  if (text.length >= 12 && text.length <= 54) score += 18;
  if (text.length > 54 && text.length <= 88) score += 6;
  if (/货币、价格和财富|风险和报酬|风险.*报酬|税额|留抵|申报|质量|边界|稳定性/.test(text)) score += 24;
  if (/[。！？!?]$/.test(text)) score += 8;
  if (incompleteDigestEnding(text)) score -= 32;
  if (/^\d+[.、]/.test(text) || (text.match(/\d+[.、]/g) || []).length >= 2) score -= 24;
  return score;
}

function digestPolish(value, fallback) {
  const text = stripNoise(value);
  if (/货币、价格和财富|货币.*价格.*财富/.test(text)) return "钱没有蒸发，真正要分清的是货币、价格和财富。";
  if (/金融资产|风险.*报酬|所有权/.test(text)) return "金融资产转移，要先看风险和报酬是否显著改变。";
  if (/风险评估|重大错报|审计抽样|内部控制/.test(text)) return "审计判断要回到风险识别、证据质量和准则边界。";
  if (/增值税|退税|留抵|销项税额|进项税额|申报/.test(text)) return "税务问题要先对齐税额、留抵和申报口径。";
  if (/AI|OpenAI|Claude|Anthropic|模型|工具|接口/i.test(text)) return "AI资讯只是背景，真正要看质量、边界和能否进入任务。";
  return sentenceComplete(text, fallback, 62);
}

function digestTextFromTheme(theme, keywordRecords, quotes, usedQuotes, usedTexts, kind) {
  const fallback = digestFallback(theme, keywordRecords, kind);
  const sources = [];
  const themedQuote = theme ? pickQuoteForTheme(theme, quotes, usedQuotes) : null;
  if (themedQuote) sources.push(themedQuote.source || themedQuote.quote || "");
  for (const item of quotes || []) sources.push(item.source || item.quote || "");
  for (const sample of theme?.samples || []) sources.push(sample.text || "");
  const candidates = sources
    .flatMap((source) => splitSentences(source).length ? splitSentences(source) : [source])
    .map((sentence) => stripNoise(sentence))
    .filter((sentence) => sentence.length >= 8)
    .map((sentence) => ({ sentence, score: digestCandidateScore(sentence, theme) }))
    .filter((item) => item.score > 0)
    .sort((a, b) => b.score - a.score);
  const picked = candidates.find((item) => usedTexts.every((text) => textSimilarity(text, item.sentence) <= 0.66))?.sentence
    || candidates[0]?.sentence
    || "";
  let text = digestPolish(picked, fallback);
  if (!text || usedTexts.some((item) => textSimilarity(item, text) > 0.66)) {
    text = sentenceComplete(fallback, fallback, 54);
  }
  if (usedTexts.some((item) => textSimilarity(item, text) > 0.66)) {
    const terms = themeTerms(theme, keywordRecords).replace(/\s*\/\s*/g, "、");
    text = sentenceComplete(`${terms}需要单独留痕，避免被群名或热词带偏`, fallback, 54);
  }
  usedTexts.push(text);
  return removeMetricPhrases(text);
}

function reportDigestFor(groupProfile, entities, data, quotes, themes, keywordRecords) {
  const selected = selectThemes(themes, keywordRecords, 3);
  const primary = selected[0];
  const secondary = selected[1];
  const tertiary = selected[2];
  const usedQuotes = new Set();
  const usedTexts = [];
  return [
    { title: "高光判断", body: digestTextFromTheme(primary, keywordRecords, quotes, usedQuotes, usedTexts, "judgement") },
    { title: "带走方法", body: digestTextFromTheme(secondary || primary, keywordRecords, quotes, usedQuotes, usedTexts, "method") },
    { title: "发酵线索", body: digestTextFromTheme(tertiary || secondary || primary, keywordRecords, quotes, usedQuotes, usedTexts, "follow") }
  ].map((item) => ({
    title: item.title,
    body: removeMetricPhrases(item.body, data)
  }));
}

function essenceFor(groupProfile, entities, data, quotes, themes, keywordRecords) {
  const lead = entities.slice(0, 4).join(" / ") || "本期主线";
  const selected = selectThemes(themes, keywordRecords, 3);
  const primary = selected[0];
  const secondary = selected[1];
  const tertiary = selected[2];
  const nextTerms = [primary, secondary, tertiary]
    .filter(Boolean)
    .map((theme) => themeTerms(theme, keywordRecords).split(" / ")[0])
    .filter(Boolean)
    .slice(0, 3)
    .join("、");
  return [
    {
      title: "讨论主线",
      body: summaryFor(groupProfile, entities, data, themes)
    },
    {
      title: primary?.title || "关键判断",
      body: themeBody(primary, keywordRecords, data, groupProfile)
    },
    {
      title: "复盘方向",
      body: nextTerms
        ? groupProfile?.groupType === "财税审计AI实务群"
          ? `可把 ${nextTerms} 分开回看，区分资讯、课程通知和真正的实务判断。`
          : `后续建议把 ${nextTerms} 分开建档，避免把工具、项目、经验和闲聊混成同一类结论。`
        : `后续继续围绕 ${lead} 做可复盘记录。`
    }
  ];
}

function evidenceIdsFromItems(items) {
  const ids = [];
  for (const item of items || []) {
    for (const id of item?.sourceMessageIds || []) {
      const text = clean(id);
      if (text && !ids.includes(text)) ids.push(text);
    }
  }
  return ids;
}

function buildContentAudit(enriched, messages, groupProfile, fingerprint) {
  const laneItems = (enriched.reportLanes || []).flatMap((lane) => lane.items || []);
  const contributorEvidenceItems = (enriched.contributors || []).map((person) => person.evidence).filter(Boolean);
  const quoteEvidenceIds = evidenceIdsFromItems(enriched.goldenQuotes || []);
  const laneEvidenceIds = evidenceIdsFromItems(laneItems);
  const contributorEvidenceIds = evidenceIdsFromItems(contributorEvidenceItems);
  return {
    mode: "fail-closed-evidence-audit",
    generatedAt: new Date().toISOString(),
    sourceFingerprint: fingerprint,
    sourceMessageCount: messages.length,
    profileDirectOutputAllowed: false,
    profileOutputPolicy: enriched.profile?.outputPolicy || { allowDirectOutput: false },
    groupType: groupProfile?.groupType || "",
    requiredBeforeRender: true,
    auditedFields: [
      "mainTopic",
      "reportDigest",
      "reportInsights",
      "reportLanes.items",
      "goldenQuotes",
      "contributors.coreSummary",
      "contributors.coreQuote"
    ],
    evidenceStats: {
      goldenQuoteEvidenceCount: quoteEvidenceIds.length,
      laneEvidenceCount: laneEvidenceIds.length,
      contributorEvidenceCount: contributorEvidenceIds.length,
      distinctEvidenceCount: new Set([...quoteEvidenceIds, ...laneEvidenceIds, ...contributorEvidenceIds]).size
    }
  };
}

const dataPath = arg("data");
const messagesPath = arg("messages");
const groupProfilePath = arg("group-profile", dataPath ? path.join(path.dirname(dataPath), "group-profile.json") : "");
const out = arg("out", dataPath);

if (!dataPath || !out) {
  console.error("用法：node enrich-community-report.mjs --data community-report-data.json --messages raw/messages.cleaned.json --group-profile group-profile.json --out community-report-data.json");
  process.exit(2);
}

const data = readJson(dataPath, {});
const messages = readJson(messagesPath, []);
const groupProfile = readJson(groupProfilePath, null);
const fingerprint = sourceFingerprint(messages, data, groupProfile);
const keywordRecords = mergeKeywords(data, groupProfile);
const entities = keyEntities(groupProfile, data, keywordRecords);
const quoteLimit = data.reportType === "community-monthly" ? 6 : 4;
const observationQuotes = messages.length ? chooseObservationQuotes(messages, entities, quoteLimit, groupProfile) : [];
const finalQuotes = observationQuotes.length >= Math.min(quoteLimit, 3)
  ? observationQuotes
  : (data.goldenQuotes || []).slice(0, quoteLimit).map((item) => ({
    ...item,
    quote: polishQuote(item.quote, entities, item.quote, { preserveActual: true })
  }));
const themes = analyzeThemes(messages, keywordRecords, groupProfile);
const usedContributorCoreQuotes = [];

const mainTopic = {
  ...(data.mainTopic || {}),
  originalTitle: isFinanceGroup(groupProfile) ? "" : (data.mainTopic?.originalTitle || data.mainTopic?.title || ""),
  originalSummary: isFinanceGroup(groupProfile) ? "" : (data.mainTopic?.originalSummary || data.mainTopic?.summary || ""),
  title: titleFor(groupProfile?.groupType, entities, data),
  summary: summaryFor(groupProfile, entities, data, themes),
  terms: entities.slice(0, 5)
};
const enrichedHeadlineStats = (data.headlineStats || []).map((item) => {
  if (clean(item.label) !== "头号热词") return item;
  const leadKeyword = keywordRecords[0];
  return {
    ...item,
    value: leadKeyword ? leadKeyword.count : item.value,
    note: leadKeyword ? short(leadKeyword.term, 8) : item.note
  };
});

const enriched = {
  ...data,
  profile: {
    ...(data.profile || {}),
    imagePositioning: groupProfile?.imagePositioning || data.profile?.imagePositioning,
    visualMotif: groupProfile?.visualMotif || data.profile?.visualMotif
  },
  groupProfile: groupProfile ? {
    groupType: groupProfile.groupType,
    domain: groupProfile.domain,
    tone: groupProfile.tone,
    uniqueEntities: groupProfile.topicSignals?.uniqueEntities?.slice(0, 10) || [],
    reportFocus: groupProfile.reportFocus || [],
    coverHookHint: groupProfile.coverHookHint || ""
  } : data.groupProfile,
  mainTopic,
  headlineStats: enrichedHeadlineStats,
  coverHook: coverHookFor(groupProfile, entities),
  essenceSummary: essenceFor(groupProfile, entities, data, finalQuotes, themes, keywordRecords),
  reportDigest: reportDigestFor(groupProfile, entities, data, finalQuotes, themes, keywordRecords),
  reportInsights: buildReportInsights(themes, keywordRecords, { ...data, groupProfile }),
  reportLanes: buildReportLanes(themes, keywordRecords, finalQuotes, data, groupProfile),
  goldenQuotes: finalQuotes,
  topKeywords: keywordRecords.slice(0, 10),
  contributors: (data.contributors || []).map((person) => {
    const rawQuote = person.originalQuote || person.quote;
    const coreQuote = contributorCoreQuote(person, rawQuote, entities, usedContributorCoreQuotes, groupProfile);
    const evidence = contributorEvidence(person, rawQuote, messages);
    const evidenceAnchor = sourceAnchorFromEvidence(evidence);
    return {
      ...person,
      originalQuote: rawQuote,
      terms: contributorTermRecords(person, rawQuote, entities, groupProfile),
      quote: isFinanceGroup(groupProfile) ? coreQuote : polishQuote(rawQuote, entities, rawQuote, { preserveActual: true }),
      summary: contributorSummary(person, rawQuote, entities, groupProfile),
      coreQuote,
      coreSummary: contributorCoreSummary(person, rawQuote, entities, groupProfile),
      sourceMessageIds: evidenceAnchor.sourceMessageIds,
      sourceSender: evidenceAnchor.sourceSender,
      sourceTime: evidenceAnchor.sourceTime,
      sourceTextHash: evidenceAnchor.sourceTextHash,
      evidence: evidenceAnchor,
      enrichment: {
        mode: "group-profile-enriched",
        groupType: groupProfile?.groupType || "",
        uniqueEntities: entities.slice(0, 5),
        themes: themes.slice(0, 3).map((item) => item.title)
      }
    };
  }),
  enrichment: {
    ...(data.enrichment || {}),
    mode: "group-profile-enriched",
    generatedAt: new Date().toISOString(),
    groupProfile: groupProfilePath || "",
    sourceMessages: messagesPath || "",
    sourceFingerprint: fingerprint,
    sourceMessageCount: messages.length,
    uniqueEntities: entities.slice(0, 10),
    themes: themes.slice(0, 5).map((item) => ({
      id: item.id,
      title: item.title,
      count: item.count,
      terms: item.terms
    }))
  }
};

enriched.contentAudit = buildContentAudit(enriched, messages, groupProfile, fingerprint);
enriched.enrichment.contentAudit = {
  mode: enriched.contentAudit.mode,
  requiredBeforeRender: true,
  sourceFingerprint: fingerprint,
  sourceMessageCount: messages.length,
  evidenceStats: enriched.contentAudit.evidenceStats
};

writeJson(out, enriched);
console.log(JSON.stringify({
  ok: true,
  out,
  groupType: enriched.groupProfile?.groupType || "",
  mainTopic: enriched.mainTopic.title,
  uniqueEntities: entities.slice(0, 6)
}, null, 2));
