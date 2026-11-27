# Skill Checkup · Phase 2 Safe Execution Playbook

Follow this playbook whenever executing a user's confirmed Skill Checkup plan (whether pasted from Step 4 of the interactive HTML report or confirmed directly in chat).

## Safety Invariants

1. **Always back up first**:
   - With Skillshare: run `skillshare backup` before uninstalling or changing targets.
   - Without Skillshare: archive or copy removed skill folders into a timestamped backup directory (e.g. `~/.skill-checkup-backups/<YYYYMMDD-HHMMSS>/`) so every deletion is reversible.
   - Before editing `~/.claude/settings.json` or `~/.codex/config.toml`, save a `.bak-<YYYYMMDD>` copy alongside it.
2. **Never delete a kept/stashed parent folder when cleaning nested pollution**:
   - If a user keeps or moves `foo-skill` but deletes `foo-skill/examples/*` or `foo-skill/node_modules/*`, delete ONLY those subdirectories—do not run `skillshare uninstall foo-skill`.
3. **Verify project copies before global removal**:
   - Copy each `project` skill into `<target-project>/.agents/skills/<skill-name>/`, confirm `SKILL.md` exists at the destination, and only then uninstall/remove it from global scope.
4. **Protect external tool-managed links**:
   - Record all non-Skillshare symlinks/junctions inside target folders (such as `ego-browser`, `tabbit`, `agent-autoloop`, etc.) *before* running `skillshare sync` or `skillshare sync --force`.
   - If `sync --force` prunes any external link, immediately restore it:
     - **Windows (no admin required)**: `cmd /c mklink /J "<dst>" "<src>"`
     - **macOS / Linux**: `ln -s "<src>" "<dst>"`

---

## Execution Checklist (Skillshare Environment)

1. **Backup**:
   ```bash
   skillshare backup
   ```
2. **Clean nested pollution** inside source (`skills/`):
   - Remove `*/node_modules`, flagged `*/examples`, and duplicate `.system/` folder if selected for cleanup.
3. **Migrate `project` skills**:
   - Copy to `<project>/.agents/skills/<name>`, verify `SKILL.md`, then add `<name>` to the global uninstall list.
4. **Uninstall `delete` skills** (batches of ~20 for clean logs):
   ```bash
   skillshare uninstall <name1> <name2> ... --force
   ```
   *(Skills go to Skillshare's 7-day trash; reversible via `skillshare trash list` / `skillshare trash restore`.)*
5. **Configure `stash`（「暂存停用」）via `.skillignore`**:
   ```bash
   skillshare disable <name>
   ```
   *(Keeps files on disk at 0 token cost. User or Agent can wake any stashed skill anytime with `skillshare enable <name> && skillshare sync`.)*
6. **Apply confirmed config fixes**:
   - **Antigravity path fix**:
     - First disable & sync the legacy target so old links in `~/.gemini/skills` are cleaned up cleanly:
       `skillshare target antigravity --skills=false && skillshare sync`
     - Update `config.yaml` (or remove + re-add target) so `antigravity` points to `~/.gemini/config/skills` with `mode: copy` (essential on Windows where symlinks/junctions may be skipped by Antigravity).
     - Copy critical external skills (such as `ego-browser`) as real directories into `~/.gemini/config/skills/` if the user uses them in Antigravity.
   - **Claude Code `skillOverrides` cleanup**:
     - Backup `~/.claude/settings.json`, clear stale/zombie `skillOverrides` entries (`{}`), and preserve all other keys (`env`, `hooks`, `enabledPlugins`, `permissions`, etc.).
   - **Codex / `~/.agents/skills` duplicate route** (only if user opted in):
     - Remove redundant `codex` target (`skillshare target remove codex`) so Codex reads cleanly through `~/.agents/skills`.
7. **Final sync & manifest check**:
   - Run `skillshare sync` (use `--force` only if copy-mode target reports stale unmanaged local duplicates, and immediately re-verify/restore external junctions afterward!).
   - Run `skillshare status` and `skillshare analyze`.

---

## Execution Checklist (Non-Skillshare Environment)

When the user does not use Skillshare:
1. Create `~/.skill-checkup-backups/<timestamp>/` and copy all targeted skill folders there.
2. **Delete**: Move unwanted skill folders from `~/.claude/skills`, `~/.codex/skills`, `~/.gemini/config/skills`, `~/.agents/skills` into the backup folder.
3. **Stash（「暂存停用」）**: Move stashed skill folders into `~/.skill-checkup-stash/<name>/` (outside every Agent's discovery path -> 0 tokens at rest; move back whenever needed).
4. **Project**: Move to `<project>/.agents/skills/<name>/`.
5. Apply requested config fixes (Claude `settings.json`, Codex `config.toml`, etc.) and re-run `scripts/scan_audit.py` to verify final numbers.

---

## Final Verification Report Format

Always end Phase 2 with a concise Before vs After table containing:
- Total active global skills
- Always-loaded context tokens (and whether all targets are inside the 10,000-token budget)
- Stashed (`暂存停用`) count & how to wake one back up
- Migrated project skills + clickable destination paths
- Fixed configs + backup locations for rollback
- Reminder to open a **new chat session** in Antigravity / Claude Code / Codex so the refreshed skill list takes effect.
