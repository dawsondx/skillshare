// Resize PNGs for verification (Read tool requires <2000px)
import { spawn } from 'child_process';
import { existsSync } from 'fs';

const src = process.argv[2];
const dst = process.argv[3];
if (!src || !dst) { console.error('usage: bun _resize.js <src.png> <dst.png>'); process.exit(1); }

// Try sharp via node_modules, fallback to chrome headless
const sharp = await import('sharp').catch(() => null);
if (sharp) {
  await sharp.default(src).resize({ width: 1080 }).toFile(dst);
  console.log('OK:', dst);
  process.exit(0);
}

// Fallback: launch chrome to render the image scaled
// Use data URL via fetch won't work easily. Instead: use chrome --screenshot
console.log('sharp not available, trying chrome fallback');
const CHROME = 'C:\\Users\\dawso\\AppData\\Local\\ms-playwright\\chromium-1223\\chrome-win64\\chrome.exe';
const PORT = 9500 + Math.floor(Math.random() * 200);
const child = spawn(CHROME, [
  '--headless=new',
  '--no-sandbox',
  '--disable-dev-shm-usage',
  '--disable-gpu',
  `--remote-debugging-port=${PORT}`,
  '--user-data-dir=C:\\Users\\dawso\\AppData\\Local\\Temp\\chrome-resize-' + Date.now(),
], { stdio: ['ignore','pipe','pipe'], windowsHide: true });

async function getWs() {
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (r.ok) return (await r.json()).webSocketDebuggerUrl;
    } catch {}
    await new Promise(r => setTimeout(r, 500));
  }
  throw new Error('chrome did not start');
}
const wsUrl = await getWs();
const ws = new WebSocket(wsUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
let id = 0;
const pending = new Map();
ws.onmessage = (m) => {
  const msg = JSON.parse(m.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    if (msg.error) reject(new Error(msg.error.message)); else resolve(msg.result);
  }
};
function send(method, params = {}, sessionId) {
  const reqId = ++id;
  return new Promise((resolve, reject) => {
    pending.set(reqId, { resolve, reject });
    const p = { id: reqId, method, params };
    if (sessionId) p.sessionId = sessionId;
    ws.send(JSON.stringify(p));
  });
}

const t = await send('Target.createTarget', { url: 'about:blank' });
const s = await send('Target.attachToTarget', { targetId: t.targetId, flatten: true });
const sid = s.sessionId;

const dataUrl = 'data:text/html;charset=utf-8,' + encodeURIComponent(`
<!DOCTYPE html><html><head><style>
body{margin:0;background:#222;display:flex;justify-content:center;align-items:center;min-height:100vh}
img{max-width:900px;max-height:1200px;display:block;box-shadow:0 8px 32px rgba(0,0,0,.5)}
</style></head><body><img src="file:///${src.replace(/\\/g,'/')}"/></body></html>
`);

await send('Page.enable', {}, sid);
await send('Emulation.setDeviceMetricsOverride', { width: 960, height: 1280, deviceScaleFactor: 1, mobile: false }, sid);
await send('Page.navigate', { url: dataUrl }, sid);
await new Promise(r => setTimeout(r, 3000));
const shot = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false }, sid);
const buf = Buffer.from(shot.data, 'base64');
await Bun.write(dst, buf);
console.log('OK:', dst, buf.length, 'bytes');
ws.close();
child.kill();
process.exit(0);