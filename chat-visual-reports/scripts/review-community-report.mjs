#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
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

function checkPng(file) {
  if (!file || !fs.existsSync(file)) return { ok: false, reason: "PNG 不存在" };
  const buffer = fs.readFileSync(file);
  if (buffer.length < 33) return { ok: false, reason: "PNG 文件过小" };
  const signature = buffer.subarray(0, 8).toString("hex");
  if (signature !== "89504e470d0a1a0a") return { ok: false, reason: "不是 PNG 格式" };
  return {
    ok: true,
    bytes: buffer.length,
    width: buffer.readUInt32BE(16),
    height: buffer.readUInt32BE(20)
  };
}

function paeth(a, b, c) {
  const p = a + b - c;
  const pa = Math.abs(p - a);
  const pb = Math.abs(p - b);
  const pc = Math.abs(p - c);
  if (pa <= pb && pa <= pc) return a;
  if (pb <= pc) return b;
  return c;
}

function decodePng(buffer) {
  if (buffer.subarray(0, 8).toString("hex") !== "89504e470d0a1a0a") throw new Error("不是 PNG");
  let offset = 8;
  let width = 0;
  let height = 0;
  let bitDepth = 0;
  let colorType = 0;
  let interlace = 0;
  const idat = [];

  while (offset < buffer.length) {
    const length = buffer.readUInt32BE(offset);
    const type = buffer.subarray(offset + 4, offset + 8).toString("ascii");
    const data = buffer.subarray(offset + 8, offset + 8 + length);
    if (type === "IHDR") {
      width = data.readUInt32BE(0);
      height = data.readUInt32BE(4);
      bitDepth = data[8];
      colorType = data[9];
      interlace = data[12];
    } else if (type === "IDAT") {
      idat.push(data);
    } else if (type === "IEND") {
      break;
    }
    offset += 12 + length;
  }

  if (bitDepth !== 8 || interlace !== 0) throw new Error("仅支持 8-bit 非隔行 PNG");
  const channels = colorType === 6 ? 4 : colorType === 2 ? 3 : colorType === 0 ? 1 : 0;
  if (!channels) throw new Error(`不支持的 PNG colorType: ${colorType}`);

  const raw = zlib.inflateSync(Buffer.concat(idat));
  const stride = width * channels;
  const pixels = Buffer.alloc(height * stride);
  let src = 0;
  let dst = 0;
  let prev = Buffer.alloc(stride);

  for (let y = 0; y < height; y += 1) {
    const filter = raw[src];
    src += 1;
    const row = Buffer.alloc(stride);
    for (let x = 0; x < stride; x += 1) {
      const value = raw[src + x];
      const left = x >= channels ? row[x - channels] : 0;
      const up = prev[x] || 0;
      const upLeft = x >= channels ? prev[x - channels] || 0 : 0;
      if (filter === 0) row[x] = value;
      else if (filter === 1) row[x] = (value + left) & 255;
      else if (filter === 2) row[x] = (value + up) & 255;
      else if (filter === 3) row[x] = (value + Math.floor((left + up) / 2)) & 255;
      else if (filter === 4) row[x] = (value + paeth(left, up, upLeft)) & 255;
      else throw new Error(`未知 PNG filter: ${filter}`);
    }
    row.copy(pixels, dst);
    prev = row;
    src += stride;
    dst += stride;
  }
  return { width, height, channels, pixels };
}

function checkScreenshotEdges(file, strip = 32) {
  if (!file || !fs.existsSync(file)) return { ok: false, reason: "PNG 不存在，无法检查截图边缘" };
  try {
    const decoded = decodePng(fs.readFileSync(file));
    const samples = [];
    const addPixel = (x, y) => {
      const index = (y * decoded.width + x) * decoded.channels;
      const r = decoded.pixels[index];
      const g = decoded.channels === 1 ? r : decoded.pixels[index + 1];
      const b = decoded.channels === 1 ? r : decoded.pixels[index + 2];
      const a = decoded.channels === 4 ? decoded.pixels[index + 3] : 255;
      samples.push({ r, g, b, a });
    };

    const edge = Math.min(strip, Math.floor(decoded.width / 8), Math.floor(decoded.height / 8));
    for (let y = 0; y < decoded.height; y += 1) {
      for (let x = decoded.width - edge; x < decoded.width; x += 1) addPixel(x, y);
    }
    for (let y = decoded.height - edge; y < decoded.height; y += 1) {
      for (let x = 0; x < decoded.width; x += 1) addPixel(x, y);
    }

    const black = samples.filter((pixel) => pixel.a > 200 && pixel.r < 28 && pixel.g < 34 && pixel.b < 32).length;
    const luminance = samples.reduce((sum, pixel) => sum + (0.2126 * pixel.r + 0.7152 * pixel.g + 0.0722 * pixel.b), 0) / samples.length;
    const blackRatio = samples.length ? black / samples.length : 1;
    return {
      ok: blackRatio <= 0.01 && luminance >= 110,
      blackRatio: Number(blackRatio.toFixed(4)),
      luminance: Number(luminance.toFixed(1)),
      strip: edge
    };
  } catch (error) {
    return { ok: false, reason: error.message };
  }
}

