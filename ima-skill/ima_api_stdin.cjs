#!/usr/bin/env node
// PowerShell-friendly wrapper: reads body from a file path passed as arg,
// passes it through to ima_api.cjs. Avoids argv quoting issues with JSON.

const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const [, , apiPath, bodyFile, rawOptions = '{}'] = process.argv;

if (!apiPath || !bodyFile) {
  process.stderr.write(JSON.stringify({
    code: -100,
    msg: '用法: node ima_api_stdin.cjs <apiPath> <bodyFile.json> [optionsJson]'
  }));
  process.exit(1);
}

const body = fs.readFileSync(bodyFile, 'utf8');

const scriptDir = __dirname;
const result = spawnSync(
  process.execPath,
  [path.join(scriptDir, 'ima_api.cjs'), apiPath, body, rawOptions],
  { stdio: ['ignore', 'pipe', 'pipe'], encoding: 'utf8' }
);

if (result.stdout) process.stdout.write(result.stdout);
if (result.stderr) process.stderr.write(result.stderr);
process.exit(result.status ?? 1);