#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { spawnSync } from "node:child_process";
import { prepareAvatarAssets, resolveAvatarStrict } from "./avatar-assets.mjs";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function clean(value) {
  return String(value ?? "").replace(/\uFFFD/g, "").replace(/\s+/g, " ").trim();
}

function short(value, max) {
  const text = clean(value);
  return text.length > max ? `${text.slice(0, Math.max(0, max - 1))}...` : text;
}

function firstMark(name) {
  const match = clean(name).match(/[\p{Script=Han}A-Za-z0-9]/u);
  return match ? match[0].toUpperCase() : "群";
}

function imageSrc(value, baseDir) {
  const text = clean(value);
  if (!text) return "";
  if (/^(https?:|data:|file:)/i.test(text)) return text;
  const resolved = path.isAbsolute(text) ? text : path.resolve(baseDir, text);
  if (!fs.existsSync(resolved)) return "";
  return pathToFileURL(resolved).href;
}

function browserCandidates() {
  const env = process.env.BROWSER_PATH ? [process.env.BROWSER_PATH] : [];
  if (process.platform === "win32") {
    env.push(
      "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
      "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
      "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
      "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe"
    );
  } else if (process.platform === "darwin") {
    env.push(
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
      "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"
    );
  } else {
    env.push("google-chrome", "chromium", "chromium-browser", "microsoft-edge");
  }
  return env;
}

function renderPng(htmlPath, pngPath, width, height) {
  const browser = browserCandidates().find((candidate) => {
    if (candidate.includes(path.sep) || /^[A-Za-z]:\\/.test(candidate)) return fs.existsSync(candidate);
    const result = spawnSync(process.platform === "win32" ? "where" : "which", [candidate], { encoding: "utf8" });
    return result.status === 0;
  });
  if (!browser) return { ok: false, reason: "未找到可用浏览器，已保留 HTML。" };

  fs.mkdirSync(path.dirname(pngPath), { recursive: true });
  const url = pathToFileURL(path.resolve(htmlPath)).href;
  const args = [
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--hide-scrollbars",
    "--force-device-scale-factor=1",
    "--allow-file-access-from-files",
    "--run-all-compositor-stages-before-draw",
    `--window-size=${width},${height}`,
    `--screenshot=${path.resolve(pngPath)}`,
    url
  ];
  const result = spawnSync(browser, args, { encoding: "utf8", timeout: 120000 });
  return {
    ok: result.status === 0 && fs.existsSync(pngPath) && fs.statSync(pngPath).size > 0,
    browser,
    status: result.status,
    stderr: result.stderr ? result.stderr.slice(0, 1200) : ""
  };
}

function badgePattern(code) {
  const key = clean(code).toUpperCase();
  if (key.includes("COST") || key.includes("BIZ")) {
    return `
      <path d="M32 82H88" class="badge-thin"></path>
      <rect x="34" y="61" width="10" height="21" class="badge-fill"></rect>
      <rect x="52" y="48" width="10" height="34" class="badge-fill"></rect>
      <rect x="70" y="36" width="10" height="46" class="badge-fill"></rect>
      <path d="M32 51C45 45 54 46 66 36C73 30 80 28 90 25" class="badge-line"></path>`;
  }
  if (key.includes("RADAR")) {
    return `
      <circle cx="60" cy="60" r="31" class="badge-thin"></circle>
      <circle cx="60" cy="60" r="17" class="badge-thin"></circle>
      <path d="M60 60L89 33" class="badge-line"></path>
      <circle cx="88" cy="34" r="7" class="badge-fill"></circle>`;
  }
  if (key.includes("VISUAL")) {
    return `
      <rect x="30" y="34" width="60" height="45" rx="3" class="badge-thin"></rect>
      <path d="M39 68C48 52 59 58 67 47C71 42 76 40 83 39" class="badge-line"></path>
      <circle cx="43" cy="45" r="6" class="badge-fill"></circle>`;
  }
  if (key.includes("SAGE")) {
    return `
      <path d="M33 34H55C61 34 64 38 64 43V84C61 80 57 79 51 79H33Z" class="badge-thin"></path>
      <path d="M64 43C64 38 68 34 74 34H87V79H76C70 79 67 80 64 84Z" class="badge-thin"></path>
      <path d="M42 50H55M42 62H55M73 50H82M73 62H82" class="badge-line"></path>`;
  }
  if (key.includes("BUILDER")) {
    return `
      <rect x="31" y="34" width="24" height="24" class="badge-fill"></rect>
      <rect x="65" y="34" width="24" height="24" class="badge-thin"></rect>
      <rect x="31" y="68" width="24" height="24" class="badge-thin"></rect>
      <path d="M65 81H89M77 69V93" class="badge-line"></path>`;
  }
  if (key.includes("SPARK")) {
    return `
      <path d="M60 25L68 51L94 60L68 69L60 95L52 69L26 60L52 51Z" class="badge-thin"></path>
      <path d="M60 42V78M42 60H78" class="badge-line"></path>`;
  }
  return `
    <path d="M30 74C43 48 61 52 75 36C80 30 86 28 92 29" class="badge-line"></path>
    <path d="M31 40H57M31 55H66M31 70H48" class="badge-thin"></path>
    <circle cx="35" cy="75" r="7" class="badge-fill"></circle>
    <circle cx="91" cy="29" r="7" class="badge-fill"></circle>`;
}

function badgeSvg(person, size = "large") {
  const color = clean(person.accentColor || person.type?.color || "#237C6C");
  const code = clean(person.type?.code || "MEMBER").slice(0, 7).toUpperCase();
  const mark = esc(firstMark(person.name));
  return `<svg class="badge-svg ${size}" viewBox="0 0 120 120" aria-hidden="true" style="--member:${esc(color)}">
    <rect x="12" y="12" width="96" height="96" rx="8" class="badge-frame"></rect>
    ${badgePattern(code)}
    <text x="28" y="30" text-anchor="middle" class="badge-mark">${mark}</text>
    <text x="60" y="101" text-anchor="middle" class="badge-code">${esc(code)}</text>
  </svg>`;
}

