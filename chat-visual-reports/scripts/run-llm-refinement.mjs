#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { buildLlmRefinementPack } from "./build-llm-refinement-pack.mjs";
import { applyLlmRefinement } from "./apply-llm-refinement.mjs";

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function boolArg(name, fallback = false) {
  const value = String(arg(name, fallback ? "true" : "false")).toLowerCase();
  return ["1", "true", "yes", "y"].includes(value);
}

function readJson(file, fallback = null) {
  if (!file || !fs.existsSync(file)) return fallback;
  return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function writeText(file, text) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, text, "utf8");
}

function writeJson(file, data) {
  writeText(file, `${JSON.stringify(data, null, 2)}\n`);
}

function fail(message, details = {}) {
  const error = new Error(message);
  error.details = details;
  throw error;
}

function nodeScript(scriptName, args) {
  const scriptPath = path.join(SCRIPT_DIR, scriptName);
  const child = spawnSync(process.execPath, [scriptPath, ...args], {
    cwd: process.cwd(),
    encoding: "utf8",
    maxBuffer: 1024 * 1024 * 20
  });
  const stdout = child.stdout || "";
  const stderr = child.stderr || "";
  if (child.error || child.status !== 0) {
    let parsed = null;
    try {
      parsed = JSON.parse((stderr || stdout).trim());
    } catch {
      parsed = null;
    }
    fail(`${scriptName} 执行失败`, {
      status: child.status,
      signal: child.signal || "",
      error: child.error ? child.error.message : "",
      stdout: stdout.slice(0, 4000),
      stderr: stderr.slice(0, 4000),
      parsed
    });
  }
  const text = stdout.trim() || stderr.trim();
  try {
    return JSON.parse(text);
  } catch {
    return { ok: true, raw: text };
  }
}

function detectType(runDir, requested) {
  if (requested && requested !== "auto") return requested;
  const hasCommunity = fs.existsSync(path.join(runDir, "community-report-data.json"));
  const hasSbti = fs.existsSync(path.join(runDir, "persona-data.json"));
  if (hasCommunity && !hasSbti) return "community";
  if (hasSbti && !hasCommunity) return "sbti";
  if (hasCommunity) return "community";
  if (hasSbti) return "sbti";
  fail("无法识别运行目录类型：缺少 community-report-data.json 或 persona-data.json。");
}

function reviewArtifactsReady(runDir, type) {
  if (type === "sbti") {
    return fs.existsSync(path.join(runDir, "html", "poster.html")) && fs.existsSync(path.join(runDir, "poster.png"));
  }

  const data = readJson(path.join(runDir, "community-report-data.json"), {});
  const reportType = data.reportType || "community-weekly";
  const stem = reportType === "community-monthly"
    ? "community-monthly"
    : reportType === "community-daily"
      ? "community-daily"
      : "community-weekly";
  const candidates = [
    [path.join(runDir, `${stem}.html`), path.join(runDir, `${stem}.png`)],
    [path.join(runDir, "html", `${stem}.html`), path.join(runDir, `${stem}.png`)],
    [path.join(runDir, "html", `${stem}.html`), path.join(runDir, "html", `${stem}.png`)]
  ];
  return candidates.some(([html, png]) => fs.existsSync(html) && fs.existsSync(png));
}

function runReview(runDir, type, mode, minScore) {
  if (mode === "never") return { status: "skipped", reason: "--review never" };
  const ready = reviewArtifactsReady(runDir, type);
  if (!ready && mode === "auto") {
    return {
      status: "pending-render",
      reason: "LLM 精修已应用，但 HTML/PNG 尚未生成；请渲染后运行对应 review-*。"
    };
  }
  if (!ready && mode === "always") {
    fail("无法运行 review：HTML/PNG 尚未生成。请先渲染，或使用 --review auto/never。");
  }
  const script = type === "community" ? "review-community-report.mjs" : "review-sbti-poster.mjs";
  try {
    return {
      status: "completed",
      result: nodeScript(script, ["--run-dir", runDir, "--min-score", String(minScore)])
    };
  } catch (error) {
    if (mode === "auto" && /EPERM|EACCES/.test(`${error.details?.error || ""} ${error.message}`)) {
      return {
        status: "pending-manual-review",
        reason: "当前环境不允许脚本内部启动 review 子进程；请手动运行对应 review-* 命令。",
        details: error.details || {}
      };
    }
    throw error;
  }
}

