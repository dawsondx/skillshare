#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function clean(value) {
  return String(value ?? "").replace(/\r|\n/g, " ").replace(/\s+/g, " ").trim();
}

function normalizeKey(value) {
  return clean(value).toLowerCase().replace(/\s+/g, "").replace(/[：:._-]/g, "");
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function readText(file) {
  return fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "");
}

function writeJson(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, `${JSON.stringify(value, null, 2)}\n`, "utf8");
}

function isObject(value) {
  return value && typeof value === "object" && !Array.isArray(value);
}

function getPath(object, dottedPath) {
  let current = object;
  for (const part of dottedPath.split(".")) {
    if (!isObject(current) && !Array.isArray(current)) return undefined;
    current = current?.[part];
  }
  return current;
}

function flattenLeaves(value, out = new Map()) {
  if (!isObject(value)) return out;
  for (const [key, item] of Object.entries(value)) {
    const normalized = normalizeKey(key);
    if (isObject(item)) {
      flattenLeaves(item, out);
    } else if (!Array.isArray(item) && !out.has(normalized)) {
      out.set(normalized, item);
    }
  }
  return out;
}

function firstValue(record, aliases, paths = []) {
  for (const itemPath of paths) {
    const value = getPath(record, itemPath);
    if (value !== undefined && value !== null && clean(value) !== "") return value;
  }

  const aliasSet = new Set(aliases.map(normalizeKey));
  const directValues = new Map();
  for (const [key, value] of Object.entries(record || {})) {
    const normalized = normalizeKey(key);
    if (aliasSet.has(normalized) && value !== undefined && value !== null && clean(value) !== "" && !directValues.has(normalized)) {
      directValues.set(normalized, value);
    }
  }
  for (const alias of aliases.map(normalizeKey)) {
    if (directValues.has(alias)) return directValues.get(alias);
  }

  const leaves = flattenLeaves(record);
  for (const alias of aliasSet) {
    if (leaves.has(alias) && clean(leaves.get(alias)) !== "") return leaves.get(alias);
  }
  return "";
}

function pad(value) {
  return String(value).padStart(2, "0");
}

function formatDate(date) {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) return "";
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

function formatDateOnly(date) {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) return "";
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function parseDateValue(value) {
  if (value === undefined || value === null || value === "") return null;
  if (typeof value === "number") {
    if (value > 1e12) return new Date(value);
    if (value > 1e9) return new Date(value * 1000);
    if (value > 20000 && value < 80000) {
      const epoch = Date.UTC(1899, 11, 30);
      return new Date(epoch + value * 86400000);
    }
  }

  const text = clean(value);
  if (/^\d{13}$/.test(text)) return new Date(Number(text));
  if (/^\d{10}$/.test(text)) return new Date(Number(text) * 1000);

  const normalized = text
    .replace(/[年/]/g, "-")
    .replace(/月/g, "-")
    .replace(/日/g, "")
    .replace(/\s+/, "T");
  const date = new Date(normalized);
  if (!Number.isNaN(date.getTime())) return date;
  return null;
}

function normalizeTime(value) {
  const date = parseDateValue(value);
  return date ? formatDate(date) : clean(value);
}

function matchesDateRange(timeText, startText, endText) {
  if (!startText && !endText) return true;
  const time = parseDateValue(timeText);
  if (!time) return true;
  if (startText) {
    const start = parseDateValue(`${startText} 00:00:00`) || parseDateValue(startText);
    if (start && time < start) return false;
  }
  if (endText) {
    const end = parseDateValue(`${endText} 00:00:00`) || parseDateValue(endText);
    if (end && time >= end) return false;
  }
  return true;
}

