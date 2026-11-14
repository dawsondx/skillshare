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

function writeJson(file, data) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, `${JSON.stringify(data, null, 2)}\n`, "utf8");
}

function clean(value) {
  return String(value ?? "").replace(/\uFFFD/g, "").replace(/\s+/g, " ").trim();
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

function fail(message, details = {}) {
  const error = new Error(message);
  error.details = details;
  throw error;
}

function cloneJson(value) {
  return JSON.parse(JSON.stringify(value));
}

function parseStrictResponse(file) {
  const raw = fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "");
  const text = raw.trim();
  if (!text.startsWith("{") || !text.endsWith("}")) {
    fail("LLM 响应必须是严格 JSON 对象，不能包含 Markdown、代码围栏或解释文本。", { input: file });
  }
  return JSON.parse(text);
}

function assertKeys(object, allowed, context, errors) {
  if (!object || typeof object !== "object" || Array.isArray(object)) {
    errors.push(`${context} 必须是对象`);
    return;
  }
  for (const key of Object.keys(object)) {
    if (!allowed.includes(key)) errors.push(`${context} 包含不允许字段：${key}`);
  }
}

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

function leakedTerms(text, sourceText) {
  return guardedDomainTerms
    .filter((term) => term.pattern.test(text) && !term.pattern.test(sourceText))
    .map((term) => term.label);
}

function validateText(value, field, sourceText, options = {}) {
  const text = clean(value);
  if (!text) return "";
  const min = Number(options.min ?? 1);
  const max = Number(options.max ?? 80);
  const errors = [];
  if (text.length < min) errors.push(`${field} 少于 ${min} 字`);
  if (text.length > max) errors.push(`${field} 超过 ${max} 字`);
  if (/https?:\/\/|@所有人|腾讯会议|点击链接入会|直播回放|直播哦|\.pdf\b|\.epub\b|\.zip\b/i.test(text)) {
    errors.push(`${field} 含通知、链接或文件噪声`);
  }
  if (/\uFFFD/.test(text)) errors.push(`${field} 含乱码字符`);
  if (options.noEllipsisEnd && /(\.\.\.|……|…)$/.test(text)) errors.push(`${field} 不能以省略号结尾`);
  if (options.noMetrics && /\d+\s*条|\d+\s*位成员|\d+(?:\.\d+)?%|有效讨论|主力贡献占比|关键词次数/.test(text)) {
    errors.push(`${field} 不能复读统计数字`);
  }
  const leaks = leakedTerms(text, sourceText);
  if (leaks.length) errors.push(`${field} 出现当前群没有的跨群专有词：${leaks.join("、")}`);
  if (errors.length) fail("LLM 精修文本未通过门禁。", { field, errors });
  return text;
}

function sourceAnchorSet(messages) {
  const anchors = new Set();
  for (const message of messages || []) {
    const minute = String(message.time || "").slice(0, 16);
    for (const name of [message.senderName, message.senderId, message.senderRemark]) {
      const token = normalizedToken(name);
      if (token && minute) anchors.add(`${token}|${minute}`);
    }
  }
  return anchors;
}

function assertCommunityAnchors(data, messages) {
  const anchors = sourceAnchorSet(messages);
  const missing = [];
  for (const lane of data.reportLanes || []) {
    for (const item of lane.items || []) {
      const name = normalizedToken(item.sourceName || "");
      const minute = String(item.sourceTime || "").slice(0, 16);
      if (!name || !minute || !anchors.has(`${name}|${minute}`)) {
        missing.push(`${lane.name || lane.label || "观点"}:${item.tag || item.text || "未命名"}`);
      }
    }
  }
  if (missing.length) {
    fail("当前社群报告存在未溯源观点摘录，不能应用 LLM 精修。请先重新运行 enrich-community-report.mjs。", {
      missing: missing.slice(0, 12)
    });
  }
}

function assertSbtiAnchors(persona, messages) {
  const anchors = sourceAnchorSet(messages);
  const missing = [];
  for (const person of persona.people || []) {
    const names = [person.name, person.id].map(normalizedToken).filter(Boolean);
    const times = [person.enrichment?.summarySourceTime, person.enrichment?.quoteSourceTime]
      .map((value) => String(value || "").slice(0, 16))
      .filter(Boolean);
    const ok = names.length && times.length && times.some((minute) => names.some((name) => anchors.has(`${name}|${minute}`)));
    if (!ok) missing.push(person.name || `Top${person.rank}`);
  }
  if (missing.length) {
    fail("当前 SBTI 卡片存在未溯源来源时间，不能应用 LLM 精修。请先重新运行 enrich-sbti-cards.mjs。", {
      missing: missing.slice(0, 12)
    });
  }
}

