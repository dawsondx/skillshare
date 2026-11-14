#!/usr/bin/env bun
// Direct CDP-based screenshot, bypassing Playwright's pipe transport issues on Windows.
// Uses chrome --remote-debugging-port, then runs Page.captureScreenshot.

import { spawn } from 'child_process';
import { resolve, basename, extname } from 'path';
import { existsSync } from 'fs';

const args = process.argv.slice(2);
if (args.length < 1) {
  console.error('Usage: bun _shoot.js <input.html> [output.png] [width] [height]');
  process.exit(1);
}

const inputHtml = args[0];
const stem = basename(inputHtml, extname(inputHtml));
const outputPng = args[1] && !args[1].startsWith('--') && isNaN(Number(args[1])) ? args[1] : `D:/shoot-${stem}.png`;
const widthArg = (args[1] === outputPng) ? args[2] : args[1];
const heightArg = (args[1] === outputPng) ? args[3] : args[2];
const w = parseInt(widthArg, 10) || 1080;
const h = parseInt(heightArg, 10) || 1080;

const inputPath = resolve(inputHtml);
if (!existsSync(inputPath)) {
  console.error(`Input file not found: ${inputPath}`);
  process.exit(1);
}
const outputPath = resolve(outputPng);

const CHROME = 'C:\\Users\\dawso\\AppData\\Local\\ms-playwright\\chromium-1223\\chrome-win64\\chrome.exe';
if (!existsSync(CHROME)) {
  console.error(`Chromium not found at ${CHROME}`);
  process.exit(1);
}

const PORT = 9333 + Math.floor(Math.random() * 200);
const URL_FILE = `file:///${inputPath.replace(/\\/g, '/')}`;

const chromeArgs = [
  '--headless=new',
  '--no-sandbox',
  '--disable-dev-shm-usage',
  '--disable-gpu',
  '--hide-scrollbars',
  `--remote-debugging-port=${PORT}`,
  `--window-size=${w},${h}`,
  `--user-data-dir=C:\\Users\\dawso\\AppData\\Local\\Temp\\chrome-shoot-${Date.now()}`,
];

console.log(`[shoot] launching chrome on port ${PORT}`);
const chrome = spawn(CHROME, chromeArgs, { stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
let stderrBuf = '';
chrome.stderr.on('data', d => stderrBuf += d.toString());

async function getWsUrl(port, retries = 60) {
  for (let i = 0; i < retries; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${port}/json/version`);
      if (r.ok) {
        const j = await r.json();
        return j.webSocketDebuggerUrl;
      }
    } catch {}
    await new Promise(r => setTimeout(r, 500));
  }
  throw new Error('Chrome debugger never came up. stderr=' + stderrBuf.slice(0, 800));
}

const wsUrl = await getWsUrl(PORT);
console.log(`[shoot] ws connected`);

const ws = new WebSocket(wsUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });

let id = 0;
const pending = new Map();
ws.onmessage = (m) => {
  const msg = JSON.parse(m.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    if (msg.error) reject(new Error(msg.error.message));
    else resolve(msg.result);
  }
};

function send(method, params = {}, sessionId) {
  const reqId = ++id;
  return new Promise((resolve, reject) => {
    pending.set(reqId, { resolve, reject });
    const payload = { id: reqId, method, params };
    if (sessionId) payload.sessionId = sessionId;
    ws.send(JSON.stringify(payload));
  });
}

// Create a fresh page target so we don't share state with any default tab
const newTarget = await send('Target.createTarget', { url: 'about:blank' });
const targetId = newTarget.targetId;
const session = await send('Target.attachToTarget', { targetId, flatten: true });
const sessionId = session.sessionId;

await send('Page.enable', {}, sessionId);
await send('Emulation.setDeviceMetricsOverride', {
  width: w, height: h, deviceScaleFactor: 2, mobile: false,
}, sessionId);
await send('Page.navigate', { url: URL_FILE }, sessionId);
await new Promise(r => setTimeout(r, 3500));

const shot = await send('Page.captureScreenshot', {
  format: 'png',
  clip: { x: 0, y: 0, width: w, height: h, scale: 1 },
}, sessionId);

const buf = Buffer.from(shot.data, 'base64');
await Bun.write(outputPath, buf);
console.log(`OK: ${outputPath} (${w*2}x${h*2} @2x) — ${(buf.length / 1024).toFixed(1)} KB`);

ws.close();
chrome.kill();
await new Promise(r => setTimeout(r, 300));
process.exit(0);