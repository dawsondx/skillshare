import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const blockedAvatarImageHashes = new Set([
  // WeChat "temporarily unavailable" placeholder.
  "1b8214ac4449461450d94a808d42e658d6aaac13581554e6776a8e2b83d75125"
]);

function clean(value) {
  return String(value ?? "").replace(/\uFFFD/g, "").replace(/\s+/g, " ").trim();
}

function safeFileName(value) {
  return clean(value)
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_")
    .replace(/\s+/g, "_")
    .slice(0, 80) || "avatar";
}

function imageExtension(contentType, url) {
  const type = clean(contentType).toLowerCase();
  if (type.includes("jpeg") || type.includes("jpg")) return ".jpg";
  if (type.includes("webp")) return ".webp";
  if (type.includes("gif")) return ".gif";
  if (type.includes("png")) return ".png";
  const match = clean(url).match(/\.(png|jpe?g|webp|gif)(?:[?#]|$)/i);
  return match ? `.${match[1].toLowerCase().replace("jpeg", "jpg")}` : ".png";
}

function sha256(buffer) {
  return crypto.createHash("sha256").update(buffer).digest("hex");
}

function pngSize(buffer) {
  if (buffer.length < 24 || buffer.toString("ascii", 1, 4) !== "PNG") return null;
  return { width: buffer.readUInt32BE(16), height: buffer.readUInt32BE(20), type: "png" };
}

function gifSize(buffer) {
  const head = buffer.toString("ascii", 0, 6);
  if (buffer.length < 10 || (head !== "GIF87a" && head !== "GIF89a")) return null;
  return { width: buffer.readUInt16LE(6), height: buffer.readUInt16LE(8), type: "gif" };
}

function webpSize(buffer) {
  if (buffer.length < 30 || buffer.toString("ascii", 0, 4) !== "RIFF" || buffer.toString("ascii", 8, 12) !== "WEBP") return null;
  const chunk = buffer.toString("ascii", 12, 16);
  if (chunk === "VP8X" && buffer.length >= 30) {
    const width = 1 + buffer.readUIntLE(24, 3);
    const height = 1 + buffer.readUIntLE(27, 3);
    return { width, height, type: "webp" };
  }
  if (chunk === "VP8 " && buffer.length >= 30) {
    const width = buffer.readUInt16LE(26) & 0x3fff;
    const height = buffer.readUInt16LE(28) & 0x3fff;
    return { width, height, type: "webp" };
  }
  if (chunk === "VP8L" && buffer.length >= 25) {
    const b0 = buffer[21];
    const b1 = buffer[22];
    const b2 = buffer[23];
    const b3 = buffer[24];
    const width = 1 + (((b1 & 0x3f) << 8) | b0);
    const height = 1 + ((b3 << 6) | (b2 >> 2) | ((b1 & 0xc0) << 6));
    return { width, height, type: "webp" };
  }
  return null;
}

function jpegSize(buffer) {
  if (buffer.length < 4 || buffer[0] !== 0xff || buffer[1] !== 0xd8) return null;
  let offset = 2;
  while (offset + 9 < buffer.length) {
    if (buffer[offset] !== 0xff) {
      offset += 1;
      continue;
    }
    const marker = buffer[offset + 1];
    const length = buffer.readUInt16BE(offset + 2);
    if (length < 2) return null;
    if ((marker >= 0xc0 && marker <= 0xc3) || (marker >= 0xc5 && marker <= 0xc7) || (marker >= 0xc9 && marker <= 0xcb) || (marker >= 0xcd && marker <= 0xcf)) {
      return { width: buffer.readUInt16BE(offset + 7), height: buffer.readUInt16BE(offset + 5), type: "jpg" };
    }
    offset += 2 + length;
  }
  return null;
}

function imageSize(buffer) {
  return pngSize(buffer) || jpegSize(buffer) || gifSize(buffer) || webpSize(buffer);
}

function validateImageBuffer(buffer) {
  const hash = sha256(buffer);
  if (blockedAvatarImageHashes.has(hash)) return { ok: false, reason: "blocked-placeholder", hash };
  if (buffer.length < 500) return { ok: false, reason: "too-small", hash };
  const size = imageSize(buffer);
  if (!size) return { ok: false, reason: "decode-failed", hash };
  if (size.width < 32 || size.height < 32) return { ok: false, reason: "too-small-dimensions", hash, ...size };
  return { ok: true, hash, bytes: buffer.length, ...size };
}

function resolveLocalAvatar(file, baseDir) {
  const text = clean(file);
  if (!text || /^https?:\/\//i.test(text) || /^data:/i.test(text)) return "";
  return path.isAbsolute(text) ? text : path.resolve(baseDir, text);
}

async function downloadAvatar(url, cacheDir, key) {
  const text = clean(url);
  if (!/^https?:\/\//i.test(text)) return { ok: false, reason: "not-url" };
  fs.mkdirSync(cacheDir, { recursive: true });
  const base = safeFileName(key);
  for (const ext of [".png", ".jpg", ".webp", ".gif"]) {
    const existing = path.join(cacheDir, `${base}${ext}`);
    if (!fs.existsSync(existing) || fs.statSync(existing).size <= 0) continue;
    const buffer = fs.readFileSync(existing);
    const validation = validateImageBuffer(buffer);
    if (validation.ok) return { ok: true, file: existing, validation, cached: true };
    fs.unlinkSync(existing);
    return { ok: false, reason: validation.reason, validation };
  }
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 12000);
    const response = await fetch(text, {
      signal: controller.signal,
      headers: { "user-agent": "Mozilla/5.0 chat-visual-reports avatar-cache" }
    });
    clearTimeout(timer);
    if (!response.ok) return { ok: false, reason: `http-${response.status}` };
    const contentType = response.headers.get("content-type") || "";
    if (contentType && !/^image\//i.test(contentType)) return { ok: false, reason: "not-image", contentType };
    const buffer = Buffer.from(await response.arrayBuffer());
    const validation = validateImageBuffer(buffer);
    if (!validation.ok) return { ok: false, reason: validation.reason, validation };
    const file = path.join(cacheDir, `${base}${imageExtension(contentType, text)}`);
    fs.writeFileSync(file, buffer);
    return { ok: true, file, validation, cached: false };
  } catch (error) {
    return { ok: false, reason: "download-failed", error: String(error?.message || error) };
  }
}

function cacheDataAvatar(url, cacheDir, key) {
  const text = clean(url);
  const match = text.match(/^data:(image\/[a-z0-9.+-]+);base64,(.+)$/i);
  if (!match) return { ok: false, reason: "not-data-image" };
  try {
    fs.mkdirSync(cacheDir, { recursive: true });
    const buffer = Buffer.from(match[2], "base64");
    const validation = validateImageBuffer(buffer);
    if (!validation.ok) return { ok: false, reason: validation.reason, validation };
    const file = path.join(cacheDir, `${safeFileName(key)}${imageExtension(match[1], "")}`);
    fs.writeFileSync(file, buffer);
    return { ok: true, file, validation };
  } catch (error) {
    return { ok: false, reason: "data-image-failed", error: String(error?.message || error) };
  }
}

export async function prepareAvatarAssets(items, options = {}) {
  const baseDir = path.resolve(options.baseDir || process.cwd());
  const cacheDir = path.resolve(baseDir, options.cacheDir || "avatar-reference/cache");
  const strict = Boolean(options.strict);
  const records = [];

  for (const item of items || []) {
    item.avatar = item.avatar || {};
    const avatar = item.avatar;
    const name = clean(item.name || item.senderName || item.id || "未知成员");
    const key = `${item.rank || "x"}-${item.id || name}`;
    const record = {
      rank: item.rank || "",
      id: clean(item.id),
      name,
      mode: "identity-badge",
      status: "missing",
      sourceUrl: clean(avatar.url),
      sourcePath: clean(avatar.path),
      path: "",
      reason: ""
    };

    const local = resolveLocalAvatar(avatar.path, baseDir);
    if (local && fs.existsSync(local)) {
      const buffer = fs.readFileSync(local);
      const validation = validateImageBuffer(buffer);
      if (validation.ok) {
        avatar.path = path.relative(baseDir, local).replace(/\\/g, "/");
        avatar.status = "ok";
        record.mode = "real-avatar";
        record.status = "ok";
        record.path = avatar.path;
        record.validation = validation;
        records.push(record);
        continue;
      }
      avatar.path = "";
      avatar.status = "invalid";
      avatar.invalidReason = validation.reason;
      record.status = "invalid";
      record.reason = validation.reason;
      record.validation = validation;
      records.push(record);
      continue;
    }

    if (avatar.url) {
      const downloaded = /^data:image\//i.test(clean(avatar.url))
        ? cacheDataAvatar(avatar.url, cacheDir, key)
        : await downloadAvatar(avatar.url, cacheDir, key);
      if (downloaded.ok) {
        avatar.path = path.relative(baseDir, downloaded.file).replace(/\\/g, "/");
        avatar.cachedFromUrl = avatar.url;
        avatar.status = "cached";
        record.mode = "real-avatar";
        record.status = "cached";
        record.path = avatar.path;
        record.validation = downloaded.validation;
        records.push(record);
        continue;
      }
      avatar.blockedUrl = avatar.url;
      avatar.url = "";
      avatar.status = "invalid";
      avatar.invalidReason = downloaded.reason;
      record.status = "invalid";
      record.reason = downloaded.reason;
      record.validation = downloaded.validation;
      records.push(record);
      continue;
    }

    avatar.status = "missing";
    record.reason = "missing";
    records.push(record);
  }

  const invalid = records.filter((item) => item.status !== "ok" && item.status !== "cached");
  const summary = {
    ok: !strict || invalid.length === 0,
    strict,
    total: records.length,
    realAvatarCount: records.filter((item) => item.mode === "real-avatar").length,
    identityBadgeCount: invalid.length,
    invalid,
    records
  };

  const manifest = options.manifest;
  if (manifest) {
    const file = path.isAbsolute(manifest) ? manifest : path.resolve(baseDir, manifest);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, `${JSON.stringify(summary, null, 2)}\n`, "utf8");
  }

  return summary;
}

export function hasAvatarSource(items) {
  return (items || []).some((item) => {
    const avatar = item?.avatar || {};
    return Boolean(clean(avatar.path) || clean(avatar.url) || clean(avatar.cachedFromUrl));
  });
}

export function resolveAvatarStrict(items, options = {}) {
  const policy = clean(options.policy || "auto").toLowerCase();
  if (Boolean(options.strictFlag) || policy === "strict") return true;
  if (["fallback", "badge", "identity-badge", "loose"].includes(policy)) return false;
  return hasAvatarSource(items);
}
