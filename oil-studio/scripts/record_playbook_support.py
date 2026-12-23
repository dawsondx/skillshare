#!/usr/bin/env python3
"""Shared local asset server, chrome-crop calibration, package-safety, and CLI helpers."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading
from typing import Any, Optional
from urllib.parse import urlsplit


LOCAL_SERVER_TOKEN = "{{localServer}}"
CHROME_CROP_MODES = ("all", "tab-bar-only", "none")
AUTO_ZOOM_MODES = ("replace", "off", "keep")


def is_inside_project_package(path: Path) -> bool:
    """Return True if `path` or any of its resolved ancestors is inside a `.oilstudio` package."""
    resolved = path.expanduser().resolve(strict=False)
    for candidate in (resolved, *resolved.parents):
        if candidate.name.lower().endswith(".oilstudio"):
            return True
    return False


def require_outside_project(path: Path, label: str = "output path") -> Path:
    resolved = path.expanduser()
    if is_inside_project_package(resolved):
        raise ValueError(f"{label} must not point inside a .oilstudio project package: {path}")
    return resolved


def parse_cli_json_output(stdout: str, stderr: str = "") -> Optional[dict[str, Any]]:
    """Parse either a single-line trailing JSON object or a pretty-printed multi-line JSON object."""
    for text in (stdout, stderr):
        stripped = (text or "").strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        lines = [line for line in stripped.splitlines() if line.strip()]
        if lines:
            try:
                parsed = json.loads(lines[-1])
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
        # Handle progress lines followed by a multi-line JSON block starting at the last top-level '{'.
        brace = stripped.rfind("\n{")
        if brace != -1:
            try:
                parsed = json.loads(stripped[brace + 1:])
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
    return None


def resolved_chrome_crop_spec(browser_cfg: dict[str, Any]) -> Any:
    if "chromeCrop" in browser_cfg and browser_cfg["chromeCrop"] is not None:
        return browser_cfg["chromeCrop"]
    return "all" if browser_cfg.get("cropBrowserChrome", True) else "none"


def compute_browser_chrome_crop(
    browser_cfg: dict[str, Any],
    metrics: dict[str, Any],
    *,
    snapshot: Optional[dict[str, Any]] = None,
    page_url: Optional[str] = None,
) -> tuple[Optional[float], dict[str, Any]]:
    """Resolve top browser chrome crop fraction from browser config, window metrics, and optional OCR."""
    spec = resolved_chrome_crop_spec(browser_cfg)
    if spec == "none":
        return None, {"mode": "none"}
    outer_h = metrics.get("outerHeight", 0)
    inner_h = metrics.get("innerHeight", 0)
    if not (outer_h > 0 and 0 < inner_h <= outer_h):
        raise ValueError("browserViewportInvalid")
    full_chrome_y = max(0.0, (outer_h - inner_h) / outer_h)
    if not (full_chrome_y < 1):
        raise ValueError("browserCropInvalid")
    if spec == "all":
        return full_chrome_y, {"mode": "all"}
    if isinstance(spec, dict):
        if "topFraction" in spec:
            crop_y = float(spec["topFraction"])
            if not (0 <= crop_y < 1):
                raise ValueError("browserCropInvalid")
            return crop_y, {"mode": "topFraction"}
        crop_y = float(spec["topPx"]) / float(outer_h)
        if not (0 <= crop_y < 1):
            raise ValueError("browserCropInvalid")
        return crop_y, {"mode": "topPx"}
    # "tab-bar-only": locate the address bar inside the chrome band via OCR.
    # The address bar sits below the tab strip, so take the lowest (largest y) matching box.
    host_token = ""
    if isinstance(page_url, str):
        parsed = urlsplit(page_url)
        host_token = (parsed.hostname or "").casefold().removeprefix("www.")
    if snapshot and isinstance(snapshot.get("text"), list) and host_token:
        candidates: list[tuple[float, float]] = []
        for item in snapshot["text"]:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").casefold()
            y = item.get("y")
            h = item.get("height")
            if not (isinstance(y, (int, float)) and isinstance(h, (int, float))):
                continue
            center_y = y + h / 2.0
            if 0.0 <= center_y <= full_chrome_y and host_token in text:
                candidates.append((float(y), float(h)))
        if candidates:
            addr_top, addr_h = max(candidates, key=lambda pair: pair[0])
            margin = min(addr_h * 0.65, addr_top * 0.5)
            crop_y = max(0.0, min(full_chrome_y, addr_top - margin))
            return crop_y, {"mode": "tab-bar-only", "method": "ocr"}
    fallback = round(full_chrome_y * 0.5, 4)
    return fallback, {"mode": "tab-bar-only", "method": "fallback"}


class LocalAssetServer:
    """Ephemeral loopback HTTP server for local demo files so address bars never leak disk paths."""

    def __init__(self, root: Path, mount: str = "/demo"):
        self.root = root.expanduser().resolve()
        normalized = "/" + mount.strip("/") if mount.strip("/") else ""
        self.mount = normalized
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.base_url: str = ""

    def start(self) -> str:
        root_dir = self.root
        mount_prefix = self.mount

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, directory=str(root_dir), **kwargs)

            def translate_path(self, path: str) -> str:
                cleaned = urlsplit(path).path
                if mount_prefix:
                    if cleaned.startswith(mount_prefix + "/"):
                        cleaned = cleaned[len(mount_prefix):]
                    elif cleaned == mount_prefix:
                        cleaned = "/"
                    else:
                        return str(root_dir / "__blocked_path__")
                resolved = Path(super().translate_path(cleaned)).resolve(strict=False)
                if resolved != root_dir and root_dir not in resolved.parents:
                    return str(root_dir / "__blocked_path__")
                return str(resolved)

            def log_message(self, format: str, *args: Any) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        self._server = server
        port = server.server_address[1]
        self._thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self._thread.start()
        self.base_url = f"http://127.0.0.1:{port}{self.mount}"
        return self.base_url

    def close(self) -> None:
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None
        if server is not None:
            try:
                server.shutdown()
            except OSError:
                pass
            if thread is not None and thread.is_alive():
                thread.join(timeout=2.0)
            try:
                server.server_close()
            except OSError:
                pass


def resolve_local_server_urls(book: dict[str, Any], base_url: str) -> None:
    def rewrite(url: str) -> str:
        return url.replace(LOCAL_SERVER_TOKEN, base_url, 1) if url.startswith(LOCAL_SERVER_TOKEN) else url

    for tab in (book.get("browser") or {}).get("tabs", []):
        if isinstance(tab.get("url"), str):
            tab["url"] = rewrite(tab["url"])
    for beat in book.get("beats", []):
        for action in beat.get("actions", []):
            if action.get("action", action.get("type")) == "open" and isinstance(action.get("url"), str):
                action["url"] = rewrite(action["url"])


def cli_supports_option(cli: str, command_parts: list[str], option_name: str) -> bool:
    """Best-effort capability probe via `<cli> <command> --help` without failing on older CLIs."""
    try:
        result = subprocess.run(
            [cli, *command_parts, "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if result.returncode != 0:
            return False
        payload = parse_cli_json_output(result.stdout) or {}
        commands = payload.get("commands") or []
        return any(option_name in (entry.get("options") or []) for entry in commands if isinstance(entry, dict))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def cli_supports_command(cli: str, command_name: str) -> bool:
    try:
        result = subprocess.run(
            [cli, *command_name.split(), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if result.returncode != 0:
            return False
        payload = parse_cli_json_output(result.stdout) or {}
        return bool(payload.get("commands"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    resolved = require_outside_project(path, "JSON output")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    tmp = resolved.with_name(f".{resolved.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, resolved)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
