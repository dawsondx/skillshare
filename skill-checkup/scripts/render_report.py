#!/usr/bin/env python3
"""
skill-checkup :: Standalone Interactive HTML Report Renderer
Injects audit JSON cleanly into assets/report_template.html with zero external dependencies.
"""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Render interactive Skill Checkup HTML from audit JSON.")
    parser.add_argument("--input", required=True, help="Path to audit JSON (from scan_audit.py or agent-refined)")
    parser.add_argument("--out", default="skill-checkup-report.html", help="Output standalone HTML path")
    parser.add_argument("--template", default="", help="Optional custom HTML template path")
    args = parser.parse_args()

    script_dir = Path(__file__).resolve().parent
    tpl_path = Path(args.template) if args.template else (script_dir.parent / "assets" / "report_template.html")
    if not tpl_path.exists():
        raise FileNotFoundError(f"Template not found: {tpl_path}")

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    template = tpl_path.read_text(encoding="utf-8")

    placeholder = "__AUDIT_DATA_JSON__"
    if placeholder not in template:
        raise ValueError(f"Placeholder {placeholder} missing in {tpl_path}")

    # Escape </script> defensively so skill descriptions containing it cannot break inline JSON
    json_str = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = template.replace(placeholder, json_str, 1)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    print(f"Rendered interactive Skill Checkup report -> {out_path.resolve()} ({out_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