function assertCommonResponse(response, type, expectedFingerprint) {
  const errors = [];
  assertKeys(response, ["schemaVersion", "type", "sourceFingerprint", "verdict", "issues", "updates"], "响应顶层", errors);
  if (response.schemaVersion !== "1.0.0") errors.push("schemaVersion 必须为 1.0.0");
  if (response.type !== type) errors.push(`type 必须为 ${type}`);
  if (response.sourceFingerprint !== expectedFingerprint) errors.push("sourceFingerprint 与当前 cleaned 消息不匹配");
  if (!["pass", "needs_revision"].includes(response.verdict)) errors.push("verdict 必须为 pass 或 needs_revision");
  if (response.verdict !== "pass") errors.push("LLM 判定为 needs_revision，必须先修正后再应用");
  if (!Array.isArray(response.issues)) errors.push("issues 必须为数组");
  if (!response.updates || typeof response.updates !== "object" || Array.isArray(response.updates)) errors.push("updates 必须为对象");
  if (errors.length) fail("LLM 响应未通过结构门禁。", { errors });
}

function indexOrTitle(collection, update, context) {
  if (Number.isInteger(Number(update.index))) {
    const index = Number(update.index);
    if (!collection[index]) fail(`${context} index 不存在。`, { index });
    return index;
  }
  if (clean(update.title)) {
    const index = collection.findIndex((item) => clean(item.title) === clean(update.title));
    if (index < 0) fail(`${context} title 与当前数据不匹配。`, { title: update.title });
    return index;
  }
  fail(`${context} 必须提供 index 或当前已有 title。`);
}

