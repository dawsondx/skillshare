#!/usr/bin/env python3
"""
skill-checkup :: Cross-platform Agent Skill Scanner & Health Diagnostic (v2.1)
Zero external dependencies (Python 3.9+ stdlib only).

Key features:
  - Unified 9-domain functional taxonomy (consistent across all 4 decision tiers)
  - Separate diagnosis_tag for health signals (bloat / conflict / high-use / zero-use)
  - Granular disabled_entries inventory (distinguishes live disabled skills vs zombie config keys)
    so users can selectively re-enable individual skills in Step 2 of the interactive HTML
  - Cross-platform discovery (Skillshare OR direct Antigravity/Claude/Codex/Agents/Cursor/Trae/Kiro)
  - True historical usage mining (filtering out system-prompt skill dumps)
"""

import argparse
import collections
import datetime
import json
import os
import platform
import re
from pathlib import Path

SKILL_MD_RE = re.compile(r"([A-Za-z0-9_.\-/\\]{1,140})[/\\]SKILL\.md", re.I)
CL_SKILL_RE = re.compile(r'"skill"\s*:\s*"([^"]+)"')
CL_FP_RE = re.compile(r'"file_path"\s*:\s*"([^"]*SKILL\.md)"', re.I)
CMD_RE = re.compile(r"<command-name>/?([^<]+)</command-name>")
DOLLAR_RE = re.compile(r"\$([a-z0-9][a-z0-9_\-]{2,50})")

# Unified functional domains (ordered by typical user mental model)
DOMAIN_RULES = [
    ("办公与数据", [
        "excel", "xlsx", "csv", "spreadsheet", "docx", "word", "pdf", "office",
        "表格", "数据清洗", "对账", "排版", "公文", "文档"
    ]),
    ("视觉与演示", [
        "ppt", "pptx", "slide", "deck", "diagram", "drawio", "graph", "chart",
        "flowchart", "infographic", "poster", "card", "logo", "image", "img",
        "photo", "gif", "motion", "video", "canvas", "art", "visual", "illustrat",
        "幻灯片", "演示", "流程图", "架构图", "海报", "插图", "生图", "动画", "视觉"
    ]),
    ("前端与设计", [
        "frontend", "ui", "ux", "css", "html", "tailwind", "shadcn", "react",
        "design-system", "taste-skill", "hallmark", "brand", "theme", "landing",
        "web-artifact", "webapp", "interface", "前端", "落地页", "界面", "小程序"
    ]),
    ("写作与内容", [
        "write", "writing", "writer", "article", "humanizer", "readme", "blog",
        "xhs", "gzh", "wechat", "copy", "comms", "coauthor", "story", "essay",
        "写作", "公众号", "小红书", "文案", "润色", "去ai", "长文", "短文", "标题"
    ]),
    ("资讯与调研", [
        "news", "aihot", "search", "research", "scrape", "crawl", "fetch", "proxy",
        "markdown-proxy", "last30days", "rss", "browser", "web-access", "ima",
        "新闻", "热点", "调研", "检索", "知识库", "浏览器", "抓取"
    ]),
    ("办公套件集成", [
        "lark", "feishu", "dingtalk", "dws", "slack", "notion", "gdrive", "jira",
        "confluence", "linear", "飞书", "钉钉", "知识星球", "zsxq"
    ]),
    ("效率与思维", [
        "pua", "yes", "mama", "ding", "grill", "loop", "eli5", "adhd", "neat-freak",
        "nuwa", "perspective", "mentor", "interview", "career", "job", "resume",
        "brainstorm", "workflow", "催促", "夸夸", "思维", "视角", "面试", "求职", "整理", "收尾"
    ]),
    ("开发与元技能", [
        "skill", "plugin", "mcp", "cli", "e2e", "test", "code", "review", "git",
        "cloudflare", "worker", "api", "sdk", "eval", "darwin", "auto", "mem-search",
        "宠物", "pet", "代码", "测试", "元技能", "管理"
    ]),
]


def classify_domain(rel: str, name: str, desc: str, lints: list) -> str:
    top = rel.split("/")[0].lower()
    if "node-modules-pollution" in lints or "nested-example" in lints or "empty-description" in lints:
        return "异常与污染项"
    if top == ".system" or re.match(r"^(good-skill|test-skill|demo-skill|sample-skill)", top) or top.endswith("-demo"):
        return "异常与污染项"
    if top.startswith("lark-") or top == "dws":
        return "办公套件集成"
    if top.startswith("sn-da-excel"):
        return "办公与数据"
    if top.startswith("sn-ppt"):
        return "视觉与演示"
    if top.startswith("sn-image") or top == "sn-infographic":
        return "视觉与演示"
    if top.startswith("sn-research") or top.startswith("sn-search") or top in ("sn-deep-research", "sn-dimension-research", "sn-report-format-discovery"):
        return "资讯与调研"

    hay_name = f"{rel} {name}".lower()
    hay_all = f"{hay_name} {desc}".lower()

    # Score name/path matches 3x higher than description matches
    best_domain = "效率与思维"
    best_score = 0
    for domain, kws in DOMAIN_RULES:
        score = 0
        for kw in kws:
            if kw in hay_name:
                score += 3
            elif kw in hay_all:
                score += 1
        if score > best_score:
            best_score = score
            best_domain = domain
    return best_domain


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f")
    other = len(text) - cjk
    return max(1, int(cjk * 1.15 + other * 0.27))