function avatarMarkup(person, baseDir, size = "large") {
  const src = imageSrc(person.avatar?.path || person.avatar?.url, baseDir);
  const color = clean(person.accentColor || person.type?.color || "#D4A72C");
  if (src) return `<img class="avatar ${size}" style="--member:${esc(color)}" src="${esc(src)}" alt="${esc(person.name)}">`;
  return `<div class="avatar badge ${size}" style="--member:${esc(color)}">${badgeSvg(person, size)}</div>`;
}

function sortKeywordItems(items) {
  return [...(items || [])]
    .filter((item) => clean(item.term))
    .sort((a, b) => Number(b.count || 0) - Number(a.count || 0) || clean(a.term).localeCompare(clean(b.term), "zh-Hans-CN"));
}

const dataPath = arg("data");
const out = arg("out");
const png = arg("png");
const width = Number(arg("width", "1600"));
const height = Number(arg("height", "2400"));
const strictAvatar = String(arg("strict-avatar", "false")).toLowerCase() === "true";
const avatarPolicy = arg("avatar-policy", "auto");

if (!dataPath || !out) {
  console.error("用法：node render-html-community-report.mjs --data community-report-data.json --out poster.html [--png poster.png] [--avatar-policy auto|strict|fallback] [--strict-avatar true]");
  process.exit(2);
}

const data = readJson(dataPath);
const baseDir = path.dirname(path.resolve(dataPath));
if (!data.enrichment?.sourceFingerprint || !data.enrichment?.sourceMessageCount) {
  console.error(JSON.stringify({
    ok: false,
    reason: "missing-source-fingerprint",
    message: "社群报告数据缺少来源指纹。请先运行 enrich-community-report.mjs，并通过 review-community-report.mjs 后再渲染。"
  }, null, 2));
  process.exit(4);
}
if (data.contentAudit?.mode !== "fail-closed-evidence-audit"
  || data.contentAudit?.sourceFingerprint !== data.enrichment.sourceFingerprint
  || Number(data.contentAudit?.sourceMessageCount || 0) !== Number(data.enrichment.sourceMessageCount || 0)
  || data.contentAudit?.profileDirectOutputAllowed !== false) {
  console.error(JSON.stringify({
    ok: false,
    reason: "missing-content-audit",
    message: "社群报告缺少 fail-closed 内容审计，或审计结果与当前来源指纹不一致。请重新运行 enrich-community-report.mjs 和 review-community-report.mjs。"
  }, null, 2));
  process.exit(5);
}
const periodLabel = clean(data.periodLabel || data.date || "");
const topKeywords = sortKeywordItems(data.topKeywords || []).slice(0, 8);
const contributors = (data.contributors || []).slice(0, 10);
const top1 = contributors[0];
const top2 = contributors[1];
const top3 = contributors[2];
const rest = contributors.slice(3, 10);
const resolvedStrictAvatar = resolveAvatarStrict(contributors, { strictFlag: strictAvatar, policy: avatarPolicy });
const avatarCheck = await prepareAvatarAssets(contributors, {
  baseDir,
  strict: resolvedStrictAvatar,
  manifest: path.join("avatar-reference", "community-avatar-assets.json")
});
if (!avatarCheck.ok) {
  console.error(JSON.stringify({
    ok: false,
    reason: "strict-avatar-failed",
    avatarPolicy,
    message: "部分成员缺少可用真实头像，请补图后重试；只有用户明确不想补图时，才使用 --avatar-policy fallback 生成身份徽章兜底版本。",
    manifest: path.join(baseDir, "avatar-reference", "community-avatar-assets.json"),
    needAvatar: avatarCheck.invalid.map((item) => ({ rank: item.rank, id: item.id, name: item.name, reason: item.reason })),
    invalid: avatarCheck.invalid
  }, null, 2));
  process.exit(3);
}
const outputMode = data.outputMode || (contributors.some((person) => person.avatar?.path) ? "html-avatar-linked" : "html-identity-badge");
const isModelTreeProfile = data.profile?.name === "model-tree";
const isMonthly = /monthly|月/.test(`${data.reportType || ""} ${periodLabel}`);
const isDaily = /daily/.test(`${data.reportType || ""}`);
const periodWord = isMonthly ? "本月" : isDaily ? "今日" : "本周";
const summaryStripTitle = isMonthly ? "本月高光摘录" : isDaily ? "今日高光摘录" : "本周高光摘录";
const issueTitle = isMonthly ? "月度社群报告" : isDaily ? "社群日报" : "一周社群简报";
const reportTitle = isMonthly ? "社群月报" : isDaily ? "社群日报" : "社群周报";
const topRoleLabel = isMonthly ? "本月主贡献者" : isDaily ? "今日主贡献者" : "本周主贡献者";
const quoteLimit = isMonthly ? 6 : 4;
const quotes = (data.goldenQuotes || []).slice(0, quoteLimit);

function statGrid() {
  const leadContributor = contributors[0];
  const leadKeyword = topKeywords[0];
  const stats = data.headlineStats?.length ? data.headlineStats : [
    { label: "核心证据", value: data.totalMessages, note: "高价值消息" },
    { label: "活跃成员", value: data.memberCount, note: "参与发言" },
    { label: "主力贡献", value: leadContributor ? `${leadContributor.percent}%` : "0%", note: leadContributor ? short(leadContributor.name, 8) : "暂无" },
    { label: "头号热词", value: leadKeyword ? leadKeyword.count : 0, note: leadKeyword ? short(leadKeyword.term, 8) : "暂无" }
  ];
  return stats.slice(0, 4).map((item) => `<div class="stat-tile">
    <b>${esc(item.value)}</b>
    <span>${esc(item.label)}</span>
    ${item.note ? `<em>${esc(item.note)}</em>` : ""}
  </div>`).join("");
}