function writeRunManifest(outDir, data) {
  const file = path.join(outDir, "llm-refinement-run.json");
  writeJson(file, data);
  return file;
}

const runDirArg = arg("run-dir");
if (!runDirArg) {
  console.error("用法：node run-llm-refinement.mjs --run-dir chat-visual-reports/kaopu-weekly-0301-0307 --type auto|community|sbti --llm-mode off|manual|auto [--response response.json] [--review auto|always|never]");
  process.exit(2);
}

try {
  const runDir = path.resolve(runDirArg);
  const type = detectType(runDir, arg("type", "auto"));
  const llmMode = arg("llm-mode", "manual");
  const reviewMode = arg("review", "auto");
  const minScore = Number(arg("min-score", "10"));
  const dryRun = boolArg("dry-run", false);
  const outDir = path.resolve(arg("out-dir", path.join(runDir, "llm-review")));

  if (!["off", "manual", "auto"].includes(llmMode)) fail("--llm-mode 只能是 off、manual 或 auto。");
  if (!["auto", "always", "never"].includes(reviewMode)) fail("--review 只能是 auto、always 或 never。");

  if (llmMode === "auto") {
    fail("自动外部 LLM 调用尚未启用：证据包包含群聊内容，自动发送到模型服务前需要用户明确确认外发目标和 API 配置。当前可用 --llm-mode manual。");
  }

  if (llmMode === "off") {
    const manifestPath = writeRunManifest(outDir, {
      ok: true,
      type,
      llmMode,
      status: "skipped",
      generatedAt: new Date().toISOString(),
      message: "LLM 精修已显式关闭。"
    });
    console.log(JSON.stringify({ ok: true, type, llmMode, status: "skipped", manifestPath }, null, 2));
    process.exit(0);
  }

  const packResult = buildLlmRefinementPack({
    runDir,
    requestedType: type,
    outDir
  });

  const responseArg = arg("response", arg("input", ""));
  const responsePath = responseArg ? path.resolve(responseArg) : "";
  if (!responsePath) {
    const suggestedResponsePath = path.join(outDir, "response.json");
    const manifestPath = writeRunManifest(outDir, {
      ok: true,
      type,
      llmMode,
      status: "waiting-for-response",
      generatedAt: new Date().toISOString(),
      pack: packResult,
      nextStep: `把 ${packResult.promptPath} 交给 LLM，保存严格 JSON 为 ${suggestedResponsePath}，再运行本脚本并追加 --response ${suggestedResponsePath}`
    });
    console.log(JSON.stringify({
      ok: true,
      type,
      llmMode,
      status: "waiting-for-response",
      promptPath: packResult.promptPath,
      packPath: packResult.jsonPath,
      responsePath: suggestedResponsePath,
      manifestPath
    }, null, 2));
    process.exit(0);
  }

  if (!fs.existsSync(responsePath)) fail("LLM 严格 JSON 响应文件不存在。", { responsePath });

  const applyResult = applyLlmRefinement({
    runDir,
    inputPath: responsePath,
    requestedType: type,
    dryRun
  });
  const review = dryRun ? { status: "skipped", reason: "--dry-run true" } : runReview(runDir, type, reviewMode, minScore);

  const manifestPath = writeRunManifest(outDir, {
    ok: true,
    type,
    llmMode,
    status: "completed",
    generatedAt: new Date().toISOString(),
    pack: packResult,
    responsePath,
    apply: applyResult,
    review,
    dryRun
  });

  console.log(JSON.stringify({
    ok: true,
    type,
    llmMode,
    responsePath,
    apply: applyResult,
    review,
    manifestPath
  }, null, 2));
} catch (error) {
  const runDir = runDirArg ? path.resolve(runDirArg) : process.cwd();
  const outDir = path.resolve(arg("out-dir", path.join(runDir, "llm-review")));
  let manifestPath = "";
  try {
    manifestPath = writeRunManifest(outDir, {
      ok: false,
      generatedAt: new Date().toISOString(),
      reason: error.message,
      details: error.details || {}
    });
  } catch {
    manifestPath = "";
  }
  console.error(JSON.stringify({
    ok: false,
    reason: error.message,
    details: error.details || {},
    manifestPath
  }, null, 2));
  process.exit(1);
}