def parse_frontmatter(text: str):
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?", text, re.S)
    if not m:
        return {}, text
    fm_text = m.group(1)
    body = text[m.end():]
    data = {}
    current_key = None
    for line in fm_text.splitlines():
        km = re.match(r"^([A-Za-z0-9_\-]+)\s*:\s*(.*)$", line)
        if km and not line.startswith(" "):
            k, v = km.group(1).strip(), km.group(2).strip()
            if v in (">", ">-", "|", "|-"):
                data[k] = ""
                current_key = k
            else:
                if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
                    v = v[1:-1]
                data[k] = v
                current_key = k
        elif current_key and (line.startswith("  ") or line.startswith("\t") or line.strip().startswith("- ")):
            if isinstance(data[current_key], str):
                data[current_key] = (data[current_key] + " " + line.strip()).strip()
    return data, body


def is_link_or_junction(p: Path) -> bool:
    try:
        if p.is_symlink():
            return True
        if os.name == "nt":
            st = os.stat(p, follow_symlinks=False)
            return bool(getattr(st, "st_file_attributes", 0) & 0x400)
    except OSError:
        pass
    return False


def find_skillshare_dir(home: Path):
    candidates = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / "skillshare")
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        if xdg:
            candidates.append(Path(xdg) / "skillshare")
        candidates.append(home / ".config" / "skillshare")
        candidates.append(home / "Library" / "Application Support" / "skillshare")
    candidates.append(home / ".skillshare")
    for c in candidates:
        if (c / "config.yaml").exists() or (c / "skills").exists():
            return c
    return None


def parse_simple_skillshare_yaml(yaml_path: Path):
    result = {"sources_skills": "", "mode": "", "targets": {}}
    if not yaml_path.exists():
        return result
    lines = yaml_path.read_text(encoding="utf-8", errors="replace").splitlines()
    section = None
    cur_target = None
    in_skills_block = False
    in_exclude = False

    for raw in lines:
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        stripped = raw.strip()
        if indent == 0:
            in_skills_block = in_exclude = False
            cur_target = None
            if stripped.startswith("sources:"):
                section = "sources"
            elif stripped.startswith("targets:"):
                section = "targets"
            elif stripped.startswith("mode:"):
                result["mode"] = stripped.split(":", 1)[1].strip().strip("'\"")
                section = None
            else:
                section = None
            continue
        if section == "sources" and indent >= 2 and stripped.startswith("skills:"):
            result["sources_skills"] = stripped.split(":", 1)[1].strip().strip("'\"")
            continue
        if section == "targets":
            if indent == 2 and stripped.endswith(":"):
                cur_target = stripped[:-1].strip()
                result["targets"][cur_target] = {
                    "name": cur_target, "path": "", "mode": result["mode"] or "merge",
                    "enabled": True, "exclude": [],
                }
                in_skills_block = in_exclude = False
            elif cur_target and indent == 4:
                in_exclude = False
                if stripped == "skills:":
                    in_skills_block = True
                elif stripped.startswith("path:"):
                    result["targets"][cur_target]["path"] = stripped.split(":", 1)[1].strip().strip("'\"")
                elif stripped.startswith("mode:"):
                    result["targets"][cur_target]["mode"] = stripped.split(":", 1)[1].strip().strip("'\"")
                elif stripped.startswith("enabled:"):
                    result["targets"][cur_target]["enabled"] = stripped.split(":", 1)[1].strip().lower() != "false"
            elif cur_target and in_skills_block and indent >= 6:
                if stripped.startswith("path:"):
                    result["targets"][cur_target]["path"] = stripped.split(":", 1)[1].strip().strip("'\"")
                    in_exclude = False
                elif stripped.startswith("mode:"):
                    result["targets"][cur_target]["mode"] = stripped.split(":", 1)[1].strip().strip("'\"")
                    in_exclude = False
                elif stripped.startswith("enabled:"):
                    result["targets"][cur_target]["enabled"] = stripped.split(":", 1)[1].strip().lower() != "false"
                    in_exclude = False
                elif stripped.startswith("exclude:"):
                    in_exclude = True
                elif in_exclude and stripped.startswith("- "):
                    result["targets"][cur_target]["exclude"].append(stripped[2:].strip().strip("'\""))
    return result