function formatCount(value) {
  const number = Number(value);
  if (!Number.isFinite(number) || number <= 0) return "";
  return number.toLocaleString("zh-CN");
}

function dataScopeLine() {
  const scope = data.dataScope || {};
  const sourceStart = clean(scope.sourceStartDate || scope.selectedStartDate);
  const sourceEnd = clean(scope.sourceEndDate || scope.selectedEndDate);
  const originalCount = formatCount(scope.originalChatCount);
  const periodCount = formatCount(scope.periodChatCount);
  const cleanedNumber = Number(scope.cleanedMessageCount || 0);
  const periodNumber = Number(scope.periodChatCount || 0);
  const originalNumber = Number(scope.originalChatCount || 0);
  const coreNumber = Number(scope.coreEvidenceCount || data.totalMessages || 0);
  const cleanedCount = cleanedNumber > 0 && cleanedNumber !== periodNumber && cleanedNumber !== originalNumber && cleanedNumber !== coreNumber
    ? formatCount(cleanedNumber)
    : "";
  const parts = [];
  if (sourceStart && sourceEnd) {
    parts.push(`<span>来源 ${esc(sourceStart)} 至 ${esc(sourceEnd)}</span>`);
  } else if (periodLabel) {
    parts.push(`<span>周期 ${esc(compactPeriod(periodLabel))}</span>`);
  }
  if (originalCount) parts.push(`<span>原始聊天 <b>${esc(originalCount)}</b> 条</span>`);
  if (periodCount && periodCount !== originalCount) parts.push(`<span>本期统计 <b>${esc(periodCount)}</b> 条</span>`);
  if (cleanedCount) parts.push(`<span>清洗后 <b>${esc(cleanedCount)}</b> 条</span>`);
  if (!parts.length) return "";
  return `<div class="source-scope">${parts.join("")}</div>`;
}

function keywordBars() {
  const max = Math.max(1, ...topKeywords.map((item) => Number(item.count || 1)));
  return topKeywords.map((item, index) => {
    const heat = Math.max(12, Math.round((Number(item.count || 1) / max) * 100));
    return `<div class="keyword" style="--tone:var(--tone-${(index % 5) + 1})">
      <span>${esc(short(item.term, 12))}</span>
      <i style="width:${heat}%"></i>
      <b>${esc(item.count)}</b>
    </div>`;
  }).join("");
}

function topicChips() {
  const terms = (data.mainTopic?.terms?.length ? data.mainTopic.terms : topKeywords.map((item) => item.term)).slice(0, 5);
  return terms.map((term, index) => `<span style="--tone:var(--tone-${(index % 5) + 1})">${esc(short(term, 10))}</span>`).join("");
}

function mastheadSubtitle() {
  if (data.coverHook) return clean(data.coverHook);
  const topicText = `${data.mainTopic?.title || ""} ${data.mainTopic?.summary || ""} ${topKeywords.map((item) => item.term).join(" ")}`;
  if (/低价|价格|成本|亏损|采购|接口|规模|免费/.test(topicText)) return "低价服务，最终都绕不开成本边界";
  if (/skill|流程|约束|前端|审美|风格/.test(topicText)) return "工具变强之前，流程先把输出稳住";
  if (/视频|平台|聚合/.test(topicText)) return "工具落地，正在走向多模型聚合";
  if (/模型|AI|GPT|deepseek|Gemini|大模型/i.test(topicText)) return "模型落地，拼的是质量、成本和稳定性";
  return "社群高频讨论正在形成可复用线索";
}

function metricFree(value) {
  const total = Number(data.totalMessages || 0);
  const members = Number(data.memberCount || 0);
  let text = clean(value)
    .replace(/本期\s*\d+\s*条有效讨论[，,、]?\s*/g, "")
    .replace(/本月\s*\d+\s*条有效讨论[，,、]?\s*/g, "")
    .replace(/\d+\s*位成员参与[，,、]?\s*/g, "")
    .replace(/主力贡献占比\s*\d+(?:\.\d+)?%[，,、。]?\s*/g, "")
    .replace(/\d+(?:\.\d+)?%/g, "");
  if (total) text = text.replace(new RegExp(`\\b${total}\\b\\s*条?`, "g"), "");
  if (members) text = text.replace(new RegExp(`\\b${members}\\b\\s*位?`, "g"), "");
  return text.replace(/\s+/g, " ").replace(/^[，,、。；;：:]+|[，,、；;：:]+$/g, "").trim();
}

function mastheadSummary() {
  const terms = topKeywords.slice(0, 5).map((item) => item.term).join(" / ");
  const leadContributor = contributors[0];
  const leadText = leadContributor ? `由 ${short(leadContributor.name, 8)} 等成员推动` : "由多位成员推动";
  return `${periodWord}关键词集中在 ${terms}，${leadText}，重点从热词转向可复盘判断。`;
}

function compactPeriod(value) {
  const text = clean(value);
  const match = text.match(/(20\d{2})-(\d{2})-(\d{2})\s*至\s*20\d{2}-(\d{2})-(\d{2})/);
  if (match) return `${match[1]}-${match[2]}-${match[3]} 至 ${match[4]}-${match[5]}`;
  return text;
}

function weeklySummary() {
  if (Array.isArray(data.reportDigest) && data.reportDigest.length) {
    return data.reportDigest.slice(0, 3).map((item) => [
      clean(item.title || "精华概述"),
      metricFree(item.body || "")
    ]);
  }
  if (Array.isArray(data.essenceSummary) && data.essenceSummary.length) {
    return data.essenceSummary.slice(0, 3).map((item) => [
      clean(item.title || "讨论沉淀"),
      metricFree(short(item.body || "", 62))
    ]);
  }
  const terms = topKeywords.slice(0, 4).map((item) => item.term).join(" / ");
  return [
    ["讨论主线", short(data.mainTopic?.summary || `${periodWord}讨论形成了清晰的社群主线。`, 62)],
    ["关键判断", `${terms} 是${periodWord}主要讨论信号，需要按主题拆开复盘。`],
    ["复盘方向", "把成员贡献、原始金句和高频主题分开记录，避免只留下流水账。"]
  ];
}