function applyCommunity(runDir, response, inputPath, dryRun = false) {
  const dataPath = path.join(runDir, "community-report-data.json");
  const data = readJson(dataPath, {});
  const messages = readJson(path.join(runDir, "raw", "messages.cleaned.json"), []);
  const groupProfile = readJson(path.join(runDir, "group-profile.json"), data.groupProfile || {});
  const expectedFingerprint = sourceFingerprint(messages, data, groupProfile);
  if (!data.enrichment?.sourceFingerprint || data.enrichment.sourceFingerprint !== expectedFingerprint) {
    fail("当前社群报告来源指纹缺失或不匹配，请先运行 enrich-community-report.mjs。");
  }
  assertCommonResponse(response, "community", expectedFingerprint);
  assertCommunityAnchors(data, messages);

  const sourceText = [data.groupName, ...(messages || []).map((message) => message.content || "")].join(" ");
  const updated = cloneJson(data);
  const appliedFields = [];
  const errors = [];
  const updates = response.updates || {};
  assertKeys(updates, ["mainTopic", "coverHook", "reportDigest", "reportInsights", "reportLanes", "contributors"], "updates", errors);

  if (updates.mainTopic) {
    assertKeys(updates.mainTopic, ["title", "summary"], "updates.mainTopic", errors);
    const title = validateText(updates.mainTopic.title, "mainTopic.title", sourceText, { min: 4, max: 34, noEllipsisEnd: true });
    const summary = validateText(updates.mainTopic.summary, "mainTopic.summary", sourceText, { min: 12, max: 110, noEllipsisEnd: true });
    if (title) {
      updated.mainTopic = { ...(updated.mainTopic || {}), title };
      appliedFields.push("mainTopic.title");
    }
    if (summary) {
      updated.mainTopic = { ...(updated.mainTopic || {}), summary };
      appliedFields.push("mainTopic.summary");
    }
  }

  const coverHook = validateText(updates.coverHook, "coverHook", sourceText, { min: 6, max: 32, noEllipsisEnd: true });
  if (coverHook) {
    updated.coverHook = coverHook;
    appliedFields.push("coverHook");
  }

  if (updates.reportDigest !== undefined) {
    if (!Array.isArray(updates.reportDigest)) errors.push("updates.reportDigest 必须为数组");
    for (const item of updates.reportDigest || []) {
      assertKeys(item, ["index", "title", "body"], "updates.reportDigest[]", errors);
      const index = indexOrTitle(updated.reportDigest || [], item, "reportDigest");
      if (item.title && clean(item.title) !== clean(updated.reportDigest[index]?.title)) {
        errors.push(`reportDigest[${index}].title 不允许修改`);
      }
      const body = validateText(item.body, `reportDigest[${index}].body`, sourceText, {
        min: 10,
        max: 70,
        noEllipsisEnd: true,
        noMetrics: true
      });
      if (body) {
        updated.reportDigest[index].body = body;
        appliedFields.push(`reportDigest[${index}].body`);
      }
    }
  }

  if (updates.reportInsights !== undefined) {
    if (!Array.isArray(updates.reportInsights)) errors.push("updates.reportInsights 必须为数组");
    for (const item of updates.reportInsights || []) {
      assertKeys(item, ["index", "title", "body"], "updates.reportInsights[]", errors);
      const index = indexOrTitle(updated.reportInsights || [], item, "reportInsights");
      if (item.title && clean(item.title) !== clean(updated.reportInsights[index]?.title)) {
        errors.push(`reportInsights[${index}].title 不允许修改`);
      }
      const body = validateText(item.body, `reportInsights[${index}].body`, sourceText, {
        min: 10,
        max: 76,
        noEllipsisEnd: true
      });
      if (body) {
        updated.reportInsights[index].body = body;
        appliedFields.push(`reportInsights[${index}].body`);
      }
    }
  }

  if (updates.reportLanes !== undefined) {
    if (!Array.isArray(updates.reportLanes)) errors.push("updates.reportLanes 必须为数组");
    for (const laneUpdate of updates.reportLanes || []) {
      assertKeys(laneUpdate, ["laneIndex", "name", "label", "items"], "updates.reportLanes[]", errors);
      const laneIndex = Number(laneUpdate.laneIndex);
      if (!Number.isInteger(laneIndex) || !updated.reportLanes?.[laneIndex]) {
        errors.push(`reportLanes laneIndex 不存在：${laneUpdate.laneIndex}`);
        continue;
      }
      const lane = updated.reportLanes[laneIndex];
      if (laneUpdate.name && clean(laneUpdate.name) !== clean(lane.name)) errors.push(`reportLanes[${laneIndex}].name 不允许修改`);
      if (laneUpdate.label && clean(laneUpdate.label) !== clean(lane.label)) errors.push(`reportLanes[${laneIndex}].label 不允许修改`);
      if (!Array.isArray(laneUpdate.items)) errors.push(`reportLanes[${laneIndex}].items 必须为数组`);
      for (const itemUpdate of laneUpdate.items || []) {
        assertKeys(itemUpdate, ["itemIndex", "tag", "text"], `reportLanes[${laneIndex}].items[]`, errors);
        const itemIndex = Number(itemUpdate.itemIndex);
        if (!Number.isInteger(itemIndex) || !lane.items?.[itemIndex]) {
          errors.push(`reportLanes[${laneIndex}].items itemIndex 不存在：${itemUpdate.itemIndex}`);
          continue;
        }
        if (itemUpdate.tag && clean(itemUpdate.tag) !== clean(lane.items[itemIndex].tag)) {
          errors.push(`reportLanes[${laneIndex}].items[${itemIndex}].tag 不允许修改`);
        }
        const text = validateText(itemUpdate.text, `reportLanes[${laneIndex}].items[${itemIndex}].text`, sourceText, {
          min: 8,
          max: 62,
          noEllipsisEnd: true
        });
        if (text) {
          lane.items[itemIndex].text = text;
          appliedFields.push(`reportLanes[${laneIndex}].items[${itemIndex}].text`);
        }
      }
    }
  }

  if (updates.contributors !== undefined) {
    if (!Array.isArray(updates.contributors)) errors.push("updates.contributors 必须为数组");
    for (const item of updates.contributors || []) {
      assertKeys(item, ["rank", "name", "coreSummary", "coreQuote"], "updates.contributors[]", errors);
      const rank = Number(item.rank);
      const index = (updated.contributors || []).findIndex((person) => Number(person.rank) === rank);
      if (!Number.isInteger(rank) || index < 0) {
        errors.push(`contributors rank 不存在：${item.rank}`);
        continue;
      }
      const person = updated.contributors[index];
      if (item.name && normalizedToken(item.name) !== normalizedToken(person.name)) {
        errors.push(`contributors[rank=${rank}].name 与当前成员不匹配`);
      }
      const summary = validateText(item.coreSummary, `contributors[rank=${rank}].coreSummary`, sourceText, {
        min: 10,
        max: 58,
        noEllipsisEnd: true
      });
      const quote = validateText(item.coreQuote, `contributors[rank=${rank}].coreQuote`, sourceText, {
        min: 8,
        max: 38,
        noEllipsisEnd: true
      });
      if (summary) {
        person.coreSummary = summary;
        appliedFields.push(`contributors[rank=${rank}].coreSummary`);
      }
      if (quote) {
        person.coreQuote = /[。！？!?]$/.test(quote) ? quote : `${quote}。`;
        appliedFields.push(`contributors[rank=${rank}].coreQuote`);
      }
    }
  }

  const topQuotes = (updated.contributors || []).slice(0, 3).map((person) => clean(person.coreQuote)).filter(Boolean);
  for (let i = 0; i < topQuotes.length; i += 1) {
    for (let j = i + 1; j < topQuotes.length; j += 1) {
      if (textSimilarity(topQuotes[i], topQuotes[j]) > 0.56) {
        errors.push("Top1/Top2/Top3 coreQuote 仍然过于雷同");
      }
    }
  }

  if (errors.length) fail("LLM 社群报告更新包含不允许的结构或修改。", { errors });
  if (!appliedFields.length) fail("LLM 响应没有可应用的非空白名单字段。");

  updated.enrichment = {
    ...(updated.enrichment || {}),
    llmRefinement: {
      mode: "llm-gated-refinement",
      appliedAt: new Date().toISOString(),
      sourceFingerprint: expectedFingerprint,
      sourceMessageCount: messages.length,
      input: inputPath,
      verdict: response.verdict,
      issues: response.issues || [],
      appliedFields
    }
  };

  if (!dryRun) writeJson(dataPath, updated);
  return { dataPath, appliedFields, dryRun };
}