def read_skillignore(ss_dir: Path):
    patterns = []
    for p in (ss_dir / ".skillignore", ss_dir / "skills" / ".skillignore"):
        if p.exists():
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                s = line.strip()
                if s and not s.startswith("#"):
                    patterns.append(s)
    return sorted(set(patterns))


def scan_skills_in_root(root_dir: Path, source_label: str):
    items = []
    if not root_dir.exists():
        return items
    for dirpath, dirnames, filenames in os.walk(root_dir):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", ".venv", "venv")]
        if "SKILL.md" in filenames:
            p = Path(dirpath) / "SKILL.md"
            rel = str(Path(dirpath).relative_to(root_dir)).replace("\\", "/")
            if rel == ".":
                rel = root_dir.name
            raw = p.read_text(encoding="utf-8", errors="replace")
            fm, body = parse_frontmatter(raw)
            desc = fm.get("description", "") or ""
            name = fm.get("name", Path(dirpath).name) or Path(dirpath).name
            lines_cnt = body.count("\n") + 1
            lints = []
            if not desc.strip():
                lints.append("empty-description")
            if len(desc) > 1024:
                lints.append("description-too-long")
            elif len(desc) > 900:
                lints.append("description-near-limit")
            if lines_cnt > 500:
                lints.append("body-too-long")
            if "node_modules" in rel.split("/"):
                lints.append("node-modules-pollution")
            if "/examples/" in f"/{rel}/":
                lints.append("nested-example")

            st = p.stat()
            items.append({
                "rel": rel,
                "top_folder": rel.split("/")[0],
                "name": name,
                "source_root": source_label,
                "path": str(p),
                "description": desc,
                "desc_chars": len(desc),
                "desc_tokens": estimate_tokens(desc),
                "body_chars": len(body),
                "body_tokens": estimate_tokens(body),
                "body_lines": lines_cnt,
                "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d"),
                "lints": lints,
                "fm_disabled": str(fm.get("disable-model-invocation", "")).lower() == "true"
                               or str(fm.get("disabled", "")).lower() == "true",
            })
    return items


