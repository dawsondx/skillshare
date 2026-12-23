---
name: skill-checkup
description: >
  Audit, diagnose, and declutter all user-level Agent skills across Skillshare, Antigravity,
  Claude Code, Codex, Cursor, Trae, and Kiro. Use whenever the user says their skills are too
  many, context exceeds limits, wants a skill health checkup, wants to find rarely/never-used
  skills, asks why some skills are hidden/disabled or missing from `/` slash menus, or pastes
  a generated Skill Checkup execution instruction to clean up and fix their skill setup.
---

# Skill Checkup · AI 技能深度体检台

Give the user a high-dimension, data-backed checkup of their entire Agent skill ecosystem, uncover hidden disabled configs and path mismatches, and deliver an interactive HTML decision workbench that turns their clicks into a one-click natural-language prompt for their AI Agent to execute—zero manual CLI commands required.

## Two Entry Modes

- **Mode A — Checkup & Diagnose (Default)**: User asks to audit skills, reduce context bloat, check unused skills, or investigate why skills are disabled / missing from `/skill`. Run **Phase 1**.
- **Mode B — Execute Confirmed Plan**: User pastes the natural-language execution prompt copied from Step 4 of the interactive HTML report (e.g. "请帮我执行以下本机 Skill 体检后的最终整理与配置修复方案…"). Read [references/execution-playbook.md](references/execution-playbook.md) and run **Phase 2**.

---

## Phase 1: Scan, Diagnose & Render Interactive Workbench

### Step 1. Run the Cross-Platform Scanner

Execute the bundled stdlib-only scanner (works on Windows, macOS, and Linux, with or without Skillshare):

```bash
python "<skill-dir>/scripts/scan_audit.py" --out "<temp-dir>/audit_raw.json" --workspace "<cwd>"
```

What `scan_audit.py` automatically gathers:
1. **Skill inventory**: Skillshare source (`config.yaml` + `.skillignore`) or direct union of `~/.gemini/config/skills`, `~/.claude/skills`, `~/.codex/skills`, `~/.agents/skills`, `~/.cursor/skills`, plus workspace `.agents/skills`.
2. **Hidden disabled configs & path bugs**:
   - Claude Code `~/.claude/settings.json` (`skillOverrides: "off"` & zombie keys)
   - Codex `~/.codex/config.toml` (`[[skills.config]] enabled = false`)
   - Antigravity 2.0 path mismatch (`~/.gemini/skills` legacy path vs real `~/.gemini/config/skills`) and Windows symlink/junction discovery risk
   - Skillshare `enabled: false`, `exclude` rules, `.skillignore`, and Codex/agents dual-read conflicts
3. **True historical usage**: Mines Antigravity transcripts, Claude Code sessions/history, and Codex sessions/history while excluding system-prompt skill dumps so counts reflect genuine invocations.
4. **Bloat & lint detection**: Nested suites, `examples/` folders, `node_modules` pollution, empty descriptions, and oversized descriptions/bodies.

### Step 2. Apply High-Dimension Triage (Think Like "Another User")

Read `audit_raw.json` and elevate the auto-triage into a genuinely tailored recommendation before rendering:
1. **Understand the user's real workstreams** (from their workspace rules/projects/most-used skills) so recommendations fit their actual daily work instead of generic guesses.
2. **Keep two clean, orthogonal labels on every skill**:
   - **`domain` / `category`（功能赛道 — 主分类，4 种处置统一共用）**：Always classify by *what job the skill does* (`办公与数据`、`视觉与演示`、`前端与设计`、`写作与内容`、`资讯与调研`、`效率与思维`、`办公套件集成`、`开发与元技能`、`异常与污染项`) so the user can filter by a domain in Step 3 and compare competing skills side-by-side regardless of whether they are kept or deleted.
   - **`diagnosis_tag`（体检诊断标签 — 辅助徽章）**：Short reason badge (`高频实证`、`同类撞车`、`套件碎片`、`示例污染`、`当前已暂存`、`零使用待定`等).
