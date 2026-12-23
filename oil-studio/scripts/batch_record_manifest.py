#!/usr/bin/env python3
"""Manifest loading, validation, profile merging, and fingerprint helpers for batch_record.py."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import copy
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any, Optional

import record_playbook


SAFE_SHOT_ID = re.compile(r"^[A-Za-z0-9._-]+$")

# Opt-in profiles. When omitted, each playbook preserves Oil Studio's default auto-zoom and click ripples.
PROFILES: dict[str, dict[str, Any]] = {
    "balanced": {
        "autoZoom": "replace",
        "settings": {"style": {"pointerClickVisible": True, "defaultZoomLevel": 1.2}},
        "maxZoomLevel": 1.28,
    },
    "subtle": {
        "autoZoom": "replace",
        "settings": {"style": {"pointerClickVisible": True, "defaultZoomLevel": 1.18}},
        "maxZoomLevel": 1.25,
    },
    "interactive": {
        "autoZoom": "replace",
        "settings": {"style": {"pointerClickVisible": True, "defaultZoomLevel": 1.22}},
        "maxZoomLevel": 1.3,
    },
    "calm": {
        "autoZoom": "off",
        "settings": {"style": {"pointerClickVisible": False}},
        "maxZoomLevel": 1.05,
    },
}


class BatchRecordError(Exception):
    pass


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def resolve_manifest_path(manifest_dir: Path, raw: str) -> Path:
    expanded = Path(raw).expanduser()
    return expanded.resolve() if expanded.is_absolute() else (manifest_dir / expanded).resolve()


def _validate_positive_zoom(value: Any, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not (1.0 <= value <= 3.0):
        raise BatchRecordError(f"{label} must be a finite number in [1, 3].")


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BatchRecordError(f"Failed to read manifest {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("shots"), list) or not data["shots"]:
        raise BatchRecordError("Manifest must be a JSON object with a non-empty 'shots' list.")
    defaults = data.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise BatchRecordError("Manifest 'defaults' must be a JSON object.")
    if "profile" in defaults and defaults["profile"] is not None and defaults["profile"] not in PROFILES:
        raise BatchRecordError(f"Unsupported default profile '{defaults['profile']}'. Use: {', '.join(sorted(PROFILES))}")
    if "maxZoomLevel" in defaults and defaults["maxZoomLevel"] is not None:
        _validate_positive_zoom(defaults["maxZoomLevel"], "defaults.maxZoomLevel")
    if "export" in defaults and defaults["export"] is not None and not isinstance(defaults["export"], dict):
        raise BatchRecordError("defaults.export must be a JSON object.")

    seen: set[str] = set()
    for idx, shot in enumerate(data["shots"]):
        if not isinstance(shot, dict) or not isinstance(shot.get("id"), str) or not shot["id"].strip():
            raise BatchRecordError(f"shots[{idx}] requires a non-empty string 'id'.")
        shot_id = shot["id"]
        if not SAFE_SHOT_ID.fullmatch(shot_id) or shot_id in (".", "..") or ".." in shot_id:
            raise BatchRecordError(f"Invalid shot id '{shot_id}': use only letters, digits, '.', '_' or '-' without '..'.")
        if shot_id in seen:
            raise BatchRecordError(f"Duplicate shot id: {shot_id}")
        seen.add(shot_id)
        if not isinstance(shot.get("playbook"), str) or not shot["playbook"].strip():
            raise BatchRecordError(f"Shot {shot_id} requires a 'playbook' path.")
        profile = shot.get("profile") if "profile" in shot else defaults.get("profile")
        if profile is not None and profile not in PROFILES:
            raise BatchRecordError(f"Shot {shot_id} has unsupported profile '{profile}'. Use: {', '.join(sorted(PROFILES))}")
        if "maxZoomLevel" in shot and shot["maxZoomLevel"] is not None:
            _validate_positive_zoom(shot["maxZoomLevel"], f"Shot {shot_id}.maxZoomLevel")
        if "export" in shot and shot["export"] is not None and not isinstance(shot["export"], dict):
            raise BatchRecordError(f"Shot {shot_id}.export must be a JSON object.")
        if "exportOut" in shot and shot["exportOut"] is not None:
            if not isinstance(shot["exportOut"], str) or not shot["exportOut"].strip():
                raise BatchRecordError(f"Shot {shot_id}.exportOut must be a non-empty path string.")
        if "verifyAtMs" in shot and shot["verifyAtMs"] is not None:
            times = shot["verifyAtMs"]
            if not isinstance(times, list) or any(
                isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t) or t < 0 for t in times
            ):
                raise BatchRecordError(f"Shot {shot_id}.verifyAtMs must be a list of non-negative finite numbers.")
    return data


def resolve_shot_playbook(manifest_dir: Path, defaults: dict[str, Any], shot: dict[str, Any]) -> dict[str, Any]:
    playbook_path = resolve_manifest_path(manifest_dir, shot["playbook"])
    try:
        book = json.loads(playbook_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BatchRecordError(f"Shot {shot['id']}: failed to read playbook {playbook_path}: {exc}") from exc
    profile_name = shot.get("profile") if "profile" in shot else defaults.get("profile")
    profile = PROFILES[profile_name] if profile_name else None

    merged = copy.deepcopy(book)
    if profile is not None:
        merged.setdefault("autoZoom", profile["autoZoom"])
    # Merge precedence: profile < defaults < playbook < shot.
    combined_settings: dict[str, Any] = {}
    if profile and profile.get("settings"):
        combined_settings = deep_merge(combined_settings, profile["settings"])
    if defaults.get("settings"):
        combined_settings = deep_merge(combined_settings, defaults["settings"])
    if merged.get("settings"):
        combined_settings = deep_merge(combined_settings, merged["settings"])
    if shot.get("settings"):
        combined_settings = deep_merge(combined_settings, shot["settings"])
    if combined_settings:
        merged["settings"] = combined_settings
    attach_base = playbook_path.parent
    if "attach" in shot and "attach" not in merged:
        merged["attach"] = copy.deepcopy(shot["attach"])
        attach_base = manifest_dir
    if isinstance(merged.get("attach"), dict):
        attach_cfg = merged["attach"]
        for key in ("project", "plan"):
            if isinstance(attach_cfg.get(key), str) and attach_cfg[key].strip():
                attach_cfg[key] = str(resolve_manifest_path(attach_base, attach_cfg[key]))
    browser_cfg = merged.get("browser")
    if isinstance(browser_cfg, dict) and isinstance(browser_cfg.get("localServer"), dict):
        ls_cfg = browser_cfg["localServer"]
        if isinstance(ls_cfg.get("root"), str) and ls_cfg["root"].strip():
            ls_cfg["root"] = str(resolve_manifest_path(playbook_path.parent, ls_cfg["root"]))
    record_playbook.validate_playbook(merged)
    return merged


def resolved_max_zoom(shot: dict[str, Any], defaults: dict[str, Any]) -> float:
    if shot.get("maxZoomLevel") is not None:
        return float(shot["maxZoomLevel"])
    if defaults.get("maxZoomLevel") is not None:
        return float(defaults["maxZoomLevel"])
    profile_name = shot.get("profile") if "profile" in shot else defaults.get("profile")
    if profile_name and profile_name in PROFILES:
        return float(PROFILES[profile_name]["maxZoomLevel"])
    return 1.28


def shot_fingerprint(
    resolved_playbook: dict[str, Any],
    shot: dict[str, Any],
    defaults: dict[str, Any],
    *,
    resolved_export_out: Optional[Path],
    strict: bool,
) -> str:
    payload = {
        "playbook": resolved_playbook,
        "profile": shot.get("profile") if "profile" in shot else defaults.get("profile"),
        "exportOut": str(resolved_export_out) if resolved_export_out is not None else None,
        "export": deep_merge(defaults.get("export") or {}, shot.get("export") or {}),
        "verifyAtMs": shot.get("verifyAtMs") or [],
        "maxZoomLevel": resolved_max_zoom(shot, defaults),
        "strict": strict,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def can_reuse_cached(
    entry: dict[str, Any],
    fingerprint: str,
    *,
    is_attach: bool,
    resolved_export_out: Optional[Path],
    strip_root: Optional[Path],
    verify_times: list[Any],
) -> bool:
    if not isinstance(entry, dict) or not entry.get("ok") or entry.get("passed") is not True:
        return False
    if entry.get("fingerprint") != fingerprint:
        return False
    proj = entry.get("project")
    if not isinstance(proj, str) or not Path(proj).exists():
        return False
    if resolved_export_out is not None and not is_attach and not resolved_export_out.exists():
        return False
    if strip_root is not None and verify_times:
        strips = entry.get("transitionStrips")
        if not isinstance(strips, list) or len(strips) != len(verify_times):
            return False
        for item in strips:
            if not isinstance(item, dict):
                return False
            if "stripPath" in item and not Path(item["stripPath"]).exists():
                return False
            if "frames" in item and not all(Path(p).exists() for p in item["frames"]):
                return False
    return True
