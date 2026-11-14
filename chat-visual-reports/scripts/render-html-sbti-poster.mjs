#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { spawnSync } from "node:child_process";
import os from "node:os";
import zlib from "node:zlib";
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
  return String(value ?? "").replace(/\s+/g, " ").replace(/\uFFFD/g, "").trim();
}

function short(value, max) {
  const text = clean(value);
  return text.length > max ? `${text.slice(0, Math.max(0, max - 1))}…` : text;
}

function markInitial(name) {
  const match = clean(name).match(/[\p{Script=Han}A-Za-z0-9]/u);
  return match ? match[0].toUpperCase() : "?";
}

function identitySvg(person) {
  const code = clean(person.type?.code || "SBTI").toUpperCase();
  const initial = esc(markInitial(person.name));
  const label = esc(code.slice(0, 6));
  if (code === "META") {
    return `<svg class="mark-svg" viewBox="0 0 100 100" aria-hidden="true">
      <circle class="ghost" cx="50" cy="50" r="36"></circle>
      <ellipse class="line" cx="50" cy="50" rx="39" ry="18" transform="rotate(-24 50 50)"></ellipse>
      <ellipse class="line thin" cx="50" cy="50" rx="18" ry="39" transform="rotate(24 50 50)"></ellipse>
      <circle class="fill" cx="25" cy="45" r="5"></circle>
      <circle class="fill" cx="68" cy="31" r="5"></circle>
      <circle class="fill" cx="61" cy="71" r="5"></circle>
      <text class="mark-text small" x="50" y="56">${initial}</text>
    </svg>`;
  }
  if (code === "VISUAL") {
    return `<svg class="mark-svg" viewBox="0 0 100 100" aria-hidden="true">
      <rect class="line" x="20" y="20" width="60" height="60" rx="8"></rect>
      <path class="stroke" d="M26 68 C43 34 58 74 76 31"></path>
      <path class="stroke thin" d="M31 31 L69 69"></path>
      <circle class="fill" cx="72" cy="28" r="5"></circle>
      <text class="mark-text corner" x="50" y="89">${label}</text>
    </svg>`;
  }
  if (code === "SAGE") {
    return `<svg class="mark-svg" viewBox="0 0 100 100" aria-hidden="true">
      <path class="line" d="M22 25 H48 C56 25 61 30 61 38 V78 H32 C26 78 22 74 22 68 Z"></path>
      <path class="line" d="M61 38 C61 30 66 25 74 25 H82 V78 H61 Z"></path>
      <path class="stroke thin" d="M32 42 H50 M32 54 H50 M68 42 H78 M68 54 H78"></path>
      <text class="mark-text small" x="50" y="72">${initial}</text>
    </svg>`;
  }
  if (code === "RADAR") {
    return `<svg class="mark-svg" viewBox="0 0 100 100" aria-hidden="true">
      <circle class="line" cx="50" cy="50" r="34"></circle>
      <circle class="line thin" cx="50" cy="50" r="20"></circle>
      <path class="stroke" d="M50 50 L79 33"></path>
      <path class="stroke thin" d="M25 70 A42 42 0 0 1 74 22"></path>
      <circle class="fill" cx="50" cy="50" r="5"></circle>
      <text class="mark-text corner" x="50" y="88">${label}</text>
    </svg>`;
  }
  if (code === "BUILDER") {
    return `<svg class="mark-svg" viewBox="0 0 100 100" aria-hidden="true">
      <rect class="line" x="20" y="55" width="24" height="24" rx="4"></rect>
      <rect class="line" x="47" y="55" width="33" height="24" rx="4"></rect>
      <rect class="line" x="35" y="25" width="34" height="27" rx="4"></rect>
      <path class="stroke thin" d="M32 55 V46 H52 V55 M63 55 V46"></path>
      <text class="mark-text corner" x="50" y="91">${label}</text>
    </svg>`;
  }
  if (code === "BIZ") {
    return `<svg class="mark-svg" viewBox="0 0 100 100" aria-hidden="true">
      <path class="stroke" d="M19 73 H81"></path>
      <rect class="fill soft" x="26" y="47" width="12" height="26" rx="3"></rect>
      <rect class="fill soft" x="45" y="31" width="12" height="42" rx="3"></rect>
      <rect class="fill soft" x="64" y="39" width="12" height="34" rx="3"></rect>
      <path class="stroke" d="M25 41 C41 27 54 28 75 21"></path>
      <text class="mark-text corner" x="50" y="91">${label}</text>
    </svg>`;
  }
  if (code === "SPARK") {
    return `<svg class="mark-svg" viewBox="0 0 100 100" aria-hidden="true">
      <path class="fill" d="M50 14 L59 40 L86 50 L59 60 L50 86 L41 60 L14 50 L41 40 Z"></path>
      <circle class="line" cx="50" cy="50" r="35"></circle>
      <circle class="fill" cx="76" cy="24" r="4"></circle>
      <circle class="fill" cx="24" cy="76" r="4"></circle>
      <text class="mark-text invert" x="50" y="57">${initial}</text>
    </svg>`;
  }
  return `<svg class="mark-svg" viewBox="0 0 100 100" aria-hidden="true">
    <polygon class="line" points="50,15 82,38 70,78 30,78 18,38"></polygon>
    <text class="mark-text small" x="50" y="57">${initial}</text>
    <text class="mark-text corner" x="50" y="89">${label}</text>
  </svg>`;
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
    env.push("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge");
  } else {
    env.push("google-chrome", "chromium", "chromium-browser", "microsoft-edge");
  }
  return env;
}