3. **Use the 4 plain-language tiers** (avoid opaque jargon like "冷库"):
   - `keep` (**全局常驻**): Daily high-frequency core (~15–30 skills, target `< 5,000` always-loaded tokens, max 1–2 champions per domain).
   - `stash` (**暂存停用**): Good occasional tools kept on disk via `.skillignore` / disabled config (`0` tokens at rest, 1-second re-enable when needed).
   - `project` (**移入单项目**): Domain/project-specific skills that belong in `<project>/.agents/skills/` (set `project_target` when a matching local project exists).
   - `delete` (**卸载清理**): Zero-use bloat suites, `examples/` or `node_modules` pollution, test fixtures, overlapping duplicates, and skills conflicting with workspace-specific custom skills.
4. **Populate `disabled_entries` & `conflicts`**: Keep `disabled_entries` from `scan_audit.py` intact so Step 2 lets the user selectively toggle **which hidden-disabled skills to re-enable** (separate from zombie keys for already-deleted skills), and add `conflicts` when multiple skills fight over the same domain:
   ```json
   { "domain": "PPT / 演示文稿", "count": "8 撞车", "winner": "skill-a", "losers": "skill-b, skill-c...", "query": "ppt" }
   ```
4. **Write crisp, specific `reason` strings** for key skills and groups so every row tells the user *why* in plain language. Save the refined JSON as `audit_enriched.json`.

### Step 3. Render the Standalone Interactive HTML Report

```bash
python "<skill-dir>/scripts/render_report.py" --input "<temp-dir>/audit_enriched.json" --out "<output-path>/skill-checkup-report.html"
```

The output is a single zero-CDN, offline-ready HTML file with:
- Sticky left cockpit rail with dual-mode **0–100 Health Score gauge** (defaults to current reality, toggles smoothly to projected score with transparent 4-factor breakdown) and 4-stage stepper
- Persistent sticky bottom **Action Dock** so "Next Step / Previous Step" and live score/token delta stay reachable at any scroll depth
- Stage 1: Diagnosis Hero banner (current vs projected score), KPIs, clickable bloat & conflict cards, and 4-tier plain-language distribution
- Stage 2: Hidden disabled configs & path diagnostics with selective per-skill re-enable and interactive auto-fix switches
- Stage 3: Sticky filter toolbar + explicit row checkboxes with a **contextual bulk action bar** (only appears when items are selected, with toast Undo & bulk-delete guard), 4-way segmented toggles, inline project path inputs, and `localStorage` persistence
- Stage 4: Live recorded operation ledger (per-item undo) + one-click **Copy Natural-Language Prompt for AI** (zero terminal commands for the user)

### Step 4. Deliver Concise Summary

Share the clickable link to the generated HTML file (open it in browser if helpful), give a 3-bullet executive diagnosis (current bloat, hidden disabled/path findings, projected token reduction), and tell the user:
> Open the HTML report, adjust any skill or fix toggle as you like, then click **「一键复制给 AI 的执行指令」** in Step 4 and paste it right back here—I will handle the backup, cleanup, and verification for you.

---

## Phase 2: Execute the User's Confirmed Plan

When the user pastes the generated prompt back (or asks you to execute their choices directly), read [references/execution-playbook.md](references/execution-playbook.md) first and follow the strict safety sequence:

1. **Snapshot backup first** (`skillshare backup` + `.bak` copies of modified JSON/TOML configs).
2. **Clean nested directory pollution** (`examples/`, `node_modules/`, duplicate `.system/`) before uninstalling or migrating.
3. **Migrate `project` skills first** to `<project>/.agents/skills/<name>/` and verify `SKILL.md` exists before removing from global scope.
4. **Uninstall `delete` skills** (preferring reversible trash such as `skillshare uninstall --force`) and **disable `stash` skills** (e.g. `skillshare disable <name>` into `.skillignore`).
5. **Apply checked infrastructure fixes** (e.g., fix Antigravity target to `~/.gemini/config/skills` with `--mode copy`, clear stale Claude `skillOverrides`, resolve duplicate routes).
6. **Protect & restore external symlinks/junctions** (e.g., `ego-browser`, third-party app-managed skills) if `--force` sync pruned them—on Windows use `mklink /J` without requiring admin rights.
7. **Final sync & before/after verification table** showing real `skillshare analyze` / scanner numbers before and after, plus rollback instructions.
