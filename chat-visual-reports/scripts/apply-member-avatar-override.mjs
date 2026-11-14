#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function clean(value) {
  return String(value ?? "").replace(/\s+/g, " ").trim();
}

function readJson(file, fallback = null) {
  if (!fs.existsSync(file)) return fallback;
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function writeJson(file, data) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, `${JSON.stringify(data, null, 2)}\n`, "utf8");
}

function normalized(value) {
  return clean(value).replace(/[^\p{Script=Han}A-Za-z0-9]/gu, "").toLowerCase();
}

function sameMember(item, id, name) {
  const itemId = clean(item?.id || item?.senderId || item?.senderID || item?.wxid);
  const itemName = clean(item?.name || item?.senderName || item?.nickname || item?.displayName);
  return Boolean((id && itemId === id) || (name && normalized(itemName) === normalized(name)));
}

function safeName(value) {
  return clean(value)
    .replace(/[<>:"/\\|?*\u0000-\u001F]/g, "-")
    .replace(/\s+/g, "-")
    .slice(0, 80) || "member";
}

function updateAvatarObject(target, avatarPath) {
  if (!target || typeof target !== "object") return;
  target.avatarPath = avatarPath;
  target.avatarUrl = "";
  target.avatarSource = "manual";
  if (target.avatar && typeof target.avatar === "object") {
    target.avatar.status = "ok";
    target.avatar.path = avatarPath;
    target.avatar.url = "";
    target.avatar.source = "manual";
    target.avatar.visualTraits = "使用用户补充的本地真实头像。";
  }
}

function updatePeopleFile(file, memberId, memberName, avatarPath, key = "people") {
  const data = readJson(file);
  if (!data) return 0;
  const list = Array.isArray(data) ? data : data[key];
  if (!Array.isArray(list)) return 0;
  let changed = 0;
  for (const item of list) {
    if (!sameMember(item, memberId, memberName)) continue;
    updateAvatarObject(item, avatarPath);
    changed += 1;
  }
  if (changed) writeJson(file, data);
  return changed;
}

function updateMessages(file, memberId, memberName, avatarPath) {
  const data = readJson(file);
  if (!Array.isArray(data)) return 0;
  let changed = 0;
  for (const item of data) {
    if (!sameMember(item, memberId, memberName)) continue;
    updateAvatarObject(item, avatarPath);
    changed += 1;
  }
  if (changed) writeJson(file, data);
  return changed;
}

function updateAvatarReference(file, memberId, memberName, avatarPath) {
  const data = readJson(file);
  if (!data) return 0;
  const list = Array.isArray(data) ? data : data.records;
  if (!Array.isArray(list)) return 0;
  let changed = 0;
  for (const item of list) {
    if (!sameMember(item, memberId, memberName)) continue;
    item.avatarStatus = "ok";
    item.avatarPath = avatarPath;
    item.avatarUrl = "";
    item.path = avatarPath;
    item.sourcePath = avatarPath;
    item.sourceUrl = "";
    item.status = "manual";
    item.reason = "";
    item.mode = "real-avatar";
    changed += 1;
  }
  if (Array.isArray(data)) {
    if (changed) writeJson(file, data);
    return changed;
  }
  if (changed) {
    data.invalid = (data.invalid || []).filter((item) => !sameMember(item, memberId, memberName));
    writeJson(file, data);
  }
  return changed;
}

const runDir = arg("run-dir");
const memberName = arg("member");
const memberId = arg("id");
const avatar = arg("avatar");

if (!runDir || (!memberName && !memberId) || !avatar) {
  console.error("用法：node apply-member-avatar-override.mjs --run-dir chat-visual-reports/kaopu-weekly-0301-0307 --member 成员名 [--id wxid] --avatar C:/path/avatar.png");
  process.exit(2);
}

const runRoot = path.resolve(runDir);
const avatarSource = path.resolve(avatar);
if (!fs.existsSync(runRoot)) {
  console.error(`运行目录不存在：${runRoot}`);
  process.exit(2);
}
if (!fs.existsSync(avatarSource)) {
  console.error(`头像文件不存在：${avatarSource}`);
  process.exit(2);
}

const ext = path.extname(avatarSource).toLowerCase() || ".png";
if (![".png", ".jpg", ".jpeg", ".webp"].includes(ext)) {
  console.error(`头像文件格式不支持：${ext}`);
  process.exit(2);
}

const manualDir = path.join(runRoot, "avatar-reference", "manual");
fs.mkdirSync(manualDir, { recursive: true });
const copiedName = `${safeName(memberId || memberName)}${ext}`;
const copiedPath = path.join(manualDir, copiedName);
fs.copyFileSync(avatarSource, copiedPath);
const relativeAvatarPath = path.relative(runRoot, copiedPath).replace(/\\/g, "/");

const changes = {
  membersCleaned: updateMessages(path.join(runRoot, "raw", "members.cleaned.json"), memberId, memberName, relativeAvatarPath),
  messagesCleaned: updateMessages(path.join(runRoot, "raw", "messages.cleaned.json"), memberId, memberName, relativeAvatarPath),
  membersRaw: updateMessages(path.join(runRoot, "raw", "members.json"), memberId, memberName, relativeAvatarPath),
  messagesRaw: updateMessages(path.join(runRoot, "raw", "messages.json"), memberId, memberName, relativeAvatarPath),
  persona: updatePeopleFile(path.join(runRoot, "persona-data.json"), memberId, memberName, relativeAvatarPath, "people"),
  community: updatePeopleFile(path.join(runRoot, "community-report-data.json"), memberId, memberName, relativeAvatarPath, "contributors"),
  top10Reference: updateAvatarReference(path.join(runRoot, "avatar-reference", "top10-avatar-reference.json"), memberId, memberName, relativeAvatarPath),
  dailyReference: updateAvatarReference(path.join(runRoot, "avatar-reference", "daily-avatar-reference.json"), memberId, memberName, relativeAvatarPath),
  sbtiAssets: updateAvatarReference(path.join(runRoot, "avatar-reference", "sbti-avatar-assets.json"), memberId, memberName, relativeAvatarPath),
  communityAssets: updateAvatarReference(path.join(runRoot, "avatar-reference", "community-avatar-assets.json"), memberId, memberName, relativeAvatarPath)
};

console.log(JSON.stringify({
  ok: true,
  runDir: runRoot,
  member: memberName || memberId,
  avatar: relativeAvatarPath,
  copiedTo: copiedPath,
  changes
}, null, 2));
