#!/usr/bin/env python3
"""Declarative multi-shot recording pipeline: serial capture overlapped with parallel post-processing."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
from concurrent.futures import Future, ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable, Optional

import audit_project
from batch_record_manifest import (
    PROFILES,
    SAFE_SHOT_ID,
    BatchRecordError,
    can_reuse_cached,
    deep_merge,
    load_manifest,
    resolve_manifest_path,
    resolve_shot_playbook,
    resolved_max_zoom,
    shot_fingerprint,
)
import record_playbook
from record_playbook_support import atomic_write_json, parse_cli_json_output, require_outside_project


def run_playbook_subprocess(playbook_file: Path, report_file: Path, cli: str) -> dict[str, Any]:
    script = Path(__file__).with_name("record_playbook.py")
    cmd = [sys.executable, "-B", str(script), "--playbook", str(playbook_file),
           "--out-report", str(report_file), "--cli", cli]
    child_env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=child_env,
        timeout=1800,
    )
    if report_file.exists():
        report = json.loads(report_file.read_text(encoding="utf-8"))
    else:
        report = parse_cli_json_output(proc.stdout, proc.stderr) or {"ok": False, "error": (proc.stderr or proc.stdout)[-500:]}
    if proc.returncode != 0 or not report.get("ok"):
        raise BatchRecordError(f"Playbook failed: {report.get('error') or (proc.stderr or proc.stdout)[-500:]}")
    return report


def export_shot(
    project_path: Path,
    export_out: Path,
    export_cfg: dict[str, Any],
    *,
    cli: str,
    semaphore: threading.Semaphore,
    overwrite: bool = False,
    runner: Callable[..., dict[str, Any]] = audit_project.run_cli_json,
) -> dict[str, Any]:
    export_out = require_outside_project(export_out, "exportOut")
    if export_out.exists() and not overwrite:
        raise BatchRecordError(f"Export target already exists (pass --overwrite to replace): {export_out}")
    export_out.parent.mkdir(parents=True, exist_ok=True)
    args = ["export", str(project_path), "--out", str(export_out)]
    if overwrite:
        args.append("--overwrite")
    for opt_key, flag in (
        ("aspect", "--aspect"),
        ("resolution", "--resolution"),
        ("fps", "--fps"),
        ("subtitles", "--subtitles"),
        ("quality", "--quality"),
        ("codec", "--codec"),
        ("format", "--format"),
    ):
        if export_cfg.get(opt_key) is not None:
            args += [flag, str(export_cfg[opt_key])]
    if export_cfg.get("srt") is True:
        args.append("--srt")
    elif export_cfg.get("srt") is False:
        args.append("--no-srt")
    with semaphore:
        return runner(cli, *args, timeout=1800)


def _has_pending_proposals(playbook_report: dict[str, Any]) -> bool:
    for key in (
        "settings",
        "settingsSubmission",
        "idleSubmission",
        "idleRefinement",
        "planSubmission",
        "subtitleSubmission",
        "chapterSubmission",
    ):
        value = playbook_report.get(key)
        if isinstance(value, dict) and value.get("autoApplied") is False:
            return True
    return False


def post_process_shot(
    shot_id: str,
    project_path: Path,
    *,
    shot: dict[str, Any],
    defaults: dict[str, Any],
    is_attach: bool,
    resolved_export_out: Optional[Path],
    playbook_report: dict[str, Any],
    fingerprint: str,
    cli: str,
    native_audit_caps: dict[str, bool],
    strict: bool,
    overwrite: bool,
    export_semaphore: threading.Semaphore,
    strip_root: Optional[Path],
    cli_runner: Callable[..., dict[str, Any]] = audit_project.run_cli_json,
) -> dict[str, Any]:
    started = time.monotonic()
    max_zoom = resolved_max_zoom(shot, defaults)
    pending_approval = _has_pending_proposals(playbook_report)

    audit_result = audit_project.audit_project_metadata(
        project_path,
        cli=cli,
        max_zoom=max_zoom,
        strict=strict,
        native_capabilities=native_audit_caps,
        runner=cli_runner,
    )

    strips: list[dict[str, Any]] = []
    verify_times = [float(t) for t in (shot.get("verifyAtMs") or [])]
    if strip_root is not None and verify_times:
        duration_ms = float(audit_result.get("outputDurationMs") or audit_result.get("durationMs") or 0.0)
        strips = audit_project.generate_transition_strips(
            project_path,
            verify_times,
            strip_root / shot_id,
            duration_ms=duration_ms,
            cli=cli,
            workers=2,
            runner=cli_runner,
        )

    export_result: Optional[dict[str, Any]] = None
    if resolved_export_out is not None and not is_attach:
        if pending_approval:
            export_result = {
                "skipped": True,
                "reason": "Pending proposal approval in Oil Studio; approve changes before exporting.",
            }
        else:
            export_cfg = deep_merge(defaults.get("export") or {}, shot.get("export") or {})
            export_result = export_shot(
                project_path,
                resolved_export_out,
                export_cfg,
                cli=cli,
                semaphore=export_semaphore,
                overwrite=overwrite,
                runner=cli_runner,
            )

    return {
        "id": shot_id,
        "ok": True,
        "status": "pending_approval" if pending_approval else "complete",
        "pendingApproval": pending_approval,
        "cached": False,
        "fingerprint": fingerprint,
        "project": str(project_path),
        "recordingDurationMs": playbook_report.get("recordingDurationMs"),
        "postProcessSeconds": round(time.monotonic() - started, 2),
        "audit": audit_result,
        "passed": False if pending_approval else bool(audit_result.get("passed")),
        "transitionStrips": strips,
        "export": export_result,
    }


def run_batch(
    manifest_path: Path,
    *,
    only: Optional[set[str]] = None,
    resume: bool = False,
    dry_run: bool = False,
    overwrite: bool = False,
    strict: bool = False,
    state_path: Optional[Path] = None,
    strip_root: Optional[Path] = None,
    post_workers: int = 3,
    export_workers: int = 1,
    cli_override: Optional[str] = None,
    record_runner: Callable[[Path, Path, str], dict[str, Any]] = run_playbook_subprocess,
    cli_runner: Callable[..., dict[str, Any]] = audit_project.run_cli_json,
) -> dict[str, Any]:
    manifest = load_manifest(manifest_path)
    manifest_dir = manifest_path.expanduser().resolve().parent
    defaults = manifest.get("defaults") or {}
    # Never launch an executable selected by an untrusted manifest; only honor the caller's --cli.
    cli = cli_override or "oilstudio"
    shots = manifest["shots"]
    if only:
        unknown = only - {shot["id"] for shot in shots}
        if unknown:
            raise BatchRecordError(f"Unknown shot id(s) in --only: {', '.join(sorted(unknown))}")

    resolved_state_path = require_outside_project(state_path, "--state") if state_path is not None else None
    resolved_strip_root = require_outside_project(strip_root, "--strip-dir") if strip_root is not None else None

    previous_state: dict[str, dict[str, Any]] = {}
    if resolved_state_path is not None and resolved_state_path.exists():
        try:
            loaded = json.loads(resolved_state_path.read_text(encoding="utf-8"))
            for item in loaded.get("shots") or []:
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    previous_state[item["id"]] = item
        except (OSError, json.JSONDecodeError):
            pass

    resolved_shots: list[tuple[dict[str, Any], dict[str, Any], str, bool, Optional[Path]]] = []
    seen_exports: set[Path] = set()
    for shot in shots:
        resolved_book = resolve_shot_playbook(manifest_dir, defaults, shot)
        is_attach = "attach" in resolved_book
        export_out: Optional[Path] = None
        if shot.get("exportOut") and not is_attach:
            export_out = require_outside_project(resolve_manifest_path(manifest_dir, shot["exportOut"]), f"Shot {shot['id']}.exportOut")
            if export_out in seen_exports:
                raise BatchRecordError(f"Duplicate exportOut target across shots: {export_out}")
            seen_exports.add(export_out)
        fp = shot_fingerprint(resolved_book, shot, defaults, resolved_export_out=export_out, strict=strict)
        selected = (not only) or (shot["id"] in only)
        if selected and export_out is not None and export_out.exists() and not overwrite:
            prev = previous_state.get(shot["id"])
            reusable = resume and prev is not None and can_reuse_cached(
                prev, fp, is_attach=is_attach, resolved_export_out=export_out,
                strip_root=resolved_strip_root, verify_times=shot.get("verifyAtMs") or [],
            )
            if not reusable:
                raise BatchRecordError(f"Shot {shot['id']}: exportOut already exists (pass --overwrite to replace): {export_out}")
        resolved_shots.append((shot, resolved_book, fp, is_attach, export_out))

    if dry_run:
        return {
            "ok": True,
            "dryRun": True,
            "shotCount": len(resolved_shots),
            "selected": [shot["id"] for shot, _, _, _, _ in resolved_shots if not only or shot["id"] in only],
            "fingerprints": {shot["id"]: fp for shot, _, fp, _, _ in resolved_shots},
        }

    native_audit_caps = audit_project.probe_native_audit_capabilities(cli)
    export_sem = threading.Semaphore(max(1, export_workers))
    state_lock = threading.Lock()
    results_by_id: dict[str, dict[str, Any]] = dict(previous_state)
    pending: dict[str, tuple[Future[dict[str, Any]], Optional[str]]] = {}
    wall_start = time.monotonic()

    def build_summary(overall_ok: bool) -> dict[str, Any]:
        ordered = [results_by_id[shot["id"]] for shot, _, _, _, _ in resolved_shots if shot["id"] in results_by_id]
        return {
            "ok": overall_ok,
            "manifest": str(manifest_path),
            "wallSeconds": round(time.monotonic() - wall_start, 2),
            "shotCount": len(ordered),
            "allPassed": bool(ordered) and all(item.get("ok") is True and item.get("passed") is True for item in ordered),
            "shots": ordered,
        }

    def persist_state(overall_ok: bool) -> None:
        if resolved_state_path is None:
            return
        with state_lock:
            atomic_write_json(resolved_state_path, build_summary(overall_ok))

    def collect_future(shot_id: str, future: Future[dict[str, Any]]) -> None:
        try:
            outcome = future.result()
        except Exception as exc:
            base = results_by_id.get(shot_id, {"id": shot_id})
            outcome = {**base, "id": shot_id, "ok": False, "status": "failed", "passed": False, "error": str(exc)}
        with state_lock:
            results_by_id[shot_id] = outcome
        persist_state(False)

    any_failure = False
    with tempfile.TemporaryDirectory(prefix="oil-studio-batch-") as tmp, \
            ThreadPoolExecutor(max_workers=max(1, post_workers)) as pool:
        tmp_dir = Path(tmp)
        for shot, resolved_book, fp, is_attach, export_out in resolved_shots:
            shot_id = shot["id"]
            if only and shot_id not in only:
                continue
            if resume and shot_id in previous_state and can_reuse_cached(
                previous_state[shot_id], fp, is_attach=is_attach, resolved_export_out=export_out,
                strip_root=resolved_strip_root, verify_times=shot.get("verifyAtMs") or [],
            ):
                with state_lock:
                    results_by_id[shot_id] = {**previous_state[shot_id], "cached": True}
                persist_state(False)
                continue

            attach_target = str(Path(resolved_book["attach"]["project"]).expanduser().resolve()) if is_attach else None
            if attach_target is not None:
                for prev_id, (prev_fut, prev_target) in list(pending.items()):
                    if prev_target == attach_target:
                        collect_future(prev_id, prev_fut)
                        if results_by_id[prev_id].get("ok") is not True:
                            any_failure = True
                        del pending[prev_id]

            pb_file = tmp_dir / f"{shot_id}.playbook.json"
            rp_file = tmp_dir / f"{shot_id}.report.json"
            pb_file.write_text(json.dumps(resolved_book, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                pb_report = record_runner(pb_file, rp_file, cli)
                project_path = Path(pb_report["project"])
            except Exception as exc:
                any_failure = True
                with state_lock:
                    results_by_id[shot_id] = {
                        "id": shot_id, "ok": False, "status": "failed", "passed": False,
                        "cached": False, "fingerprint": fp, "error": str(exc),
                    }
                persist_state(False)
                break

            with state_lock:
                results_by_id[shot_id] = {
                    "id": shot_id, "ok": False, "status": "recorded", "passed": False,
                    "cached": False, "fingerprint": fp, "project": str(project_path),
                }
            persist_state(False)
            fut = pool.submit(
                post_process_shot,
                shot_id,
                project_path,
                shot=shot,
                defaults=defaults,
                is_attach=is_attach,
                resolved_export_out=export_out,
                playbook_report=pb_report,
                fingerprint=fp,
                cli=cli,
                native_audit_caps=native_audit_caps,
                strict=strict,
                overwrite=overwrite,
                export_semaphore=export_sem,
                strip_root=resolved_strip_root,
                cli_runner=cli_runner,
            )
            pending[shot_id] = (fut, attach_target)

        for shot_id, (future, _) in pending.items():
            collect_future(shot_id, future)
            if results_by_id[shot_id].get("ok") is not True:
                any_failure = True

    summary = build_summary(not any_failure)
    persist_state(not any_failure)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Record multiple Playbook shots serially while overlapping post-processing, auditing, and export."
    )
    parser.add_argument("--manifest", required=True, type=Path, help="Batch shotlist manifest JSON")
    parser.add_argument("--only", help="Comma-separated shot IDs to run")
    parser.add_argument("--resume", action="store_true", help="Reuse unchanged passing shots from --state when outputs exist")
    parser.add_argument("--dry-run", action="store_true", help="Validate manifest and all referenced playbooks without recording")
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting existing exportOut files")
    parser.add_argument("--strict", action="store_true", help="Fail shot audits on advisory zoom warnings")
    parser.add_argument("--state", type=Path, help="Path to persist/load batch execution state JSON")
    parser.add_argument("--strip-dir", type=Path, help="Root directory for per-shot transition contact strips")
    parser.add_argument("--post-workers", type=int, default=3, help="Background post-processing workers (default: 3)")
    parser.add_argument("--export-workers", type=int, default=1, help="Concurrent export limit (default: 1)")
    parser.add_argument("--cli", help="Optional override for oilstudio CLI binary")
    args = parser.parse_args()

    try:
        only_set = {tok.strip() for tok in args.only.split(",") if tok.strip()} if args.only else None
        summary = run_batch(
            args.manifest.expanduser(),
            only=only_set,
            resume=args.resume,
            dry_run=args.dry_run,
            overwrite=args.overwrite,
            strict=args.strict,
            state_path=args.state,
            strip_root=args.strip_dir,
            post_workers=args.post_workers,
            export_workers=args.export_workers,
            cli_override=args.cli,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if not summary.get("ok"):
            return 1
        if args.dry_run:
            return 0
        return 0 if summary.get("allPassed") else 2
    except (BatchRecordError, record_playbook.PlaybookError, audit_project.AuditError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
