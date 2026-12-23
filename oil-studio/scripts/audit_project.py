#!/usr/bin/env python3
"""Multi-layer project quality audit, transition contact strips, and sharded review manifest."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import subprocess
import tempfile
from typing import Any, Callable, Optional

from audit_strips import (
    DEFAULT_TRANSITION_OFFSETS_MS,
    build_review_shards,
    generate_transition_strips,
    parse_offsets_arg,
    parse_transitions_arg,
    tile_frames_horizontally,
    transitions_from_playbook_report,
)
from record_playbook_support import (
    atomic_write_json,
    cli_supports_command,
    cli_supports_option,
    parse_cli_json_output,
    require_outside_project,
)


class AuditError(Exception):
    pass


def run_cli_json(cli: str, *args: str, timeout: float = 180) -> dict[str, Any]:
    cmd = [cli, *map(str, args)]
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    payload = parse_cli_json_output(result.stdout, result.stderr)
    if payload is None:
        raise AuditError(f"Non-JSON CLI output for {' '.join(cmd)}: {result.stdout[-400:]}")
    if result.returncode != 0 or payload.get("ok") is False:
        raise AuditError(f"CLI failed for {' '.join(cmd)}: {json.dumps(payload, ensure_ascii=False)}")
    return payload


def _project_source_span(
    start_ms: float,
    end_ms: float,
    segments: list[dict[str, Any]],
) -> list[tuple[float, float]]:
    """Project a source-time interval onto retained output-time intervals without bridging gaps."""
    if end_ms <= start_ms:
        return []
    projected: list[tuple[float, float]] = []
    for seg in segments:
        s0, s1 = seg.get("sourceStartMs"), seg.get("sourceEndMs")
        o0, o1 = seg.get("outputStartMs"), seg.get("outputEndMs")
        if None in (s0, s1, o0, o1) or float(s1) <= float(s0) or float(o1) <= float(o0):
            continue
        fs0, fs1, fo0, fo1 = float(s0), float(s1), float(o0), float(o1)
        inter_s0 = max(fs0, start_ms)
        inter_s1 = min(fs1, end_ms)
        if inter_s1 <= inter_s0 + 0.5:
            continue
        r0 = (inter_s0 - fs0) / (fs1 - fs0)
        r1 = (inter_s1 - fs0) / (fs1 - fs0)
        projected.append((fo0 + r0 * (fo1 - fo0), fo0 + r1 * (fo1 - fo0)))
    return projected


def audit_from_context_and_settings(
    project_path: Path,
    context: dict[str, Any],
    settings_payload: dict[str, Any],
    *,
    max_zoom: float = 1.25,
    min_zoom_gap_ms: float = 1800.0,
    min_zoom_duration_ms: float = 1500.0,
    strict: bool = False,
) -> dict[str, Any]:
    """Compute the structured audit summary when running against an older CLI without full `oilstudio audit`."""
    style = (settings_payload.get("settings") or {}).get("style") or {}
    subtitles_cfg = (settings_payload.get("settings") or {}).get("subtitles") or {}
    output = context.get("output") or {}
    output_duration_ms = float(output.get("durationMs") or output.get("outputDurationMs") or 0.0)
    is_voice_over = bool(context.get("voiceOver", False))
    slices = context.get("slices") or []
    screen_clips = context.get("screenClips") or []
    all_zooms = context.get("zooms") or []

    # Voice-over zooms live on screenClips' source clock; standard recordings live on slices.
    projection_segments = screen_clips if (is_voice_over and screen_clips) else slices

    visible: list[dict[str, Any]] = []
    for z in all_zooms:
        if z.get("visible") is False or z.get("disabled") is True:
            continue
        z0 = float(z.get("sourceStartMs", 0))
        z1 = float(z.get("sourceEndMs", 0))
        spans = _project_source_span(z0, z1, projection_segments) if projection_segments else ([(z0, z1)] if z1 > z0 else [])
        for o_start, o_end in spans:
            visible.append({
                "id": z.get("id", ""),
                "level": float(z.get("level", 1.0)),
                "origin": str(z.get("origin", "recorded")),
                "outputStartMs": o_start,
                "outputEndMs": o_end,
            })
    visible.sort(key=lambda item: (item["outputStartMs"], item["outputEndMs"]))

    max_level = max((z["level"] for z in visible), default=1.0)
    recorded_count = sum(1 for z in visible if z["origin"] in ("recorded", "auto", "generated"))
    user_count = sum(1 for z in visible if z["origin"] == "user")
    over_limit = [
        {
            "id": z["id"],
            "level": round(z["level"], 3),
            "origin": z["origin"],
            "outputStartMs": round(z["outputStartMs"], 1),
            "outputEndMs": round(z["outputEndMs"], 1),
        }
        for z in visible
        if z["level"] > max_zoom + 0.001
    ]
    short_zooms = [
        {
            "id": z["id"],
            "outputDurationMs": round(z["outputEndMs"] - z["outputStartMs"], 1),
            "outputStartMs": round(z["outputStartMs"], 1),
            "outputEndMs": round(z["outputEndMs"], 1),
        }
        for z in visible
        if (z["outputEndMs"] - z["outputStartMs"]) < min_zoom_duration_ms - 0.5
    ]
    rapid_transitions = []
    if visible:
        latest_ending = visible[0]
        for nxt in visible[1:]:
            gap = nxt["outputStartMs"] - latest_ending["outputEndMs"]
            if gap < min_zoom_gap_ms - 0.5:
                rapid_transitions.append({
                    "firstId": latest_ending["id"],
                    "secondId": nxt["id"],
                    "outputGapMs": round(max(0.0, gap), 1),
                    "atOutputMs": round(latest_ending["outputEndMs"], 1),
                })
            if nxt["outputEndMs"] > latest_ending["outputEndMs"]:
                latest_ending = nxt

    activity = context.get("activity") or []
    clicks = sum(1 for item in activity if item.get("kind") == "click")
    scrolls = sum(1 for item in activity if item.get("kind") == "scroll")
    keys = sum(1 for item in activity if item.get("kind") == "key")
    screen_gaps = context.get("screenGaps") or []
    mixed_display_voice_over = bool(context["mixedDisplayVoiceOver"]) if "mixedDisplayVoiceOver" in context else None
    subtitles_ctx = context.get("subtitles")
    subtitle_count = int(subtitles_ctx["count"]) if isinstance(subtitles_ctx, dict) and "count" in subtitles_ctx else None
    chapter_count = len(context["chapters"]) if isinstance(context.get("chapters"), list) else None

    issues: list[dict[str, Any]] = []
    if screen_gaps:
        issues.append({"code": "screen_gaps_remaining", "severity": "error", "count": len(screen_gaps)})
    if over_limit:
        issues.append({"code": "zoom_exceeds_limit", "severity": "warning", "count": len(over_limit), "limit": max_zoom})
    if rapid_transitions:
        issues.append({"code": "rapid_zoom_transition", "severity": "warning", "count": len(rapid_transitions), "minOutputGapMs": min_zoom_gap_ms})
    if short_zooms:
        issues.append({"code": "short_zoom", "severity": "info", "count": len(short_zooms), "minOutputDurationMs": min_zoom_duration_ms})
    if mixed_display_voice_over is True:
        issues.append({"code": "mixed_display_voice_over", "severity": "info"})

    passed = not any(
        issue["severity"] == "error" or (strict and issue["severity"] == "warning")
        for issue in issues
    )

    return {
        "ok": True,
        "title": context.get("title") or project_path.stem,
        "project": str(project_path),
        "projectFingerprint": context.get("projectFingerprint"),
        "outputDurationMs": round(output_duration_ms, 1),
        "voiceOver": is_voice_over,
        "mixedDisplayVoiceOver": mixed_display_voice_over,
        "sliceCount": len(slices),
        "screenClipsCount": len(screen_clips),
        "screenGaps": screen_gaps,
        "style": {
            "backdropMode": style.get("backdropMode"),
            "canvasAspect": style.get("canvasAspect"),
            "screenFraming": style.get("screenFraming"),
            "cropNormalized": style.get("cropNormalized"),
            "pointerClickVisible": style.get("pointerClickVisible"),
            "defaultZoomLevel": style.get("defaultZoomLevel"),
            "cameraHidden": style.get("cameraHidden"),
        },
        "zooms": {
            "count": len(all_zooms),
            "visibleCount": len(visible),
            "recordedCount": recorded_count,
            "userCount": user_count,
            "maxLevel": round(max_level, 3),
            "overLimit": over_limit,
            "shortZooms": short_zooms,
            "rapidTransitions": rapid_transitions,
        },
        "activity": {"clickCount": clicks, "scrollCount": scrolls, "keyCount": keys},
        "subtitles": {
            "count": subtitle_count,
            "enabled": subtitles_cfg.get("enabled"),
            "fontScale": subtitles_cfg.get("fontScale"),
            "boxOpacity": subtitles_cfg.get("boxOpacity"),
            "chapterCount": chapter_count,
            "chapterProgressEnabled": subtitles_cfg.get("chapterProgressEnabled"),
        },
        "issues": issues,
        "strict": strict,
        "passed": passed,
    }


def probe_native_audit_capabilities(cli: str) -> dict[str, bool]:
    has_audit = cli_supports_command(cli, "audit")
    if not has_audit:
        return {"audit": False, "min_zoom_duration_ms": False, "strict": False}
    return {
        "audit": True,
        "min_zoom_duration_ms": cli_supports_option(cli, ["audit"], "min-zoom-duration-ms"),
        "strict": cli_supports_option(cli, ["audit"], "strict"),
    }


def audit_project_metadata(
    project_path: Path,
    *,
    cli: str = "oilstudio",
    max_zoom: float = 1.25,
    min_zoom_gap_ms: float = 1800.0,
    min_zoom_duration_ms: float = 1500.0,
    strict: bool = False,
    plan_path: Optional[Path] = None,
    use_native_audit: Optional[bool] = None,
    native_capabilities: Optional[dict[str, bool]] = None,
    runner: Callable[..., dict[str, Any]] = run_cli_json,
) -> dict[str, Any]:
    """Run Layer 1 metadata audit on one project via native `oilstudio audit` or context fallback."""
    resolved = project_path.expanduser()
    if native_capabilities is not None:
        caps = native_capabilities
    elif use_native_audit is True:
        caps = {"audit": True, "min_zoom_duration_ms": True, "strict": True}
    elif use_native_audit is False:
        caps = {"audit": False, "min_zoom_duration_ms": False, "strict": False}
    else:
        caps = probe_native_audit_capabilities(cli)
    native = bool(caps.get("audit"))
    supports_duration = bool(caps.get("min_zoom_duration_ms"))
    supports_strict = bool(caps.get("strict"))
    if native and ((abs(min_zoom_duration_ms - 1500.0) > 0.5 and not supports_duration) or (strict and not supports_strict)):
        native = False
    if native:
        args = [
            "audit", str(resolved),
            "--max-zoom", str(max_zoom),
            "--min-zoom-gap-ms", str(min_zoom_gap_ms),
        ]
        if supports_duration:
            args += ["--min-zoom-duration-ms", str(min_zoom_duration_ms)]
        if strict and supports_strict:
            args.append("--strict")
        if plan_path is not None:
            args += ["--plan", str(plan_path.expanduser())]
        result = runner(cli, *args)
        result["project"] = str(resolved)
        return result

    with tempfile.TemporaryDirectory(prefix="oil-studio-audit-") as tmp:
        ctx_file = Path(tmp) / "context.json"
        ctx_args = ["context", str(resolved), "--no-pauses", "--out", str(ctx_file)]
        if plan_path is not None:
            ctx_args += ["--plan", str(plan_path.expanduser())]
        runner(cli, *ctx_args)
        context = json.loads(ctx_file.read_text(encoding="utf-8"))
        settings = runner(cli, "settings", "get", str(resolved))
        return audit_from_context_and_settings(
            resolved,
            context,
            settings,
            max_zoom=max_zoom,
            min_zoom_gap_ms=min_zoom_gap_ms,
            min_zoom_duration_ms=min_zoom_duration_ms,
            strict=strict,
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit Oil Studio projects in parallel and generate state-transition review strips."
    )
    parser.add_argument("projects", nargs="+", type=Path, help="One or more .oilstudio project paths")
    parser.add_argument("--max-zoom", type=float, default=1.25, help="Advisory zoom level threshold (default: 1.25)")
    parser.add_argument("--min-zoom-gap-ms", type=float, default=1800.0, help="Advisory minimum gap between zooms in output ms (default: 1800)")
    parser.add_argument("--min-zoom-duration-ms", type=float, default=1500.0, help="Advisory minimum zoom hold in output ms (default: 1500)")
    parser.add_argument("--strict", action="store_true", help="Treat advisory zoom warnings as audit failures (exit 2)")
    parser.add_argument("--plan", type=Path, help="Optional unapplied editing plan JSON (single project only)")
    parser.add_argument("--transitions", help="Comma-separated output timestamps (ms) for transition contact strips")
    parser.add_argument("--transitions-from-report", type=Path, help="Read transition timestamps from a record_playbook.py report JSON")
    parser.add_argument("--offsets", help="Comma-separated frame offsets in ms around each transition (default: -300,100,600,1500)")
    parser.add_argument("--strip-dir", type=Path, help="Directory where transition contact strips will be saved (single project only)")
    parser.add_argument("--shards", type=int, default=0, help="Split transition strips into N parallel blind-review shards")
    parser.add_argument("--workers", type=int, default=4, help="Parallel worker count (default: 4)")
    parser.add_argument("--cli", default="oilstudio", help="Path to oilstudio CLI binary")
    parser.add_argument("--out", type=Path, help="Optional JSON report output path (must be outside .oilstudio packages)")
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting an existing --out report file")
    args = parser.parse_args()

    try:
        if len(args.projects) > 1 and (args.plan is not None or args.strip_dir is not None):
            raise AuditError("--plan and --strip-dir only apply when auditing a single project.")
        if args.out is not None:
            out_path = require_outside_project(args.out, "--out")
            if out_path.exists() and not args.overwrite:
                raise AuditError(f"Output file already exists (pass --overwrite to replace): {out_path}")
        offsets_ms = parse_offsets_arg(args.offsets)
        native_caps = probe_native_audit_capabilities(args.cli)
        workers = max(1, args.workers)
        audits_by_index: dict[int, dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=min(workers, len(args.projects))) as pool:
            future_map = {
                pool.submit(
                    audit_project_metadata,
                    proj,
                    cli=args.cli,
                    max_zoom=args.max_zoom,
                    min_zoom_gap_ms=args.min_zoom_gap_ms,
                    min_zoom_duration_ms=args.min_zoom_duration_ms,
                    strict=args.strict,
                    plan_path=args.plan,
                    native_capabilities=native_caps,
                ): idx
                for idx, proj in enumerate(args.projects)
            }
            for fut in as_completed(future_map):
                idx = future_map[fut]
                audits_by_index[idx] = fut.result()

        results = [audits_by_index[i] for i in range(len(args.projects))]
        strips: list[dict[str, Any]] = []
        review_shards: list[dict[str, Any]] = []

        if args.strip_dir is not None:
            transitions = parse_transitions_arg(args.transitions)
            if args.transitions_from_report is not None:
                transitions = sorted(set(transitions + transitions_from_playbook_report(args.transitions_from_report)))
            duration_ms = float(results[0].get("outputDurationMs") or results[0].get("durationMs") or 0.0)
            if not transitions:
                over = (results[0].get("zooms") or {}).get("overLimit") or []
                rapid = (results[0].get("zooms") or {}).get("rapidTransitions") or []
                transitions = sorted({
                    *[float(item["outputStartMs"]) for item in over if "outputStartMs" in item],
                    *[float(item["atOutputMs"]) for item in rapid if "atOutputMs" in item],
                })
            if transitions:
                strips = generate_transition_strips(
                    args.projects[0].expanduser(),
                    transitions,
                    args.strip_dir.expanduser(),
                    duration_ms=duration_ms,
                    cli=args.cli,
                    plan_path=args.plan,
                    offsets_ms=offsets_ms,
                    workers=workers,
                    runner=run_cli_json,
                )
            if args.shards > 0 and strips:
                with tempfile.TemporaryDirectory(prefix="oil-studio-shards-") as tmp:
                    ctx_file = Path(tmp) / "ctx.json"
                    ctx_args = ["context", str(args.projects[0].expanduser()), "--no-pauses", "--out", str(ctx_file)]
                    if args.plan is not None:
                        ctx_args += ["--plan", str(args.plan.expanduser())]
                    run_cli_json(args.cli, *ctx_args)
                    utterances = json.loads(ctx_file.read_text(encoding="utf-8")).get("utterances") or []
                review_shards = build_review_shards(strips, utterances, args.shards)

        summary: dict[str, Any] = {
            "ok": True,
            "projectCount": len(results),
            "passedCount": sum(1 for item in results if item.get("passed") is True),
            "allPassed": all(item.get("passed") is True for item in results),
            "projects": results,
        }
        if strips:
            summary["transitionStrips"] = strips
        if review_shards:
            summary["reviewShards"] = review_shards

        encoded = json.dumps(summary, ensure_ascii=False, indent=2)
        if args.out is not None:
            atomic_write_json(args.out, summary)
        print(encoded)
        return 0 if summary["allPassed"] else 2
    except (AuditError, OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