const aliases = {
  sequence: ["序号", "编号", "no", "seq", "sequence", "id", "msgid", "messageid", "localid"],
  time: ["时间", "发送时间", "消息时间", "formattedtime", "date", "datetime", "time", "timestamp", "createtime", "createdat", "msgtime", "sendtime"],
  senderName: ["发送者昵称", "发送者", "发送人", "昵称", "群昵称", "displayname", "senderdisplayname", "sendername", "sendernickname", "sendernick", "sender", "fromname", "nickname", "username", "user", "name", "talkername"],
  senderId: ["发送者微信id", "微信id", "wxid", "userid", "uid", "senderusername", "senderid", "senderwxid", "fromuser", "openid", "talker"],
  senderRemark: ["发送者备注", "备注", "remark", "alias", "senderremark"],
  senderRole: ["发送者身份", "身份", "角色", "role", "senderrole", "identity"],
  messageType: ["消息类型", "类型", "type", "messagetype", "msgtype", "contenttype", "msgsubtype"],
  content: ["内容", "消息内容", "文本", "正文", "message", "text", "content", "body", "plain", "plaintext", "caption", "msg"],
  avatar: ["头像", "头像路径", "头像url", "头像链接", "图片", "图片路径", "senderavatarkey", "avatarkey", "avatar", "avatarpath", "avatarurl", "headimg", "headimgurl", "portrait", "profileimage", "image", "imageurl", "picture"]
};

const paths = {
  senderName: ["sender.name", "sender.nickname", "sender.displayName", "from.name", "from.nickname", "user.name", "user.nickname", "member.name", "member.nickname"],
  senderId: ["sender.id", "sender.wxid", "sender.userId", "from.id", "from.wxid", "user.id", "user.wxid", "member.id"],
  senderRemark: ["sender.remark", "from.remark", "user.remark", "member.remark"],
  senderRole: ["sender.role", "from.role", "user.role", "member.role"],
  avatar: ["sender.avatar", "sender.avatarUrl", "sender.headImgUrl", "from.avatar", "user.avatar", "user.avatarUrl", "member.avatar", "member.avatarUrl"]
};

function scoreMessageRecord(record) {
  if (!isObject(record)) return 0;
  let score = 0;
  if (clean(firstValue(record, aliases.time))) score += 2;
  if (clean(firstValue(record, aliases.content))) score += 2;
  if (clean(firstValue(record, aliases.senderName, paths.senderName))) score += 2;
  if (clean(firstValue(record, aliases.messageType))) score += 1;
  return score;
}

function collectArrays(value, currentPath = "$", depth = 0, out = []) {
  if (depth > 6) return out;
  if (Array.isArray(value)) {
    const objects = value.filter(isObject);
    if (objects.length) {
      const score = objects.slice(0, 20).reduce((sum, item) => sum + scoreMessageRecord(item), 0);
      out.push({ path: currentPath, value, score, objects: objects.length });
    }
    return out;
  }
  if (!isObject(value)) return out;
  for (const [key, item] of Object.entries(value)) {
    collectArrays(item, `${currentPath}.${key}`, depth + 1, out);
  }
  return out;
}

function chooseMessageArray(root) {
  if (Array.isArray(root)) return { path: "$", records: root };
  const preferredKeys = new Set(["messages", "messagelist", "records", "items", "list", "rows", "data", "chatrecords", "chatrecordslist", "msgs", "msglist"]);
  const arrays = collectArrays(root)
    .map((item) => {
      const lastKey = normalizeKey(item.path.split(".").at(-1));
      const preferredBonus = preferredKeys.has(lastKey) ? 1000 : 0;
      return { ...item, rank: preferredBonus + item.score + item.objects };
    })
    .sort((a, b) => b.rank - a.rank);
  const picked = arrays.find((item) => item.score >= 4) || arrays[0];
  if (!picked) return { path: "", records: [] };
  return { path: picked.path, records: picked.value };
}

function chooseMembers(root) {
  if (!isObject(root)) return [];
  const candidates = ["members", "users", "senders", "groupMembers", "memberList", "userList", "contacts", "participants"];
  const result = [];
  const seen = new Set();
  for (const key of candidates) {
    const value = root[key];
    if (!Array.isArray(value)) continue;
    for (const item of value.filter(isObject)) {
      const id = clean(firstValue(item, aliases.senderId, paths.senderId) || item.wxid || item.id);
      const name = clean(firstValue(item, aliases.senderName, paths.senderName) || item.displayName || item.nickname);
      const dedupeKey = id || name || `${key}:${result.length}`;
      if (seen.has(dedupeKey)) continue;
      seen.add(dedupeKey);
      result.push(item);
    }
  }
  return result;
}