let crcTable;
function crc32(buffer) {
  if (!crcTable) {
    crcTable = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      crcTable[n] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (const byte of buffer) crc = crcTable[(crc ^ byte) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

function pngChunk(type, data) {
  const typeBuffer = Buffer.from(type, "ascii");
  const out = Buffer.alloc(12 + data.length);
  out.writeUInt32BE(data.length, 0);
  typeBuffer.copy(out, 4);
  data.copy(out, 8);
  out.writeUInt32BE(crc32(Buffer.concat([typeBuffer, data])), 8 + data.length);
  return out;
}

function parsePng(buffer) {
  const signature = buffer.subarray(0, 8);
  const chunks = [];
  let offset = 8;
  while (offset < buffer.length) {
    const length = buffer.readUInt32BE(offset);
    const type = buffer.toString("ascii", offset + 4, offset + 8);
    const data = buffer.subarray(offset + 8, offset + 8 + length);
    const raw = buffer.subarray(offset, offset + 12 + length);
    chunks.push({ type, data, raw });
    offset += 12 + length;
    if (type === "IEND") break;
  }
  return { signature, chunks };
}

function scanlineBytes(width, bitDepth, colorType) {
  const channels = new Map([[0, 1], [2, 3], [3, 1], [4, 2], [6, 4]]).get(colorType);
  if (!channels) return 0;
  return 1 + Math.ceil((width * bitDepth * channels) / 8);
}

function cropPngToCanvas(pngPath, targetWidth, targetHeight) {
  const buffer = fs.readFileSync(pngPath);
  const { signature, chunks } = parsePng(buffer);
  const ihdr = chunks.find((chunk) => chunk.type === "IHDR");
  if (!ihdr) return { ok: false, reason: "PNG 缺少 IHDR。" };
  const actualWidth = ihdr.data.readUInt32BE(0);
  const actualHeight = ihdr.data.readUInt32BE(4);
  const bitDepth = ihdr.data[8];
  const colorType = ihdr.data[9];
  const interlace = ihdr.data[12];
  if (actualWidth !== targetWidth || actualHeight === targetHeight) {
    return { ok: actualWidth === targetWidth && actualHeight === targetHeight, width: actualWidth, height: actualHeight };
  }
  if (actualWidth !== targetWidth || actualHeight < targetHeight || interlace !== 0) {
    return { ok: false, width: actualWidth, height: actualHeight, reason: "PNG 尺寸或交错模式不支持自动裁切。" };
  }
  const rowBytes = scanlineBytes(actualWidth, bitDepth, colorType);
  if (!rowBytes) return { ok: false, reason: "PNG 色彩类型不支持自动裁切。" };
  const idat = Buffer.concat(chunks.filter((chunk) => chunk.type === "IDAT").map((chunk) => chunk.data));
  const inflated = zlib.inflateSync(idat);
  const cropped = inflated.subarray(0, rowBytes * targetHeight);
  const nextIdat = zlib.deflateSync(cropped);
  const nextChunks = [];
  let wroteIdat = false;
  for (const chunk of chunks) {
    if (chunk.type === "IHDR") {
      const nextIhdr = Buffer.from(chunk.data);
      nextIhdr.writeUInt32BE(targetHeight, 4);
      nextChunks.push(pngChunk("IHDR", nextIhdr));
    } else if (chunk.type === "IDAT") {
      if (!wroteIdat) {
        nextChunks.push(pngChunk("IDAT", nextIdat));
        wroteIdat = true;
      }
    } else {
      nextChunks.push(chunk.raw);
    }
  }
  fs.writeFileSync(pngPath, Buffer.concat([signature, ...nextChunks]));
  return { ok: true, width: targetWidth, height: targetHeight, croppedFromHeight: actualHeight };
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
  const viewportHeight = height + 140;
  const commonArgs = [
    "--disable-gpu",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--hide-scrollbars",
    "--allow-file-access-from-files",
    "--run-all-compositor-stages-before-draw",
    "--force-device-scale-factor=1",
    `--window-size=${width},${viewportHeight}`,
    `--screenshot=${path.resolve(pngPath)}`,
    url
  ];
  const failures = [];
  for (const headlessFlag of ["--headless=new", "--headless"]) {
    const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "chat-visual-poster-"));
    const result = spawnSync(browser, [headlessFlag, `--user-data-dir=${userDataDir}`, ...commonArgs], { encoding: "utf8" });
    if (result.status === 0 && fs.existsSync(pngPath)) {
      const crop = cropPngToCanvas(pngPath, width, height);
      if (crop.ok) return { ok: true, browser, pngPath, crop };
      failures.push({
        flag: headlessFlag,
        status: result.status,
        stderr: `PNG 尺寸校正失败：${crop.reason || `${crop.width}x${crop.height}`}`,
        stdout: String(result.stdout || "").slice(0, 300)
      });
      continue;
    }
    failures.push({
      flag: headlessFlag,
      status: result.status,
      stderr: String(result.stderr || "").slice(0, 500),
      stdout: String(result.stdout || "").slice(0, 300)
    });
  }
  return { ok: false, browser, reason: "浏览器截图失败，已保留 HTML。", failures };
}

function renderBasicPng(personaPath, pngPath, width, height, previous) {
  const resolvedScript = path.join(path.dirname(fileURLToPath(import.meta.url)), "render-basic-png.ps1");
  if (!fs.existsSync(resolvedScript)) return previous;
  const powershell = process.platform === "win32"
    ? path.join(process.env.SystemRoot || "C:\\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    : "pwsh";
  const result = spawnSync(powershell, [
    "-ExecutionPolicy",
    "Bypass",
    "-File",
    resolvedScript,
    "-Persona",
    path.resolve(personaPath),
    "-Out",
    path.resolve(pngPath),
    "-Width",
    String(width),
    "-Height",
    String(height)
  ], { encoding: "utf8" });
  if (result.status === 0 && fs.existsSync(pngPath)) {
    return { ok: true, renderer: "system-drawing-fallback", pngPath, previous };
  }
  return {
    ...previous,
    fallback: {
      ok: false,
      status: result.status,
      signal: result.signal,
      error: result.error ? String(result.error.message || result.error) : "",
      stderr: String(result.stderr || "").slice(0, 500),
      stdout: String(result.stdout || "").slice(0, 300)
    }
  };
}

const personaPath = arg("persona");
const out = arg("out");
const png = arg("png");
const width = Number(arg("width", "2400"));
const height = Number(arg("height", "1440"));
const strictAvatar = String(arg("strict-avatar", "false")).toLowerCase() === "true";
const avatarPolicy = arg("avatar-policy", "auto");

if (!personaPath || !out) {
  console.error("用法：node render-html-sbti-poster.mjs --persona persona-data.json --out poster.html [--png poster.png] [--width 2400] [--height 1440] [--avatar-policy auto|strict|fallback] [--strict-avatar true]");
  process.exit(2);
}

const data = readJson(personaPath);
const baseDir = path.dirname(path.resolve(personaPath));
if (!data.enrichment?.sbtiCards?.sourceFingerprint || !data.enrichment?.sbtiCards?.sourceMessageCount) {
  console.error(JSON.stringify({
    ok: false,
    reason: "missing-source-fingerprint",
    message: "SBTI 画像数据缺少来源指纹。请先运行 enrich-sbti-cards.mjs，并通过 review-sbti-poster.mjs 后再渲染。"
  }, null, 2));
  process.exit(4);
}
const people = (data.people || []).slice(0, 10);
const isModelTreeProfile = data.profile?.name === "model-tree";
const resolvedStrictAvatar = resolveAvatarStrict(people, { strictFlag: strictAvatar, policy: avatarPolicy });
const avatarCheck = await prepareAvatarAssets(people, {
  baseDir,
  strict: resolvedStrictAvatar,
  manifest: path.join("avatar-reference", "sbti-avatar-assets.json")
});
if (!avatarCheck.ok) {
  console.error(JSON.stringify({
    ok: false,
    reason: "strict-avatar-failed",
    avatarPolicy,
    message: "部分成员缺少可用真实头像，请补图后重试；只有用户明确不想补图时，才使用 --avatar-policy fallback 生成身份徽章兜底版本。",
    manifest: path.join(baseDir, "avatar-reference", "sbti-avatar-assets.json"),
    needAvatar: avatarCheck.invalid.map((item) => ({ rank: item.rank, id: item.id, name: item.name, reason: item.reason })),
    invalid: avatarCheck.invalid
  }, null, 2));
  process.exit(3);
}
const top3 = people.slice(0, 3);
const rest = people.slice(3);
const hasAvatar = people.some((person) => person.avatar?.path);
const outputMode = hasAvatar ? "html-avatar-linked" : "html-identity-badge";
const rankingLabel = people.length >= 10 ? "Top10" : `Top${people.length}`;
const totalMessages = Number(data.totalMessages || 0);
const memberCount = Number(data.memberCount || people.length || 0);
const titleSize = clean(data.groupName).length > 12 ? 62 : 70;
const topKeywordItems = (data.topKeywords || []).slice(0, 6);
const keywordNoise = new Set(["引用", "图片", "表情包", "title", "des", "action", "随便", "友们", "看看", "的作品"]);
const meaningfulKeywordItems = topKeywordItems
  .map((item) => ({ ...item, term: clean(item.term) }))
  .filter((item) => item.term && !keywordNoise.has(item.term) && !/(复制打开|这个就相当于|的作品|好友们|友们)/.test(item.term))
  .slice(0, 5);
const groupProfile = data.groupProfile || {};
const profileTopicTerms = (groupProfile.uniqueEntities || [])
  .map((item) => clean(typeof item === "string" ? item : item.term))
  .filter(Boolean);
const topicTerms = [...profileTopicTerms, ...meaningfulKeywordItems.map((item) => item.term)]
  .filter((term, index, list) => term && list.findIndex((item) => item.toLowerCase() === term.toLowerCase()) === index)
  .slice(0, 5);
const topicLine = topicTerms.slice(0, 4).join("、") || "本期社群讨论";
const dateText = clean(data.period || "");
const palette = ["#2F80ED", "#F08A16", "#2F9B68", "#7C55C7", "#E85D2A", "#188FCB", "#D76B00", "#3E9F75", "#9055BF", "#F08A16"];
const periodScope = /^\d{4}-\d{2}$/.test(dateText) ? "本月" : /^\d{4}-\d{2}-\d{2}$/.test(dateText) ? "今日" : "本周";
const observationLabel = `${periodScope}观察`;
const topNames = people.slice(0, 3).map((person) => clean(person.name)).filter(Boolean);
const cardGridClass = `card-grid count-${people.length}`;

function includesTerm(pattern) {
  return topicTerms.some((term) => pattern.test(term));
}

function makeObservationLine() {
  const leadNames = topNames.length ? `，由 ${topNames.join("、")} 等成员持续推进` : "";
  if (/数据分析|BI|Excel|Power BI|DAX|Tableau/i.test(`${groupProfile.groupType || ""} ${groupProfile.domain || ""} ${topicTerms.join(" ")}`)) {
    return `${periodScope}主线很清楚：围绕 ${topicLine}，把公式、模型、报表与工具选择沉淀成可复用的数据分析经验${leadNames}。`;
  }
  if (includesTerm(/AI/i) && includesTerm(/工具|模型|自动化|项目/)) {
    return `${periodScope}主线很清楚：把 AI 从新鲜工具变成可练习的工作能力，工具、模型和项目讨论被不断推向真实任务${leadNames}。`;
  }
  if (includesTerm(/学习|方法|认知/)) {
    return `${periodScope}讨论更像一次共同校准：把学习里的疑问沉淀成方法，再把方法放回真实任务里验证${leadNames}。`;
  }
  if (topicTerms.length) {
    return `${periodScope}关键词落在 ${topicTerms.slice(0, 3).join("、")}，讨论重点正在从观点表达收束到下一步行动${leadNames}。`;
  }
  return `${periodScope}成员持续把问题讲清楚、把经验留下来，社群讨论正在变成可复用的方法资产。`;
}

function makeClosingLine() {
  if (/数据分析|BI|Excel|Power BI|DAX|Tableau/i.test(`${groupProfile.groupType || ""} ${groupProfile.domain || ""} ${topicTerms.join(" ")}`)) {
    return `把 ${topicTerms.slice(0, 2).join("和") || "数据问题"} 讲透，下一次实操就少走一段弯路。`;
  }
  if (includesTerm(/AI/i) && includesTerm(/工具|模型|自动化|项目/)) {
    return "把 AI 用成每天可练的能力：小工具先跑起来，真实工作再接上。";
  }
  if (includesTerm(/学习|方法|认知/)) {
    return "把每次提问变成方法，把每次尝试推进成新的能力。";
  }
  if (topicTerms.length) {
    return `把 ${topicTerms.slice(0, 2).join("和")} 里的好问题，沉淀成下一次行动。`;
  }
  return "把讨论留下，把行动推前一步。";
}

const observationLine = makeObservationLine();
const closingLine = makeClosingLine();

function portrait(person, size = "large") {
  const avatar = person.avatar || {};
  const src = imageSrc(avatar.path || avatar.url, baseDir);
  const color = clean(person.type?.color || "#2563EB");
  const fit = /contain|完整|签名|截图|二维码|文字|logo/i.test(clean(avatar.fit || avatar.objectFit || avatar.visualTraits))
    ? "fit-contain"
    : "fit-cover";
  if (src) {
    return `<div class="portrait ${size} ${fit}" style="--type:${esc(color)}"><img src="${esc(src)}" alt="${esc(person.name)} 的头像"></div>`;
  }
  const codeClass = clean(person.type?.code || "SBTI").toLowerCase();
  return `<div class="portrait ${size} identity identity-${esc(codeClass)}" style="--type:${esc(color)}">
    ${identitySvg(person)}
  </div>`;
}

function termTags(person, limit = 4) {
  return (person.terms || [])
    .slice(0, limit)
    .map((item) => clean(item.term))
    .filter(Boolean)
    .map((term) => `<span>${esc(term)}</span>`)
    .join("");
}

function roleLabel(person) {
  const name = clean(person.type?.name || "社群贡献者");
  if (/智能体|模型|META/i.test(`${person.type?.code || ""}${name}`)) return "主线收束";
  if (/SAGE|方法|学习|认知/.test(`${person.type?.code || ""}${name}`)) return "认知校准";
  if (/BUILDER|建造|接口|工具/.test(`${person.type?.code || ""}${name}`)) return "工具实操";
  if (/BIZ|增长|商业|成本/.test(`${person.type?.code || ""}${name}`)) return "成本校准";
  if (/SPARK|闪光/.test(`${person.type?.code || ""}${name}`)) return "需求触发";
  return name.length > 6 ? name.slice(0, 6) : name;
}

function isBadCardText(value) {
  const text = clean(value);
  return !text
    || /@所有人|腾讯会议|点击链接入会|复制该信息|直播回放|直播哦|今晚\d{1,2}点|z-library|1lib\.sk|z-lib\.sk|\.pdf\b|\.epub\b|\.zip\b|当前微信版本不支持展示该内容/i.test(text)
    || /围绕\s+[^，。]{1,24}\s+提供连续信息/.test(text);
}

function coreTextFromQuote(value) {
  const text = clean(value)
    .replace(/@所有人/g, "")
    .replace(/^(今日思考|我的理解是|我对此的理解是|简单说就是)[:：]\s*/g, "")
    .trim();
  if (!text || isBadCardText(text)) return "";
  const rules = isModelTreeProfile ? [
    [/模型树是一个有清晰路径的积累游戏/, "把模型树看成有清晰路径的积累游戏，提醒行动可以慢但不能断。"],
    [/终身记录.*复利|成长.*复利/, "把成长放进终身记录，强调长期积累带来的复利。"],
    [/进度条|进度可视化|让AI帮我实现/, "用 AI 做阅读进度工具，按提需求、体验、修问题的方式迭代。"],
    [/定位地图|大致方向.*犯错.*纠正/, "用“定位地图”解释成长路径：先有方向，再在调整中找到位置。"],
    [/解决自身问题.*建立|自身问题需求出发/, "把模型树理解为从自身问题出发建立的学习系统。"],
    [/教育是复杂系统/, "把教育理解为复杂系统，提醒长期支持比短期判断更重要。"],
    [/模型树链接.*学期|学生群/, "设想把模型树按学期发送到学生群，做成持续复盘的学习单元。"],
    [/完整性.*行动机制/, "用完整性模型看行动机制，提醒每次行动都要形成闭环。"],
    [/可以慢.*不能断/, "提醒行动可以慢但不能断，持续推进比一时速度更重要。"]
  ] : [];
  for (const [pattern, summary] of rules) {
    if (pattern.test(text)) return summary;
  }
  const sentence = text.split(/[。！？!?；;]/).map(clean).filter(Boolean)[0] || text;
  return short(/[。！？!?]$/.test(sentence) ? sentence : `${sentence}。`, 52);
}

function safeCardSummary(person) {
  const description = clean(person.description);
  if (description && !isBadCardText(description)) return description;
  return coreTextFromQuote(person.quote) || "补充具体观点，帮助讨论沉淀为可复盘材料。";
}

function safeCardQuote(person, summary) {
  const quote = clean(person.quote)
    .replace(/@所有人/g, "")
    .replace(/^(今日思考|我的理解是|我对此的理解是|简单说就是)[:：]\s*/g, "")
    .trim();
  if (!quote || isBadCardText(quote)) return summary;
  return quote;
}

function personCard(person, index) {
  if (!person) return "";
  const color = palette[index % palette.length];
  const fullSummary = safeCardSummary(person);
  const quote = short(safeCardQuote(person, fullSummary), 44);
  const summary = short(fullSummary, 54);
  const isHero = Number(person.rank) === 1;
  const heroRibbon = isHero ? `<div class="hero-ribbon">${periodScope}主贡献者</div>` : "";
  return `<article class="person-card rank-${person.rank}" style="--type:${esc(color)}">
    <div class="card-visual">
      ${portrait(person, "card-bg")}
    </div>
    ${heroRibbon}
    <div class="rank-badge">${person.rank}</div>
    <div class="card-copy">
      <div class="name-line">
        <h2>${esc(person.name)}</h2>
        <span>${person.count} 条（${person.percent}%）</span>
      </div>
      <div class="dash"></div>
      <div class="type-pill">${esc(roleLabel(person))}</div>
      <p class="summary">${esc(summary)}</p>
      <blockquote><span>“</span>${esc(quote)}</blockquote>
    </div>
  </article>`;
}

const cards = [...people.map(personCard)];

const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(data.groupName)} · SBTI 成员画像</title>
<style>
:root {
  color-scheme: light;
  --paper: #fbedd2;
  --paper-light: #fff8e7;
  --ink: #22160f;
  --soft-ink: #6f5b49;
  --muted: #786b5d;
  --line: #eccb97;
  --orange: #e84b18;
  --gold: #f0a11f;
  --blue: #2f80d4;
  --green: #2e9368;
  --purple: #8054bc;
}
* { box-sizing: border-box; }
html, body {
  width: ${width}px;
  height: ${height}px;
  margin: 0;
  overflow: hidden;
}
body {
  width: ${width}px;
  height: ${height}px;
  background: var(--paper);
  color: var(--ink);
  font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", Arial, sans-serif;
  letter-spacing: 0;
}
.poster {
  position: relative;
  width: ${width}px;
  height: ${height}px;
  padding: 30px 56px 24px;
  background:
    radial-gradient(circle at 12% 8%, rgba(255,255,255,.8), transparent 18%),
    radial-gradient(circle at 85% 10%, rgba(255,212,92,.22), transparent 20%),
    linear-gradient(90deg, rgba(143,96,40,.08) 1px, transparent 1px),
    linear-gradient(0deg, rgba(143,96,40,.06) 1px, transparent 1px),
    var(--paper);
  background-size: auto, auto, 46px 46px, 46px 46px, auto;
}
.poster::before,
.poster::after {
  content: "";
  position: absolute;
  border: 2px solid rgba(232, 75, 24, .22);
  border-radius: 999px;
  pointer-events: none;
}
.poster::before {
  display: none;
  width: 280px;
  height: 280px;
  right: 66px;
  top: 52px;
  background:
    radial-gradient(circle at 50% 50%, rgba(240,161,31,.16) 0 34%, transparent 35%),
    repeating-conic-gradient(from 8deg, rgba(232,75,24,.16) 0 8deg, transparent 8deg 18deg);
  opacity: .7;
}
.poster::after {
  width: 220px;
  height: 220px;
  left: 18px;
  bottom: 20px;
  border-color: rgba(47,128,212,.12);
}
.header {
  position: relative;
  z-index: 1;
  display: grid;
  grid-template-columns: 1fr;
  align-items: start;
  gap: 0;
  min-height: 112px;
  padding: 0 0 6px;
}
.headline {
  min-width: 0;
}
.sparkle {
  display: inline-block;
  color: var(--gold);
  font-size: 42px;
  transform: translateY(-8px);
}
h1 {
  display: inline;
  margin: 0 8px;
  font-size: ${titleSize}px;
  line-height: 1;
  font-weight: 950;
  letter-spacing: 0;
}
.accent-title {
  color: var(--orange);
}
.meta-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 14px;
  color: #3b3027;
  font-size: 26px;
  font-weight: 700;
}
.meta-item {
  display: inline-flex;
  align-items: center;
  gap: 9px;
}
.meta-icon {
  width: 28px;
  height: 28px;
  display: inline-grid;
  place-items: center;
  border: 2px solid var(--gold);
  border-radius: 7px;
  color: var(--orange);
  font-size: 17px;
  font-weight: 950;
}
.meta-sep {
  color: #a88b66;
}
.header-note {
  text-align: right;
  color: #4f3f31;
  font-size: 20px;
  line-height: 1.4;
  white-space: nowrap;
}
.header-kicker {
  display: inline-block;
  margin-top: 4px;
  padding: 10px 14px;
  border: 2px solid rgba(232, 75, 24, .26);
  border-radius: 8px;
  background: rgba(255, 250, 239, .72);
  color: var(--orange);
  font-size: 20px;
  font-weight: 950;
}
.laurel {
  position: relative;
  width: 118px;
  height: 92px;
  margin: 18px 10px 0 auto;
  opacity: .38;
}
.laurel::before,
.laurel::after {
  content: "";
  position: absolute;
  top: 6px;
  width: 46px;
  height: 78px;
  border: 8px solid #d69b54;
  border-top-color: transparent;
  border-bottom-color: transparent;
  border-radius: 50%;
}
.laurel::before {
  left: 10px;
  transform: rotate(-24deg);
}
.laurel::after {
  right: 10px;
  transform: rotate(24deg);
}
.laurel span {
  position: absolute;
  inset: 24px 0 auto;
  text-align: center;
  color: #d69b54;
  font-size: 34px;
  font-weight: 950;
}
.insight-strip {
  position: relative;
  z-index: 2;
  min-height: 82px;
  margin: 0 0 30px;
  padding: 14px 22px 14px 24px;
  display: grid;
  grid-template-columns: 144px minmax(0, 1fr) auto;
  align-items: center;
  gap: 20px;
  border: 2px solid #e5bf84;
  border-radius: 8px;
  background:
    linear-gradient(90deg, rgba(255,250,239,.95), rgba(255,246,224,.92) 62%, rgba(255,232,190,.9)),
    #fff6e4;
  color: #2f261f;
  box-shadow: 0 8px 0 rgba(137, 94, 42, .12);
}
.insight-label {
  color: var(--orange);
  font-size: 26px;
  font-weight: 950;
}
.insight-text {
  min-width: 0;
  font-size: 25px;
  line-height: 1.32;
  font-weight: 850;
}
.insight-keywords {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
  max-width: 470px;
}
.insight-keywords span {
  padding: 7px 11px;
  border: 2px solid currentColor;
  border-radius: 8px;
  background: rgba(255, 255, 255, .48);
  color: var(--chip);
  font-size: 18px;
  font-weight: 950;
  line-height: 1;
}
.card-grid {
  position: relative;
  z-index: 1;
  display: grid;
  grid-template-columns: repeat(10, 1fr);
  grid-auto-rows: 480px;
  gap: 16px;
  margin-top: 0;
}
.person-card {
  position: relative;
  grid-column: span 2;
  overflow: hidden;
  display: block;
  border: 2px solid #efd2a4;
  border-radius: 8px;
  background:
    linear-gradient(135deg, color-mix(in srgb, var(--type) 18%, #fffaf0), #fff7e7 58%, color-mix(in srgb, var(--type) 14%, #f8dcae)),
    var(--paper-light);
  box-shadow: 0 8px 0 rgba(137, 94, 42, .12);
}
.person-card.rank-1 {
  z-index: 3;
  transform: scale(1.025);
  transform-origin: center;
  border-width: 3px;
  border-color: color-mix(in srgb, var(--type) 52%, #f1c27a);
  box-shadow:
    0 10px 0 rgba(137, 94, 42, .16),
    0 0 0 5px rgba(255, 249, 233, .72),
    0 22px 36px rgba(82, 48, 18, .2);
}
.card-grid.count-9 .person-card:nth-child(6) { grid-column: 2 / span 2; }
.card-grid.count-8 .person-card:nth-child(6) { grid-column: 3 / span 2; }
.card-grid.count-7 .person-card:nth-child(6) { grid-column: 4 / span 2; }
.card-grid.count-6 .person-card:nth-child(6) { grid-column: 5 / span 2; }
.person-card::before {
  content: "";
  position: absolute;
  z-index: 1;
  inset: 0;
  background:
    linear-gradient(180deg, rgba(255, 250, 239, .04) 0%, rgba(255, 250, 239, 0) 42%, rgba(51, 31, 15, .2) 100%);
  pointer-events: none;
}
.person-card::after {
  content: "";
  position: absolute;
  z-index: 4;
  inset: auto 0 0;
  height: 3px;
  background: linear-gradient(90deg, transparent, var(--type), transparent);
  opacity: .35;
}
.rank-badge {
  position: absolute;
  z-index: 5;
  left: 14px;
  top: 14px;
  width: 58px;
  height: 58px;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: var(--type);
  color: #fffaf0;
  font-size: 38px;
  font-weight: 950;
  line-height: 1;
  box-shadow: 0 5px 0 rgba(72, 40, 14, .18);
}
.rank-1 .rank-badge {
  width: 72px;
  height: 72px;
  font-size: 48px;
  box-shadow: 0 7px 0 rgba(72, 40, 14, .2);
}
.hero-ribbon {
  position: absolute;
  z-index: 5;
  top: 18px;
  right: 18px;
  padding: 8px 12px;
  border: 2px solid rgba(255, 250, 239, .72);
  border-radius: 8px;
  background: color-mix(in srgb, var(--type) 86%, #f5a43c);
  color: #fffaf0;
  font-size: 18px;
  font-weight: 950;
  line-height: 1;
  box-shadow: 0 5px 0 rgba(72, 40, 14, .18);
}
.card-visual {
  position: absolute;
  z-index: 0;
  inset: 0;
  overflow: hidden;
  background:
    linear-gradient(135deg, color-mix(in srgb, var(--type) 12%, #fffaf0), #fff7e7 58%, color-mix(in srgb, var(--type) 10%, #f8dcae));
}
.portrait.card-bg {
  width: 100%;
  height: 100%;
  border: 0;
  border-radius: 0;
  background: color-mix(in srgb, var(--type) 9%, #fffaf0);
  box-shadow: none;
  overflow: hidden;
}
.portrait.card-bg img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: center;
}
.portrait.card-bg.fit-contain img {
  padding: 24px;
  object-fit: contain;
  background:
    radial-gradient(circle at 22% 18%, rgba(255,255,255,.76), transparent 30%),
    color-mix(in srgb, var(--type) 6%, #fffaf0);
}
.identity.card-bg {
  display: grid;
  place-items: center;
}
.image-stage {
  position: relative;
  height: 222px;
  margin: 9px 9px 0;
  padding: 0;
  overflow: hidden;
  border-radius: 6px 6px 0 0;
  background:
    linear-gradient(135deg, color-mix(in srgb, var(--type) 12%, #fffaf0), #fff7e7 58%, color-mix(in srgb, var(--type) 10%, #f8dcae));
}
.portrait.card {
  width: 100%;
  height: 100%;
  border: 0;
  border-radius: 0;
  background: color-mix(in srgb, var(--type) 7%, #fffaf0);
  box-shadow: none;
  overflow: hidden;
}
.portrait.card img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: center;
}
.identity.card {
  display: grid;
  place-items: center;
}
.stage-deco {
  position: absolute;
  z-index: 3;
  color: var(--type);
  pointer-events: none;
}
.deco-a::before {
  content: "✦";
  position: absolute;
  right: 28px;
  top: 28px;
  font-size: 28px;
}
.deco-b::before {
  content: "?";
  position: absolute;
  right: 24px;
  bottom: 22px;
  width: 42px;
  height: 42px;
  display: grid;
  place-items: center;
  border: 2px solid currentColor;
  border-radius: 50%;
  background: rgba(255,255,255,.72);
  font-size: 25px;
  font-weight: 950;
}
.card-copy {
  position: absolute;
  z-index: 3;
  left: 16px;
  right: 16px;
  bottom: 14px;
  min-height: 206px;
  display: flex;
  flex-direction: column;
  padding: 14px 18px 12px;
  border: 1px solid rgba(235, 199, 144, .82);
  border-radius: 8px;
  background:
    linear-gradient(180deg, rgba(255, 250, 239, .9), rgba(255, 246, 229, .78));
  box-shadow: 0 10px 22px rgba(96, 77, 61, .14);
  backdrop-filter: blur(7px) saturate(1.05);
}
.rank-1 .card-copy {
  left: 18px;
  right: 18px;
  bottom: 16px;
  min-height: 220px;
  padding: 16px 20px 14px;
  background:
    linear-gradient(180deg, rgba(255, 250, 239, .94), rgba(255, 246, 229, .82));
  border-color: color-mix(in srgb, var(--type) 32%, #efc894);
}
.name-line {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: baseline;
  gap: 10px;
}
.name-line h2 {
  min-width: 0;
  margin: 0;
  font-size: 30px;
  line-height: 1.1;
  font-weight: 950;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.rank-1 .name-line h2 {
  font-size: 34px;
}
.rank-1 .name-line span {
  font-size: 17px;
}
.name-line span {
  color: #3a3028;
  font-size: 16px;
  font-weight: 700;
  white-space: nowrap;
}
.dash {
  height: 1px;
  margin: 7px 0 7px;
  border-top: 2px dashed #efc894;
}
.type-pill {
  display: inline-block;
  align-self: flex-start;
  max-width: 100%;
  padding: 5px 12px;
  border-radius: 8px;
  background: var(--type);
  color: #fffdf8;
  font-size: 17px;
  font-weight: 900;
  line-height: 1.1;
}
.summary {
  height: 48px;
  margin: 8px 0 5px;
  color: #2f2822;
  font-size: 18px;
  line-height: 1.28;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
blockquote {
  min-height: 42px;
  margin: auto 0 0;
  padding-top: 7px;
  border-top: 1px solid color-mix(in srgb, var(--type) 28%, #efc894);
  color: var(--type);
  font-size: 17px;
  font-weight: 900;
  line-height: 1.24;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow-wrap: anywhere;
}
blockquote span {
  margin-right: 4px;
  font-size: 30px;
  line-height: 0;
}
.mark-svg { width: 72%; height: 72%; overflow: visible; }
.mark-svg .line,
.mark-svg .ghost {
  fill: none;
  stroke: var(--type);
  stroke-width: 6;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.mark-svg .thin { stroke-width: 3; opacity: .7; }
.mark-svg .stroke {
  fill: none;
  stroke: var(--type);
  stroke-width: 7;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.mark-svg .fill { fill: var(--type); }
.mark-svg .soft { opacity: .75; }
.mark-text {
  fill: var(--type);
  font-family: "Microsoft YaHei", "PingFang SC", Arial, sans-serif;
  font-weight: 950;
  text-anchor: middle;
  dominant-baseline: middle;
}
.mark-text.small { font-size: 25px; }
.mark-text.corner { font-size: 12px; }
.mark-text.invert { fill: #fffaf0; font-size: 26px; }
.summary-card {
  padding: 42px 34px;
  border-color: #eec88d;
  background:
    radial-gradient(circle at 80% 20%, rgba(240,161,31,.18), transparent 22%),
    linear-gradient(145deg, #fff8e7, #f9e7c5);
}
.summary-title {
  color: var(--orange);
  font-size: 42px;
  font-weight: 950;
}
.summary-card p {
  margin: 18px 0 24px;
  color: #3b3027;
  font-size: 23px;
  line-height: 1.45;
}
.summary-keywords {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.summary-keywords span {
  padding: 8px 12px;
  border: 2px solid color-mix(in srgb, var(--type) 68%, #ffffff);
  border-radius: 8px;
  background: rgba(255,255,255,.7);
  color: var(--type);
  font-size: 20px;
  font-weight: 900;
}
footer {
  position: absolute;
  z-index: 2;
  left: 56px;
  right: 56px;
  bottom: 34px;
  min-height: 124px;
  display: grid;
  grid-template-columns: 260px 1fr 260px;
  align-items: center;
  gap: 26px;
  color: #604d3d;
}
.footer-line {
  position: absolute;
  left: 284px;
  right: 284px;
  bottom: 78px;
  height: 2px;
  border-top: 2px dashed #e4ba7f;
}
.footer-slogan {
  position: absolute;
  left: 284px;
  right: 284px;
  bottom: 18px;
  z-index: 20;
  text-align: center;
  color: #5a402e;
  font-size: 34px;
  line-height: 1.16;
  font-weight: 900;
  letter-spacing: 0;
  text-shadow: 0 2px 0 rgba(255,255,255,.7);
}
.desk-deco {
  position: absolute;
  z-index: 20;
  left: 0;
  bottom: 14px;
  display: flex;
  align-items: end;
  gap: 14px;
}
.desk-deco.right {
  left: auto;
  right: 0;
  justify-content: end;
}
.book-stack {
  width: 105px;
  height: 66px;
  position: relative;
}
.book-stack::before,
.book-stack::after,
.book {
  content: "";
  position: absolute;
  left: 0;
  width: 104px;
  height: 18px;
  border: 2px solid #8f6a44;
  border-radius: 6px;
  background: #9fd2ca;
  box-shadow: 4px 4px 0 rgba(96,77,61,.14);
}
.book-stack::before { bottom: 0; background: #87bfc2; }
.book-stack::after { bottom: 22px; left: 10px; background: #f2d98f; }
.book { bottom: 44px; left: 4px; background: #b7cbe9; }
.cup {
  width: 60px;
  height: 52px;
  border: 3px solid #8f6a44;
  border-radius: 0 0 20px 20px;
  background: #fff8e7;
  position: relative;
}
.cup::before {
  content: "";
  position: absolute;
  left: 9px;
  right: 9px;
  top: 8px;
  height: 10px;
  border-radius: 50%;
  background: #8a5631;
}
.cup::after {
  content: "";
  position: absolute;
  right: -18px;
  top: 14px;
  width: 18px;
  height: 20px;
  border: 3px solid #8f6a44;
  border-left: 0;
  border-radius: 0 12px 12px 0;
}
.notebook {
  width: 118px;
  height: 70px;
  border: 3px solid #8f6a44;
  border-radius: 8px;
  background: repeating-linear-gradient(0deg, #fffaf0 0 13px, #efd4a9 14px 15px);
  transform: rotate(-4deg);
  box-shadow: 4px 4px 0 rgba(96,77,61,.14);
}
.plant {
  position: relative;
  width: 70px;
  height: 82px;
}
.plant::after {
  content: "";
  position: absolute;
  bottom: 0;
  left: 16px;
  width: 40px;
  height: 34px;
  border: 3px solid #8f6a44;
  border-radius: 0 0 12px 12px;
  background: #c88446;
}
.leaf {
  position: absolute;
  bottom: 28px;
  left: 32px;
  width: 16px;
  height: 42px;
  border-radius: 100% 0;
  background: #469c61;
  transform-origin: bottom;
}
.leaf:nth-child(1) { transform: rotate(-46deg); }
.leaf:nth-child(2) { transform: rotate(-18deg); height: 54px; }
.leaf:nth-child(3) { transform: rotate(20deg); height: 50px; }
.leaf:nth-child(4) { transform: rotate(48deg); height: 40px; }
</style>
</head>
<body>
<main class="poster">
  <header class="header">
    <div class="headline">
      <span class="sparkle">✧</span>
      <h1>${esc(data.groupName)} · <span class="accent-title">${esc(rankingLabel)} 人物贡献榜</span></h1>
      <span class="sparkle">✧</span>
      <div class="meta-line">
        <span class="meta-item"><i class="meta-icon">聊</i>共 ${totalMessages} 条有效消息</span>
        <span class="meta-sep">|</span>
        <span class="meta-item"><i class="meta-icon">日</i>${esc(dateText)}</span>
        <span class="meta-sep">|</span>
        <span>主题：${esc(topicLine)}</span>
      </div>
    </div>
  </header>
  <section class="insight-strip">
    <div class="insight-label">${esc(observationLabel)}</div>
    <div class="insight-text">${esc(observationLine)}</div>
    <div class="insight-keywords">
      ${meaningfulKeywordItems.map((item, index) => `<span style="--chip:${esc(palette[index % palette.length])}">${esc(item.term)}</span>`).join("")}
    </div>
  </section>
  <section class="${esc(cardGridClass)}">
    ${cards.join("\n")}
  </section>
  <footer>
    <div class="desk-deco">
      <div class="book-stack"><span class="book"></span></div>
      <div class="cup"></div>
    </div>
    <div>
      <div class="footer-line"></div>
      <div class="footer-slogan">♡ ${esc(closingLine)} ♡</div>
    </div>
    <div class="desk-deco right">
      <div class="notebook"></div>
      <div class="plant"><span class="leaf"></span><span class="leaf"></span><span class="leaf"></span><span class="leaf"></span></div>
    </div>
  </footer>
</main>
</body>
</html>`;

fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, html, "utf8");

let screenshot = { ok: false, reason: "未请求 PNG 截图。" };
if (png) {
  screenshot = renderPng(out, png, width, height);
  if (!screenshot.ok) screenshot = renderBasicPng(personaPath, png, width, height, screenshot);
}

const ok = !png || screenshot.ok;
console.log(JSON.stringify({ ok, html: out, png: screenshot.ok ? png : "", outputMode, avatarCheck, screenshot }, null, 2));
if (!ok) process.exit(1);