def mine_real_usage(home: Path, skills: list):
    name_to_rels = {}
    for s in skills:
        rel = s["rel"]
        flat = rel.replace("/", "__")
        for alias in {s["name"].lower(), s["top_folder"].lower(), Path(rel).name.lower(), flat.lower()}:
            if len(alias) >= 3:
                name_to_rels.setdefault(alias, []).append(rel)

    usage = {s["rel"]: {"ag": 0, "cl": 0, "cx": 0, "hist": 0, "total": 0, "last": ""} for s in skills}

    def record(tok: str, src: str, dstr: str, seen: set):
        t = tok.strip().lower()
        if ":" in t:
            t = t.split(":")[-1]
        seg = t.replace("\\", "/").split("/")[-1]
        for cand in (t, seg):
            if cand in name_to_rels:
                for r in name_to_rels[cand]:
                    if r not in seen:
                        seen.add(r)
                        usage[r][src] += 1
                        usage[r]["total"] += 1
                        if dstr and dstr > usage[r]["last"]:
                            usage[r]["last"] = dstr

    ag_sessions = cl_sessions = cx_sessions = 0

    ag_brain = home / ".gemini" / "antigravity" / "brain"
    if ag_brain.exists():
        for d in ag_brain.iterdir():
            if not d.is_dir():
                continue
            tf = d / ".system_generated" / "logs" / "transcript.jsonl"
            if not tf.exists():
                continue
            ag_sessions += 1
            dstr = datetime.datetime.fromtimestamp(tf.stat().st_mtime).strftime("%Y-%m-%d")
            seen = set()
            try:
                with open(tf, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if "SKILL.md" not in line and "skill.md" not in line:
                            continue
                        if len(line) > 30000:
                            continue
                        if '"read_file"' in line or '"view_file"' in line or '"Path"' in line or "<SKILL>" in line:
                            norm = re.sub(r"\\+", "/", line)
                            for m in SKILL_MD_RE.finditer(norm):
                                record(m.group(1), "ag", dstr, seen)
            except OSError:
                pass

    cl_proj = home / ".claude" / "projects"
    if cl_proj.exists():
        for jf in cl_proj.rglob("*.jsonl"):
            cl_sessions += 1
            dstr = datetime.datetime.fromtimestamp(jf.stat().st_mtime).strftime("%Y-%m-%d")
            seen = set()
            try:
                with open(jf, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if '"skill"' in line:
                            for m in CL_SKILL_RE.finditer(line):
                                record(m.group(1), "cl", dstr, seen)
                        if "SKILL.md" in line:
                            for m in CL_FP_RE.finditer(line):
                                for m2 in SKILL_MD_RE.finditer(m.group(1)):
                                    record(m2.group(1), "cl", dstr, seen)
                        if "<command-name>" in line:
                            for m in CMD_RE.finditer(line):
                                record(m.group(1), "cl", dstr, seen)
            except OSError:
                pass

    cx_sess = home / ".codex" / "sessions"
    if cx_sess.exists():
        for jf in cx_sess.rglob("*.jsonl"):
            cx_sessions += 1
            dstr = datetime.datetime.fromtimestamp(jf.stat().st_mtime).strftime("%Y-%m-%d")
            seen = set()
            try:
                with open(jf, "rb") as f:
                    for raw in f:
                        if b'"role":"developer"' in raw or b'"role":"system"' in raw or b"### Available skills" in raw:
                            continue
                        is_user = b'"type":"user_message"' in raw or b'"role":"user"' in raw
                        is_call = b'"type":"function_call"' in raw or b'"type":"custom_tool_call"' in raw
                        if not (is_user or is_call) or len(raw) > 50000:
                            continue
                        line = raw.decode("utf-8", errors="ignore")
                        if "SKILL.md" in line or "skill.md" in line:
                            for m in SKILL_MD_RE.finditer(line):
                                record(m.group(1), "cx", dstr, seen)
                        if is_user and "$" in line:
                            for m in DOLLAR_RE.finditer(line):
                                cand = m.group(1).lower()
                                if cand in name_to_rels:
                                    record(cand, "cx", dstr, seen)
            except OSError:
                pass

    for hp in (home / ".claude" / "history.jsonl", home / ".codex" / "history.jsonl"):
        if not hp.exists():
            continue
        try:
            with open(hp, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    try:
                        obj = json.loads(line)
                        disp = obj.get("display", "") or obj.get("text", "")
                    except Exception:
                        disp = line
                    for m in re.finditer(r'(?:^|\s)[/\$]([a-z0-9][a-z0-9_\-]{2,50})', disp, re.I):
                        cand = m.group(1).lower()
                        if cand in name_to_rels:
                            for r in name_to_rels[cand]:
                                usage[r]["hist"] += 1
                                usage[r]["total"] += 1
        except OSError:
            pass

    return usage, {"antigravity": ag_sessions, "claude": cl_sessions, "codex": cx_sessions}


def inspect_hidden_configs(home: Path, ss_dir, ss_cfg: dict, skillignore: list, skills: list):
    issues = []
    disabled_map = collections.defaultdict(list)
    disabled_entries = []  # Granular per-skill entries for Step 2 selective re-enable!
    tools_overview = []

    # Build lookup of skills currently present in library
    skill_lookup = {}
    for s in skills:
        rel = s["rel"]
        flat = rel.replace("/", "__").lower()
        for k in (rel.lower(), s["top_folder"].lower(), s["name"].lower(), flat):
            skill_lookup.setdefault(k, s)

    # 1. Skillshare .skillignore (暂存停用)
    if skillignore:
        ig_path = str((ss_dir / "skills" / ".skillignore") if (ss_dir / "skills" / ".skillignore").exists() else (ss_dir / ".skillignore"))
        for pat in skillignore:
            clean = pat.strip().rstrip("/*")
            s = skill_lookup.get(clean.lower())
            disabled_map[clean.lower()].append("Skillshare .skillignore（暂存停用）")
            disabled_entries.append({
                "id": f"ig::{clean}",
                "skill": s["rel"] if s else clean,
                "name": s["name"] if s else clean,
                "source": "skillignore",
                "source_label": "Skillshare .skillignore（暂存停用）",
                "config_path": ig_path,
                "exists": s is not None,
                "desc_tokens": s["desc_tokens"] if s else 0,
                "use": s["usage"]["total"] if (s and "usage" in s) else 0,
                "domain": s.get("domain", "") if s else "",
            })

    # 2. Claude Code ~/.claude/settings.json -> skillOverrides
    cl_settings = home / ".claude" / "settings.json"
    cl_off = []
    cl_zombie_cnt = 0
    if cl_settings.exists():
        try:
            d = json.loads(cl_settings.read_text(encoding="utf-8", errors="replace"))
            ov = d.get("skillOverrides", {}) or {}
            cl_off = sorted([k for k, v in ov.items() if str(v).lower() == "off"])
            for k in cl_off:
                s = skill_lookup.get(k.lower())
                disabled_map[k.lower()].append("Claude settings.json（skillOverrides=off）")
                if not s:
                    cl_zombie_cnt += 1
                disabled_entries.append({
                    "id": f"cl::{k}",
                    "skill": s["rel"] if s else k,
                    "name": s["name"] if s else k,
                    "raw_key": k,
                    "source": "claude_override",
                    "source_label": "Claude Code (settings.json)",
                    "config_path": str(cl_settings),
                    "exists": s is not None,
                    "desc_tokens": s["desc_tokens"] if s else 0,
                    "use": s["usage"]["total"] if (s and "usage" in s) else 0,
                    "domain": s.get("domain", "") if s else "",
                })
            if cl_off:
                live_cnt = len(cl_off) - cl_zombie_cnt
                issues.append({
                    "id": "claude-overrides",
                    "severity": "critical" if len(cl_off) >= 20 else "warning",
                    "title": f"Claude Code 配置文件里隐藏关闭了 {len(cl_off)} 条 Skill 记录",
                    "tool": "Claude Code",
                    "path": str(cl_settings),
                    "summary": f"在 ~/.claude/settings.json 的 skillOverrides 中，有 {live_cnt} 个仍在库里的 Skill 被单独关掉，外加 {cl_zombie_cnt} 条已删除技能的僵尸残留记录。",
                    "what_changes": "勾选后将清理失效僵尸记录，并严格按你在下方「被关闭 Skill 恢复台」里挑中的项目，在 Claude 中恢复启用。",
                    "fix_label": f"清理 {cl_zombie_cnt} 条僵尸记录并按下方勾选同步 Claude 启用状态（先备份）",
                    "fix_default": True,
                })
        except Exception:
            pass

    # 3. Codex ~/.codex/config.toml -> enabled = false
    cx_cfg = home / ".codex" / "config.toml"
    if cx_cfg.exists():
        try:
            txt = cx_cfg.read_text(encoding="utf-8", errors="replace")
            cx_off = re.findall(r'path\s*=\s*"([^"]+)"\s*\n\s*enabled\s*=\s*false', txt)
            for p in cx_off:
                key = Path(p).parent.name if p.lower().endswith("skill.md") else Path(p).name
                s = skill_lookup.get(key.lower())
                disabled_map[key.lower()].append("Codex config.toml（enabled=false）")
                disabled_entries.append({
                    "id": f"cx::{key}",
                    "skill": s["rel"] if s else key,
                    "name": s["name"] if s else key,
                    "raw_key": p,
                    "source": "codex_toml",
                    "source_label": "Codex (config.toml)",
                    "config_path": str(cx_cfg),
                    "exists": s is not None,
                    "desc_tokens": s["desc_tokens"] if s else 0,
                    "use": s["usage"]["total"] if (s and "usage" in s) else 0,
                    "domain": s.get("domain", "") if s else "",
                })
        except Exception:
            pass

    # 4. Frontmatter disabled skills
    for s in skills:
        if s.get("fm_disabled"):
            disabled_entries.append({
                "id": f"fm::{s['rel']}",
                "skill": s["rel"],
                "name": s["name"],
                "source": "frontmatter",
                "source_label": "SKILL.md 自身禁用标记",
                "config_path": s["path"],
                "exists": True,
                "desc_tokens": s["desc_tokens"],
                "use": s["usage"]["total"] if "usage" in s else 0,
                "domain": s.get("domain", ""),
            })

    # 5. Antigravity path mismatch & Windows symlink/junction risk
    ag_real = home / ".gemini" / "config" / "skills"
    ag_legacy = home / ".gemini" / "skills"
    ag_target = ss_cfg.get("targets", {}).get("antigravity")
    if ag_target:
        tpath = Path(ag_target.get("path", ""))
        if tpath and str(tpath).lower().rstrip("\\/") != str(ag_real).lower().rstrip("\\/"):
            issues.append({
                "id": "antigravity-path-mismatch",
                "severity": "critical",
                "title": "Antigravity 同步路径错位：所以你在对话框里输 / 找不到全局 Skill",
                "tool": "Antigravity 2.0",
                "path": str(ss_dir / "config.yaml") if ss_dir else str(tpath),
                "summary": f"Skillshare 当前把 Skill 放到了旧目录 {tpath}，但 Antigravity 2.0 实际只会去 {ag_real} 里找技能。",
                "what_changes": "修完后，你在 Antigravity 新开对话并输入 /，就能直接看到并调用所有「全局常驻」的 Skill。",
                "fix_label": f"把 Antigravity 同步路径改到 {ag_real} 并使用 copy 实体复制模式",
                "fix_default": True,
            })
        elif os.name == "nt" and ag_target.get("mode", "merge") != "copy":
            issues.append({
                "id": "antigravity-symlink-mode",
                "severity": "warning",
                "title": "Antigravity 在 Windows 下使用软链模式，容易漏读 Skill",
                "tool": "Antigravity 2.0",
                "path": str(ag_real),
                "summary": "Windows 下的快捷方式/目录联接有时会被 Antigravity 跳过扫描，导致明明同步了却呼不出来。",
                "what_changes": "改为 copy 实体复制模式后，每个 Skill 都是真实文件夹，Antigravity 100% 可发现。",
                "fix_label": "将 Skillshare 的 antigravity 目标切换为 copy 模式",
                "fix_default": True,
            })

    if os.name == "nt" and ag_real.exists():
        juncs = [p.name for p in ag_real.iterdir() if p.is_dir() and is_link_or_junction(p)]
        if juncs:
            issues.append({
                "id": "antigravity-junctions",
                "severity": "info",
                "title": f"Antigravity 目录中有 {len(juncs)} 个快捷联接目录（{', '.join(juncs[:4])}）",
                "tool": "Antigravity 2.0",
                "path": str(ag_real),
                "summary": f"这些目录是 Windows Junction 软链而非实体文件夹，如果在 Antigravity 的 / 菜单里搜不到它们，转为实体副本即可解决。",
                "what_changes": "如果不影响使用可保持关闭；打开开关则会让 AI 将它们转为实体副本。",
                "fix_label": f"将 {', '.join(juncs[:5])} 转为实体文件夹",
                "fix_default": False,
            })

    # 6. Skillshare target disabled / Codex dual-read
    if ss_dir:
        for tname, tinfo in ss_cfg.get("targets", {}).items():
            if not tinfo.get("enabled", True):
                issues.append({
                    "id": f"ss-target-off-{tname}",
                    "severity": "info",
                    "title": f"工具目标「{tname}」已关闭 Skill 同步",
                    "tool": f"Skillshare → {tname}",
                    "path": str(ss_dir / "config.yaml"),
                    "summary": f"你在 Skillshare 中把 {tname} ({tinfo.get('path')}) 设为了关闭同步。如果你不用这个工具，保持关闭即可。",
                    "what_changes": "保持关闭不会影响其他工具；打开开关则会让 AI 重新开启该工具的同步。",
                    "fix_label": f"重新开启 {tname} 的 Skill 同步",
                    "fix_default": False,
                })

        t_paths = {k: str(v.get("path", "")).lower().replace("\\", "/") for k, v in ss_cfg.get("targets", {}).items() if v.get("enabled", True)}
        if any(p.endswith("/.codex/skills") for p in t_paths.values()) and any(p.endswith("/.agents/skills") for p in t_paths.values()):
            issues.append({
                "id": "codex-dual-read",
                "severity": "warning",
                "title": "Codex 可能同时读到双份 Skill（两个目录都在同步）",
                "tool": "Codex + ~/.agents",
                "path": str(ss_dir / "config.yaml"),
                "summary": "Codex 会自动读取 ~/.codex/skills 和通用的 ~/.agents/skills，两处同时同步同一批 Skill 容易造成重复加载。",
                "what_changes": "打开开关后，AI 会只保留 ~/.agents/skills 作为单一同步入口，避免 Codex 看到两份相同技能。",
                "fix_label": "移除重复的 codex 目标，统一通过 ~/.agents/skills 供应",
                "fix_default": False,
            })

    # 7. Tool directories overview
    known_dirs = [
        ("Antigravity 2.0（真实目录）", ag_real),
        ("Gemini CLI / 旧路径", ag_legacy),
        ("Claude Code", home / ".claude" / "skills"),
        ("Codex", home / ".codex" / "skills"),
        ("通用标准 (~/.agents)", home / ".agents" / "skills"),
        ("Cursor", home / ".cursor" / "skills"),
        ("Trae", home / ".trae" / "skills"),
        ("Trae CN", home / ".trae-cn" / "skills"),
        ("Kiro", home / ".kiro" / "skills"),
    ]
    for label, dpath in known_dirs:
        if dpath.exists():
            entries = [x for x in dpath.iterdir() if x.is_dir() and not x.name.startswith(".")]
            links = sum(1 for x in entries if is_link_or_junction(x))
            tools_overview.append({
                "label": label,
                "path": str(dpath),
                "total": len(entries),
                "linked": links,
                "local": len(entries) - links,
            })

    return issues, disabled_map, disabled_entries, tools_overview, cl_off


def auto_triage_skill(s: dict, suite_counts: dict):
    """Returns (tier, diagnosis_tag, reason) — orthogonal to functional domain!"""
    rel = s["rel"]
    top = s["top_folder"]
    use = s["usage"]["total"]
    desc_tok = s["desc_tokens"]
    lints = s["lints"]

    if "node-modules-pollution" in lints:
        return "delete", "目录污染", "依赖目录 node_modules 里的内部文件被误扫成 Skill，严重拖慢扫描并污染上下文"
    if "nested-example" in lints:
        return "delete", "示例文件污染", "属于父技能自带的 examples/ 示例文件，并非日常主力却白白占用每轮对话 Token"
    if "empty-description" in lints:
        return "delete", "空描述子目录", "description 为空，属于父技能的内部子目录被误识别为独立 Skill"
    if top == ".system" or rel.startswith(".system/"):
        return "delete", "系统重复项", "Codex 等工具自带的 .system 技能被重复拉进了用户库，建议清理"
    if re.match(r"^(good-skill|test-skill|demo-skill|sample-skill)", top, re.I) or top.endswith("-demo"):
        return "delete", "测试占位", "测试样例或 Demo 占位技能，无实际业务价值，建议直接卸载"
    if s.get("ignored_by_skillignore"):
        return "stash", "当前已暂存", "已在 .skillignore 中暂存停用（平时 0 Token 占用；如需恢复可在第 2 步一键重新启用）"
    if suite_counts.get(top, 0) >= 8 and use == 0:
        return "delete", "套件碎片", f"单一仓库递归平铺出 {suite_counts[top]} 个子技能且历史 0 使用，是上下文膨胀的主要元凶"
    if use >= 2:
        return "keep", "高频实证", f"历史真实调用 {use} 次，已验证的高频主力技能，建议全局常驻"
    if use == 1:
        if desc_tok > 260:
            return "stash", "低频高耗", f"仅使用过 1 次但常驻描述高达 {desc_tok} tokens，建议暂存停用、要用再开"
        return "keep", "已验证常用", "历史真实使用过且描述体积可控，建议全局常驻"
    if s.get("hidden_disabled_reasons"):
        return "delete", "已关且零用", "已在配置中被关闭且 0 次使用；如确定不再需要建议直接卸载"
    if desc_tok >= 240:
        return "stash", "高耗待观察", f"历史 0 使用且单条描述高达 {desc_tok} tokens，建议先暂存停用或卸载"
    return "stash", "零使用待定", "历史日志中尚无调用痕迹，建议先暂存停用（保留文件但 0 Token 负担），确认不用可卸载"


def main():
    parser = argparse.ArgumentParser(description="Scan local Agent skills and produce structured audit JSON.")
    parser.add_argument("--out", default="skill_checkup_data.json", help="Output JSON path")
    parser.add_argument("--workspace", default="", help="Optional current workspace path to inspect .agents/skills")
    parser.add_argument("--budget", type=int, default=10000, help="Always-loaded token budget (default 10000)")
    args = parser.parse_args()

    home = Path.home()
    ss_dir = find_skillshare_dir(home)
    ss_cfg = parse_simple_skillshare_yaml(ss_dir / "config.yaml") if ss_dir else {"targets": {}}
    skillignore = read_skillignore(ss_dir) if ss_dir else []

    skills = []
    source_mode = "direct"
    if ss_dir and (ss_dir / "skills").exists():
        source_mode = "skillshare"
        skills = scan_skills_in_root(ss_dir / "skills", "skillshare")
    else:
        seen_real = set()
        for label, dpath in [
            ("antigravity", home / ".gemini" / "config" / "skills"),
            ("claude", home / ".claude" / "skills"),
            ("codex", home / ".codex" / "skills"),
            ("agents", home / ".agents" / "skills"),
            ("cursor", home / ".cursor" / "skills"),
        ]:
            if not dpath.exists():
                continue
            for item in scan_skills_in_root(dpath, label):
                rp = str(Path(item["path"]).resolve()).lower()
                if rp not in seen_real:
                    seen_real.add(rp)
                    skills.append(item)

    ws_skills = []
    ws_path = Path(args.workspace) if args.workspace else Path.cwd()
    for cand in (ws_path / ".agents" / "skills", ws_path / ".agent" / "skills"):
        if cand.exists():
            ws_skills = scan_skills_in_root(cand, "workspace")
            break

    usage, scan_counts = mine_real_usage(home, skills)
    for s in skills:
        s["usage"] = usage.get(s["rel"], {"ag": 0, "cl": 0, "cx": 0, "hist": 0, "total": 0, "last": ""})
        s["domain"] = classify_domain(s["rel"], s["name"], s["description"], s["lints"])

    issues, disabled_map, disabled_entries, tools_overview, cl_off = inspect_hidden_configs(
        home, ss_dir, ss_cfg, skillignore, skills
    )

    top_counts = collections.Counter(s["top_folder"] for s in skills)
    prefix_counts = collections.Counter(
        s["top_folder"].split("-")[0] + "-*" for s in skills if "-" in s["top_folder"]
    )
    ignore_set = {p.lower().rstrip("/*") for p in skillignore}

    enriched_skills = []
    for s in skills:
        rel = s["rel"]
        flat = rel.replace("/", "__").lower()
        top_l = s["top_folder"].lower()
        name_l = s["name"].lower()
        reasons = []
        for k in {flat, top_l, name_l, rel.lower()}:
            if k in disabled_map:
                for r in disabled_map[k]:
                    if r not in reasons:
                        reasons.append(r)
        if s["fm_disabled"]:
            reasons.append("SKILL.md 自身禁用标记")
        s["hidden_disabled_reasons"] = reasons
        s["ignored_by_skillignore"] = (top_l in ignore_set) or (name_l in ignore_set) or (rel.lower() in ignore_set)

        tier, diag_tag, reason = auto_triage_skill(s, top_counts)
        s["tier"] = tier
        s["category"] = s["domain"]          # Unified functional domain!
        s["diagnosis_tag"] = diag_tag        # Orthogonal health diagnosis tag!
        s["reason"] = reason
        s["project_target"] = ""
        enriched_skills.append(s)

    # Bloat groups
    bloat_groups = []
    for top, cnt in top_counts.most_common():
        if cnt >= 4:
            sub = [x for x in enriched_skills if x["top_folder"] == top]
            bloat_groups.append({
                "title": f"嵌套套件：{top} ({cnt} 个子技能)",
                "query": top,
                "count": cnt,
                "tokens": sum(x["desc_tokens"] for x in sub),
                "used": sum(1 for x in sub if x["usage"]["total"] > 0),
                "note": "单一文件夹内包含大量嵌套 SKILL.md，被工具递归平铺进了顶层上下文",
            })
    for pref, cnt in prefix_counts.most_common():
        stem = pref[:-1]
        sub = [x for x in enriched_skills if x["top_folder"].startswith(stem) and top_counts[x["top_folder"]] < 4]
        if len(sub) >= 5:
            bloat_groups.append({
                "title": f"同前缀全家桶：{pref} ({len(sub)} 个)",
                "query": stem,
                "count": len(sub),
                "tokens": sum(x["desc_tokens"] for x in sub),
                "used": sum(1 for x in sub if x["usage"]["total"] > 0),
                "note": "整套安装但通常只有极少数被实际使用，易造成注意力稀释",
            })
    bloat_groups.sort(key=lambda x: -x["tokens"])

    total_always = sum(x["desc_tokens"] for x in enriched_skills if not x["ignored_by_skillignore"])
    total_on_demand = sum(x["body_tokens"] for x in enriched_skills if not x["ignored_by_skillignore"])
    used_cnt = sum(1 for x in enriched_skills if x["usage"]["total"] > 0)

    payload = {
        "schema_version": "2.1",
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "machine": {
            "os": platform.system(),
            "source_mode": source_mode,
            "skillshare_dir": str(ss_dir) if ss_dir else "",
            "workspace": str(ws_path),
        },
        "budget": {
            "always_loaded_limit": args.budget,
            "healthy_target": int(args.budget * 0.5),
            "on_demand_limit": 100000,
        },
        "metrics": {
            "total_skills": len(enriched_skills),
            "active_now": sum(1 for x in enriched_skills if not x["ignored_by_skillignore"]),
            "ignored_now": sum(1 for x in enriched_skills if x["ignored_by_skillignore"]),
            "used_skills": used_cnt,
            "zero_use_skills": len(enriched_skills) - used_cnt,
            "always_loaded_tokens": total_always,
            "on_demand_tokens": total_on_demand,
            "sessions_scanned": scan_counts,
            "hidden_disabled_count": len([e for e in disabled_entries if e["exists"]]),
            "zombie_disabled_count": len([e for e in disabled_entries if not e["exists"]]),
            "claude_overrides_count": len(cl_off),
            "workspace_skills_count": len(ws_skills),
        },
        "tools_overview": tools_overview,
        "workspace_skills": [
            {"rel": w["rel"], "name": w["name"], "desc_tokens": w["desc_tokens"]} for w in ws_skills
        ],
        "issues": issues,
        "disabled_entries": disabled_entries,
        "bloat_groups": bloat_groups[:6],
        "conflicts": [],
        "skills": enriched_skills,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Scanned {len(enriched_skills)} skills ({source_mode}) across {sum(scan_counts.values())} sessions.")
    print(f"Always-loaded: ~{total_always:,} tok | Used: {used_cnt}/{len(enriched_skills)} | Issues: {len(issues)} | Disabled entries: {len(disabled_entries)}")
    print(f"Saved audit JSON -> {out_path.resolve()}")


if __name__ == "__main__":
    main()