function avatarFields(value, sourceDir, avatarIndex = new Map()) {
  const text = clean(value);
  if (!text) return { avatarText: "", avatarPath: "", avatarUrl: "", avatarSource: "" };
  if (avatarIndex.has(text)) return avatarFields(avatarIndex.get(text), sourceDir, new Map());
  if (/^https?:\/\//i.test(text) || /^data:image\//i.test(text)) {
    return { avatarText: text, avatarPath: "", avatarUrl: text, avatarSource: "url" };
  }
  const candidate = path.isAbsolute(text) ? text : path.resolve(sourceDir, text);
  if (fs.existsSync(candidate)) {
    return { avatarText: text, avatarPath: candidate, avatarUrl: "", avatarSource: "path" };
  }
  return { avatarText: text, avatarPath: "", avatarUrl: "", avatarSource: "text" };
}

function buildAvatarIndex(root, sourceDir = "") {
  const index = new Map();
  const add = (key, value) => {
    const normalizedKey = clean(key);
    const avatarValue = clean(value);
    if (normalizedKey && avatarValue) index.set(normalizedKey, avatarValue);
  };

  if (isObject(root?.avatars)) {
    const embeddedDir = sourceDir ? path.join(path.dirname(sourceDir), "avatar-reference", "embedded") : "";
    for (const [key, value] of Object.entries(root.avatars)) {
      if (typeof value === "string") add(key, value);
      if (isObject(value)) {
        // WeFlow/arkme: avatars with base64 field
        const b64 = value.base64 || value.Base64;
        if (b64 && embeddedDir) {
          try {
            fs.mkdirSync(embeddedDir, { recursive: true });
            const safeName = clean(key).replace(/[^a-zA-Z0-9_-]/g, "_") + ".jpg";
            const filePath = path.join(embeddedDir, safeName);
            fs.writeFileSync(filePath, Buffer.from(b64, "base64"));
            add(key, filePath);
            continue;
          } catch { /* fall through to other aliases */ }
        }
        add(key, firstValue(value, aliases.avatar, paths.avatar));
      }
    }
  }

  for (const member of chooseMembers(root)) {
    const avatar = firstValue(member, aliases.avatar, paths.avatar);
    if (!avatar) continue;
    const keys = [
      firstValue(member, aliases.senderId, paths.senderId),
      firstValue(member, aliases.senderName, paths.senderName),
      member.wxid,
      member.senderUsername,
      member.displayName,
      member.nickname,
      member.remark
    ].map(clean).filter(Boolean);
    for (const key of keys) add(key, avatar);
  }
  if (Array.isArray(root?.senders)) {
    for (const sender of root.senders.filter(isObject)) {
      const avatar = clean(sender.avatar || sender.avatarUrl || sender.headImgUrl);
      if (!avatar) continue;
      for (const key of [sender.senderID, sender.senderId, sender.wxid, sender.displayName, sender.nickname].map(clean).filter(Boolean)) {
        add(key, avatar);
      }
    }
  }

  const sessionId = clean(root?.session?.wxid || root?.session?.id);
  const sessionAvatar = clean(root?.session?.avatar || root?.session?.avatarUrl);
  if (sessionId && sessionAvatar) add(sessionId, sessionAvatar);
  return index;
}

function memberKeys(member) {
  return [
    firstValue(member, aliases.senderId, paths.senderId),
    firstValue(member, aliases.senderName, paths.senderName),
    member.senderID,
    member.senderId,
    member.wxid,
    member.id,
    member.displayName,
    member.nickname,
    member.remark
  ].map(clean).filter(Boolean);
}

