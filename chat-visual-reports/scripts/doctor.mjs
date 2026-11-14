#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";

function arg(name, fallback = "") {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function commandExists(command) {
  const result = spawnSync(process.platform === "win32" ? "where" : "which", [command], { encoding: "utf8" });
  return result.status === 0;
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

function usableBrowser() {
  for (const candidate of browserCandidates()) {
    if (!candidate) continue;
    if (candidate.includes(path.sep) || /^[A-Za-z]:\\/.test(candidate)) {
      if (fs.existsSync(candidate)) return candidate;
    } else if (commandExists(candidate)) {
      return candidate;
    }
  }
  return "";
}

function commandRuns(command, args = ["--version"]) {
  try {
    const result = spawnSync(command, args, { encoding: "utf8", timeout: 12000 });
    return {
      ok: result.status === 0,
      status: result.status,
      error: result.error ? String(result.error.message || result.error) : "",
      stderr: String(result.stderr || "").slice(0, 300),
      stdout: String(result.stdout || "").slice(0, 300)
    };
  } catch (error) {
    return { ok: false, error: String(error?.message || error) };
  }
}

function usablePowerShell() {
  if (process.platform === "win32") {
    const systemPowerShell = path.join(process.env.SystemRoot || "C:\\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe");
    if (fs.existsSync(systemPowerShell)) return systemPowerShell;
    if (commandExists("powershell.exe")) return "powershell.exe";
    if (commandExists("powershell")) return "powershell";
    return "";
  }
  return commandExists("pwsh") ? "pwsh" : "";
}

function check(name, ok, detail = "") {
  return { name, ok: Boolean(ok), detail };
}

const root = path.resolve(arg("root", process.cwd()));
const reportsDir = path.join(root, "output", "chat-visual-reports");
const outputDir = path.join(root, "output");
const checks = [];

checks.push(check("Node.js 可用", /^v?(\d+)/.test(process.version), process.version));
checks.push(check("profiles/default.json 存在", fs.existsSync(path.join(root, ".codex", "skills", "chat-visual-reports", "profiles", "default.json"))));
checks.push(check("profiles/model-tree.json 存在", fs.existsSync(path.join(root, ".codex", "skills", "chat-visual-reports", "profiles", "model-tree.json"))));
const powershell = usablePowerShell();
const powershellProbe = powershell
  ? commandRuns(powershell, process.platform === "win32" ? ["-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"] : ["-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"])
  : { ok: false };
checks.push(check("PowerShell 可执行", Boolean(powershell) && powershellProbe.ok, powershellProbe.ok ? powershell : `${powershell || "未找到"} ${powershellProbe.error || powershellProbe.stderr || ""}`.trim()));
const browser = usableBrowser();
const browserProbe = browser ? commandRuns(browser, ["--version"]) : { ok: false };
checks.push(check("浏览器截图引擎可执行", Boolean(browser) && browserProbe.ok, browserProbe.ok ? browser : `${browser || "未找到 Chrome/Edge/Chromium"} ${browserProbe.error || browserProbe.stderr || ""}`.trim()));

try {
  fs.mkdirSync(reportsDir, { recursive: true });
  fs.mkdirSync(outputDir, { recursive: true });
  const probe = path.join(reportsDir, ".doctor-write-test");
  fs.writeFileSync(probe, "ok", "utf8");
  fs.unlinkSync(probe);
  checks.push(check("output/chat-visual-reports 可写", true, root));
} catch (error) {
  checks.push(check("output/chat-visual-reports 可写", false, String(error?.message || error)));
}

const ok = checks.every((item) => item.ok || item.name === "浏览器截图引擎可用");
const result = {
  ok,
  platform: process.platform,
  root,
  checks,
  note: browserProbe.ok
    ? "当前环境可走 HTML 截图 PNG 路径。"
    : "当前环境未发现浏览器，建议走生图提示词或安装 Chrome/Edge/Chromium 后再导出 PNG。"
};

console.log(JSON.stringify(result, null, 2));
process.exit(ok ? 0 : 1);
