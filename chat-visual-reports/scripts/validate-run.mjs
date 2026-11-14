#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function readJson(file, fallback = null) {
  if (!fs.existsSync(file)) return fallback;
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function normalizedToken(value) {
  return String(value ?? "").replace(/\s+/g, " ").trim().replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "").toLowerCase();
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

function cssRule(html, selector) {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = html.match(new RegExp(`${escaped}\\s*\\{([\\s\\S]*?)\\}`, "m"));
  return match ? match[1] : "";
}

function hasUnsafeAvatarFrame(html) {
  const selectors = [
    ".avatar",
    ".avatar.badge",
    ".feature-person",
    ".support-person",
    ".person-card",
    ".person-card.rank-1",
    ".portrait.card-bg",
    ".portrait.card"
  ];
  const blocks = selectors.map((selector) => cssRule(html, selector));
  const badgeFrame = html.match(/\.badge-frame,\s*\.badge-thin\s*\{([\s\S]*?)\}/m);
  if (badgeFrame) blocks.push(badgeFrame[1]);
  const scope = blocks.filter(Boolean).join("\n");
  return /(?:border|stroke)\s*:\s*[^;]*(?:var\(--ink\)|#(?:000000|000|101816|111111|111827|22160f)|\bblack\b|rgba?\(\s*(?:0|1[0-9]|2[0-9])\s*,\s*(?:0|1[0-9]|2[0-9])\s*,\s*(?:0|1[0-9]|2[0-9]))/i.test(scope);
}

const runDir = arg("run-dir");
const requireDownload = String(arg("require-output", arg("require-download", "false"))).toLowerCase() === "true";
if (!runDir) {
  console.error("用法：node validate-run.mjs --run-dir <chat-visual-reports/kaopu-weekly-0301-0307> [--require-output true]");
  process.exit(2);
}

const checks = [];
function check(name, ok, detail = "") {
  checks.push({ name, ok: Boolean(ok), detail });
}

const resolvedRunDir = path.resolve(runDir);
const runName = path.basename(resolvedRunDir);
const outputDir = path.join(resolvedRunDir, "output");
const legacyGeneratedDir = path.join(resolvedRunDir, "generated");
const htmlDir = path.join(resolvedRunDir, "html");
const rawDir = path.join(resolvedRunDir, "raw");
const manifestCandidates = [
  path.join(resolvedRunDir, "chat-visual-reports-manifest.json"),
  path.join(resolvedRunDir, "chat-excel-visual-daily-manifest.json")
];
const manifestPath = manifestCandidates.find((file) => fs.existsSync(file)) || manifestCandidates[0];
const messagesPath = path.join(rawDir, "messages.json");
const cleanedMessagesPath = path.join(rawDir, "messages.cleaned.json");
const precleanSummaryPath = path.join(rawDir, "preclean-summary.json");
const personaPath = path.join(resolvedRunDir, "persona-data.json");
const communityReportPath = path.join(resolvedRunDir, "community-report-data.json");
const dailyDataPath = path.join(resolvedRunDir, "daily-data.json");
const groupProfilePath = path.join(resolvedRunDir, "group-profile.json");
const designReviewPath = path.join(resolvedRunDir, "design-review.json");
const sbtiDesignReviewPath = path.join(resolvedRunDir, "sbti-design-review.json");
const avatarManifestPath = path.join(resolvedRunDir, "avatar-reference", "top10-avatar-reference.json");
const dailyAvatarManifestPath = path.join(resolvedRunDir, "avatar-reference", "daily-avatar-reference.json");
const sbtiAvatarAssetsPath = path.join(resolvedRunDir, "avatar-reference", "sbti-avatar-assets.json");
const communityAvatarAssetsPath = path.join(resolvedRunDir, "avatar-reference", "community-avatar-assets.json");
const toolRoot = path.resolve(resolvedRunDir, "..", "..");
const outputDirCandidates = [
  path.join(resolvedRunDir, "output"),
  path.join(toolRoot, "output")
];
const rootOutputDir = outputDirCandidates.find((dir) => fs.existsSync(dir)) || outputDirCandidates[0];
const deliveryOutputDir = rootOutputDir;

check("运行目录存在", fs.existsSync(resolvedRunDir), resolvedRunDir);
check("清单文件存在", fs.existsSync(manifestPath), manifestPath);
check("原始消息存在", fs.existsSync(messagesPath), messagesPath);
const manifest = readJson(manifestPath, null);

const messages = readJson(messagesPath, []);
check("消息数大于 0", Array.isArray(messages) && messages.length > 0, `${Array.isArray(messages) ? messages.length : 0} 条`);
const cleanedMessages = readJson(cleanedMessagesPath, null);
const precleanSummary = readJson(precleanSummaryPath, null);
const shouldHavePreclean = Boolean(manifest?.cleanedMessagesPath || manifest?.precleanSummaryPath);
if (shouldHavePreclean || cleanedMessages || precleanSummary) {
  check("预清洗消息存在", Array.isArray(cleanedMessages) && cleanedMessages.length > 0, `${Array.isArray(cleanedMessages) ? cleanedMessages.length : 0} 条`);
  check("预清洗摘要存在", Boolean(precleanSummary?.ok), precleanSummaryPath);
  check(
    "预清洗保留数一致",
    !precleanSummary || Number(precleanSummary.keptMessages) === Number(Array.isArray(cleanedMessages) ? cleanedMessages.length : -1),
    `${precleanSummary?.keptMessages ?? "?"} / ${Array.isArray(cleanedMessages) ? cleanedMessages.length : "?"}`
  );
  check(
    "预清洗记录清洗策略",
    Boolean(precleanSummary?.cleaningMode?.effective || precleanSummary?.options?.effectiveCleaningMode),
    precleanSummary?.cleaningMode?.effective || precleanSummary?.options?.effectiveCleaningMode || "未记录"
  );
  check(
    "预清洗记录语义标签",
    Boolean(precleanSummary?.tagCounts?.kept && Object.keys(precleanSummary.tagCounts.kept).length > 0),
    Object.keys(precleanSummary?.tagCounts?.kept || {}).join(", ") || "未记录"
  );
  check(
    "预清洗记录内容重点方向",
    Boolean(precleanSummary?.contentFocus?.effective || precleanSummary?.options?.contentFocus),
    (precleanSummary?.contentFocus?.labels || precleanSummary?.contentFocus?.effective || precleanSummary?.options?.contentFocus || []).join(", ") || "未记录"
  );
}

const persona = readJson(personaPath, null);
const community = readJson(communityReportPath, null) || readJson(dailyDataPath, null);
const groupProfile = readJson(groupProfilePath, null);
if (persona) {
  check("画像数据存在", true, personaPath);
  check("群画像存在", Boolean(persona.groupProfile || groupProfile), groupProfilePath);
  check("SBTI 卡片已语义增强", (persona.people || []).every((person) => person.enrichment?.mode === "semantic-enriched"), "");
  const personaFingerprint = persona.enrichment?.sbtiCards?.sourceFingerprint || "";
  const expectedPersonaFingerprint = sourceFingerprint(Array.isArray(cleanedMessages) ? cleanedMessages : [], persona, persona.groupProfile || groupProfile);
  check(
    "SBTI 来源指纹匹配当前 cleaned 消息",
    Boolean(personaFingerprint) && personaFingerprint === expectedPersonaFingerprint,
    personaFingerprint ? "已记录" : "未记录"
  );
  const personaLlmRefinements = [
    persona.enrichment?.llmRefinement || null,
    persona.enrichment?.sbtiCards?.llmRefinement || null
  ].filter(Boolean);
  if (personaLlmRefinements.length) {
    const invalidLlm = personaLlmRefinements.filter((item) => {
      return item.mode !== "llm-gated-refinement"
        || item.sourceFingerprint !== expectedPersonaFingerprint
        || (item.sourceMessageCount && Number(item.sourceMessageCount) !== (Array.isArray(cleanedMessages) ? cleanedMessages.length : 0))
        || !Array.isArray(item.appliedFields)
        || item.appliedFields.length === 0;
    });
    check(
      "SBTI LLM 精修记录匹配当前 cleaned 消息",
      invalidLlm.length === 0,
      invalidLlm.length ? "LLM 精修记录无效" : "已记录"
    );
  }
  check(
    "SBTI 使用成员画像清洗策略",
    ["persona", "balanced", "community"].includes(persona.filterMode?.effectiveCleaningMode) || Boolean(persona.filterMode?.contentFocus?.explicit),
    persona.filterMode?.effectiveCleaningMode || "未记录"
  );
  check("画像包含成员榜", Boolean(persona?.people?.length), `${persona?.people?.length || 0} 人`);
  if (persona?.people?.length) {
    const groupToken = normalizedToken(persona.groupName);
    const groupInRank = groupToken
      ? persona.people.filter((person) => normalizedToken(person.name) === groupToken)
      : [];
    check("成员榜不包含群名本身", groupInRank.length === 0, groupInRank.map((person) => person.name).join(", "));
    const badCardText = persona.people.filter((person) => {
      const text = `${person.description || ""} ${person.quote || ""}`;
      return /围绕\s+[^，。]{1,24}\s+提供连续信息|@所有人|腾讯会议|点击链接入会|直播回放|直播哦|z-library|1lib\.sk|z-lib\.sk|\.pdf\b|\.epub\b|\.zip\b/i.test(text);
    });
    check("SBTI 卡片简介/金句无通知和模板句", badCardText.length === 0, badCardText.map((person) => person.name).join(", "));
    if (fs.existsSync(sbtiDesignReviewPath)) {
      const review = readJson(sbtiDesignReviewPath, null);
      const lowScores = (review?.scores || []).filter((item) => Number(item.score) < Number(review.requiredScore || 10));
      check("SBTI 专项自检达到要求", Boolean(review?.ok) && lowScores.length === 0, lowScores.map((item) => `${item.name}:${item.score}`).join(", "));
    }
  }
} else {
  check("社群报告数据存在", Boolean(community), communityReportPath);
  check("群画像存在", Boolean(community?.groupProfile || groupProfile), groupProfilePath);
  check("社群报告已差异化增强", community?.enrichment?.mode === "group-profile-enriched", "");
  const communityFingerprint = community?.enrichment?.sourceFingerprint || "";
  const expectedCommunityFingerprint = sourceFingerprint(Array.isArray(cleanedMessages) ? cleanedMessages : [], community || {}, community?.groupProfile || groupProfile);
  check(
    "社群报告来源指纹匹配当前 cleaned 消息",
    Boolean(communityFingerprint) && communityFingerprint === expectedCommunityFingerprint,
    communityFingerprint ? "已记录" : "未记录"
  );
  const contentAudit = community?.contentAudit || {};
  check(
    "社群报告采用 fail-closed 内容审计",
    contentAudit.mode === "fail-closed-evidence-audit"
      && contentAudit.sourceFingerprint === expectedCommunityFingerprint
      && Number(contentAudit.sourceMessageCount || 0) === (Array.isArray(cleanedMessages) ? cleanedMessages.length : 0)
      && contentAudit.profileDirectOutputAllowed === false,
    contentAudit.mode || "未记录"
  );
  if (community?.enrichment?.llmRefinement) {
    const item = community.enrichment.llmRefinement;
    check(
      "社群报告 LLM 精修记录匹配当前 cleaned 消息",
      item.mode === "llm-gated-refinement"
        && item.sourceFingerprint === expectedCommunityFingerprint
        && Number(item.sourceMessageCount || 0) === (Array.isArray(cleanedMessages) ? cleanedMessages.length : 0)
        && Array.isArray(item.appliedFields)
        && item.appliedFields.length > 0,
      item.sourceFingerprint ? "已记录" : "未记录"
    );
  }
  check("社群报告记录清洗策略", Boolean(community?.filterMode?.effectiveCleaningMode), community?.filterMode?.effectiveCleaningMode || "未记录");
  check("社群报告包含活跃成员", Boolean(community?.contributors?.length), `${community?.contributors?.length || 0} 人`);
  if (community?.contributors?.length) {
    const groupToken = normalizedToken(community.groupName);
    const groupInRank = groupToken
      ? community.contributors.filter((person) => normalizedToken(person.name) === groupToken)
      : [];
    check("活跃成员榜不包含群名本身", groupInRank.length === 0, groupInRank.map((person) => person.name).join(", "));
  }
  if (fs.existsSync(designReviewPath)) {
    const review = readJson(designReviewPath, null);
    const lowScores = (review?.scores || []).filter((item) => Number(item.score) < Number(review.requiredScore || 10));
    const scoreNames = (review?.scores || []).map((item) => item.name);
    const hasRequiredReviews = ["版式验收", "设计五原则"].every((name) => scoreNames.includes(name));
    check("内容/设计/配色/版式/五原则自检均满分", Boolean(review?.ok) && hasRequiredReviews && lowScores.length === 0, lowScores.map((item) => `${item.name}:${item.score}`).join(", "));
  } else {
    check("社群报告自检文件存在", false, designReviewPath);
  }
}

let pngs = [];
const runOutputDir = fs.existsSync(outputDir) ? outputDir : legacyGeneratedDir;
if (fs.existsSync(runOutputDir)) {
  pngs = fs.readdirSync(runOutputDir).filter((name) => name.toLowerCase().endsWith(".png"));
}
check("输出目录存在", fs.existsSync(runOutputDir), runOutputDir);
check("输出目录中存在 PNG", pngs.length > 0, pngs.join(", "));

if (requireDownload) {
  let outputPngs = [];
  if (fs.existsSync(deliveryOutputDir)) {
    outputPngs = fs.readdirSync(deliveryOutputDir).filter((name) => name.toLowerCase().endsWith(".png"));
  }
  check("统一 output 目录存在", fs.existsSync(deliveryOutputDir), deliveryOutputDir);
  check("统一 output 目录中存在 PNG", outputPngs.length > 0, outputPngs.join(", "));
} else {
  check("统一 output 目录校验为可选项", true, deliveryOutputDir);
}

const avatarPath = fs.existsSync(avatarManifestPath) ? avatarManifestPath : dailyAvatarManifestPath;
if (fs.existsSync(avatarPath)) {
  const avatars = readJson(avatarPath, []);
  const invalid = avatars.filter((item) => item.avatarStatus === "placeholder");
  check("头像/身份徽章清单存在", true, avatarPath);
  check("未把占位头像当作真实头像", invalid.length === 0, invalid.map((item) => item.name).join(", "));
} else {
  check("头像清单不存在时可降级为身份徽章", true, avatarPath);
}

const avatarAssetPaths = [sbtiAvatarAssetsPath, communityAvatarAssetsPath].filter((file) => fs.existsSync(file));
if (avatarAssetPaths.length) {
  for (const file of avatarAssetPaths) {
    const assets = readJson(file, null);
    const records = Array.isArray(assets?.records) ? assets.records : [];
    const total = Number(assets?.total || records.length);
    const covered = Number(assets?.realAvatarCount || 0) + Number(assets?.identityBadgeCount || 0);
    const badReal = records.filter((item) => item.mode === "real-avatar" && !["ok", "cached"].includes(item.status));
    check("头像资产预检存在", Boolean(assets), file);
    check("头像资产均有显示方案", total > 0 && covered === total, `${covered} / ${total}`);
    check("无效头像未作为真实头像使用", badReal.length === 0, badReal.map((item) => `${item.name}:${item.reason || item.status}`).join(", "));
    if (assets?.strict) {
      check("严格头像模式全部真实头像通过", Boolean(assets.ok) && Number(assets.identityBadgeCount || 0) === 0, (assets.invalid || []).map((item) => `${item.name}:${item.reason}`).join(", "));
    }
  }
} else {
  check("头像资产预检文件不存在时可兼容旧产物", true, "");
}

if (fs.existsSync(htmlDir)) {
  const unsafeHtmlFiles = fs
    .readdirSync(htmlDir)
    .filter((name) => name.toLowerCase().endsWith(".html"))
    .filter((name) => hasUnsafeAvatarFrame(fs.readFileSync(path.join(htmlDir, name), "utf8")));
  check("头像/身份徽章无黑色悼念式边框", unsafeHtmlFiles.length === 0, unsafeHtmlFiles.join(", "));
} else {
  check("HTML 头像边框验收可跳过", true, htmlDir);
}

const ok = checks.every((item) => item.ok);
console.log(JSON.stringify({ ok, checks }, null, 2));
process.exit(ok ? 0 : 1);