function memberMeta(member) {
  return {
    id: clean(firstValue(member, aliases.senderId, paths.senderId) || member.wxid || member.id || member.username),
    transportId: clean(member.senderID || member.senderId),
    name: clean(firstValue(member, aliases.senderName, paths.senderName) || member.displayName || member.nickname || member.originalName),
    remark: clean(firstValue(member, aliases.senderRemark, paths.senderRemark) || member.remark),
    role: clean(firstValue(member, aliases.senderRole, paths.senderRole))
  };
}

function buildMemberIndex(root) {
  const index = new Map();
  for (const member of chooseMembers(root)) {
    const meta = memberMeta(member);
    for (const key of memberKeys(member)) {
      if (!index.has(key)) index.set(key, meta);
    }
  }
  if (Array.isArray(root?.senders)) {
    for (const sender of root.senders.filter(isObject)) {
      const meta = {
        id: clean(sender.wxid || sender.id || sender.senderID),
        transportId: clean(sender.senderID || sender.senderId),
        name: clean(sender.displayName || sender.nickname || sender.name),
        remark: clean(sender.remark),
        role: clean(sender.role)
      };
      for (const key of [sender.senderID, sender.senderId, sender.wxid, sender.displayName, sender.nickname].map(clean).filter(Boolean)) {
        if (!index.has(key)) index.set(key, meta);
      }
    }
  }
  const sessionMeta = {
    id: clean(root?.session?.wxid || root?.session?.id),
    transportId: "",
    name: clean(root?.session?.displayName || root?.session?.nickname),
    remark: clean(root?.session?.remark),
    role: clean(root?.session?.type)
  };
  for (const key of [sessionMeta.id, sessionMeta.name].map(clean).filter(Boolean)) {
    if (!index.has(key)) index.set(key, sessionMeta);
  }
  return index;
}

function avatarForRecord(record, sourceDir, avatarIndex) {
  const direct = firstValue(record, aliases.avatar, paths.avatar);
  const directAvatar = avatarFields(direct, sourceDir, avatarIndex);
  if (directAvatar.avatarPath || directAvatar.avatarUrl) return directAvatar;

  const candidateKeys = [
    record?.senderAvatarKey,
    record?.avatarKey,
    record?.senderID,
    record?.senderId,
    firstValue(record, aliases.senderId, paths.senderId),
    record?.senderUsername,
    record?.fromUser,
    record?.talker,
    firstValue(record, aliases.senderName, paths.senderName)
  ].map(clean).filter(Boolean);

  for (const key of candidateKeys) {
    if (!avatarIndex.has(key)) continue;
    const resolved = avatarFields(avatarIndex.get(key), sourceDir, avatarIndex);
    if (resolved.avatarPath || resolved.avatarUrl) {
      return { ...resolved, avatarText: key, avatarSource: resolved.avatarSource || "avatar-map" };
    }
  }

  return directAvatar;
}

function parseJsonlRecords(text, file) {
  const records = [];
  const errors = [];
  const lines = text.split(/\r?\n/);
  for (const [index, line] of lines.entries()) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const value = JSON.parse(trimmed);
      if (Array.isArray(value)) records.push(...value);
      else records.push(value);
    } catch (error) {
      errors.push({ line: index + 1, message: error.message });
    }
  }
  if (errors.length) {
    const sample = errors.slice(0, 3).map((item) => `${item.line}: ${item.message}`).join("; ");
    throw new Error(`JSONL 解析失败：${file}，${errors.length} 行无法解析。${sample}`);
  }
  return records;
}

function pushArrayFrom(record, keys, out) {
  for (const key of keys) {
    const value = record?.[key];
    if (Array.isArray(value)) out.push(...value.filter(isObject));
  }
}

