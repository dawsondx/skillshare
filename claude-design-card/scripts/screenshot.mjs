#!/usr/bin/env node
import { chromium } from 'playwright';
import { resolve, basename, extname } from 'path';
import { existsSync } from 'fs';

const args = process.argv.slice(2);

if (args.length === 0) {
  console.error('Usage: node screenshot.mjs <input.html> [output.png] [width] [height]');
  process.exit(1);
}

const inputHtml = args[0];
const stem = basename(inputHtml, extname(inputHtml));

// Detect: if args[1] looks like a path (non-numeric, no --prefix), it's the output
const arg1IsPath = args[1] && !args[1].startsWith('--') && isNaN(Number(args[1]));

let outputPng;
let w, h;

if (arg1IsPath) {
  outputPng = args[1];
  w = args[2] ? parseInt(args[2], 10) : 1080;
  h = args[3] ? parseInt(args[3], 10) : 1440;
} else {
  outputPng = `C:/tmp/claude-card-${stem}.png`;
  w = args[1] ? parseInt(args[1], 10) : 1080;
  h = args[2] ? parseInt(args[2], 10) : 1440;
}

if (isNaN(w) || isNaN(h) || w <= 0 || h <= 0) {
  console.error(`Invalid dimensions: ${w}×${h}`);
  process.exit(1);
}

const inputPath = resolve(inputHtml);
if (!existsSync(inputPath)) {
  console.error(`Input not found: ${inputPath}`);
  process.exit(1);
}
const outputPath = resolve(outputPng);

const DPR = 2;

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ deviceScaleFactor: DPR });
  const page = await context.newPage();
  await page.setViewportSize({ width: w, height: h });
  await page.goto(`file://${inputPath}`);
  await page.waitForTimeout(3000);
  await page.screenshot({ path: outputPath, clip: { x: 0, y: 0, width: w, height: h } });
  console.log(`✅ ${outputPath} (${w * DPR}×${h * DPR}px @${DPR}x)`);
  await browser.close();
})();
