#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function toSlug(value) {
  const ascii = String(value || "")
    .normalize("NFKD")
    .replace(/[^\w\s-]/g, "")
    .trim()
    .replace(/[\s_]+/g, "-")
    .replace(/-+/g, "-")
    .toLowerCase();
  return ascii || "chat-report";
}

const group = arg("group");
const period = arg("period");
const root = path.resolve(arg("root", process.cwd()));
const source = arg("source") || arg("input") || arg("xlsx") || arg("json");
const xlsx = arg("xlsx");
const json = arg("json");
const profile = arg("profile", "default");
const slug = toSlug(arg("slug", `${period || "period"}-${group || "group"}-sbti`));

// 如果提供了 --source 或 --xlsx 或 --json，取其所在目录作为根目录；否则用 cwd
const resolvedSource = source ? path.resolve(source) : "";
const sourceRoot = (() => {
  if (xlsx) return path.dirname(path.resolve(xlsx));
  if (json) return path.dirname(path.resolve(json));
  if (source) return path.dirname(path.resolve(source));
  return root;
})();

// 输出根目录：源文件所在目录下创建 chat-visual-reports/<slug>
const runRoot = path.join(sourceRoot, "chat-visual-reports");

if (!group || !period) {
  console.error("用法：node init-run.mjs --group \"群名\" --period YYYY-MM [--slug run-slug] [--source chat.xlsx|chat.json] [--root 项目根目录]");
  process.exit(2);
}

const runDir = path.join(runRoot, slug);
const rawDir = path.join(runDir, "raw");
const outputDir = path.join(runDir, "output");
const avatarReferenceDir = path.join(runDir, "avatar-reference");
const htmlDir = path.join(runDir, "html");
const messagesPath = path.join(rawDir, "messages.json");
const membersPath = path.join(rawDir, "members.json");
const cleanedMessagesPath = path.join(rawDir, "messages.cleaned.json");
const cleanedMembersPath = path.join(rawDir, "members.cleaned.json");
const precleanSummaryPath = path.join(rawDir, "preclean-summary.json");
const sourceExt = path.extname(resolvedSource).toLowerCase();
const sourceType = sourceExt === ".jsonl" ? "jsonl" : (sourceExt === ".json" ? "json" : "excel");

const manifest = {
  schemaVersion: "1.0.0",
  sourceType,
  group,
  period,
  profile,
  slug,
  root: sourceRoot,
  source: resolvedSource,
  xlsx: xlsx ? path.resolve(xlsx) : (sourceType === "excel" ? resolvedSource : ""),
  json: json ? path.resolve(json) : (sourceType === "json" ? resolvedSource : ""),
  jsonl: sourceType === "jsonl" ? resolvedSource : "",
  runDir,
  rawDir,
  messagesPath,
  membersPath,
  cleanedMessagesPath,
  cleanedMembersPath,
  precleanSummaryPath,
  outputDir,
  avatarReferenceDir,
  htmlDir,
  outputModes: [
    "image-model-avatar-conditioned",
    "image-model-trait-linked",
    "html-avatar-linked",
    "html-identity-badge",
    "html-emoji-decorated"
  ],
  requiredChecks: [
    "解析上传的 Excel/JSON/JSONL 并生成 raw/messages.json",
    "运行预清洗并生成 raw/messages.cleaned.json、raw/members.cleaned.json 和 raw/preclean-summary.json",
    "从过滤后的消息重新计算 Top10",
    "检查 avatar-reference/ 目录下的头像清单",
    "最终 PNG 统一复制到 output/",
    "交付前运行 validate-run.mjs"
  ],
  createdAt: new Date().toISOString()
};

for (const dir of [runDir, rawDir, outputDir, avatarReferenceDir, htmlDir]) {
  fs.mkdirSync(dir, { recursive: true });
}

const manifestPath = path.join(runDir, "chat-visual-reports-manifest.json");
fs.writeFileSync(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`, "utf8");

console.log(`已创建运行目录：${runDir}`);
console.log(`已创建清单：${manifestPath}`);
console.log("");
console.log("后续命令示例：");
if (sourceType === "json" || sourceType === "jsonl") {
  console.log(`node .codex\\skills\\chat-visual-reports\\scripts\\parse-chat-json.mjs --json "${manifest.json || manifest.jsonl || manifest.source || "聊天记录.json"}" --out-dir "${rawDir}" --group "${group}"`);
} else {
  console.log(`powershell -ExecutionPolicy Bypass -File .codex\\skills\\chat-visual-reports\\scripts\\parse-chat-excel.ps1 -Xlsx "${manifest.xlsx || manifest.source || "聊天记录.xlsx"}" -OutDir "${rawDir}" -GroupName "${group}"`);
}
console.log(`node .codex\\skills\\chat-visual-reports\\scripts\\preclean-chat-messages.mjs --messages "${messagesPath}" --members "${membersPath}" --out-messages "${cleanedMessagesPath}" --out-members "${cleanedMembersPath}" --summary "${precleanSummaryPath}" --group "${group}" --profile "${profile}"`);
console.log(`node .codex\\skills\\chat-visual-reports\\scripts\\build-chat-persona-data.mjs --messages "${cleanedMessagesPath}" --members "${cleanedMembersPath}" --out "${path.join(runDir, "persona-data.json")}" --group "${group}" --period "${period}" --profile "${profile}"`);
console.log(`node .codex\\skills\\chat-visual-reports\\scripts\\render-html-sbti-poster.mjs --persona "${path.join(runDir, "persona-data.json")}" --out "${path.join(htmlDir, "poster.html")}" --png "${path.join(runDir, "poster.png")}"`);
console.log(`powershell -ExecutionPolicy Bypass -File .codex\\skills\\chat-visual-reports\\scripts\\render-basic-png.ps1 -Persona "${path.join(runDir, "persona-data.json")}" -Out "${path.join(runDir, "poster.png")}"`);