function normalizeLineDelimitedRoot(records) {
  const root = {
    messages: [],
    members: [],
    senders: [],
    groupMembers: [],
    avatars: {}
  };
  for (const record of records.filter(isObject)) {
    pushArrayFrom(record, ["messages", "messageList", "records", "items", "list", "rows", "data", "chatRecords", "msgs", "msgList"], root.messages);
    pushArrayFrom(record, ["members", "users", "contacts", "participants"], root.members);
    pushArrayFrom(record, ["senders", "senderList"], root.senders);
    pushArrayFrom(record, ["groupMembers", "groupMemberList"], root.groupMembers);
    if (isObject(record.avatars)) Object.assign(root.avatars, record.avatars);

    const messageScore = scoreMessageRecord(record);
    const content = clean(firstValue(record, aliases.content));
    const time = clean(firstValue(record, aliases.time));
    const sender = clean(firstValue(record, aliases.senderName, paths.senderName) || firstValue(record, aliases.senderId, paths.senderId));
    if (messageScore >= 4 || (content && (time || sender))) {
      root.messages.push(record);
      continue;
    }
    const avatar = clean(firstValue(record, aliases.avatar, paths.avatar));
    if (sender || avatar) root.members.push(record);
  }
  return root;
}

function readChatSource(file) {
  const text = readText(file);
  const ext = path.extname(file).toLowerCase();
  if (ext === ".jsonl") {
    const records = parseJsonlRecords(text, file);
    return { root: normalizeLineDelimitedRoot(records), sourceFormat: "jsonl", lineCount: records.length };
  }
  try {
    return { root: JSON.parse(text), sourceFormat: "json", lineCount: 0 };
  } catch (jsonError) {
    const records = parseJsonlRecords(text, file);
    return { root: normalizeLineDelimitedRoot(records), sourceFormat: "jsonl", lineCount: records.length, jsonError: jsonError.message };
  }
}

const jsonPath = arg("json") || arg("input") || arg("source");
const outDir = arg("out-dir") || arg("out") || arg("raw-dir");
const groupName = arg("group", "");
const startDate = arg("start-date", "");
const endDate = arg("end-date", "");

if (!jsonPath || !outDir) {
  console.error("用法：node parse-chat-json.mjs --json chat.json|chat.jsonl --out-dir chat-visual-reports/kaopu-weekly-0301-0307/raw [--group 群名] [--start-date YYYY-MM-DD] [--end-date YYYY-MM-DD]");
  process.exit(2);
}
if (!fs.existsSync(jsonPath)) {
  console.error(`JSON/JSONL 文件不存在：${jsonPath}`);
  process.exit(2);
}

const resolvedJson = path.resolve(jsonPath);
const sourceDir = path.dirname(resolvedJson);
const source = readChatSource(resolvedJson);
const root = source.root;
const picked = chooseMessageArray(root);
if (!picked.records.length) {
  console.error("无法从 JSON/JSONL 中识别消息数组。请提供数组、JSONL 消息行，或包含 messages/list/records/data 等字段的对象。");
  process.exit(2);
}

const explicitMembers = new Map();
const avatarIndex = buildAvatarIndex(root, sourceDir);
const memberIndex = buildMemberIndex(root);
let sourceStart = null;
let sourceEnd = null;
let sourceDatedRows = 0;
for (const record of picked.records) {
  if (!isObject(record)) continue;
  const date = parseDateValue(firstValue(record, aliases.time));
  if (!date) continue;
  sourceDatedRows += 1;
  if (!sourceStart || date < sourceStart) sourceStart = date;
  if (!sourceEnd || date > sourceEnd) sourceEnd = date;
}
for (const member of chooseMembers(root)) {
  const meta = memberMeta(member);
  const id = meta.id;
  const name = meta.name;
  const key = id || name;
  if (!key) continue;
  const avatar = avatarForRecord(member, sourceDir, avatarIndex);
  explicitMembers.set(key, {
    id,
    name,
    remark: meta.remark,
    role: meta.role,
    messageCount: 0,
    avatarPath: avatar.avatarPath,
    avatarUrl: avatar.avatarUrl,
    avatarSource: avatar.avatarSource
  });
}

const messages = [];
const members = new Map(explicitMembers);
let skippedByDate = 0;
let skippedEmpty = 0;

