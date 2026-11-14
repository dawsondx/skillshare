#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function readJson(file, fallback = null) {
  if (!file || !fs.existsSync(file)) return fallback;
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function writeText(file, text) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, text, "utf8");
}

function writeJson(file, data) {
  writeText(file, `${JSON.stringify(data, null, 2)}\n`);
}

function clean(value) {
  return String(value ?? "").replace(/\uFFFD/g, "").replace(/\s+/g, " ").trim();
}

function short(value, max = 180) {
  const text = clean(value);
  return text.length > max ? `${text.slice(0, Math.max(0, max - 1))}…` : text;
}

function normalizedToken(value) {
  return clean(value).replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "").toLowerCase();
}

function sourceFingerprint(messages, data, groupProfile) {
  const payload = {
    groupName: data?.groupName || "",
    period: data?.periodLabel || data?.date || data?.period || "",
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

function detectType(runDir, requested) {
  if (requested && requested !== "auto") return requested;
  if (fs.existsSync(path.join(runDir, "community-report-data.json"))) return "community";
  if (fs.existsSync(path.join(runDir, "persona-data.json"))) return "sbti";
  throw new Error("无法识别运行目录类型：缺少 community-report-data.json 或 persona-data.json");
}

function findMessage(messages, name, time) {
  const key = normalizedToken(name);
  const minute = String(time || "").slice(0, 16);
  if (!key || !minute) return null;
  return messages.find((message) => {
    const names = [message.senderName, message.senderId, message.senderRemark]
      .map(normalizedToken)
      .filter(Boolean);
    return names.includes(key) && String(message.time || "").slice(0, 16) === minute;
  }) || null;
}

function scoreEvidenceMessage(message) {
  const text = clean(message.content);
  let score = Math.min(text.length, 90);
  if (text.length >= 12 && text.length <= 100) score += 20;
  if (/应该|需要|可以|不能|关键|本质|因为|所以|发现|建议|案例|模型|方法|工具|行动|复盘|数据|场景|需求|学习|经验|判断/.test(text)) score += 28;
  if (/哈哈|捂脸|旺柴|呲牙|收到|谢谢|早上好|晚上好/.test(text)) score -= 18;
  if (/腾讯会议|直播|回放|\.pdf|\.epub|\.zip|@所有人|http/i.test(text)) score -= 60;
  return score;
}

function nearbyEvidence(messages, names = [], limit = 12) {
  const nameTokens = new Set(names.map(normalizedToken).filter(Boolean));
  return (messages || [])
    .filter((message) => {
      if (!nameTokens.size) return true;
      return nameTokens.has(normalizedToken(message.senderName)) || nameTokens.has(normalizedToken(message.senderId));
    })
    .map((message) => ({ message, score: scoreEvidenceMessage(message) }))
    .sort((a, b) => b.score - a.score)
    .slice(0, limit)
    .map(({ message }) => ({
      senderName: clean(message.senderName),
      senderId: clean(message.senderId),
      time: clean(message.time),
      content: short(message.content, 220)
    }));
}

function uniqueEntities(groupProfile, data) {
  return (groupProfile?.topicSignals?.uniqueEntities || data?.groupProfile?.uniqueEntities || [])
    .map((item) => clean(item?.term || item))
    .filter(Boolean)
    .slice(0, 12);
}

function communityPack(runDir, outDir) {
  const dataPath = path.join(runDir, "community-report-data.json");
  const data = readJson(dataPath, {});
  const messages = readJson(path.join(runDir, "raw", "messages.cleaned.json"), []);
  const groupProfile = readJson(path.join(runDir, "group-profile.json"), data.groupProfile || {});
  const fingerprint = sourceFingerprint(messages, data, groupProfile);
  const recordedFingerprint = data.enrichment?.sourceFingerprint || "";
  if (!recordedFingerprint || recordedFingerprint !== fingerprint) {
    throw new Error("社群报告来源指纹缺失或不匹配，请先重新运行 enrich-community-report.mjs。");
  }

  const laneEvidence = (data.reportLanes || []).flatMap((lane, laneIndex) => (lane.items || []).map((item, itemIndex) => {
    const source = findMessage(messages, item.sourceName, item.sourceTime);
    return {
      laneIndex,
      itemIndex,
      laneName: clean(lane.name || lane.label),
      tag: clean(item.tag),
      currentText: clean(item.text),
      sourceName: clean(item.sourceName),
      sourceTime: clean(item.sourceTime),
      sourceQuote: short(item.quote, 160),
      sourceMessage: source ? short(source.content, 260) : ""
    };
  }));

  const contributors = (data.contributors || []).slice(0, 10);
  const topContributorEvidence = contributors.slice(0, 3).map((person) => ({
    rank: person.rank,
    name: clean(person.name),
    count: person.count,
    percent: person.percent,
    currentCoreSummary: clean(person.coreSummary),
    currentCoreQuote: clean(person.coreQuote),
    originalQuote: short(person.originalQuote || person.quote, 240),
    evidence: nearbyEvidence(messages, [person.name, person.id], 6)
  }));

  const pack = {
    schemaVersion: "1.0.0",
    type: "community",
    sourceFingerprint: fingerprint,
    groupName: clean(data.groupName),
    period: clean(data.periodLabel || data.date || data.period),
    reportType: clean(data.reportType),
    groupProfile: {
      groupType: groupProfile?.groupType || data.groupProfile?.groupType || "",
      domain: groupProfile?.domain || data.groupProfile?.domain || "",
      uniqueEntities: uniqueEntities(groupProfile, data)
    },
    immutableFacts: {
      sourceMessageCount: data.sourceMessageCount,
      totalMessages: data.totalMessages,
      memberCount: data.memberCount,
      headlineStats: data.headlineStats,
      topKeywords: (data.topKeywords || []).slice(0, 10),
      contributors: contributors.map((person) => ({
        rank: person.rank,
        name: person.name,
        count: person.count,
        percent: person.percent
      }))
    },
    currentDraft: {
      mainTopic: data.mainTopic,
      coverHook: data.coverHook,
      reportDigest: data.reportDigest,
      reportInsights: data.reportInsights,
      reportLanes: data.reportLanes,
      topContributorEvidence
    },
    evidence: {
      laneEvidence,
      representativeMessages: nearbyEvidence(messages, [], 36)
    },
    responseContract: {
      format: "strict-json",
      requiredTopLevelKeys: ["schemaVersion", "type", "sourceFingerprint", "verdict", "issues", "updates"],
      allowedVerdicts: ["pass", "needs_revision"],
      mutableFields: [
        "updates.mainTopic.title",
        "updates.mainTopic.summary",
        "updates.coverHook",
        "updates.reportDigest[].body",
        "updates.reportInsights[].body",
        "updates.reportLanes[].items[].text",
        "updates.contributors[].coreSummary",
        "updates.contributors[].coreQuote"
      ],
      immutableRule: "不允许修改数字、群名、成员姓名、排名、发言数、占比、来源时间、关键词计数或头像字段。"
    }
  };

  const jsonPath = path.join(outDir, "community-llm-refinement-pack.json");
  const promptPath = path.join(outDir, "community-llm-refinement-prompt.md");
  writeJson(jsonPath, pack);
  writeText(promptPath, communityPrompt(pack));
  return { jsonPath, promptPath, fingerprint };
}

function sbtiPack(runDir, outDir) {
  const personaPath = path.join(runDir, "persona-data.json");
  const persona = readJson(personaPath, {});
  const messages = readJson(path.join(runDir, "raw", "messages.cleaned.json"), []);
  const groupProfile = readJson(path.join(runDir, "group-profile.json"), persona.groupProfile || {});
  const fingerprint = sourceFingerprint(messages, persona, groupProfile);
  const recordedFingerprint = persona.enrichment?.sbtiCards?.sourceFingerprint || "";
  if (!recordedFingerprint || recordedFingerprint !== fingerprint) {
    throw new Error("SBTI 来源指纹缺失或不匹配，请先重新运行 enrich-sbti-cards.mjs。");
  }

  const people = (persona.people || []).slice(0, 10).map((person) => ({
    rank: person.rank,
    name: clean(person.name),
    count: person.count,
    percent: person.percent,
    type: person.type,
    terms: (person.terms || []).slice(0, 5),
    currentDescription: clean(person.description),
    currentQuote: clean(person.quote),
    summarySourceTime: clean(person.enrichment?.summarySourceTime),
    quoteSourceTime: clean(person.enrichment?.quoteSourceTime),
    summarySource: short(person.enrichment?.summarySource, 220),
    quoteSource: short(person.enrichment?.quoteSource, 220),
    evidence: nearbyEvidence(messages, [person.name, person.id], 6)
  }));

  const pack = {
    schemaVersion: "1.0.0",
    type: "sbti",
    sourceFingerprint: fingerprint,
    groupName: clean(persona.groupName),
    period: clean(persona.period),
    groupProfile: {
      groupType: groupProfile?.groupType || persona.groupProfile?.groupType || "",
      domain: groupProfile?.domain || persona.groupProfile?.domain || "",
      uniqueEntities: uniqueEntities(groupProfile, persona)
    },
    immutableFacts: {
      totalMessages: persona.totalMessages,
      people: people.map((person) => ({
        rank: person.rank,
        name: person.name,
        count: person.count,
        percent: person.percent,
        type: person.type,
        terms: person.terms
      }))
    },
    currentDraft: { people },
    responseContract: {
      format: "strict-json",
      requiredTopLevelKeys: ["schemaVersion", "type", "sourceFingerprint", "verdict", "issues", "updates"],
      allowedVerdicts: ["pass", "needs_revision"],
      mutableFields: ["updates.people[].description", "updates.people[].quote"],
      immutableRule: "不允许修改姓名、排名、发言数、占比、类型、关键词、头像或来源时间。"
    }
  };

  const jsonPath = path.join(outDir, "sbti-llm-refinement-pack.json");
  const promptPath = path.join(outDir, "sbti-llm-refinement-prompt.md");
  writeJson(jsonPath, pack);
  writeText(promptPath, sbtiPrompt(pack));
  return { jsonPath, promptPath, fingerprint };
}

function communityPrompt(pack) {
  return `# LLM 精修审核任务：社群报告

你是中文社群报告的内容审核与精修专家。只基于下方 JSON 包里的 evidence 和 immutableFacts 判断与改写。

最高原则：数据内容正确性第一。不要添加证据中没有的群、工具、产品、课程、人物、数字或结论；不要串入其他群聊的领域词。

请完成：
1. 检查是否存在串群、模板腔、无证据支撑、指挥社群行动、重复统计数字的问题。
2. 在不改变事实、数字、姓名、排行、来源时间的前提下，只润色 responseContract.mutableFields 中列出的字段。
3. 如果证据不足以支持某个修改，保留原文，或在 issues 中说明。

必须返回严格 JSON，不要 Markdown，不要解释正文。允许只返回需要修改的条目；空字符串会被应用脚本忽略。

JSON 结构：
{
  "schemaVersion": "1.0.0",
  "type": "community",
  "sourceFingerprint": "${pack.sourceFingerprint}",
  "verdict": "pass",
  "issues": [],
  "updates": {
    "mainTopic": { "title": "", "summary": "" },
    "coverHook": "",
    "reportDigest": [
      { "index": 0, "body": "" }
    ],
    "reportInsights": [
      { "index": 0, "body": "" }
    ],
    "reportLanes": [
      { "laneIndex": 0, "items": [{ "itemIndex": 0, "text": "" }] }
    ],
    "contributors": [
      { "rank": 1, "name": "", "coreSummary": "", "coreQuote": "" }
    ]
  }
}

审核包：

\`\`\`json
${JSON.stringify(pack, null, 2)}
\`\`\`
`;
}

function sbtiPrompt(pack) {
  return `# LLM 精修审核任务：SBTI 成员画像

你是中文成员画像海报的内容审核与精修专家。只基于下方 JSON 包里的每位成员 evidence 改写。

最高原则：数据内容正确性第一。不要添加证据中没有的群、工具、产品、课程、人物、数字或结论；不要串入其他群聊的领域词。

请完成：
1. 检查每张卡的 description 和 quote 是否准确、有差异、不模板化。
2. description 用第三人称概括成员贡献；quote 用一句可传播短句表达该成员的判断。
3. 不改姓名、发言数、占比、类型、关键词、头像、来源时间。

必须返回严格 JSON，不要 Markdown，不要解释正文。允许只返回需要修改的成员；空字符串会被应用脚本忽略。

JSON 结构：
{
  "schemaVersion": "1.0.0",
  "type": "sbti",
  "sourceFingerprint": "${pack.sourceFingerprint}",
  "verdict": "pass",
  "issues": [],
  "updates": {
    "people": [
      { "rank": 1, "name": "", "description": "", "quote": "" }
    ]
  }
}

审核包：

\`\`\`json
${JSON.stringify(pack, null, 2)}
\`\`\`
`;
}

export function buildLlmRefinementPack({ runDir, requestedType = "auto", outDir = "" }) {
  const resolvedRunDir = path.resolve(runDir);
  const type = detectType(resolvedRunDir, requestedType);
  const resolvedOutDir = path.resolve(outDir || path.join(resolvedRunDir, "llm-review"));
  const result = type === "community" ? communityPack(resolvedRunDir, resolvedOutDir) : sbtiPack(resolvedRunDir, resolvedOutDir);
  return { ok: true, type, outDir: resolvedOutDir, ...result };
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const runDirArg = arg("run-dir");
  if (!runDirArg) {
    console.error("用法：node build-llm-refinement-pack.mjs --run-dir chat-visual-reports/kaopu-weekly-0301-0307 [--type auto|community|sbti]");
    process.exit(2);
  }

  try {
    const result = buildLlmRefinementPack({
      runDir: runDirArg,
      requestedType: arg("type", "auto"),
      outDir: arg("out-dir", "")
    });
    console.log(JSON.stringify(result, null, 2));
  } catch (error) {
    console.error(JSON.stringify({ ok: false, reason: error.message }, null, 2));
    process.exit(1);
  }
}
