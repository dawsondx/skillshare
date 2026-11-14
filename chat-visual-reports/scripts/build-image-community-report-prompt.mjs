#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { prepareAvatarAssets, resolveAvatarStrict } from "./avatar-assets.mjs";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function clean(value) {
  return String(value ?? "").replace(/\s+/g, " ").replace(/\uFFFD/g, "").trim();
}

function short(value, max) {
  const text = clean(value);
  return text.length > max ? `${text.slice(0, Math.max(0, max - 1))}…` : text;
}

function sortKeywordItems(items) {
  return [...(items || [])]
    .filter((item) => clean(item.term))
    .sort((a, b) => Number(b.count || 0) - Number(a.count || 0) || clean(a.term).localeCompare(clean(b.term), "zh-Hans-CN"));
}

function list(items, mapper) {
  return items.map(mapper).filter(Boolean).join("\n");
}

function formatCount(value) {
  const number = Number(value);
  if (!Number.isFinite(number) || number <= 0) return "";
  return number.toLocaleString("zh-CN");
}

function sourceScopeText(scope = {}) {
  const parts = [];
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
  if (sourceStart && sourceEnd) parts.push(`来源 ${sourceStart} 至 ${sourceEnd}`);
  if (originalCount) parts.push(`原始聊天 ${originalCount} 条`);
  if (periodCount && periodCount !== originalCount) parts.push(`本期统计 ${periodCount} 条`);
  if (cleanedCount) parts.push(`清洗后 ${cleanedCount} 条`);
  return parts.join(" ｜ ");
}

function badgeLanguage(person) {
  const typeName = clean(person.type?.name) || "社群成员";
  const code = clean(person.type?.code) || "MEMBER";
  const termText = (person.terms || []).map((item) => clean(item.term)).filter(Boolean).slice(0, 3).join(" / ");
  const base = `${code} ${typeName}`;
  if (code === "MODEL") return `${base}：模型节点、分层卡片、接口连线，关键词 ${termText}`;
  if (code === "COST") return `${base}：算盘格、账本线、价格标签，关键词 ${termText}`;
  if (code === "RADAR") return `${base}：雷达环、扫描线、趋势坐标，关键词 ${termText}`;
  if (code === "SPARK") return `${base}：星芒、即时反馈波纹、短句气泡，关键词 ${termText}`;
  if (code === "BUILDER") return `${base}：模块块、搭建网格、工具符号，关键词 ${termText}`;
  if (code === "VISUAL") return `${base}：画框、笔触、图片角标，关键词 ${termText}`;
  if (code === "SAGE") return `${base}：书页、批注线、知识索引，关键词 ${termText}`;
  return `${base}：几何身份徽章、类型色、关键词 ${termText}`;
}

const dataPath = arg("data");
const out = arg("out");
const mode = arg("mode", "");
const strictAvatar = String(arg("strict-avatar", "false")).toLowerCase() === "true";
const avatarPolicy = arg("avatar-policy", "auto");

if (!dataPath || !out) {
  console.error("用法：node build-image-community-report-prompt.mjs --data community-report-data.json --out image-prompt.md [--mode image-model-avatar-conditioned|image-model-trait-linked] [--avatar-policy auto|strict|fallback] [--strict-avatar true]");
  process.exit(2);
}