for (const [index, record] of picked.records.entries()) {
  if (!isObject(record)) continue;
  const timeRaw = firstValue(record, aliases.time);
  const time = normalizeTime(timeRaw);
  if (!matchesDateRange(time || timeRaw, startDate, endDate)) {
    skippedByDate += 1;
    continue;
  }

  const rawSenderId = clean(firstValue(record, aliases.senderId, paths.senderId));
  const rawSenderName = clean(firstValue(record, aliases.senderName, paths.senderName));
  const senderMeta = memberIndex.get(rawSenderId) || memberIndex.get(rawSenderName) || {};
  const senderName = rawSenderName || senderMeta.name || "未知成员";
  const content = clean(firstValue(record, aliases.content));
  if (!senderName && !content) {
    skippedEmpty += 1;
    continue;
  }

  const senderId = clean(senderMeta.id || rawSenderId);
  const avatar = avatarForRecord(record, sourceDir, avatarIndex);
  const key = senderId || senderName || `unknown-${index + 1}`;
  if (!members.has(key)) {
    members.set(key, {
      id: senderId,
      name: senderName || "未知成员",
      remark: clean(firstValue(record, aliases.senderRemark, paths.senderRemark) || senderMeta.remark),
      role: clean(firstValue(record, aliases.senderRole, paths.senderRole) || senderMeta.role),
      messageCount: 0,
      avatarPath: "",
      avatarUrl: "",
      avatarSource: ""
    });
  }

  const member = members.get(key);
  member.messageCount += 1;
  if (!member.name && senderName) member.name = senderName;
  if (!member.avatarPath && avatar.avatarPath) {
    member.avatarPath = avatar.avatarPath;
    member.avatarSource = avatar.avatarSource;
  }
  if (!member.avatarUrl && avatar.avatarUrl) {
    member.avatarUrl = avatar.avatarUrl;
    member.avatarSource = avatar.avatarSource;
  }

  messages.push({
    row: index + 1,
    sequence: clean(firstValue(record, aliases.sequence)) || String(index + 1),
    time,
    timeRaw: clean(timeRaw),
    senderName: senderName || member.name || "未知成员",
    senderId,
    senderRemark: clean(firstValue(record, aliases.senderRemark, paths.senderRemark)),
    senderRole: clean(firstValue(record, aliases.senderRole, paths.senderRole)),
    messageType: clean(firstValue(record, aliases.messageType)),
    content,
    avatarText: avatar.avatarText,
    avatarPath: avatar.avatarPath,
    avatarUrl: avatar.avatarUrl,
    avatarSource: avatar.avatarSource,
    avatarKey: clean(record.senderAvatarKey || record.avatarKey)
  });
}

const memberList = [...members.values()].sort((a, b) => b.messageCount - a.messageCount || a.name.localeCompare(b.name, "zh-Hans-CN"));
const summary = {
  ok: true,
  groupName,
  sourceType: source.sourceFormat,
  json: resolvedJson,
  jsonlLineCount: source.lineCount,
  messageArrayPath: picked.path,
  totalRows: picked.records.length,
  sourceTotalRows: picked.records.length,
  sourceDatedRows,
  sourceStartTime: formatDate(sourceStart),
  sourceEndTime: formatDate(sourceEnd),
  sourceStartDate: formatDateOnly(sourceStart),
  sourceEndDate: formatDateOnly(sourceEnd),
  messageCount: messages.length,
  memberCount: memberList.length,
  startDate,
  endDate,
  selectedStartDate: startDate,
  selectedEndDate: endDate,
  skippedByDate,
  skippedEmpty,
  explicitMemberCount: explicitMembers.size,
  avatarMapCount: avatarIndex.size,
  messageAvatarCount: messages.filter((message) => message.avatarPath || message.avatarUrl).length,
  memberAvatarCount: memberList.filter((member) => member.avatarPath || member.avatarUrl).length
};

writeJson(path.join(outDir, "messages.json"), messages);
writeJson(path.join(outDir, "members.json"), memberList);
writeJson(path.join(outDir, "source-summary.json"), summary);

console.log(JSON.stringify(summary, null, 2));