function insightCards() {
  if (Array.isArray(data.reportInsights) && data.reportInsights.length) {
    return data.reportInsights.slice(0, 3).map((item, index) => `<div class="insight-line insight-${index + 1}">
      <b>${esc(short(item.title || "观察", 10))}</b><span>${esc(short(item.body || "", 60))}</span>
    </div>`).join("");
  }
  const keywordText = `${data.mainTopic?.title || ""} ${data.mainTopic?.summary || ""} ${topKeywords.map((item) => item.term).join(" ")}`;
  const cards = [];
  if (isModelTreeProfile && /模型树|阅读法|写作|认知|复利|增强回路|行动图|日记路|终身记录|成长/.test(keywordText)) {
    cards.push(["认知复利", "终身记录和持续复盘，让理解力进入长期增强回路。"]);
    cards.push(["系统学习", "从孤立知识走向关系系统，模型树负责把拼图连起来。"]);
    cards.push(["行动闭环", "模型树管认知，行动图管做事，日记路管长期修心。"]);
  }
  if (/成本|价格|低价|免费/.test(keywordText) || /成本|价格|低价|免费/.test(data.mainTopic?.summary || "")) {
    cards.push(["成本边界", "低价服务最终会回到接口采购、使用规模和长期损耗。"]);
  }
  if (/模型|AI|GPT|deepseek|Gemini|大模型/i.test(keywordText)) {
    cards.push(["模型平台", `模型能力、调用限制和平台选择是${periodWord}讨论的主轴。`]);
  }
  if (/skill|提示词|小程序|接口/i.test(keywordText)) {
    cards.push(["工具落地", "skill、接口和小程序承担把能力落到具体场景的任务。"]);
  }
  while (cards.length < 3) {
    const keyword = topKeywords[cards.length];
    cards.push(keyword
      ? [`${keyword.term}信号`, `${keyword.term} 出现 ${keyword.count} 次，适合作为独立复盘标签。`]
      : ["讨论沉淀", "按主题保留成员贡献和可引用观点，不展示完整流水账。"]);
  }
  return cards.slice(0, 3).map(([title, body], index) => `<div class="insight-line insight-${index + 1}">
    <b>${esc(title)}</b><span>${esc(body)}</span>
  </div>`).join("");
}

function featurePerson(person) {
  if (!person) return "";
  const core = metricFree(person.coreQuote || person.coreSummary || person.summary || person.quote || `${periodWord}参与了关键讨论。`);
  return `<article class="feature-person" style="--member:${esc(person.accentColor || person.type?.color || "#237C6C")}">
    <div class="feature-head">
      <div><span>TOP 01</span><em>${esc(topRoleLabel)}</em><h2>${esc(short(person.name, 14))}</h2></div>
      ${avatarMarkup(person, baseDir, "large")}
    </div>
    <p class="person-role">${esc(person.type?.name || "活跃成员")} / ${esc(person.type?.code || "MEMBER")}</p>
    <p class="person-quote">${esc(core)}</p>
    <div class="feature-meta">
      <b>${esc(person.count)}</b><span>条消息</span><strong>${esc(person.percent)}%</strong>
    </div>
  </article>`;
}

function supportPerson(person, label) {
  if (!person) return "";
  const core = metricFree(person.coreQuote || person.coreSummary || person.summary || person.quote || `参与${periodWord}讨论。`);
  return `<article class="support-person" style="--member:${esc(person.accentColor || person.type?.color || "#D65A31")}">
    ${avatarMarkup(person, baseDir, "small")}
    <div class="support-main">
      <div class="support-kicker"><span>${esc(label)}</span><em>${esc(person.type?.name || "活跃成员")} / ${esc(person.type?.code || "MEMBER")}</em></div>
      <h3>${esc(short(person.name, 14))}</h3>
      <p>${esc(core)}</p>
    </div>
    <div class="support-count"><b>${esc(person.count)}</b><span>${esc(person.percent)}%</span></div>
  </article>`;
}

function memberRows() {
  return rest.map((person) => `<article class="member-row" style="--member:${esc(person.accentColor || person.type?.color || "#365B9D")}">
    ${avatarMarkup(person, baseDir, "tiny")}
    <div class="member-main">
      <b>${esc(short(person.name, 16))}</b>
      <span>${esc(person.type?.name || "活跃成员")}</span>
      <p>${esc(short(person.summary || person.quote || `参与${periodWord}讨论。`, 42))}</p>
    </div>
    <strong>${esc(person.count)}</strong>
  </article>`).join("");
}

function pickQuote(pattern, fallbackIndex = 0) {
  return quotes.find((item) => pattern.test(clean(item.quote))) || quotes[fallbackIndex] || null;
}

function quoteSource(item) {
  if (!item) return "群内讨论";
  return `${short(item.name, 12)}${item.time ? ` / ${String(item.time).slice(5, 16)}` : ""}`;
}