const data = readJson(dataPath);
const baseDir = path.dirname(path.resolve(dataPath));
if (!data.enrichment?.sourceFingerprint || !data.enrichment?.sourceMessageCount) {
  console.error(JSON.stringify({
    ok: false,
    reason: "missing-source-fingerprint",
    message: "社群报告数据缺少来源指纹。请先运行 enrich-community-report.mjs，并通过 review-community-report.mjs 后再生成生图提示词。"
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
const contributors = (data.contributors || []).slice(0, 10);
const resolvedStrictAvatar = resolveAvatarStrict(contributors, { strictFlag: strictAvatar, policy: avatarPolicy });
const avatarCheck = await prepareAvatarAssets(contributors, {
  baseDir,
  strict: resolvedStrictAvatar,
  manifest: path.join("avatar-reference", "community-image-avatar-assets.json")
});
if (!avatarCheck.ok) {
  console.error(JSON.stringify({
    ok: false,
    reason: "strict-avatar-failed",
    avatarPolicy,
    message: "部分成员缺少可用真实头像，请补图后重试；只有用户明确不想补图时，才使用 --avatar-policy fallback 生成身份徽章兜底版本。",
    manifest: path.join(baseDir, "avatar-reference", "community-image-avatar-assets.json"),
    needAvatar: avatarCheck.invalid.map((item) => ({ rank: item.rank, id: item.id, name: item.name, reason: item.reason })),
    invalid: avatarCheck.invalid
  }, null, 2));
  process.exit(3);
}
const hasAvatar = contributors.some((person) => clean(person.avatar?.path));
const outputMode = mode || (hasAvatar ? "image-model-avatar-conditioned" : "image-model-trait-linked");

const groupName = clean(data.groupName) || "群聊";
const period = clean(data.periodLabel || data.date);
const isMonthly = data.reportType === "community-monthly";
const isWeekly = data.reportType === "community-weekly";
const periodWord = isMonthly ? "本月" : isWeekly ? "本周" : "今日";
const reportLabel = isMonthly ? "社群月报" : isWeekly ? "社群周报" : "社群日报";
const keywords = sortKeywordItems(data.topKeywords || []).slice(0, 10);
const quoteLimit = isMonthly ? 6 : 4;
const quotes = (data.goldenQuotes || []).slice(0, quoteLimit);
const mainTopic = data.mainTopic || {};
const profile = data.profile || {};
const topContributor = contributors[0];
const leadKeyword = keywords[0];
const keywordLine = keywords.map((item) => `${clean(item.term)} ${item.count}`).join(" / ");
const nextFocus = keywords.slice(0, 4).map((item) => clean(item.term)).filter(Boolean).join(" / ");

const headlineStats = data.headlineStats?.length ? data.headlineStats : [
  { label: "核心证据", value: data.totalMessages || 0, note: "高价值消息" },
  { label: "活跃成员", value: data.memberCount || contributors.length, note: "参与发言" },
  { label: "主力贡献", value: topContributor ? `${topContributor.percent}%` : "0%", note: clean(topContributor?.name) || "暂无" },
  { label: "头号热词", value: leadKeyword ? leadKeyword.count : 0, note: clean(leadKeyword?.term) || "暂无" },
];
const statsBlock = headlineStats
  .slice(0, 4)
  .map((item) => `${clean(item.label)} ${clean(item.value)}${item.note ? `（${clean(item.note)}）` : ""}`)
  .join(" · ");
const sourceScope = sourceScopeText(data.dataScope || {});

const avatarLines = list(contributors, (person) => {
  const avatar = person.avatar || {};
  if (clean(avatar.path)) return `- Top${person.rank} ${clean(person.name)}：使用本地头像参考图 ${clean(avatar.path)}，并把头像主色、构图和识别特征延展为海报徽章。`;
  const reason = avatar.invalidReason ? `（原头像无效：${clean(avatar.invalidReason)}）` : "";
  return `- Top${person.rank} ${clean(person.name)}：无可用真实头像${reason}，不要画真人脸；使用“${badgeLanguage(person)}”做非真人身份徽章。`;
});

const contributorLines = list(contributors, (person) => {
  const terms = (person.terms || []).map((item) => clean(item.term)).filter(Boolean).slice(0, 4).join("、");
  return `Top${person.rank}｜${clean(person.name)}｜${person.count}条｜${person.percent}%｜${clean(person.type?.code)} ${clean(person.type?.name)}｜关键词：${terms}｜短金句：${short(person.quote, 34)}`;
});

const quoteLines = list(quotes, (item, index) => {
  return `${index + 1}. ${clean(item.name)}：“${short(item.quote, 48)}”`;
});

const essenceSummary = data.reportDigest?.length ? data.reportDigest.slice(0, 3) : data.essenceSummary?.length ? data.essenceSummary.slice(0, 3) : [
  { title: "讨论主线", body: clean(mainTopic.summary) || `围绕${periodWord}核心议题形成了密集讨论。` },
  { title: "关键判断", body: `${nextFocus || `${periodWord}高频主题`} 需要按主题拆开复盘，不要只保留流水账。` },
  { title: "复盘方向", body: "把成员贡献、原始金句和高频主题分开记录，形成可带走的讨论沉淀。" },
];
const insightLines = (data.reportInsights || []).slice(0, 3).map((item, index) => {
  return `${index + 1}. ${clean(item.title)}：${short(item.body, 58)}`;
});
const laneLines = (data.reportLanes || []).slice(0, 2).map((lane) => {
  const items = (lane.items || []).slice(0, isMonthly ? 3 : 2).map((item) => `${clean(item.tag)}：${short(item.text, 42)}（${clean(item.sourceName || "聊天记录")}）`).join(" / ");
  return `${clean(lane.name)}｜${clean(lane.label)}：${items}`;
});

const prompt = `Use case: infographic-diagram
Asset type: 一张适合手机转发的中文群聊分析图，竖版 2:3 或 4:5，建议 1024x1536 或更高清。
Output mode: ${outputMode}

Primary request:
生成一张「${groupName}」${reportLabel}，周期为「${period}」。它应该像编辑型信息图海报，而不是网页截图、后台 dashboard 或卡片墙。

必须准确出现的中文信息:
- 主标题：${groupName}
- 副标题：${period} · ${reportLabel}
- 定位短句：${clean(profile.imagePositioning) || "群聊高频讨论观察"}
- ${sourceScope || "按当前上传聊天记录动态统计，不写死数字"}
- 核心数据：${statsBlock}
- ${periodWord}主线：${clean(mainTopic.title)}
- 主线摘要：${clean(mainTopic.summary)}
- 高频关键词：${keywordLine}
- ${periodWord}观察：${insightLines.length ? insightLines.join("；") : "按真实聊天内容提炼，不使用固定模板结论。"}

Top10 成员榜:
${contributorLines}

观点摘录区（由原始金句提炼）:
${quoteLines}
${laneLines.length ? `\n动态观点双栏:\n${laneLines.join("\n")}` : ""}

底部高光摘录模块:
${essenceSummary.map((item) => `- ${clean(item.title)}：${short(item.body, 62)}`).join("\n")}

头像/身份参考:
${avatarLines}

版式要求:
- 采用清晰网格：深色刊头、主线/关键词信号区、Top3 成员区、Top4-10 榜单区、观点摘录区、底部高光摘录区。
- 刊头必须有一句从本期主线提炼出的判断型封面钩子，并加入轻量“${clean(profile.visualMotif) || "主题节点与分叉脉络"}”母题，避免看起来像通用报告模板。
- Top1 必须明显更大，Top2/Top3 次一级，Top4-10 用紧凑榜单，整体有对齐、对比、重复、亲密和留白。
- Top2/Top3 的成员短句有空间时优先显示完整句；不要在短句中间过早加省略号后留下大块空白，只有真的放不下时才截断。
- 画面有分享欲：深墨刊头 + 暖纸底 + 珊瑚红、青绿、金黄、蓝色等克制多色强调；不要单一米色、单一紫蓝渐变或花哨霓虹。
- 关键词像贴纸，成员头像位像身份徽章，观点摘录像编辑批注；头像和身份徽章只能使用暖纸、浅金、身份色细描边和柔和投影，严禁黑色/近黑色粗边框，避免遗照、讣告或悼念感；圆角不超过 8px，避免卡片套卡片。
- 中文优先可读。若空间不足，优先保留标题、周期、核心数据、Top10 姓名/条数、关键词、${isMonthly ? "4-6" : "2-3"} 条观点摘录和底部高光摘录；减少装饰和长句，不要把小字硬塞成乱码。

禁止项:
- 不要出现“输出模式”“数据来源”“脚本说明”“下载提示”等制作元信息。
- 不要画二维码、水印、假品牌标识、手机 App 截图外壳。
- 不要把群名放进成员榜。
- 没有真实头像时不要生成随机真人头像、帅哥美女或同一张脸；只用类型化几何身份徽章。
- 头像、头像框和身份徽章不要出现黑框、深灰粗框、白花黑边等悼念视觉联想。
- 不要使用讨论时间线模块，避免重复主线标题。
- 不要黑边、裁切、文字互相覆盖或底部无意义空白。`;

fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, `${prompt}\n`, "utf8");
console.log(JSON.stringify({
  ok: true,
  out,
  outputMode,
  groupName,
  period,
  contributors: contributors.length,
  hasAvatar,
  avatarCheck,
}, null, 2));