function applySbti(runDir, response, inputPath, dryRun = false) {
  const personaPath = path.join(runDir, "persona-data.json");
  const persona = readJson(personaPath, {});
  const messages = readJson(path.join(runDir, "raw", "messages.cleaned.json"), []);
  const groupProfile = readJson(path.join(runDir, "group-profile.json"), persona.groupProfile || {});
  const expectedFingerprint = sourceFingerprint(messages, persona, groupProfile);
  if (!persona.enrichment?.sbtiCards?.sourceFingerprint || persona.enrichment.sbtiCards.sourceFingerprint !== expectedFingerprint) {
    fail("当前 SBTI 来源指纹缺失或不匹配，请先运行 enrich-sbti-cards.mjs。");
  }
  assertCommonResponse(response, "sbti", expectedFingerprint);
  assertSbtiAnchors(persona, messages);

  const sourceText = [persona.groupName, ...(messages || []).map((message) => message.content || "")].join(" ");
  const updated = cloneJson(persona);
  const errors = [];
  const appliedFields = [];
  const updates = response.updates || {};
  assertKeys(updates, ["people"], "updates", errors);
  if (!Array.isArray(updates.people)) errors.push("updates.people 必须为数组");

  for (const item of updates.people || []) {
    assertKeys(item, ["rank", "name", "description", "quote"], "updates.people[]", errors);
    const rank = Number(item.rank);
    const index = (updated.people || []).findIndex((person) => Number(person.rank) === rank);
    if (!Number.isInteger(rank) || index < 0) {
      errors.push(`people rank 不存在：${item.rank}`);
      continue;
    }
    const person = updated.people[index];
    if (item.name && normalizedToken(item.name) !== normalizedToken(person.name)) {
      errors.push(`people[rank=${rank}].name 与当前成员不匹配`);
    }
    const description = validateText(item.description, `people[rank=${rank}].description`, sourceText, {
      min: 12,
      max: 64,
      noEllipsisEnd: true
    });
    const quote = validateText(item.quote, `people[rank=${rank}].quote`, sourceText, {
      min: 8,
      max: 34,
      noEllipsisEnd: true
    });
    const nextDescription = description || person.description || "";
    const nextQuote = quote || person.quote || "";
    if (nextDescription && nextQuote && textSimilarity(nextDescription, nextQuote) >= 0.72) {
      errors.push(`people[rank=${rank}] description 和 quote 仍然过于相似`);
    }
    if (description) {
      person.description = description;
      appliedFields.push(`people[rank=${rank}].description`);
    }
    if (quote) {
      person.quote = /[。！？!?]$/.test(quote) ? quote : `${quote}。`;
      appliedFields.push(`people[rank=${rank}].quote`);
    }
    if (description || quote) {
      person.enrichment = {
        ...(person.enrichment || {}),
        llmRefinement: {
          appliedAt: new Date().toISOString(),
          fields: [
            description ? "description" : "",
            quote ? "quote" : ""
          ].filter(Boolean)
        }
      };
    }
  }

  const updatedQuotes = (updated.people || []).slice(0, 10).map((person) => clean(person.quote)).filter(Boolean);
  for (let i = 0; i < updatedQuotes.length; i += 1) {
    for (let j = i + 1; j < updatedQuotes.length; j += 1) {
      if (textSimilarity(updatedQuotes[i], updatedQuotes[j]) > 0.72) {
        errors.push("SBTI 成员金句存在过高相似度");
      }
    }
  }

  if (errors.length) fail("LLM SBTI 更新包含不允许的结构或修改。", { errors });
  if (!appliedFields.length) fail("LLM 响应没有可应用的非空白名单字段。");

  updated.enrichment = {
    ...(updated.enrichment || {}),
    llmRefinement: {
      mode: "llm-gated-refinement",
      appliedAt: new Date().toISOString(),
      sourceFingerprint: expectedFingerprint,
      sourceMessageCount: messages.length,
      input: inputPath,
      verdict: response.verdict,
      issues: response.issues || [],
      appliedFields
    },
    sbtiCards: {
      ...(updated.enrichment?.sbtiCards || {}),
      llmRefinement: {
        mode: "llm-gated-refinement",
        appliedAt: new Date().toISOString(),
        sourceFingerprint: expectedFingerprint,
        appliedFields
      }
    }
  };

  if (!dryRun) writeJson(personaPath, updated);
  return { dataPath: personaPath, appliedFields, dryRun };
}

