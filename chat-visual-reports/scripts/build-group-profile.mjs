#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { loadTopicProfile, scoreProfileRules } from "./topic-profile.mjs";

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
    .replace(/@所有人/g, "")
    .replace(/@[^\s，。！？:：]{1,24}/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function normalizedToken(value) {
  return clean(value).replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "").toLowerCase();
}

function countMatches(text, pattern) {
  const match = text.match(pattern);
  return match ? match.length : 0;
}

function countOccurrences(haystack, needle) {
  const text = clean(needle);
  if (!text) return 0;
  return (haystack.match(new RegExp(text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi")) || []).length;
}

const asciiDomainOverrides = [
  {
    groupType: "数据分析/BI学习群",
    domain: "Excel / Power BI / DAX / M / Tableau",
    tone: "实操型、答疑型、案例拆解型",
    pattern: /\b(excel|power\s*bi|pbi|dax|tableau|power\s*query|powerquery|m\s*language|sql|pivot|vba)\b/i,
    entityPatterns: [
      ["Excel", /\bexcel\b/gi],
      ["Power BI", /\bpower\s*bi\b|\bpbi\b/gi],
      ["DAX", /\bdax\b/gi],
      ["Power Query", /\bpower\s*query\b|\bpowerquery\b/gi],
      ["Tableau", /\btableau\b/gi],
      ["SQL", /\bsql\b/gi],
      ["数据模型", /数据模型|模型关系|度量值|measure/gi],
      ["透视表", /透视表|pivot/gi]
    ],
    reportFocus: ["工具实操", "公式模型", "案例拆解", "答疑精华", "下月练习"],
    sbtiFocus: ["实操贡献", "公式判断", "案例拆解", "可复用金句"],
    coverVerb: "把表格、模型和报表问题沉淀成可复用的数据分析经验",
    visualMotif: "工作簿网格、度量值卡片和仪表板批注"
  }
];

function matchAsciiDomainOverride(text, groupName = "") {
  const source = clean(text);
  const groupText = clean(groupName);
  for (const rule of asciiDomainOverrides) {
    const score = countMatches(source, rule.pattern);
    const nameMatched = rule.pattern.test(groupText);
    if (nameMatched || score >= 4) return { ...rule, score: Math.max(score, nameMatched ? 4 : 0) };
  }
  return null;
}

function mergeAsciiDomainTerms(terms, messages, groupName) {
  const text = `${groupName} ${stripNoise(messages.map((message) => message.content).join(" "))}`;
  const merged = [...terms];
  const seen = new Set(merged.map((item) => normalizedToken(item.term)));
  const matchedRule = matchAsciiDomainOverride(text, groupName);
  if (!matchedRule) return merged;

  for (const [term, pattern] of matchedRule.entityPatterns || []) {
    const count = countMatches(text, pattern);
    if (count <= 0) continue;
    const normalized = normalizedToken(term);
    if (!seen.has(normalized)) {
      merged.push({ term, count, source: "domain-override" });
      seen.add(normalized);
    }
  }
  return merged;
}

const genericTerms = new Set([
  "这个", "那个", "就是", "可以", "不是", "没有", "现在", "感觉", "最近", "一下", "一个",
  "什么", "我们", "他们", "大家", "群里", "问题", "内容", "消息", "老师", "学习", "思考",
  "方法", "模型", "案例", "工具", "系统", "复盘", "行动", "需要", "应该", "因为", "所以",
  "讨论", "主题", "主线", "社群", "成员", "观点", "知识", "记录", "训练", "输出", "输入",
  "分享", "看看", "真的", "可能", "进行", "这个月", "本月", "今天", "一周", "月度",
  "那么", "如果", "其实", "然后", "但是", "而且", "数据", "产品", "成长", "能力",
  "AI", "ai", "AIGC", "GPT", "http", "https", "com", "www", "链接", "网盘",
  "夸克", "夸克网盘", "夸克网盘链接", "百度网盘", "提取码", "腾讯会议", "会议",
  "会议密码", "点击链接", "点击链接直接加入", "直播", "回放", "奸笑", "哈哈",
  "教程合集", "课程合集", "资料合集", "加入会议", "一起学", "哪位同学", "哪位高手",
  "提前谢啦", "并希望拓展财务方", "借此向各位学习", "法律业务", "面法律业务"
]);

const domainRules = [
  {
    groupType: "财税审计AI实务群",
    domain: "财会 / 税务 / 审计 / AI",
    tone: "实务型、学习型、案例拆解型",
    pattern: /财会|财务|财税|税务|税|审计|会计|注会|CPA|cpa|发票|报税|纳税|套期会计|风险评估|高新技术企业|CFO|AI|AIGC|大模型|智能体/g,
    reportFocus: ["财税实务", "审计学习", "AI工具", "案例问题", "可复用方法"],
    sbtiFocus: ["实务判断", "学习贡献", "AI 应用边界", "问题意识"],
    coverVerb: "把财税审计和AI讨论沉淀成可落地的实务判断",
    visualMotif: "账簿批注、审计索引和AI节点"
  },
  {
    groupType: "学习成长群",
    domain: "学习 / 方法 / 复盘",
    tone: "学习型、共创型、复盘型",
    pattern: /学习|课程|作业|阅读|写作|训练|复盘|认知|成长|模型树|行动图|日记路|终身记录|读书|方法论/g,
    reportFocus: ["本期主线", "问题意识", "关键判断", "练习反馈", "下期可复盘点"],
    sbtiFocus: ["贡献的认知", "提出的问题", "提供的方法", "可复用金句"],
    coverVerb: "把讨论沉淀成可复盘的方法",
    visualMotif: "笔记索引、学习路径和分叉节点"
  },
  {
    groupType: "AI工具群",
    domain: "AI / 工具 / 自动化",
    tone: "实验型、工具型、落地型",
    pattern: /AI|AIGC|GPT|Claude|Gemini|DeepSeek|智能体|提示词|自动化|工作流|模型|接口|API|插件|agent|MCP|生图/g,
    reportFocus: ["工具进展", "使用场景", "效果反馈", "风险限制", "下一步实验"],
    sbtiFocus: ["工具判断", "实验贡献", "使用经验", "可复用提示"],
    coverVerb: "把工具试用转成真实场景里的判断",
    visualMotif: "工具节点、调用链路和实验看板"
  },
  {
    groupType: "项目协作群",
    domain: "项目 / 交付 / 决策",
    tone: "协作型、推进型、决策型",
    pattern: /项目|需求|进度|排期|上线|发布|版本|bug|修复|测试|开发|接口|PR|评审|交付|里程碑|阻塞/g,
    reportFocus: ["本期进展", "关键决策", "阻塞问题", "责任人", "下一步动作"],
    sbtiFocus: ["推进贡献", "决策建议", "问题发现", "交付金句"],
    coverVerb: "把零散沟通压缩成可执行的推进线",
    visualMotif: "里程碑、任务卡和决策节点"
  },
  {
    groupType: "运营增长群",
    domain: "运营 / 用户 / 增长",
    tone: "业务型、反馈型、行动型",
    pattern: /运营|用户|增长|转化|成交|营销|活动|流量|留存|复购|社群|内容|私域|投放|客户|反馈|数据/g,
    reportFocus: ["用户反馈", "增长动作", "转化线索", "内容机会", "下期实验"],
    sbtiFocus: ["用户洞察", "运营动作", "增长判断", "转化金句"],
    coverVerb: "把用户反馈翻译成下一轮增长动作",
    visualMotif: "漏斗、反馈贴纸和行动箭头"
  },
  {
    groupType: "课程课堂群",
    domain: "课程 / 答疑 / 作业",
    tone: "教学型、答疑型、陪伴型",
    pattern: /课堂|上课|课程|作业|老师|学员|打卡|直播|回放|答疑|练习|讲义|课件|考试|知识点/g,
    reportFocus: ["知识点", "高频疑问", "作业反馈", "优秀讨论", "下次预习"],
    sbtiFocus: ["答疑贡献", "练习反馈", "知识点补充", "学习金句"],
    coverVerb: "把课堂讨论整理成可复习的知识索引",
    visualMotif: "课本、批注线和答疑索引"
  },
  {
    groupType: "设计创作群",
    domain: "设计 / 视觉 / 内容表达",
    tone: "审美型、创作型、评审型",
    pattern: /设计|版式|配色|海报|视觉|图片|视频|生图|字体|排版|审美|风格|原型|动效|文案|封面/g,
    reportFocus: ["设计判断", "视觉问题", "修改建议", "风格方向", "可复用规范"],
    sbtiFocus: ["审美判断", "修改建议", "风格贡献", "设计金句"],
    coverVerb: "把主观审美讨论变成可执行的设计判断",
    visualMotif: "网格、色票和批注框"
  },
  {
    groupType: "生活互助群",
    domain: "生活 / 互助 / 情绪",
    tone: "陪伴型、互助型、轻松型",
    pattern: /生活|孩子|家长|学校|家庭|情绪|健康|工作|城市|吃饭|天气|旅行|互助|求助|经验|建议/g,
    reportFocus: ["本期事件", "情绪共鸣", "互助建议", "经验沉淀", "下期关注"],
    sbtiFocus: ["互助贡献", "情绪回应", "经验建议", "共鸣金句"],
    coverVerb: "把日常交流整理成彼此可带走的经验",
    visualMotif: "便签、对话气泡和温暖索引"
  }
];

const priorityEntityPatterns = [
  ["财税实务", /财税.{0,8}实务|实务.{0,8}财税/g],
  ["注会", /注会|CPA|cpa|注册会计师/g],
  ["套期会计", /套期.{0,6}会计|套期的确认和计量/g],
  ["风险评估", /风险评估|重大错报风险|内部控制体系/g],
  ["增值税申报", /增值税.{0,8}申报|申报.{0,8}增值税/g],
  ["出口退税", /出口退税|退税率|留抵税额/g],
  ["金融资产", /金融资产/g],
  ["风险和报酬", /风险.{0,8}报酬|报酬.{0,8}风险/g],
  ["DRG", /\bDRG\b/g],
  ["财税", /财税/g],
  ["审计", /审计/g],
  ["高新技术企业", /高新技术企业/g],
  ["模型树", /模型树/g],
  ["行动图", /行动图/g],
  ["日记路", /日记路/g],
  ["终身记录", /终身记录/g],
  ["从众心理", /从众心理/g],
  ["影响行为", /影响行为/g],
  ["学以致用", /学以致用/g],
  ["说服成交", /说服.{0,8}成交|成交.{0,8}说服/g],
  ["纳税数据", /纳税.{0,8}数据|数据.{0,8}纳税/g],
  ["纳税人数", /纳税人数/g],
  ["需求场景", /需求.{0,6}场景|场景.{0,6}需求/g],
  ["用户反馈", /用户.{0,6}反馈|反馈.{0,6}用户/g],
  ["版式配色", /版式.{0,6}配色|配色.{0,6}版式/g],
  ["提示词", /提示词/g],
  ["智能体", /智能体/g],
  ["自动化", /自动化/g],
  ["工作流", /工作流/g]
];

function makeExcludedTokens(group, members) {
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
  for (const member of members || []) {
    add(member.name);
    add(member.remark);
    add(member.id);
  }
  return tokens;
}

function extractTerms(messages, profile, excludedTokens) {
  const all = stripNoise(messages.map((message) => message.content).join(" "));
  const items = [];
  for (const term of profile.keywords || []) {
    const normalized = normalizedToken(term);
    if (excludedTokens.has(normalized)) continue;
    const count = countOccurrences(all, term);
    if (count > 0) items.push({ term, count, source: "profile" });
  }

  for (const [term, pattern] of priorityEntityPatterns) {
    const count = countMatches(all, pattern);
    if (count > 0 && !items.some((item) => normalizedToken(item.term) === normalizedToken(term))) {
      items.push({ term, count, source: "entity-pattern" });
    }
  }

  const freq = new Map();
  for (const match of all.matchAll(/[\p{Script=Han}]{2,8}|[A-Za-z][A-Za-z0-9.+_-]{1,24}/gu)) {
    const token = clean(match[0]);
    const normalized = normalizedToken(token);
    if (!normalized || excludedTokens.has(normalized) || genericTerms.has(token) || genericTerms.has(token.toLowerCase())) continue;
    if (/^\d+$|^[a-f0-9]{8,}$/i.test(token)) continue;
    if (/腾讯会议|会议密码|点击链接|直播|回放|pdf|epub|zip|http|www|夸克|网盘|提取码|奸笑|教程合集|课程合集|资料合集|加入会议|一起学|希望拓展|哪位同学|哪位高手|提前谢啦|借此向各位学习|法律业务/i.test(token)) continue;
    if (token.length > 6 && /的|了|在|和|与|或|好像|关于/.test(token)) continue;
    freq.set(token, (freq.get(token) || 0) + 1);
  }
  for (const [term, count] of [...freq.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "zh-Hans-CN"))) {
    if (!items.some((item) => normalizedToken(item.term) === normalizedToken(term))) {
      items.push({ term, count, source: "message" });
    }
  }
  return items.sort((a, b) => b.count - a.count || a.term.localeCompare(b.term, "zh-Hans-CN"));
}

function classifyGroup(messages, profile, groupName) {
  const text = `${groupName} ${stripNoise(messages.map((message) => message.content).join(" "))}`;
  const domainOverride = matchAsciiDomainOverride(text, groupName);
  if (domainOverride) {
    return {
      groupType: domainOverride.groupType,
      domain: domainOverride.domain,
      tone: domainOverride.tone,
      score: domainOverride.score,
      reportFocus: domainOverride.reportFocus,
      sbtiFocus: domainOverride.sbtiFocus,
      coverVerb: domainOverride.coverVerb,
      visualMotif: domainOverride.visualMotif,
      matchedProfileRule: null,
      candidates: [{ groupType: domainOverride.groupType, score: domainOverride.score }]
    };
  }
  const scored = domainRules
    .map((rule) => ({ ...rule, score: countMatches(text, rule.pattern) }))
    .sort((a, b) => b.score - a.score);

  const profileScores = scoreProfileRules(profile.topicRules || [], text);
  const winner = scored[0]?.score > 0 ? scored[0] : {
    groupType: "通用社群",
    domain: profile.displayName || "群聊讨论",
    tone: "讨论型、观察型、沉淀型",
    score: 0,
    reportFocus: ["本期主线", "高频话题", "成员贡献", "观点摘录", "讨论沉淀"],
    sbtiFocus: ["观点贡献", "问题意识", "互动价值", "可传播金句"],
    coverVerb: "把高频讨论整理成可复查的社群报告",
    visualMotif: profile.visualMotif || "主题节点与分叉脉络"
  };

  const canUseProfileRule = profile.name !== "default" || winner.groupType === "通用社群";

  return {
    groupType: winner.groupType,
    domain: winner.domain,
    tone: winner.tone,
    score: winner.score || 0,
    reportFocus: winner.reportFocus,
    sbtiFocus: winner.sbtiFocus,
    coverVerb: winner.coverVerb,
    visualMotif: winner.visualMotif,
    matchedProfileRule: canUseProfileRule && profileScores[0]?.score > 0 ? {
      score: profileScores[0].score,
      title: profileScores[0].rule.title || "",
      summary: profileScores[0].rule.summary || ""
    } : null,
    candidates: scored.map((item) => ({ groupType: item.groupType, score: item.score })).slice(0, 5)
  };
}

function isFinanceGroup(groupProfile) {
  return groupProfile?.groupType === "财税审计AI实务群";
}

function isFinanceGenericTerm(term) {
  return /^(学习|方法|流程|营销|用户|产品|项目|运营|增长|商业|方案|社群|工具|模型|数据|案例|行动)$/.test(clean(term));
}

function isFinanceProfileSpecificTerm(term) {
  const text = clean(term);
  if (!text || isFinanceGenericTerm(text)) return false;
  if (/我是律师|法律业务|借此向各位学习|地利|天时|人和/.test(text)) return false;
  if (/业余报考注会|点看|第\d+章|被审计单位|^险评估/.test(text)) return false;
  return /AI|AIGC|Anthropic|Claude|OpenAI|MiniMax|API|财税|财务|税务|增值税|出口退税|退税|纳税|申报|会计|审计|注会|CPA|金融资产|风险评估|风险和报酬|套期|成本|DRG|高新技术企业/i.test(text);
}

function pickUniqueEntities(terms, profile, limit = 12, groupProfile = null) {
  const profileSpecific = new Set((profile.keywords || [])
    .filter((term) => !genericTerms.has(term) && clean(term).length >= 2)
    .map(normalizedToken));

  const picked = [];
  for (const item of terms) {
    const term = clean(item.term);
    const normalized = normalizedToken(term);
    if (!term || genericTerms.has(term) || genericTerms.has(term.toLowerCase())) continue;
    if (isFinanceGroup(groupProfile) && isFinanceGenericTerm(term)) continue;
    if (isFinanceGroup(groupProfile) && !isFinanceProfileSpecificTerm(term)) continue;
    if (/哈哈|的人的|程度上|关于|好像|受到周围|加入会议|一起学|希望拓展|哪位同学|哪位高手|提前谢啦|借此向各位学习|法律业务/.test(term)) continue;
    if (term.length < 2) continue;
    const specificity = (profileSpecific.has(normalized) ? 2 : 0)
      + (item.source === "domain-override" ? 5 : item.source === "entity-pattern" ? 3 : item.source === "message" ? 2 : 1)
      + Math.min(3, Number(item.count || 0));
    picked.push({ term, count: item.count, source: item.source, specificity });
  }

  return picked
    .sort((a, b) => b.specificity - a.specificity || b.count - a.count || a.term.localeCompare(b.term, "zh-Hans-CN"))
    .slice(0, limit);
}

const messagesPath = arg("messages");
const membersPath = arg("members");
const out = arg("out");
const group = arg("group", "群聊");
const period = arg("period", "");
const profileName = arg("profile", "default");

if (!messagesPath || !out) {
  console.error("用法：node build-group-profile.mjs --messages raw/messages.cleaned.json --out group-profile.json [--members raw/members.cleaned.json] [--group 群名] [--period 2026-04] [--profile default|model-tree]");
  process.exit(2);
}

const profile = loadTopicProfile(profileName);
const messages = readJson(messagesPath, []);
const members = readJson(membersPath, []);
const excludedTokens = makeExcludedTokens(group, members);
const terms = mergeAsciiDomainTerms(extractTerms(messages, profile, excludedTokens), messages, group);
const groupProfile = classifyGroup(messages, profile, group);
const uniqueEntities = pickUniqueEntities(terms, profile, 12, groupProfile);
const topTerms = isFinanceGroup(groupProfile)
  ? terms.filter((item) => isFinanceProfileSpecificTerm(item.term)).slice(0, 16)
  : terms.slice(0, 16);
const leadTerms = uniqueEntities.slice(0, 5).map((item) => item.term);
const messageText = stripNoise(messages.map((message) => message.content).join(" "));

const data = {
  schemaVersion: "1.0.0",
  generatedAt: new Date().toISOString(),
  groupName: group,
  period,
  source: {
    messages: messagesPath,
    members: membersPath || "",
    messageCount: messages.length,
    memberCount: Array.isArray(members) ? members.length : 0,
    baseProfile: profile.name,
    profileOutputPolicy: profile.outputPolicy || { allowDirectOutput: false }
  },
  groupType: groupProfile.groupType,
  domain: groupProfile.domain,
  tone: groupProfile.tone,
  imagePositioning: `${groupProfile.domain}观察`,
  visualMotif: groupProfile.visualMotif,
  reportFocus: groupProfile.reportFocus,
  sbtiFocus: groupProfile.sbtiFocus,
  coverHookHint: `${groupProfile.coverVerb}。`,
  topicSignals: {
    topTerms,
    uniqueEntities,
    leadTerms,
    typeCandidates: groupProfile.candidates,
    matchedProfileRule: groupProfile.matchedProfileRule
  },
  writingGuidance: {
    summaryRule: `优先围绕「${leadTerms.slice(0, 3).join(" / ") || groupProfile.domain}」写本群独有内容，避免只写通用的学习、方法、复盘。`,
    sbtiCardRule: "成员卡上方写第三人称观点总结，底部写可传播金句；两者不能复述同一句原文。",
    reportRule: `报告模块围绕 ${groupProfile.reportFocus.join(" / ")} 组织。`
  },
  acceptance: {
    minUniqueEntities: Math.min(3, Math.max(1, uniqueEntities.length)),
    genericTopicWarning: uniqueEntities.length < 3,
    mustMentionAnyOf: leadTerms.slice(0, 5)
  },
  evidence: {
    sampleMessages: messages
      .map((message) => stripNoise(message.content))
      .filter((text) => text.length >= 8)
      .slice(0, 12)
      .map((text) => short(text, 90)),
    textLength: messageText.length
  }
};

writeJson(out, data);
console.log(JSON.stringify({
  ok: true,
  out,
  groupType: data.groupType,
  uniqueEntities: data.topicSignals.uniqueEntities.slice(0, 6).map((item) => item.term)
}, null, 2));