function hexColors(html) {
  return [...new Set([...html.matchAll(/#[0-9A-Fa-f]{6}\b/g)].map((item) => item[0].toUpperCase()))];
}

function isGray(hex) {
  const r = Number.parseInt(hex.slice(1, 3), 16);
  const g = Number.parseInt(hex.slice(3, 5), 16);
  const b = Number.parseInt(hex.slice(5, 7), 16);
  return Math.max(r, g, b) - Math.min(r, g, b) < 18;
}

function scoreFromChecks(checks) {
  const failed = checks.filter((item) => !item.ok);
  return Math.max(0, 10 - failed.length);
}

function pack(name, checks) {
  return {
    name,
    score: scoreFromChecks(checks),
    checks
  };
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function cssRule(html, selector) {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = html.match(new RegExp(`${escaped}\\s*\\{([\\s\\S]*?)\\}`, "m"));
  return match ? match[1] : "";
}

function avatarFrameCheck(html) {
  const blocks = [
    cssRule(html, ".avatar"),
    cssRule(html, ".avatar.badge")
  ];
  const badgeFrame = html.match(/\.badge-frame,\s*\.badge-thin\s*\{([\s\S]*?)\}/m);
  if (badgeFrame) blocks.push(badgeFrame[1]);
  const scope = blocks.filter(Boolean).join("\n");
  const unsafe = /(?:border|stroke)\s*:\s*[^;]*(?:var\(--ink\)|#(?:000000|000|101816|111111|111827|22160f)|\bblack\b|rgba?\(\s*(?:0|1[0-9]|2[0-9])\s*,\s*(?:0|1[0-9]|2[0-9])\s*,\s*(?:0|1[0-9]|2[0-9]))/i.test(scope);
  const safeLanguage = /#e8c891|#d8b77a|color-mix\(in srgb,\s*var\(--member/i.test(scope);
  return { ok: Boolean(scope) && !unsafe && safeLanguage, unsafe, safeLanguage };
}

function firstPx(rule, property) {
  const match = rule.match(new RegExp(`${property}:\\s*([^;]+);`));
  if (!match) return null;
  const values = [...match[1].matchAll(/(\d+(?:\.\d+)?)px/g)].map((item) => Number(item[1]));
  return values.length ? values[0] : null;
}

function rowBudget(html, canvasHeight) {
  const poster = cssRule(html, ".poster");
  const rowsMatch = poster.match(/grid-template-rows:\s*([^;]+);/);
  const rows = rowsMatch ? [...rowsMatch[1].matchAll(/(\d+(?:\.\d+)?)px/g)].map((item) => Number(item[1])) : [];
  const padding = firstPx(poster, "padding") ?? 0;
  const root = cssRule(html, ":root");
  const rootGap = firstPx(root, "--grid-gap");
  const directGap = firstPx(poster, "gap");
  const gap = directGap ?? rootGap ?? 0;
  const used = rows.reduce((sum, value) => sum + value, 0) + Math.max(0, rows.length - 1) * gap + padding * 2;
  return {
    ok: rows.length >= 4 && used <= canvasHeight - 24 && canvasHeight - used <= 80,
    rows,
    used,
    canvasHeight,
    remaining: canvasHeight - used
  };
}

function defaultCommunityRenderPath(runDir, extension) {
  if (!runDir) return "";
  const candidates = [
    path.join(runDir, `community-monthly.${extension}`),
    path.join(runDir, `community-weekly.${extension}`),
    path.join(runDir, `community-daily.${extension}`),
    path.join(runDir, "html", `community-monthly.${extension}`),
    path.join(runDir, "html", `community-weekly.${extension}`),
    path.join(runDir, "html", `community-daily.${extension}`)
  ];
  return candidates.find((file) => fs.existsSync(file)) || candidates[0];
}

const runDir = arg("run-dir");
const dataPath = arg("data", runDir ? path.join(runDir, "community-report-data.json") : "");
const htmlPath = arg("html", defaultCommunityRenderPath(runDir, "html"));
const pngPath = arg("png", defaultCommunityRenderPath(runDir, "png"));
const out = arg("out", runDir ? path.join(runDir, "design-review.json") : "");
const minScore = Number(arg("min-score", "10"));

if (!runDir && (!dataPath || !htmlPath || !pngPath)) {
  console.error("用法：node review-community-report.mjs --run-dir RUN [--min-score 10]");
  process.exit(2);
}

const data = readJson(dataPath, {});
const groupProfile = data.groupProfile || readJson(path.join(path.dirname(dataPath), "group-profile.json"), null);
const sourceMessages = readJson(path.join(path.dirname(dataPath), "raw", "messages.cleaned.json"), []);
const html = fs.existsSync(htmlPath) ? fs.readFileSync(htmlPath, "utf8") : "";
const png = checkPng(pngPath);
const edgeCheck = checkScreenshotEdges(pngPath);
const groupToken = normalizedToken(data.groupName);
const contributorTokens = (data.contributors || []).map((person) => normalizedToken(person.name));
const colors = hexColors(html);
const accentColors = colors.filter((hex) => !isGray(hex));
const requiredPalette = ["#101816", "#F6F0E4", "#D65A31", "#237C6C", "#D4A72C", "#365B9D"];
const budget = rowBudget(html, png.height || 2400);
const mainTopicTitle = String(data.mainTopic?.title || "").trim();
const mainTopicTitleCount = mainTopicTitle ? (html.match(new RegExp(escapeRegExp(mainTopicTitle), "g")) || []).length : 0;
const reportType = String(data.reportType || "");
const periodText = String(data.periodLabel || data.date || "");
const isMonthly = /monthly|月/.test(`${reportType} ${periodText}`);
const isDaily = /daily/.test(reportType);
const expectedIssue = isMonthly ? "月度社群报告" : isDaily ? "社群日报" : "一周社群简报";
const expectedMainLine = isMonthly ? "本月主线" : isDaily ? "今日主线" : "本周主线";
const expectedTopRole = isMonthly ? "本月主贡献者" : isDaily ? "今日主贡献者" : "本周主贡献者";
const extractCount = (html.match(/class="extract"/g) || []).length;
const requiredExtractCount = isMonthly ? 6 : 4;
const avatarFrame = avatarFrameCheck(html);
const uniqueEntities = (groupProfile?.uniqueEntities || groupProfile?.topicSignals?.uniqueEntities || [])
  .map((item) => String(item?.term || item || "").trim())
  .filter(Boolean);
const uniqueEntityText = uniqueEntities.join(" ");
const reportText = `${data.mainTopic?.title || ""} ${data.mainTopic?.summary || ""} ${(data.essenceSummary || []).map((item) => `${item.title || ""} ${item.body || ""}`).join(" ")} ${(data.topKeywords || []).map((item) => item.term).join(" ")}`;
const specificEntityHits = uniqueEntities.filter((term) => term && reportText.includes(term));
const keywordCounts = (data.topKeywords || []).map((item) => Number(item.count || 0));
const keywordsSorted = keywordCounts.every((count, index) => index === 0 || keywordCounts[index - 1] >= count);
const hasDigestSummary = html.includes("高光摘录") || html.includes("精华概述") || html.includes("高光判断");
const dynamicInsightCount = Array.isArray(data.reportInsights) ? data.reportInsights.length : 0;
const dynamicLaneCount = Array.isArray(data.reportLanes) ? data.reportLanes.length : 0;
const dynamicLaneItemCount = (data.reportLanes || []).reduce((sum, lane) => sum + (lane.items || []).length, 0);
const effectiveCleaningMode = String(data.filterMode?.effectiveCleaningMode || "");
const contentFocus = data.filterMode?.contentFocus || data.precleanContentFocus || null;
const customFocus = Boolean(contentFocus?.explicit);
const cleaningModeAllowed = isMonthly
  ? ["knowledge-balanced", "knowledge", "balanced"].includes(effectiveCleaningMode) || (customFocus && ["community", "persona"].includes(effectiveCleaningMode))
  : ["balanced", "community", "knowledge-balanced", "knowledge"].includes(effectiveCleaningMode) || (customFocus && effectiveCleaningMode === "persona");
const totalMessagesText = String(Number(data.totalMessages || 0));
const visibleHtmlText = html
  .replace(/<style[\s\S]*?<\/style>/gi, " ")
  .replace(/<script[\s\S]*?<\/script>/gi, " ")
  .replace(/<[^>]+>/g, " ");
const totalMessageOccurrences = totalMessagesText !== "0"
  ? (visibleHtmlText.match(new RegExp(`(^|[^0-9.])${escapeRegExp(totalMessagesText)}([^0-9.]|$)`, "g")) || []).length
  : 0;
const dataScope = data.dataScope || {};
const dataScopeReady = Number(dataScope.originalChatCount || 0) > 0
  && Boolean(clean(dataScope.sourceStartDate || dataScope.selectedStartDate))
  && Boolean(clean(dataScope.sourceEndDate || dataScope.selectedEndDate));
const dataScopeHtmlReady = html.includes("原始聊天")
  && (html.includes("来源") || html.includes("周期"));
const digest = Array.isArray(data.reportDigest) ? data.reportDigest : [];
const digestTitles = digest.map((item) => String(item.title || ""));
const digestText = digest.map((item) => `${item.title || ""} ${item.body || ""}`).join(" ");
const digestHasRequiredTitles = ["高光判断", "带走方法", "发酵线索"].every((title) => digestTitles.includes(title));
const digestHasMetricNoise = new RegExp(`${escapeRegExp(totalMessagesText)}\\s*条|\\d+\\s*位成员|\\d+(?:\\.\\d+)?%|有效讨论|核心证据|精选讨论|主力贡献占比`).test(digestText);
const topThreeCore = (data.contributors || []).slice(0, 3).map((person) => String(person.coreSummary || ""));
const topCoreComplete = topThreeCore.length >= 3 && topThreeCore.every((text) => text && !/(\.\.\.|……|…)$/.test(text.trim()));
const topThreeCoreQuotes = (data.contributors || []).slice(0, 3).map((person) => String(person.coreQuote || ""));
const topCoreQuotesReady = topThreeCoreQuotes.length >= 3
  && topThreeCoreQuotes.every((text) => text.length >= 8 && text.length <= 38 && /[。！？]$/.test(text.trim()))
  && topThreeCoreQuotes.every((text, index) => topThreeCoreQuotes.every((other, otherIndex) => index === otherIndex || textSimilarity(text, other) <= 0.56));
const topSupportTypeLabels = (data.contributors || []).slice(1, 3).map((person) => {
  const name = String(person.type?.name || "活跃成员").trim();
  const code = String(person.type?.code || "MEMBER").trim();
  return { name, code, label: `${name} / ${code}` };
});
const topSupportTypeLabelsReady = topSupportTypeLabels.length === 2
  && html.includes("support-kicker")
  && topSupportTypeLabels.every((item) => html.includes(item.label) || (html.includes(item.name) && html.includes(item.code)));
const sourceMessageText = [
  data.groupName,
  ...(sourceMessages || []).map((message) => message.content || "")
].join(" ");
const generatedReportText = [
  html,
  JSON.stringify({
    mainTopic: data.mainTopic,
    essenceSummary: data.essenceSummary,
    reportInsights: data.reportInsights,
    reportLanes: data.reportLanes,
    reportDigest: data.reportDigest,
    topKeywords: data.topKeywords,
    goldenQuotes: data.goldenQuotes,
    contributors: (data.contributors || []).map((person) => ({
      name: person.name,
      terms: person.terms,
      summary: person.summary,
      quote: person.quote,
      coreQuote: person.coreQuote,
      coreSummary: person.coreSummary
    })),
    enrichmentThemes: data.enrichment?.themes
  })
].join(" ");
const isFinanceTaxReport = groupProfile?.groupType === "财税审计AI实务群";
const financeForbiddenTemplatePatterns = [
  /营销才有判断/,
  /先看清机制，再谈方法/,
  /工具要放回任务里，才看得出边界/,
  /先把项目和业务说清楚/,
  /用户反馈，是下一轮动作的入口/,
  /项目与协作现实/,
  /经验与学习节奏/,
  /表达与设计判断/,
  /彩礼/,
  /QQ音乐/,
  /轻音少女/,
  /模型树/,
  /行动图/,
  /日记路/
];
const financeForbiddenTemplates = isFinanceTaxReport
  ? financeForbiddenTemplatePatterns
      .filter((pattern) => pattern.test(generatedReportText))
      .map((pattern) => pattern.source.replace(/\\/g, ""))
  : [];
const financeGenericKeywords = isFinanceTaxReport
  ? [
      ...(data.topKeywords || []),
      ...(data.contributors || []).flatMap((person) => person.terms || [])
    ]
      .map((item) => String(item.term || "").trim())
      .filter((term) => /^(营销|用户|增长|运营|商业|产品|项目|流程|社群|方案|学习|方法|行动|案例)$/.test(term))
  : [];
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
  .filter((term) => term.pattern.test(generatedReportText) && !term.pattern.test(sourceMessageText))
  .map((term) => term.label);
const sourceMessageToken = normalizedToken(sourceMessageText);
const ungroundedUniqueEntities = uniqueEntities.filter((term) => {
  const token = normalizedToken(term);
  return token.length >= 2 && !sourceMessageToken.includes(token);
});
const currentSourceFingerprint = sourceFingerprint(sourceMessages, data, groupProfile);
const sourceFingerprintReady = Boolean(data.enrichment?.sourceFingerprint)
  && data.enrichment.sourceFingerprint === currentSourceFingerprint
  && Number(data.enrichment?.sourceMessageCount || 0) === sourceMessages.length;
const llmRefinement = data.enrichment?.llmRefinement || null;
const llmRefinementReady = !llmRefinement
  || (llmRefinement.mode === "llm-gated-refinement"
    && llmRefinement.sourceFingerprint === currentSourceFingerprint
    && Number(llmRefinement.sourceMessageCount || 0) === sourceMessages.length
    && Array.isArray(llmRefinement.appliedFields)
    && llmRefinement.appliedFields.length > 0);
const sourceAnchors = new Set((sourceMessages || []).map((message) => {
  const name = normalizedToken(message.senderName || message.sender || message.name || "");
  const minute = String(message.time || "").slice(0, 16);
  return `${name}|${minute}`;
}));
const laneItems = (data.reportLanes || []).flatMap((lane) => (lane.items || []).map((item) => ({
  lane: lane.name || lane.label || "",
  ...item
})));
const missingLaneSources = laneItems.filter((item) => {
  const name = normalizedToken(item.sourceName || "");
  const minute = String(item.sourceTime || "").slice(0, 16);
  if (!name || !minute || name === normalizedToken("聊天记录")) return true;
  return !sourceAnchors.has(`${name}|${minute}`);
});
const laneEvidenceMissing = laneItems.filter((item) => !Array.isArray(item.sourceMessageIds) || item.sourceMessageIds.length === 0 || !item.sourceTextHash);
const laneDuplicatePairs = [];
for (let index = 0; index < laneItems.length; index += 1) {
  for (let otherIndex = index + 1; otherIndex < laneItems.length; otherIndex += 1) {
    const left = laneItems[index]?.text || "";
    const right = laneItems[otherIndex]?.text || "";
    if (left && right && textSimilarity(left, right) > 0.78) laneDuplicatePairs.push(`${index + 1}-${otherIndex + 1}`);
  }
}
const topContributorEvidenceMissing = (data.contributors || []).slice(0, 3)
  .filter((person) => !Array.isArray(person.sourceMessageIds) || person.sourceMessageIds.length === 0 || !person.sourceTextHash);
const contentAudit = data.contentAudit || {};
const contentAuditReady = contentAudit.mode === "fail-closed-evidence-audit"
  && contentAudit.sourceFingerprint === currentSourceFingerprint
  && Number(contentAudit.sourceMessageCount || 0) === sourceMessages.length
  && contentAudit.profileDirectOutputAllowed === false
  && contentAudit.profileOutputPolicy?.allowDirectOutput !== true
  && Number(contentAudit.evidenceStats?.distinctEvidenceCount || 0) >= Math.min(3, sourceMessages.length);
const profileDirectOutputStrings = collectProfileDirectOutputStrings();
const profileOutputLeaks = profileDirectOutputStrings
  .filter((item) => generatedReportText.includes(item.text) && !sourceMessageText.includes(item.text))
  .map((item) => `${item.file}:${item.text.slice(0, 24)}`);

const contentChecks = [
  { ok: ["community-daily", "community-weekly", "community-monthly"].includes(data.reportType), item: "报告类型为 community-daily、community-weekly 或 community-monthly" },
  { ok: isMonthly ? /20\d{2}[-./年]\d{1,2}/.test(periodText) : isDaily ? /20\d{2}[-./年]\d{1,2}[-./月]\d{1,2}/.test(periodText) : /20\d{2}[-./年]\d{1,2}[-./月]\d{1,2}.+20\d{2}[-./年]\d{1,2}[-./月]\d{1,2}/.test(periodText), item: isMonthly ? "统计周期为月度范围" : isDaily ? "统计周期为单日日期" : "统计周期为一周日期范围" },
  { ok: cleaningModeAllowed, item: isMonthly ? "月报默认使用 knowledge-balanced/knowledge；用户显式自定义重点时允许 community/persona" : "日报/周报默认使用 balanced/community；用户显式自定义重点时允许 persona" },
  { ok: Number(data.totalMessages) > 0, item: "有效消息数大于 0" },
  { ok: Number(data.sourceMessageCount) >= Number(data.totalMessages), item: "源消息数不小于过滤后消息数" },
  { ok: Number(data.memberCount) > 0, item: "活跃成员数大于 0" },
  { ok: groupToken && !contributorTokens.includes(groupToken), item: "成员榜不包含群名本身" },
  { ok: (data.topKeywords || []).length >= 6, item: "关键词不少于 6 个" },
  { ok: keywordsSorted, item: "关键词按出现次数降序排列，热力图不被群画像实体插队" },
  { ok: (data.goldenQuotes || []).length >= (isMonthly ? 6 : 3), item: isMonthly ? "月报金句不少于 6 条" : "金句不少于 3 条" },
  { ok: Boolean(data.mainTopic?.title && data.mainTopic?.summary), item: "包含本期主线标题和摘要" },
  { ok: dataScopeReady, item: "包含动态来源范围：来源起止日期、原始聊天数和统计期消息数来自 source-summary/preclean-summary" },
  { ok: (data.contributors || []).length >= 8, item: "包含足够的活跃成员榜数据" },
  { ok: Boolean(groupProfile?.groupType), item: "包含自动群画像，用于适配不同群类型" },
  { ok: uniqueEntities.length >= 3, item: `群画像包含至少 3 个本群专属实体（当前：${uniqueEntityText || "无"}）` },
  { ok: ungroundedUniqueEntities.length === 0, item: `群画像实体必须来自当前 cleaned 消息${ungroundedUniqueEntities.length ? `（未溯源：${ungroundedUniqueEntities.join("、")}）` : ""}` },
  { ok: specificEntityHits.length >= 1, item: "主线、关键词或讨论沉淀引用本群专属实体，避免换群名模板化" },
  { ok: dynamicInsightCount >= 3, item: "包含基于聊天内容提炼的动态观察，不使用固定三条结论" },
  { ok: dynamicLaneCount >= 2 && dynamicLaneItemCount >= requiredExtractCount, item: "观点摘录双栏来自动态主题聚类，不复用固定方法线/工具线模板" },
  { ok: sourceFingerprintReady, item: "增强结果的来源指纹必须匹配当前 cleaned 消息，禁止复用其他群/其他运行的数据" },
  { ok: llmRefinementReady, item: "如果使用 LLM 精修，精修记录必须来自当前 cleaned 消息并通过白名单门禁" },
  { ok: contentAuditReady, item: "内容审计采用 fail-closed 证据门禁，且 profile 不能直接输出文案" },
  { ok: missingLaneSources.length === 0, item: `观点摘录每条都必须锚定当前群原始消息发送者和时间${missingLaneSources.length ? `（缺失 ${missingLaneSources.length} 条）` : ""}` },
  { ok: laneEvidenceMissing.length === 0, item: `观点摘录每条都必须带 sourceMessageIds 和 sourceTextHash${laneEvidenceMissing.length ? `（缺失 ${laneEvidenceMissing.length} 条）` : ""}` },
  { ok: topContributorEvidenceMissing.length === 0, item: `Top1/Top2/Top3 必须带成员证据锚点${topContributorEvidenceMissing.length ? `（缺失：${topContributorEvidenceMissing.map((p) => p.name).join("、")}）` : ""}` },
  { ok: laneDuplicatePairs.length === 0, item: `观点摘录不得出现高度雷同内容${laneDuplicatePairs.length ? `（重复位置：${laneDuplicatePairs.join("、")}）` : ""}` },
  { ok: leakedDomainTerms.length === 0, item: `报告不得出现当前群原文、群名和群画像都没有的跨群专有词${leakedDomainTerms.length ? `（疑似串群：${leakedDomainTerms.join("、")}）` : ""}` },
  { ok: profileOutputLeaks.length === 0, item: `报告不得直接泄漏 profiles 中的固定文案${profileOutputLeaks.length ? `（命中：${profileOutputLeaks.slice(0, 3).join("；")}）` : ""}` },
  { ok: financeForbiddenTemplates.length === 0, item: `财税审计群不得出现通用营销/工具模板句${financeForbiddenTemplates.length ? `（命中：${financeForbiddenTemplates.join("、")}）` : ""}` },
  { ok: financeGenericKeywords.length === 0, item: `财税审计群关键词不得被通用 profile 泛词带偏${financeGenericKeywords.length ? `（命中：${financeGenericKeywords.join("、")}）` : ""}` },
  { ok: digest.length >= 3 && digestHasRequiredTitles && !digestHasMetricNoise, item: "底部高光摘录包含高光判断、带走方法、发酵线索，且不复读统计数字" },
  { ok: topCoreComplete, item: "Top1/Top2/Top3 都有完整核心概述，不以省略号结尾" },
  { ok: topCoreQuotesReady, item: "Top1/Top2/Top3 红框内容使用精炼且不雷同的成员金句" },
  { ok: topSupportTypeLabelsReady, item: "Top2/Top3 必须显示成员类型/SBTI 标签，不能只显示姓名和金句" },
  { ok: data.enrichment?.mode === "group-profile-enriched", item: "报告经过群画像差异化增强" }
];

const designChecks = [
  { ok: html.includes(`width: 1600px`) && html.includes(`height: 2400px`), item: "固定 1600x2400 海报画布" },
  { ok: html.includes(expectedIssue) && html.includes(expectedMainLine), item: "有封面叙事和主线区" },
  { ok: html.includes("tree-rhythm") && /<small>[^<]{8,}<\/small>/.test(html), item: "刊头有判断型封面钩子和主题脉络母题" },
  { ok: (html.includes("核心证据") || html.includes("有效讨论") || html.includes("精选讨论")) && html.includes("主力贡献") && html.includes("头号热词"), item: "刊头统计使用核心证据、参与结构和主题信号" },
  { ok: dataScopeHtmlReady, item: "刊头展示动态来源范围，不把核心证据误称为全量聊天数" },
  { ok: totalMessageOccurrences <= 1, item: "核心证据总数只在统计卡出现，不在主线、底部和来源范围中反复出现" },
  { ok: !/文本观点|图片\/表情|媒体\/表情/.test(html), item: "刊头不使用文本观点数、图片/表情数等低价值导出指标" },
  { ok: hasDigestSummary && html.includes("高光判断") && html.includes("带走方法") && html.includes("发酵线索") && !/一句话|社群能量|下周关注|下一步行动|核心共识|方法沉淀|工具线索|关键共识|可复用方法|后续观察/.test(html), item: "底部使用高光摘录收束，不回退到模板化总结标签或指挥口吻" },
  { ok: mainTopicTitleCount <= 1, item: "刊头和主线卡片不重复同一主线标题" },
  { ok: (html.includes("活跃成员前三") || html.includes("TOP 01")) && html.includes("观点摘录") && html.includes("extract-lane") && !/\.timeline-(?:box|rail|card)\s*\{/.test(html), item: "成员和观点摘录有明确层级，默认不展示讨论节奏模块" },
  { ok: !/-webkit-line-clamp|text-overflow:\s*ellipsis|white-space:\s*nowrap/.test(cssRule(html, ".support-main p")) && !/\.\.\.|……/.test(topThreeCore.join(" ")), item: "Top2/Top3 核心内容完整显示，不靠 CSS 截断" },
  { ok: html.includes("badge-svg") || html.includes("<img class=\"avatar"), item: "头像缺失时使用身份徽章而不是首字圆圈" },
  { ok: avatarFrame.ok, item: "头像/身份徽章使用暖金或身份色细描边，避免黑框悼念感" },
  { ok: !/border-radius:\s*(1[2-9]|[2-9]\d)px/i.test(html), item: "卡片圆角不超过 8px" },
  { ok: !/orb|blob|bokeh|radial-gradient/i.test(html), item: "没有渐变球、光斑、泡泡类装饰" },
  { ok: !/如何使用|功能说明|快捷键/.test(html), item: "画面不出现使用说明文案" },
  { ok: !/输出模式|数据来源|用户上传的群聊 Excel/.test(html), item: "画面不出现输出模式、数据来源等制作元信息" },
  { ok: html.includes("summary-strip") && hasDigestSummary, item: "底部使用高光摘录模块收束，不留下无意义空白" },
  { ok: png.ok && png.width === 1600 && png.height === 2400, item: "PNG 尺寸正确" },
  { ok: png.ok && png.bytes > 200000, item: "PNG 不是空白或异常小图" },
  { ok: edgeCheck.ok, item: `截图边缘正确：右边/下边无异常黑边（黑边占比 ${edgeCheck.blackRatio ?? "NA"}，亮度 ${edgeCheck.luminance ?? "NA"}）` },
  { ok: /box-shadow:\s*(8px|9px|10px)/.test(html) || /--shadow:\s*(8px|9px|10px)\s+(8px|9px|10px)/.test(html), item: "用硬阴影建立海报层级" }
];

const colorChecks = [
  { ok: requiredPalette.every((hex) => colors.includes(hex)), item: "包含深墨、暖纸、珊瑚、青绿、金黄、蓝色核心色" },
  { ok: accentColors.length >= 6, item: "非灰色彩不少于 6 个" },
  { ok: html.includes("--ink: #101816") && html.includes("--paper: #F6F0E4"), item: "深色封面和暖纸底明确分工" },
  { ok: html.includes("--coral") && html.includes("--teal") && html.includes("--gold") && html.includes("--blue"), item: "强调色不是单一色系" },
  { ok: !/linear-gradient\([^)]*purple|#7C3AED|#8B5CF6/i.test(html), item: "没有套用紫蓝渐变模板" },
  { ok: accentColors.length >= 4 && requiredPalette.slice(2).every((hex) => colors.includes(hex)), item: "不是全米色/灰色单调方案" },
  { ok: html.includes("color-mix") || html.includes("var(--tone"), item: "关键词热力使用受控色彩映射" },
  { ok: html.includes("background: var(--ink)") && html.includes("background: var(--paper)"), item: "封面和正文背景有清晰反差" },
  { ok: html.includes("var(--member)"), item: "成员身份色参与头像和排行视觉" },
  { ok: colors.length <= 18, item: "总色数受控，没有花哨堆色" }
];

const layoutChecks = [
  { ok: html.includes(".insight-list") && html.includes("insight-line"), item: "主线区不是大面积空白，至少有 3 个摘要支点" },
  { ok: html.includes(".lower-board") && /grid-template-columns:\s*repeat\(12,\s*1fr\)/.test(html), item: "底部使用 12 列网格承载成员榜与观点摘录" },
  { ok: html.includes(".voice-panel") && /grid-template-rows:\s*auto\s+1fr/.test(cssRule(html, ".voice-panel")), item: "右下观点摘录区有固定阅读轨道，不靠内容撑开" },
  { ok: html.includes(".extract-board") && html.includes(".extract-lane") && html.includes(".extract") && /grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/.test(cssRule(html, ".extract-board")) && extractCount >= requiredExtractCount, item: isMonthly ? "月报观点摘录采用 3 行 2 列短观点索引" : "观点摘录采用动态双轨结构，避免单条金句过重" },
  { ok: !isMonthly || (html.includes("monthly-extract-board") && /grid-template-rows:\s*auto\s+repeat\(3,\s*minmax\(0,\s*1fr\)\)/.test(cssRule(html, ".monthly-extract-board .extract-lane")) && html.includes("月度观点摘录")), item: "月报观点区使用 3x2 版式，不退回 2x2" },
  { ok: !/<article class="panel voice-panel">\s*<div>\s*<div class="panel-title"/.test(html) && !html.includes("quote-stack"), item: "观点摘录直接占据面板剩余高度，不留下内部假空白" },
  { ok: !/timeline-card|time-row|讨论节奏/.test(html), item: "默认海报不展示讨论节奏模块，避免底部重复和拥挤" },
  { ok: html.includes(".summary-strip") && html.includes(".summary-essence") && html.includes(".summary-item"), item: "底部空白被高光摘录模块承接，形成明确收尾" },
  { ok: budget.ok, item: `主网格行高预算均衡：不贴底，也不留下过量底部空白（已用 ${budget.used}px，剩余 ${budget.remaining}px）` },
  { ok: (budget.rows?.[0] || 0) >= 360 && (budget.rows?.[4] || 0) >= 190, item: "刊头和总结区获得足够行高，避免标题贴底和尾部空白失衡" },
  { ok: !/min-height:\s*330px;[\s\S]{0,900}<h2>\$\{esc\(data\.mainTopic/is.test(html), item: "主线卡片有内容填充，不是标题加一句话的空框" },
  { ok: html.includes(".spotlight-stage") && html.includes(".feature-person") && /grid-column:\s*span\s*6/.test(cssRule(html, ".feature-person")) && html.includes(".support-stack") && html.includes(expectedTopRole), item: "Top3 有主次宽度，Top1 有主角身份，不是平均卡片墙" },
  { ok: html.includes("活跃贡献者") && html.includes("观点摘录") && html.includes("extract-lane") && extractCount >= requiredExtractCount, item: "下半区同时保留榜单扫描和观点阅读" },
  { ok: !/closing-strip|输出模式|数据来源/.test(html), item: "海报不使用制作信息底栏" },
  { ok: !/使用说明|如何使用|快捷键|placeholder|占位/.test(html), item: "版面中没有说明书或占位痕迹" }
];

const principleChecks = [
  { ok: /\.poster\s*\{[\s\S]*display:\s*grid[\s\S]*grid-template-rows:/m.test(html), item: "对齐：整张海报使用主网格控制垂直节奏" },
  { ok: html.includes(".signal-grid") && html.includes(".spotlight-stage") && html.includes(".lower-board") && /grid-template-columns:\s*repeat\(12,\s*1fr\)/.test(html), item: "对齐：主体区域复用 12 列网格" },
  { ok: html.includes("background: var(--ink)") && html.includes("background: var(--paper-2)"), item: "对比：深色刊头与暖纸内容区形成清晰反差" },
  { ok: /font-size:\s*(6[0-9]|70)px/.test(html) && /font-size:\s*34px/.test(html) && /font-size:\s*24px/.test(html), item: "对比：标题、区块标题和正文有明确字号层级" },
  { ok: (html.match(/class="keyword"/g) || []).length >= 8 && (html.match(/class="member-row"/g) || []).length >= 4, item: "重复：关键词条和榜单行采用一致组件语言" },
  { ok: html.includes("--shadow") && html.includes("border: 2px solid var(--ink)"), item: "重复：边框与硬阴影作为统一视觉语法" },
  { ok: html.includes(".signal-grid") && html.includes(".spotlight-stage") && html.includes(".lower-board") && html.includes(".summary-strip"), item: "亲密：主线、成员、榜单/观点摘录、讨论沉淀按语义分组" },
  { ok: html.includes(".voice-panel") && html.includes(".extract-board") && html.includes("extract-lane"), item: "亲密：观点摘录独立成组，避免和制作信息混放" },
  { ok: /padding:\s*56px 64px/.test(html) && /--grid-gap:\s*24px/.test(html), item: "留白：画布边距和模块 gutter 明确统一" },
  { ok: !/position:\s*absolute/.test(html) && !/margin-top:\s*(34|36)px/.test(html), item: "留白：不用负空间压叠或临时外边距拼接模块" }
];

const review = {
  ok: false,
  requiredScore: minScore,
  generatedAt: new Date().toISOString(),
  files: { data: dataPath, html: htmlPath, png: pngPath },
  scores: [
    pack("内容正确性", contentChecks),
    pack("设计美观度", designChecks),
    pack("配色要求", colorChecks),
    pack("版式验收", layoutChecks),
    pack("设计五原则", principleChecks)
  ]
};
review.ok = review.scores.every((item) => item.score >= minScore);
review.overallScore = Math.min(...review.scores.map((item) => item.score));
review.reflection = review.ok
  ? "五项均达到 10 分，验收环节可以放行。"
  : "存在低于 10 分的项目，必须回到 acceptance-tests.md 和渲染脚本修正后重新生成。";

if (out) {
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, `${JSON.stringify(review, null, 2)}\n`, "utf8");
}

console.log(JSON.stringify(review, null, 2));
process.exit(review.ok ? 0 : 1);