function insightExtracts() {
  if (Array.isArray(data.reportLanes) && data.reportLanes.length) {
    return data.reportLanes.slice(0, 2).map((lane) => `<section class="extract-lane" style="--lane:${esc(lane.tone || "var(--blue)")}">
      <div class="lane-head"><span>${esc(short(lane.name || "观点线", 8))}</span><b>${esc(short(lane.label || "本期观察", 16))}</b></div>
      ${(lane.items || []).slice(0, isMonthly ? 3 : 2).map((item) => {
        const source = `${short(item.sourceName || "聊天记录", 12)}${item.sourceTime ? ` / ${String(item.sourceTime).slice(5, 16)}` : ""}`;
        return `<article class="extract">
          <span>${esc(short(item.tag || "观点", 8))}</span>
          <p>${esc(short(item.text || item.quote || "", 54))}</p>
          <cite>${esc(source)}</cite>
        </article>`;
      }).join("")}
    </section>`).join("");
  }
  const topicText = `${data.mainTopic?.title || ""} ${data.mainTopic?.summary || ""} ${topKeywords.map((item) => item.term).join(" ")} ${quotes.map((item) => item.quote).join(" ")}`;
  const lanes = isModelTreeProfile && /模型树|阅读法|写作|认知|复利|增强回路|行动图|日记路|终身记录|成长/.test(topicText) ? [
    {
      name: "方法线",
      label: "记录与复利",
      tone: "var(--teal)",
      items: [
        {
          tag: "长期积累",
          text: "终身记录让成长进入复利回路。",
          quote: pickQuote(/终身记录|认知提升|复利|成长/, 0)
        },
        {
          tag: "系统理解",
          text: "学习要从孤立知识走向关系系统。",
          quote: pickQuote(/系统|关系|地图|理解|框架/, 1)
        },
        ...(isMonthly ? [{
          tag: "阅读写作",
          text: "阅读和写作把输入转成可复盘材料。",
          quote: pickQuote(/阅读|写作|输出|材料|记录/, 4)
        }] : [])
      ]
    },
    {
      name: "工具线",
      label: "认知与行动",
      tone: "var(--blue)",
      items: [
        {
          tag: "三大课题",
          text: "模型树管认知，行动图管做事，日记路管修心。",
          quote: pickQuote(/三大人生课题|管认知|管做事|管修心/, 2)
        },
        {
          tag: "行动判断",
          text: "优先级来自价值、代价和兑现时间。",
          quote: pickQuote(/优先级|价值|代价|兑现时间|净流入/, 3)
        },
        ...(isMonthly ? [{
          tag: "复盘工具",
          text: "日记路把分散行动沉淀为长期线索。",
          quote: pickQuote(/日记路|复盘|行动图|长期|线索/, 5)
        }] : [])
      ]
    }
  ] : [
    {
      name: "方法线",
      label: "流程与约束",
      tone: "var(--teal)",
      items: [
        {
          tag: "流程补短",
          text: "skill 是模型能力未覆盖时的流程补丁。",
          quote: pickQuote(/skill.*弥补|弥补.*skill|模型能力上来/i, 0)
        },
        {
          tag: "审美约束",
          text: "skill 可约束默认审美，让输出更稳定。",
          quote: pickQuote(/蓝紫渐变|前端|不要蓝紫|限制/, 1)
        },
        ...(isMonthly ? [{
          tag: "规则沉淀",
          text: "把一次修正固化为下次可复用的标准。",
          quote: pickQuote(/标准|规则|复用|沉淀|流程/, 4)
        }] : [])
      ]
    },
    {
      name: "工具线",
      label: "模型与平台",
      tone: "var(--blue)",
      items: [
        {
          tag: "任务验证",
          text: "模型可靠性要回到具体任务验证。",
          quote: pickQuote(/法律问题|国外大模型|国内/, 2)
        },
        {
          tag: "平台聚合",
          text: "AI 视频工具正在走向多模型聚合。",
          quote: pickQuote(/AI视频网站|联合各个模型|视频/, 3)
        },
        ...(isMonthly ? [{
          tag: "调用边界",
          text: "工具选择要同时看质量、成本和稳定调用。",
          quote: pickQuote(/质量|成本|稳定|调用|限制|接口/, 5)
        }] : [])
      ]
    }
  ];

  return lanes.map((lane) => `<section class="extract-lane" style="--lane:${lane.tone}">
    <div class="lane-head"><span>${esc(lane.name)}</span><b>${esc(lane.label)}</b></div>
    ${lane.items.map((item) => `<article class="extract">
      <span>${esc(item.tag)}</span>
      <p>${esc(item.text)}</p>
      <cite>${esc(quoteSource(item.quote))}</cite>
    </article>`).join("")}
  </section>`).join("");
}

function extractBoardClass() {
  return isMonthly ? "extract-board monthly-extract-board" : "extract-board";
}

