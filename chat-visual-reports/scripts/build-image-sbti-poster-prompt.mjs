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

function isBadCardText(value) {
  const text = clean(value);
  return !text
    || /@所有人|腾讯会议|点击链接入会|复制该信息|直播回放|直播哦|今晚\d{1,2}点|z-library|1lib\.sk|z-lib\.sk|\.pdf\b|\.epub\b|\.zip\b|当前微信版本不支持展示该内容/i.test(text)
    || /围绕\s+[^，。]{1,24}\s+提供连续信息/.test(text);
}

function safeCardText(value, fallback = "补充具体观点，帮助讨论沉淀为可复盘材料。") {
  const text = clean(value)
    .replace(/@所有人/g, "")
    .replace(/^(今日思考|我的理解是|我对此的理解是|简单说就是)[:：]\s*/g, "")
    .trim();
  return isBadCardText(text) ? fallback : text;
}

const personaPath = arg("persona");
const out = arg("out");
const mode = arg("mode", "");
const strictAvatar = String(arg("strict-avatar", "false")).toLowerCase() === "true";
const avatarPolicy = arg("avatar-policy", "auto");

if (!personaPath || !out) {
  console.error("用法：node build-image-sbti-poster-prompt.mjs --persona persona-data.json --out image-prompt.md [--mode image-model-avatar-conditioned|image-model-trait-linked] [--avatar-policy auto|strict|fallback] [--strict-avatar true]");
  process.exit(2);
}

const data = readJson(personaPath);
const baseDir = path.dirname(path.resolve(personaPath));
if (!data.enrichment?.sbtiCards?.sourceFingerprint || !data.enrichment?.sbtiCards?.sourceMessageCount) {
  console.error(JSON.stringify({
    ok: false,
    reason: "missing-source-fingerprint",
    message: "SBTI 画像数据缺少来源指纹。请先运行 enrich-sbti-cards.mjs，并通过 review-sbti-poster.mjs 后再生成生图提示词。"
  }, null, 2));
  process.exit(4);
}
const people = (data.people || []).slice(0, 10);
const resolvedStrictAvatar = resolveAvatarStrict(people, { strictFlag: strictAvatar, policy: avatarPolicy });
const avatarCheck = await prepareAvatarAssets(people, {
  baseDir,
  strict: resolvedStrictAvatar,
  manifest: path.join("avatar-reference", "sbti-image-avatar-assets.json")
});
if (!avatarCheck.ok) {
  console.error(JSON.stringify({
    ok: false,
    reason: "strict-avatar-failed",
    avatarPolicy,
    message: "部分成员缺少可用真实头像，请补图后重试；只有用户明确不想补图时，才使用 --avatar-policy fallback 生成身份徽章兜底版本。",
    manifest: path.join(baseDir, "avatar-reference", "sbti-image-avatar-assets.json"),
    needAvatar: avatarCheck.invalid.map((item) => ({ rank: item.rank, id: item.id, name: item.name, reason: item.reason })),
    invalid: avatarCheck.invalid
  }, null, 2));
  process.exit(3);
}
const hasAvatar = people.some((person) => person.avatar?.path);
const outputMode = mode || (hasAvatar ? "image-model-avatar-conditioned" : "image-model-trait-linked");

const avatarLines = people.map((person) => {
  const avatar = person.avatar || {};
  if (avatar.path) return `- 第 ${person.rank} 位 ${person.name}：请附加本地头像参考图 ${avatar.path}，作为真实头像参考。`;
  const reason = avatar.invalidReason ? `（原头像无效：${avatar.invalidReason}）` : "";
  return `- 第 ${person.rank} 位 ${person.name}：无可用真实头像${reason}，不要生成真人脸；用 ${avatar.fallbackEmoji || "✨"}、姓名首字、类型色和聊天行为做非真人身份徽章。`;
}).join("\n");

const cardLines = people.map((person) => {
  const terms = (person.terms || []).map((item) => clean(item.term)).filter(Boolean).slice(0, 4).join("、");
  const summary = safeCardText(person.description);
  const quote = safeCardText(person.quote, summary);
  return `第 ${person.rank} 张卡：
- 姓名：${clean(person.name)}
- 发言数：${person.count} 条，占比 ${person.percent}%
- 类型：${clean(person.type?.code)} · ${clean(person.type?.name)}
- 关键词：${terms}
- 金句：“${short(quote, 42)}”
- 画像：${short(summary, 72)}
- 头像/装饰依据：${clean(person.avatar?.visualTraits)}`;
}).join("\n\n");

const prompt = `生成一张中文信息图海报，主题是群聊成员 SBTI 风格画像。

【输出模式】
${outputMode}

【画面规格】
横版高清海报，固定 2400x1440，5 列 x 2 行人物贡献榜，适合横屏分享和大图查看。画面必须有完整中文标题、本月观察横条、Top10 成员卡片、关键词和底部一句话金句。

【标题信息】
主标题：${clean(data.groupName)} · SBTI 成员画像 Top10
副标题：统计周期 ${clean(data.period)} · 共 ${data.totalMessages || 0} 条消息

【头像参考】
${avatarLines}

【Top10 卡片内容】
${cardLines}

【视觉方向】
- 设计成精致的信息图海报，不要像网页截图或后台报表。
- 顶部是大标题和元信息；标题下方放一条“本月观察”横条，写一句积极、具体、基于聊天记录的总结。
- 主体是 5 列 x 2 行成员卡片网格，卡片采用“全图头像/图片背景 + 底部暖纸半透明蒙板”。
- 每位成员都有独立卡片，卡片里必须有姓名、发言数、类型码、类型名、关键词和短金句。
- 卡片简介必须是成员原始发言中提炼出的核心观点，不要使用“围绕某某提供连续信息”这类模板句；金句不得使用 @所有人、直播通知、会议链接、电子书文件名或转发资料标题。
- Top1 必须有“本月主贡献者”标识和更强边框/阴影；Top2-10 保持统一组件语言。
- 底部用一句大号金句收束，周围可有书本、咖啡、笔记、绿植等克制学习感装饰。
- 如果附加了头像参考图，角色或图形必须保留头像主色、构图、表情和标志性元素。
- 如果没有头像，使用 emoji、姓名首字、类型颜色和关键词图标；不要生成随机真人肖像。
- 头像、身份徽章和卡片人物框只能使用暖纸、浅金、身份色细描边和柔和投影；严禁黑色/近黑色粗边框，避免遗照、讣告或悼念感。
- 中文文字清晰优先。文字放不下时删减描述，保留姓名、发言数、类型和金句。
- 配色使用暖纸背景、深墨文字、珊瑚橙、青绿、金黄、蓝色和紫色作为受控强调色；不要紫蓝渐变模板，不要花哨光斑。

【禁止】
- 不要把无头像成员画成随机真人。
- 不要让 10 张卡片串用头像。
- 不要给头像或身份徽章加黑框、深灰粗框、白花黑边等悼念视觉联想。
- 不要把 @所有人、直播提醒、会议链接、文件名、书籍下载标题当作金句或成员画像。
- 不要出现不可读乱码、假二维码、伪造品牌标识。
- 不要只输出抽象背景，必须是包含数据内容的成员画像海报。`;

fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, `${prompt}\n`, "utf8");
console.log(JSON.stringify({ ok: true, out, outputMode, people: people.length, hasAvatar, avatarCheck }, null, 2));
