#!/usr/bin/env python3
"""Transition contact strip generator and sharded visual review manifest builder."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Optional

from record_playbook_support import require_outside_project


DEFAULT_TRANSITION_OFFSETS_MS = (-300, 100, 600, 1500)


def parse_transitions_arg(raw: Optional[str]) -> list[float]:
    if not raw:
        return []
    values: list[float] = []
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        num = float(token)
        if not math.isfinite(num) or num < 0:
            raise ValueError(f"Invalid transition timestamp: {token}")
        values.append(num)
    return sorted(set(values))


def parse_offsets_arg(raw: Optional[str]) -> tuple[int, ...]:
    if not raw:
        return DEFAULT_TRANSITION_OFFSETS_MS
    values: list[int] = []
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        values.append(int(token))
    if not values:
        raise ValueError("--offsets must contain at least one integer millisecond offset.")
    return tuple(values)


def transitions_from_playbook_report(report_path: Path) -> list[float]:
    """Extract output timestamps (ms) for timed actions from a record_playbook.py JSON report."""
    report = json.loads(report_path.expanduser().read_text(encoding="utf-8"))
    clip = report.get("screenClip")
    offset = float(clip.get("outputStartMs", 0.0)) if isinstance(clip, dict) else 0.0
    points: list[float] = []
    for item in report.get("timedActions") or []:
        ms = item.get("declaredMs") if item.get("declaredMs") is not None else item.get("atMs")
        if isinstance(ms, (int, float)) and math.isfinite(ms):
            points.append(max(0.0, offset + float(ms)))
    return sorted({round(p, 1) for p in points})


def tile_frames_horizontally(frame_paths: list[Path], out_path: Path, labels: Optional[list[str]] = None) -> bool:
    """Combine N frames side-by-side into a contact strip using Pillow or ffmpeg. Returns True if tiled."""
    if not frame_paths:
        return False
    out_path = require_outside_project(out_path, "transition strip")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image, ImageDraw  # type: ignore

        images = []
        try:
            for path in frame_paths:
                with Image.open(path) as raw:
                    images.append(raw.convert("RGB"))
            target_h = min(360, min(img.height for img in images))
            resized = [img.resize((max(1, int(round(img.width * target_h / img.height))), target_h)) for img in images]
            banner_h = 28 if labels else 0
            gap = 6
            total_w = sum(img.width for img in resized) + gap * (len(resized) - 1)
            canvas = Image.new("RGB", (total_w, target_h + banner_h), (18, 20, 24))
            draw = ImageDraw.Draw(canvas)
            cursor_x = 0
            for idx, img in enumerate(resized):
                canvas.paste(img, (cursor_x, banner_h))
                if labels and idx < len(labels):
                    draw.text((cursor_x + 8, 6), labels[idx], fill=(240, 244, 248))
                cursor_x += img.width + gap
            canvas.save(out_path)
            return True
        finally:
            for img in images:
                img.close()
    except Exception:
        pass

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and len(frame_paths) >= 2:
        inputs: list[str] = []
        for path in frame_paths:
            inputs += ["-i", str(path)]
        scale_chain = ";".join(f"[{i}:v]scale=-2:360[v{i}]" for i in range(len(frame_paths)))
        stack_in = "".join(f"[v{i}]" for i in range(len(frame_paths)))
        filt = f"{scale_chain};{stack_in}hstack=inputs={len(frame_paths)}[out]"
        proc = subprocess.run(
            [ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", filt, "-map", "[out]", str(out_path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        return proc.returncode == 0 and out_path.exists()
    return False


def generate_transition_strips(
    project_path: Path,
    transition_times_ms: list[float],
    strip_dir: Path,
    *,
    duration_ms: float,
    cli: str = "oilstudio",
    plan_path: Optional[Path] = None,
    offsets_ms: tuple[int, ...] = DEFAULT_TRANSITION_OFFSETS_MS,
    workers: int = 4,
    runner: Callable[..., dict[str, Any]],
) -> list[dict[str, Any]]:
    """Extract offset frames in parallel and tile each transition into a 1xN contact strip."""
    if not transition_times_ms or duration_ms <= 0:
        return []
    strip_dir = require_outside_project(strip_dir, "strip directory")
    strip_dir.mkdir(parents=True, exist_ok=True)
    max_ms = max(0.0, duration_ms - 50.0)
    jobs: list[tuple[int, int, float, Path]] = []
    per_transition: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="oil-studio-strips-") as tmp:
        tmp_dir = Path(tmp)
        for t_idx, center_ms in enumerate(transition_times_ms):
            frame_entries: list[dict[str, Any]] = []
            for o_idx, delta in enumerate(offsets_ms):
                sample_ms = round(min(max_ms, max(0.0, center_ms + delta)), 1)
                frame_path = tmp_dir / f"t{t_idx:03d}_{o_idx}.png"
                jobs.append((t_idx, o_idx, sample_ms, frame_path))
                sign = "+" if delta >= 0 else ""
                frame_entries.append({
                    "offsetMs": delta,
                    "outputMs": sample_ms,
                    "label": f"{sign}{delta}ms ({sample_ms / 1000:.2f}s)",
                    "tempPath": frame_path,
                })
            per_transition.append({"index": t_idx, "transitionMs": round(center_ms, 1), "samples": frame_entries})

        def extract(sample_ms: float, out_path: Path) -> None:
            args = ["frame", str(project_path), "--output-ms", str(sample_ms), "--out", str(out_path), "--overwrite"]
            if plan_path is not None:
                args += ["--plan", str(plan_path)]
            runner(cli, *args)

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [pool.submit(extract, sample_ms, frame_path) for _, _, sample_ms, frame_path in jobs]
            for fut in as_completed(futures):
                fut.result()

        results: list[dict[str, Any]] = []
        for entry in per_transition:
            idx = entry["index"]
            t_ms = entry["transitionMs"]
            paths = [s["tempPath"] for s in entry["samples"]]
            labels = [s["label"] for s in entry["samples"]]
            strip_path = strip_dir / f"transition_{idx + 1:02d}_{int(round(t_ms))}ms.png"
            tiled = tile_frames_horizontally(paths, strip_path, labels=labels)
            if tiled:
                results.append({
                    "index": idx,
                    "transitionMs": t_ms,
                    "stripPath": str(strip_path),
                    "samples": [{"offsetMs": s["offsetMs"], "outputMs": s["outputMs"]} for s in entry["samples"]],
                })
            else:
                saved_frames: list[str] = []
                for o_idx, s in enumerate(entry["samples"]):
                    dest = strip_dir / f"transition_{idx + 1:02d}_{int(round(t_ms))}ms_{o_idx}.png"
                    shutil.copy2(s["tempPath"], dest)
                    saved_frames.append(str(dest))
                results.append({
                    "index": idx,
                    "transitionMs": t_ms,
                    "frames": saved_frames,
                    "samples": [{"offsetMs": s["offsetMs"], "outputMs": s["outputMs"]} for s in entry["samples"]],
                })
        return results


def build_review_shards(
    items: list[dict[str, Any]],
    utterances: list[dict[str, Any]],
    shard_count: int,
) -> list[dict[str, Any]]:
    """Pair transition strips with aligned spoken context and split evenly into N review shards."""
    if not items or shard_count <= 0:
        return []
    enriched: list[dict[str, Any]] = []
    for item in items:
        t_ms = float(item.get("transitionMs", 0.0))
        spoken = [
            str(u.get("text") or "").strip()
            for u in utterances
            if u.get("outputStartMs") is not None and u.get("outputEndMs") is not None
            and float(u["outputEndMs"]) >= t_ms - 2000.0
            and float(u["outputStartMs"]) <= t_ms + 2500.0
            and str(u.get("text") or "").strip()
        ]
        enriched.append({**item, "spokenContext": " ".join(spoken)})

    count = min(shard_count, len(enriched))
    chunk = math.ceil(len(enriched) / count)
    shards: list[dict[str, Any]] = []
    for idx in range(count):
        slice_items = enriched[idx * chunk:(idx + 1) * chunk]
        if slice_items:
            shards.append({"shard": idx + 1, "itemCount": len(slice_items), "items": slice_items})
    return shards