const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(data.groupName)} ${esc(periodLabel)} ${esc(reportTitle)}</title>
<style>
:root {
  --ink: #101816;
  --paper: #F6F0E4;
  --paper-2: #FFF9EC;
  --line: #D8CDBB;
  --muted: #6E695F;
  --coral: #D65A31;
  --teal: #237C6C;
  --gold: #D4A72C;
  --blue: #365B9D;
  --plum: #7A4E86;
  --lime: #B6C64A;
  --tone-1: #D65A31;
  --tone-2: #237C6C;
  --tone-3: #D4A72C;
  --tone-4: #365B9D;
  --tone-5: #7A4E86;
  --shadow: 8px 8px 0 rgba(16,24,22,.12);
  --grid-gap: 24px;
}
* { box-sizing: border-box; }
html {
  width: ${width}px;
  height: ${height}px;
  margin: 0;
  overflow: hidden;
  background: var(--paper);
}
body { margin: 0; }
body {
  width: ${width}px;
  height: ${height}px;
  overflow: hidden;
  background: var(--paper);
  color: var(--ink);
  font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", system-ui, sans-serif;
}
.poster {
  width: ${width}px;
  height: ${height}px;
  padding: 56px 64px;
  display: grid;
  grid-template-rows: 420px 306px 488px 754px 200px;
  gap: var(--grid-gap);
  align-content: start;
  overflow: hidden;
  background: var(--paper);
  background-image:
    linear-gradient(rgba(16,24,22,.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(16,24,22,.035) 1px, transparent 1px);
  background-size: 48px 48px;
}
.panel,
.masthead {
  border: 2px solid var(--ink);
  box-shadow: var(--shadow);
}
.masthead {
  min-height: 0;
  display: grid;
  grid-template-columns: 1fr 430px;
  gap: 56px;
  padding: 42px 44px;
  align-items: start;
  color: var(--paper-2);
  background: var(--ink);
}
.masthead > div {
  min-width: 0;
}
.issue {
  display: flex;
  align-items: center;
  gap: 14px;
  color: var(--gold);
  font-size: 22px;
  font-weight: 1000;
}
.issue span {
  display: block;
  width: 72px;
  height: 8px;
  background: var(--coral);
}
.issue b {
  display: block;
  white-space: nowrap;
}
.tree-rhythm {
  flex: 0 0 168px;
  width: 168px;
  height: 34px;
}
.tree-rhythm path {
  fill: none;
  stroke: rgba(255,249,236,.58);
  stroke-width: 3;
  stroke-linecap: square;
  stroke-linejoin: round;
}
.tree-rhythm circle {
  fill: var(--gold);
  stroke: var(--ink);
  stroke-width: 2;
}
.masthead h1 {
  margin: 22px 0 0;
  font-size: 60px;
  line-height: 1.02;
}
.masthead h1 small {
  display: block;
  margin-top: 12px;
  color: var(--gold);
  font-size: 32px;
  line-height: 1.12;
}
.masthead p {
  max-width: 830px;
  margin: 16px 0 0;
  color: rgba(255,249,236,.82);
  font-size: 21px;
  line-height: 1.28;
}
.source-scope {
  max-width: 900px;
  margin-top: 16px;
  padding: 12px 14px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  align-items: center;
  background: rgba(255,249,236,.07);
  border-left: 8px solid var(--coral);
  border-top: 1px solid rgba(255,249,236,.18);
  color: rgba(255,249,236,.78);
  font-size: 16px;
  font-weight: 900;
  line-height: 1.25;
}
.source-scope span {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
}
.source-scope b {
  color: var(--paper-2);
  font-size: 18px;
}
.stat-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}
.stat-tile {
  min-height: 129px;
  padding: 16px 18px;
  background: rgba(255,249,236,.08);
  border: 1px solid rgba(255,249,236,.2);
}
.stat-tile b {
  display: block;
  color: var(--paper-2);
  font-size: 44px;
  line-height: 1;
}
.stat-tile span {
  display: block;
  margin-top: 9px;
  color: rgba(255,249,236,.7);
  font-size: 18px;
  font-weight: 900;
}
.stat-tile em {
  display: block;
  margin-top: 5px;
  color: var(--gold);
  font-size: 15px;
  font-style: normal;
  font-weight: 900;
}
.signal-grid,
.spotlight-stage,
.lower-board {
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(12, 1fr);
  gap: var(--grid-gap);
}
.panel {
  min-height: 0;
  overflow: hidden;
  background: var(--paper-2);
}
.main-topic {
  grid-column: span 5;
  display: grid;
  grid-template-rows: auto auto 1fr auto;
  padding: 26px 28px;
}
.signal-grid .panel {
  background: rgba(255,249,236,.72);
  border: 1px solid color-mix(in srgb, var(--ink) 62%, var(--line));
  box-shadow: 5px 5px 0 rgba(16,24,22,.08);
}
.main-topic {
  background-image:
    linear-gradient(90deg, transparent 0 68%, color-mix(in srgb, var(--teal) 13%, transparent) 68% calc(68% + 3px), transparent calc(68% + 3px)),
    linear-gradient(31deg, transparent 0 73%, color-mix(in srgb, var(--gold) 18%, transparent) 73% calc(73% + 2px), transparent calc(73% + 2px));
}
.insight-panel {
  grid-column: span 3;
  padding: 20px 22px;
}
.keyword-panel {
  grid-column: span 4;
  padding: 24px 26px;
}
.section-kicker {
  display: inline-block;
  justify-self: start;
  padding: 8px 12px;
  background: var(--teal);
  color: white;
  font-size: 17px;
  font-weight: 1000;
}
.main-topic h2 {
  margin: 18px 0 10px;
  font-size: 42px;
  line-height: 1.08;
}
.main-topic p {
  margin: 0;
  font-size: 23px;
  line-height: 1.33;
}
.topic-terms {
  align-self: end;
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.topic-terms span {
  padding: 7px 10px;
  color: var(--ink);
  background: color-mix(in srgb, var(--tone) 18%, var(--paper-2));
  border: 1px solid var(--line);
  border-left: 6px solid var(--tone);
  font-size: 16px;
  font-weight: 1000;
}
.panel-title {
  display: flex;
  justify-content: space-between;
  align-items: end;
  margin-bottom: 14px;
}
.panel-title h2 {
  margin: 0;
  font-size: 34px;
  line-height: 1;
}
.panel-title span {
  color: var(--muted);
  font-size: 16px;
  font-weight: 900;
}
.insight-list {
  display: grid;
  gap: 7px;
}
.insight-line {
  padding-bottom: 7px;
  border-bottom: 1px solid var(--line);
}
.insight-line b {
  display: block;
  color: var(--teal);
  font-size: 18px;
  font-weight: 1000;
}
.insight-line span {
  display: block;
  height: 34px;
  margin-top: 4px;
  overflow: hidden;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.25;
}
.keyword-list {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 9px 12px;
}
.keyword {
  height: 46px;
  display: grid;
  grid-template-columns: 1fr 30px;
  grid-template-rows: 22px 8px;
  gap: 4px 10px;
  align-items: center;
  padding: 6px 10px 8px;
  border: 1px solid var(--line);
}
.keyword span,
.keyword b {
  grid-row: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 17px;
  font-weight: 1000;
}
.keyword span { grid-column: 1; }
.keyword i {
  display: block;
  grid-column: 1 / 3;
  grid-row: 2;
  height: 10px;
  background: var(--tone);
}
.keyword b {
  grid-column: 2;
  color: var(--muted);
  text-align: right;
  font-size: 15px;
}
.feature-person {
  grid-column: span 6;
  padding: 28px 30px;
  background: color-mix(in srgb, var(--member) 15%, var(--paper-2));
  border: 2px solid color-mix(in srgb, var(--member) 38%, #dfc08a);
  box-shadow: 8px 8px 0 rgba(137,94,42,.13);
}
.feature-head {
  display: grid;
  grid-template-columns: 1fr 168px;
  gap: 24px;
  align-items: start;
}
.feature-head span {
  color: var(--member);
  font-size: 30px;
  font-weight: 1000;
}
.support-kicker {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.support-kicker span {
  flex: 0 0 auto;
  color: var(--member);
  font-size: 30px;
  font-weight: 1000;
}
.support-kicker em {
  display: inline-block;
  max-width: 190px;
  overflow: hidden;
  color: var(--member);
  font-size: 16px;
  font-style: normal;
  font-weight: 1000;
  line-height: 1.1;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.feature-head em {
  display: inline-block;
  margin-left: 12px;
  padding: 6px 9px;
  color: var(--paper-2);
  background: var(--member);
  font-size: 16px;
  font-style: normal;
  font-weight: 1000;
}
.feature-head h2 {
  margin: 22px 0 0;
  font-size: 58px;
  line-height: 1.02;
}
.person-role {
  margin: 14px 0 0;
  color: var(--member);
  font-size: 23px;
  font-weight: 1000;
}
.person-quote {
  min-height: 96px;
  margin: 18px 0 0;
  font-size: 24px;
  line-height: 1.34;
}
.feature-meta {
  margin-top: 22px;
  display: grid;
  grid-template-columns: max-content max-content 1fr;
  gap: 12px;
  align-items: baseline;
}
.feature-meta b {
  font-size: 68px;
  line-height: 1;
}
.feature-meta span,
.feature-meta strong {
  color: var(--muted);
  font-size: 20px;
  font-weight: 900;
}
.feature-meta strong {
  justify-self: end;
  color: var(--member);
}
.support-stack {
  grid-column: span 6;
  display: grid;
  grid-template-rows: 1fr 1fr;
  gap: var(--grid-gap);
}
.support-person {
  display: grid;
  grid-template-columns: 98px 1fr 92px;
  gap: 18px;
  align-items: center;
  padding: 20px 22px;
  background: var(--paper-2);
  border: 2px solid color-mix(in srgb, var(--member) 32%, #dfc08a);
  box-shadow: 7px 7px 0 rgba(137,94,42,.11);
}
.support-main h3 {
  margin: 7px 0;
  max-height: 74px;
  overflow: hidden;
  font-size: 36px;
  line-height: 1.05;
}
.support-main p {
  margin: 0;
  font-size: 20px;
  line-height: 1.32;
}
.support-count {
  text-align: right;
}
.support-count b {
  display: block;
  color: var(--member);
  font-size: 42px;
  line-height: 1;
}
.support-count span {
  color: var(--muted);
  font-size: 16px;
  font-weight: 900;
}
.rank-panel {
  grid-column: span 5;
  padding: 24px 28px;
}
.voice-panel {
  grid-column: span 7;
  padding: 28px 34px;
  display: grid;
  grid-template-rows: auto 1fr;
  gap: 26px;
}
.rank-list {
  display: grid;
  gap: 0;
}
.member-row {
  height: 88px;
  display: grid;
  grid-template-columns: 62px 1fr 62px;
  gap: 14px;
  align-items: center;
  border-bottom: 1px solid var(--line);
}
.member-main b {
  display: inline-block;
  max-width: 278px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 23px;
}
.member-main,
.support-main {
  min-width: 0;
}
.member-main span {
  display: inline-block;
  margin-left: 8px;
  color: var(--member);
  font-size: 15px;
  font-weight: 1000;
}
.member-main p {
  margin: 7px 0 0;
  color: var(--muted);
  font-size: 16px;
  line-height: 1.24;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.member-row strong {
  color: var(--member);
  text-align: right;
  font-size: 32px;
}
.extract-board {
  min-height: 0;
  height: 100%;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 24px;
}
.monthly-extract-board {
  gap: 22px;
}
.extract-lane {
  min-height: 0;
  display: grid;
  grid-template-rows: auto repeat(2, minmax(0, 1fr));
  gap: 16px;
  padding-top: 14px;
  border-top: 8px solid var(--lane);
}
.monthly-extract-board .extract-lane {
  grid-template-rows: auto repeat(3, minmax(0, 1fr));
  gap: 12px;
  padding-top: 12px;
  border-top-width: 7px;
}
.lane-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}
.monthly-extract-board .lane-head {
  padding-bottom: 10px;
}
.lane-head span {
  color: var(--lane);
  font-size: 25px;
  font-weight: 1000;
  line-height: 1;
}
.monthly-extract-board .lane-head span {
  font-size: 23px;
}
.lane-head b {
  color: var(--muted);
  font-size: 15px;
  font-weight: 900;
}
.extract {
  min-height: 0;
  display: grid;
  grid-template-rows: auto 1fr auto;
  align-content: stretch;
  gap: 12px;
  overflow: hidden;
  padding: 14px 0 14px 20px;
  border-left: 4px solid var(--lane);
  background:
    linear-gradient(90deg, color-mix(in srgb, var(--lane) 6%, transparent), transparent 70%);
}
.monthly-extract-board .extract {
  gap: 8px;
  padding: 10px 0 10px 18px;
}
.extract span {
  color: var(--lane);
  font-size: 14px;
  font-weight: 1000;
  letter-spacing: 0;
}
.monthly-extract-board .extract span {
  font-size: 13px;
}
.extract p {
  margin: 0;
  overflow: hidden;
  color: var(--ink);
  font-size: 22px;
  line-height: 1.34;
  font-weight: 900;
}
.monthly-extract-board .extract p {
  display: -webkit-box;
  font-size: 19px;
  line-height: 1.28;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
.extract cite {
  display: block;
  min-width: 0;
  overflow: hidden;
  color: var(--muted);
  font-size: 15px;
  font-style: normal;
  font-weight: 800;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.monthly-extract-board .extract cite {
  font-size: 13px;
}
.summary-strip {
  min-height: 0;
  display: grid;
  grid-template-columns: 248px 1fr;
  gap: 28px;
  padding: 26px 30px;
  color: var(--paper-2);
  background: var(--ink);
  border: 2px solid var(--ink);
  box-shadow: var(--shadow);
}
.summary-title {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding-right: 22px;
  border-right: 2px solid rgba(255,249,236,.16);
}
.summary-title b {
  color: var(--gold);
  font-size: 34px;
  line-height: 1;
}
.summary-title span {
  max-width: 190px;
  color: rgba(255,249,236,.68);
  font-size: 17px;
  line-height: 1.35;
  font-weight: 900;
}
.summary-title i {
  color: rgba(255,249,236,.6);
  font-size: 17px;
  font-style: normal;
  font-weight: 900;
}
.summary-essence {
  min-width: 0;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 24px;
  align-items: stretch;
}
.summary-item {
  min-width: 0;
  padding: 0 0 0 18px;
  border-left: 8px solid var(--tone);
}
.summary-item b {
  display: block;
  color: var(--paper-2);
  font-size: 21px;
  line-height: 1;
}
.summary-item span {
  display: block;
  margin-top: 16px;
  color: rgba(255,249,236,.78);
  font-size: 18px;
  line-height: 1.38;
}
.avatar {
  display: block;
  object-fit: cover;
  background:
    linear-gradient(180deg, rgba(255,249,236,.95), rgba(247,231,201,.9));
  border: 2px solid color-mix(in srgb, var(--member, var(--gold)) 28%, #e8c891);
  box-shadow:
    0 0 0 3px rgba(255,249,236,.88),
    0 6px 0 rgba(137,94,42,.12);
}
.avatar.large { width: 166px; height: 166px; }
.avatar.small { width: 88px; height: 88px; }
.avatar.tiny { width: 56px; height: 56px; }
.avatar.badge {
  display: flex;
  align-items: center;
  justify-content: center;
  background:
    linear-gradient(135deg, rgba(255,255,255,.8) 0 28%, rgba(255,249,236,.28) 28% 100%),
    color-mix(in srgb, var(--member, var(--gold)) 10%, var(--paper-2));
}
.badge-svg {
  width: 100%;
  height: 100%;
}
.badge-frame,
.badge-thin {
  fill: none;
  stroke: color-mix(in srgb, var(--member, var(--gold)) 36%, #d8b77a);
  stroke-width: 4;
}
.badge-thin { stroke-width: 3.25; }
.badge-line {
  fill: none;
  stroke: var(--member);
  stroke-width: 7;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.badge-fill { fill: var(--member); }
.badge-mark {
  fill: color-mix(in srgb, var(--member, var(--gold)) 40%, #6f5435);
  font-size: 20px;
  font-weight: 1000;
}
.badge-code {
  fill: var(--member);
  font-size: 13px;
  font-weight: 1000;
}
</style>
</head>
<body>
<main class="poster">
  <section class="masthead">
    <div>
      <div class="issue"><span></span><b>${esc(issueTitle)} / ${esc(periodLabel)}</b><svg class="tree-rhythm" viewBox="0 0 168 34" aria-hidden="true"><path d="M2 17H64L86 7H126M64 17L88 27H166"></path><circle cx="64" cy="17" r="4"></circle><circle cx="126" cy="7" r="4"></circle><circle cx="166" cy="27" r="4"></circle></svg></div>
      <h1>${esc(data.groupName)}<small>${esc(mastheadSubtitle())}</small></h1>
      <p>${esc(mastheadSummary())}</p>
      ${dataScopeLine()}
    </div>
    <aside class="stat-grid">${statGrid()}</aside>
  </section>

  <section class="signal-grid">
    <article class="panel main-topic">
      <span class="section-kicker">${esc(periodWord)}主线</span>
      <h2>${esc(data.mainTopic?.title || "社群讨论摘要")}</h2>
      <p>${esc(metricFree(data.mainTopic?.summary || `${periodWord}消息已完成聚合，重点保留成员观点、关键词和金句。`))}</p>
      <div class="topic-terms">${topicChips()}</div>
    </article>
    <article class="panel insight-panel">
      <div class="panel-title"><h2>${esc(periodWord)}观察</h2><span>从讨论提炼</span></div>
      <div class="insight-list">${insightCards()}</div>
    </article>
    <article class="panel keyword-panel">
      <div class="panel-title"><h2>关键词热力</h2><span>出现次数</span></div>
      <div class="keyword-list">${keywordBars()}</div>
    </article>
  </section>

  <section class="spotlight-stage">
    ${featurePerson(top1)}
    <div class="support-stack">
      ${supportPerson(top2, "TOP 02")}
      ${supportPerson(top3, "TOP 03")}
    </div>
  </section>

  <section class="lower-board">
    <article class="panel rank-panel">
      <div class="panel-title"><h2>活跃贡献者</h2><span>第 4-${Math.min(10, contributors.length)} 名</span></div>
      <div class="rank-list">${memberRows()}</div>
    </article>
    <article class="panel voice-panel">
      <div class="panel-title"><h2>${isMonthly ? "月度观点摘录" : "观点摘录"}</h2><span>${isMonthly ? "6 条短观点索引" : "从原始消息提炼"}</span></div>
      <div class="${extractBoardClass()}">${insightExtracts()}</div>
    </article>
  </section>

  <section class="summary-strip">
    <div class="summary-title"><b>${esc(summaryStripTitle)}</b><span>群里浮出水面的真实判断</span><i>${esc(compactPeriod(periodLabel))}</i></div>
    <div class="summary-essence">
      ${weeklySummary().map(([title, body], index) => `<div class="summary-item" style="--tone:var(--tone-${(index % 5) + 1})"><b>${esc(title)}</b><span>${esc(body)}</span></div>`).join("")}
    </div>
  </section>
</main>
</body>
</html>`;

fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, html, "utf8");

let screenshot = { ok: false, reason: "未请求 PNG 截图。" };
if (png) screenshot = renderPng(out, png, width, height);

const ok = !png || screenshot.ok;
console.log(JSON.stringify({ ok, html: out, png: screenshot.ok ? png : "", outputMode, avatarCheck, screenshot }, null, 2));
if (!ok) process.exit(1);