function detectType(runDir, requested, response) {
  if (requested && requested !== "auto") return requested;
  if (response?.type === "community" || response?.type === "sbti") return response.type;
  if (fs.existsSync(path.join(runDir, "community-report-data.json")) && !fs.existsSync(path.join(runDir, "persona-data.json"))) return "community";
  if (fs.existsSync(path.join(runDir, "persona-data.json")) && !fs.existsSync(path.join(runDir, "community-report-data.json"))) return "sbti";
  fail("无法自动识别类型，请显式传入 --type community 或 --type sbti。");
}

export function applyLlmRefinement({ runDir, inputPath, requestedType = "auto", dryRun = false }) {
  const resolvedRunDir = path.resolve(runDir);
  const resolvedInputPath = path.resolve(inputPath);
  const response = parseStrictResponse(resolvedInputPath);
  const type = detectType(resolvedRunDir, requestedType, response);
  const result = type === "community"
    ? applyCommunity(resolvedRunDir, response, resolvedInputPath, dryRun)
    : applySbti(resolvedRunDir, response, resolvedInputPath, dryRun);
  return {
    ok: true,
    type,
    ...result,
    message: "LLM 精修已通过白名单和来源门禁。请继续运行对应 review-* 脚本，满分后再渲染或生成生图提示词。"
  };
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const runDirArg = arg("run-dir");
  const inputArg = arg("input");
  const requestedType = arg("type", "auto");
  const dryRun = ["true", "1", "yes"].includes(String(arg("dry-run", "false")).toLowerCase());

  if (!runDirArg || !inputArg) {
    console.error("用法：node apply-llm-refinement.mjs --run-dir chat-visual-reports/kaopu-weekly-0301-0307 --type community|sbti|auto --input chat-visual-reports/kaopu-weekly-0301-0307/llm-review/response.json");
    process.exit(2);
  }

  try {
    const result = applyLlmRefinement({
      runDir: runDirArg,
      inputPath: inputArg,
      requestedType,
      dryRun
    });
    console.log(JSON.stringify(result, null, 2));
  } catch (error) {
    console.error(JSON.stringify({
      ok: false,
      reason: error.message,
      details: error.details || {}
    }, null, 2));
    process.exit(1);
  }
}
