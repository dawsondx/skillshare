#!/usr/bin/env python3
"""Record a browser demonstration from a JSON playbook."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import json
import math
import re
import shutil
import signal
import subprocess
import tempfile
import time
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from record_playbook_browser import StageWindowHost, WindowsStageHost, action_point, browser_call, comparable_urls_match, inject_hud, inspect_page, message, open_tab, page_metrics, run_action, run_isolated_script, selector_point, start_stage_host, switch_tab, to_window_point, wait_for_render_stability, warmup_page
from record_playbook_bridge import BrowserBridge, activate as activate_bridge
from record_playbook_support import (
    AUTO_ZOOM_MODES as _AUTO_ZOOM_MODES,
    CHROME_CROP_MODES as _CHROME_CROP_MODES,
    LOCAL_SERVER_TOKEN,
    LocalAssetServer,
    cli_supports_option,
    compute_browser_chrome_crop as _compute_browser_chrome_crop,
    require_outside_project,
    resolve_local_server_urls,
    resolved_chrome_crop_spec,
)


class PlaybookError(Exception):
    pass


ACTIONS = {"open", "click", "move", "scroll", "wheel", "input", "press", "eval", "wait", "mark", "switchTab"}
POINTER_ACTIONS = {"click", "move", "input", "wheel"}
POSITIONS = {"top-right", "bottom-left", "top-left"}
HOSTS = {"stage-window", "cdp", "browser", "ego-browser"}
AUTO_ZOOM_MODES = set(_AUTO_ZOOM_MODES)
CHROME_CROP_MODES = set(_CHROME_CROP_MODES)
# Text that must never be recorded: automation control bars and cursor captions of agent browsers, and
# browser prompts that cover the page. Matched in the pre-recording window snapshot after removing
# whitespace and case; `browser.preflightForbid` replaces the list.
DEFAULT_PREFLIGHT_FORBID: list[str] = [
    "Agent 正在控制", "终止任务", "Agent is controlling", "Agent is in control",
    "Clicking element", "Playbook click action", "Playbook move action", "Playbook input action",
    "翻译此页", "Translate this page", "正受到自动测试软件的控制", "is being controlled by automated test software",
]


def fail(message_key: str, **values: Any) -> None:
    raise PlaybookError(message(message_key, **values))


def require(condition: bool, message_key: str, **values: Any) -> None:
    if not condition:
        fail(message_key, **values)


def error_text(error: Exception) -> str:
    if isinstance(error, PlaybookError):
        return str(error)
    if isinstance(error, subprocess.TimeoutExpired):
        command = error.cmd if isinstance(error.cmd, str) else " ".join(map(str, error.cmd))
        return message("commandTimeout", command=command, timeout=error.timeout)
    if isinstance(error, json.JSONDecodeError):
        return message("runtimeJSONError", line=error.lineno, column=error.colno)
    if isinstance(error, KeyError):
        return message("missingDataField", field=error.args[0] if error.args else "")
    if isinstance(error, TypeError):
        return message("runtimeTypeError")
    if isinstance(error, OSError):
        return message("osOperationFailed", detail=error.strerror or error.filename or type(error).__name__)
    if isinstance(error, ValueError):
        return str(error)
    return message("unexpectedError", detail=str(error))


def load_playbook(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        fail("readPlaybookOS", path=path)
    except json.JSONDecodeError as exc:
        fail("readPlaybookJSON", line=exc.lineno, column=exc.colno)
    require(isinstance(value, dict), "topLevelObject")
    validate_playbook(value)
    return value


def validate_playbook(book: dict[str, Any]) -> None:
    source = book.get("source")
    require(isinstance(source, dict), "sourceObject")
    for key in ("sourceId", "app", "title"):
        if key in source:
            require(isinstance(source[key], str) and bool(source[key].strip()), "sourceFieldNonempty", key=key)
    require(any(source.get(key) for key in ("sourceId", "app", "title")), "sourceRequired")
    require("exactTitle" not in source or isinstance(source["exactTitle"], bool), "exactTitleBoolean")
    browser = book.get("browser")
    require(browser is None or isinstance(browser, dict), "browserObject")
    browser = browser or {}
    require(browser.get("host") in (None, *HOSTS), "browserHost")
    cdp_url = browser.get("cdpURL")
    require(cdp_url is None or is_loopback_http_url(cdp_url), "browserCdpURL")
    host = resolve_host(browser)
    require((host == "cdp") == (cdp_url is not None), "browserCdpURLHost")
    require(not (host == "stage-window" and "sourceId" in source), "stageSourceIdConflict")
    space = browser.get("space", browser.get("spaceId"))
    require(space is None or isinstance(space, (str, int)) and not isinstance(space, bool), "browserSpaceType")
    page_ref = browser.get("page", "p1")
    require(isinstance(page_ref, str) and (page_ref == "user" or re.fullmatch(r"p[1-9][0-9]*", page_ref)),
        "browserPageFormat")
    require(isinstance(browser.get("cropBrowserChrome", True), bool), "cropBrowserChromeBoolean")
    validate_chrome_crop(browser.get("chromeCrop"))
    require("warmupTabs" not in browser or isinstance(browser["warmupTabs"], bool), "warmupTabsBoolean")
    if "setupScript" in browser:
        require(isinstance(browser["setupScript"], str) and bool(browser["setupScript"].strip()), "setupScriptNonempty")
    local_server = browser.get("localServer")
    has_local_server = local_server is not None
    if has_local_server:
        validate_local_server(local_server)
    preflight_seconds = browser.get("preflightSeconds", 0)
    require(isinstance(preflight_seconds, (int, float)) and math.isfinite(preflight_seconds)
        and 0 <= preflight_seconds <= 10, "preflightSecondsRange")
    require("preflight" not in browser or isinstance(browser["preflight"], bool), "preflightBoolean")
    for key, message_key in (("preflightContains", "preflightContainsArray"), ("preflightForbid", "preflightForbidArray")):
        texts = browser.get(key, [])
        require(isinstance(texts, list) and all(isinstance(text, str) and bool(text.strip()) for text in texts), message_key)
    require(not (browser.get("preflightContains") or browser.get("preflightForbid")) or preflight_enabled(browser),
        "preflightTextNeedsPreflight")
    require(browser.get("scratchDir") is None or isinstance(browser.get("scratchDir"), str)
        and bool(browser["scratchDir"].strip()), "scratchDirectoryNonempty")
    tabs = browser.get("tabs", [])
    require(isinstance(tabs, list) and all(isinstance(tab, dict) and isinstance(tab.get("id"), str) and tab["id"].strip()
        and tab["id"] != "main" and is_allowed_page_url(tab.get("url"), allow_local_token=has_local_server)
        and ("setupScript" not in tab or (isinstance(tab["setupScript"], str) and bool(tab["setupScript"].strip())))
        for tab in tabs) and len({tab["id"] for tab in tabs}) == len(tabs), "browserTabs")
    require(not tabs or host != "stage-window", "tabsNeedBrowser")
    tab_ids = {"main", *(tab["id"] for tab in tabs)}
    require("autoZoom" not in book or book["autoZoom"] in AUTO_ZOOM_MODES, "autoZoomInvalid")
    settings = book.get("settings")
    require(settings is None or isinstance(settings, dict) and bool(settings), "settingsObject")
    attach = book.get("attach")
    if attach is not None:
        require(isinstance(attach, dict) and is_nonnegative_number(attach.get("atOutputMs")), "attachObject")
        require(isinstance(attach.get("project"), str) and attach["project"].rstrip("/").endswith(".oilstudio"),
            "attachProjectPath")
        require("durationMs" not in attach or is_nonnegative_number(attach["durationMs"]) and attach["durationMs"] > 0,
            "attachDurationRange")
        require("plan" not in attach or isinstance(attach["plan"], str) and bool(attach["plan"].strip()), "attachPlanPath")
        require("replaceUntilOutputMs" not in attach or is_nonnegative_number(attach["replaceUntilOutputMs"])
            and attach["replaceUntilOutputMs"] > attach["atOutputMs"], "attachReplaceRange")
    beats = book.get("beats")
    require(isinstance(beats, list) and bool(beats), "beatsNonempty")
    ids: set[str] = set()
    first_open: Optional[tuple[int, int]] = None
    for beat_index, beat in enumerate(beats):
        require(isinstance(beat, dict), "beatObject", index=beat_index)
        identifier = beat.get("id")
        require(isinstance(identifier, str) and identifier.strip(), "beatIdNonempty", index=beat_index)
        require(identifier not in ids, "duplicateBeatId", identifier=identifier)
        ids.add(identifier)
        require("subtitle" not in beat or isinstance(beat["subtitle"], str), "subtitleRequired", identifier=identifier)
        actions = beat.get("actions", [])
        require(isinstance(actions, list), "beatActionsArray", identifier=identifier)
        for action_index, action in enumerate(actions):
            validate_action(identifier, action_index, action, allow_local_token=has_local_server)
            if action.get("action", action.get("type")) == "switchTab":
                prefix = message("actionPrefix", beat_id=identifier, index=action_index)
                require(host != "stage-window", "tabsNeedBrowser")
                require(action["tab"] in tab_ids, "actionSwitchTab", prefix=prefix)
            if action.get("action", action.get("type")) == "open" and first_open is None:
                first_open = (beat_index, action_index)
            if "atMs" in action:
                prefix = message("actionPrefix", beat_id=identifier, index=action_index)
                require(attach is not None and is_nonnegative_number(action["atMs"]), "actionAtMsRange", prefix=prefix)
                require((beat_index, action_index) != (0, 0), "actionAtMsOpen", prefix=prefix)
        hud = beat.get("hud")
        if hud is not None:
            require(isinstance(hud, dict), "beatHudObject", identifier=identifier)
            require(hud.get("position", "top-right") in POSITIONS, "hudPositionInvalid", identifier=identifier)
            for key in ("badge", "title", "detail"):
                require(key not in hud or isinstance(hud[key], str), "hudFieldString", identifier=identifier, key=key)
            pills = hud.get("pills", [])
            require(isinstance(pills, list), "hudPillsArray", identifier=identifier)
            for pill in pills:
                require(isinstance(pill, dict) and isinstance(pill.get("label"), str)
                    and isinstance(pill.get("value"), str), "hudPillFields", identifier=identifier)
                color = pill.get("color")
                require(color is None or isinstance(color, str) and re.fullmatch(r"(?:#[0-9a-fA-F]{3}|#[0-9a-fA-F]{4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8})", color),
                    "hudPillColor")
        zoom = beat.get("zoom")
        if zoom is not None:
            require(isinstance(zoom, dict), "beatZoomObject", identifier=identifier)
            level = zoom.get("level")
            require(isinstance(level, (int, float)) and math.isfinite(level) and 1 <= level <= 3,
                "zoomLevelRange", identifier=identifier)
            mode = zoom.get("mode")
            require(mode is None or mode in ("auto", "manual"), "zoomModeInvalid", identifier=identifier)
            has_selector = isinstance(zoom.get("selector"), str) and bool(zoom["selector"].strip())
            has_target = isinstance(zoom.get("target"), dict)
            require(not (has_selector and has_target) and ((mode == "auto" and not has_selector and not has_target) or (mode != "auto" and (has_selector or has_target))),
                "zoomSelectorTarget", identifier=identifier)
            if has_target:
                target = zoom["target"]
                require(all(isinstance(target.get(axis), (int, float)) and math.isfinite(target[axis])
                    and 0 <= target[axis] <= 1 for axis in ("x", "y")), "zoomTargetRange", identifier=identifier)
            require(zoom.get("transition", "smooth") in ("smooth", "instant"), "zoomTransitionInvalid", identifier=identifier)
    require(first_open == (0, 0), "firstOpenRequired")


def resolve_host(browser: dict[str, Any]) -> str:
    """The browser host follows from the playbook alone, never from what happens to be installed.

    The isolated stage is the default because it never shows automation overlays. Agent browsers that
    draw a control bar while they drive the page (ego-browser) are used only when asked for by name."""
    host = browser.get("host")
    if host == "ego-browser":
        return "browser"
    if host is not None:
        return host
    if browser.get("cdpURL") is not None:
        return "cdp"
    return "browser" if browser.get("page") == "user" else "stage-window"


def preflight_enabled(browser: dict[str, Any]) -> bool:
    """Real browsers can show overlays and prompts that the playbook doesn't control, so they get a
    window snapshot check before recording unless the playbook turns it off."""
    if "preflight" in browser:
        return browser["preflight"]
    return browser.get("preflightSeconds", 0) > 0 or resolve_host(browser) != "stage-window"


def record_start_arguments(source_id: str, attach: Optional[dict[str, Any]]) -> list[str]:
    arguments = ["record", "start", "--source", source_id]
    if attach is None:
        return arguments
    arguments += ["--into", str(Path(attach["project"]).expanduser()), "--at-output-ms", str(int(round(attach["atOutputMs"])))]
    # Times are on the plan's cut timeline when the plan hasn't been applied yet.
    if attach.get("plan"):
        arguments += ["--plan", str(Path(attach["plan"]).expanduser())]
    replace_until = attach.get("replaceUntilOutputMs")
    # On the plan's timeline the take spans more of the current timeline than its own length, so an
    # older clip right after it could cover its tail once the plan applies; clear the whole span.
    if replace_until is None and attach.get("plan") and "durationMs" in attach:
        replace_until = attach["atOutputMs"] + attach["durationMs"]
    if replace_until is not None:
        arguments += ["--replace-until-output-ms", str(int(round(replace_until)))]
    return arguments


def is_loopback_http_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1") \
            and parts.port is not None and not parts.username and not parts.password and parts.path in ("", "/")
    except ValueError:
        return False


def is_nonnegative_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def is_allowed_page_url(value: Any, *, allow_local_token: bool = False) -> bool:
    if not isinstance(value, str):
        return False
    if value.startswith(("https://", "http://")):
        return True
    return allow_local_token and value.startswith(LOCAL_SERVER_TOKEN)


def validate_chrome_crop(value: Any) -> None:
    if value is None:
        return
    if isinstance(value, str):
        require(value in CHROME_CROP_MODES, "chromeCropInvalid")
        return
    require(isinstance(value, dict) and len(value) == 1, "chromeCropInvalid")
    if "topFraction" in value:
        frac = value["topFraction"]
        require(is_nonnegative_number(frac) and frac < 0.5, "chromeCropInvalid")
        return
    if "topPx" in value:
        px = value["topPx"]
        require(is_nonnegative_number(px), "chromeCropInvalid")
        return
    fail("chromeCropInvalid")


def validate_local_server(value: Any) -> None:
    require(isinstance(value, dict), "localServerInvalid")
    root = value.get("root")
    require(isinstance(root, str) and bool(root.strip()) and Path(root).expanduser().is_dir(), "localServerInvalid")
    mount = value.get("mount", "/demo")
    require(isinstance(mount, str) and mount.startswith("/") and not mount.endswith("//"), "localServerInvalid")


def compute_browser_chrome_crop(
    browser_cfg: dict[str, Any],
    metrics: dict[str, Any],
    *,
    snapshot: Optional[dict[str, Any]] = None,
    page_url: Optional[str] = None,
) -> tuple[Optional[float], dict[str, Any]]:
    try:
        return _compute_browser_chrome_crop(browser_cfg, metrics, snapshot=snapshot, page_url=page_url)
    except ValueError as exc:
        key = str(exc)
        if key in ("browserViewportInvalid", "browserCropInvalid"):
            fail(key)
        raise


# While more than this remains, the wait re-reads the recorder clock instead of trusting wall time.
TIMED_ACTION_RESYNC_MS = 1000.0
# Longest single sleep between recorder clock reads.
TIMED_ACTION_MAX_SLEEP_MS = 5000.0


def wait_until_recorded_ms(target_ms: float, recording_status: Callable[[], dict[str, Any]],
    now: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """Returns when a CLI command started next reaches the App as this take records `target_ms`
    (source milliseconds since the take began).

    In attach mode the take starts at the voice-over anchor, so a take-relative time is the
    offset into the voice-over where the action should land. Each `record status` read also measures
    the command round trip (process start, socket, reply); the next command costs about the same, so
    the wait ends that much early."""
    while True:
        sent = now()
        status = recording_status()
        round_trip_ms = max(0.0, (now() - sent) * 1000)
        remaining_ms = target_ms - float(status.get("durationSourceMs", 0)) - round_trip_ms
        if remaining_ms <= 0:
            return status
        if remaining_ms > TIMED_ACTION_RESYNC_MS:
            time.sleep(min(remaining_ms - TIMED_ACTION_RESYNC_MS / 2, TIMED_ACTION_MAX_SLEEP_MS) / 1000)
            continue
        time.sleep(remaining_ms / 1000)
        return status


def validate_action(beat_id: str, index: int, action: Any, *, allow_local_token: bool = False) -> None:
    prefix = message("actionPrefix", beat_id=beat_id, index=index)
    require(isinstance(action, dict), "actionObject", prefix=prefix)
    kind = action.get("action", action.get("type"))
    require(kind in ACTIONS, "actionUnsupported", prefix=prefix)
    if kind == "open":
        require(is_allowed_page_url(action.get("url"), allow_local_token=allow_local_token),
            "actionOpenURL", prefix=prefix)
    elif kind in ("click", "move"):
        selector = action.get("selector")
        fraction = action.get("fraction")
        require((isinstance(selector, str) and bool(selector.strip())) != (isinstance(fraction, dict)),
            "actionSelectorFraction", prefix=prefix)
        if fraction is not None:
            require(all(isinstance(fraction.get(axis), (int, float)) and math.isfinite(fraction[axis])
                and 0 <= fraction[axis] <= 1 for axis in ("u", "v")), "actionFractionRange", prefix=prefix)
    elif kind == "scroll":
        require(("y" in action) != ("selector" in action), "actionScrollTarget", prefix=prefix)
        require("y" not in action or isinstance(action["y"], (int, float)) and math.isfinite(action["y"]),
            "actionFiniteY", prefix=prefix)
        require("selector" not in action or isinstance(action["selector"], str) and bool(action["selector"].strip()),
            "actionSelectorNonempty", prefix=prefix)
        require(isinstance(action.get("durationMs", 600), (int, float)) and math.isfinite(action.get("durationMs", 600)) and action.get("durationMs", 600) >= 0,
            "actionDurationNonnegative", prefix=prefix)
    elif kind == "wheel":
        selector = action.get("selector")
        fraction = action.get("fraction")
        require((isinstance(selector, str) and bool(selector.strip())) != (isinstance(fraction, dict)),
            "actionSelectorFraction", prefix=prefix)
        if fraction is not None:
            require(all(isinstance(fraction.get(axis), (int, float)) and math.isfinite(fraction[axis])
                and 0 <= fraction[axis] <= 1 for axis in ("u", "v")), "actionFractionRange", prefix=prefix)
        deltas = [action.get(key, 0) for key in ("deltaX", "deltaY")]
        require(all(isinstance(delta, (int, float)) and not isinstance(delta, bool) and math.isfinite(delta) for delta in deltas)
            and any(deltas), "actionWheelDelta", prefix=prefix)
        require(isinstance(action.get("durationMs", 600), (int, float)) and math.isfinite(action.get("durationMs", 600)) and action.get("durationMs", 600) >= 0,
            "actionDurationNonnegative", prefix=prefix)
    elif kind == "switchTab":
        require(isinstance(action.get("tab"), str) and bool(action["tab"].strip()), "actionSwitchTab", prefix=prefix)
    elif kind == "input":
        require(isinstance(action.get("selector"), str) and bool(action["selector"].strip()),
            "actionInputSelector", prefix=prefix)
        require("value" in action or "to" in action, "actionInputValue", prefix=prefix)
        require(("from" in action) == ("to" in action), "actionFromToPair", prefix=prefix)
        if "to" in action:
            require(all(isinstance(action[key], (int, float)) and math.isfinite(action[key]) for key in ("from", "to")),
                "actionFromToFinite", prefix=prefix)
        if "durationMs" in action:
            require(isinstance(action["durationMs"], (int, float)) and math.isfinite(action["durationMs"]) and action["durationMs"] >= 0,
                "actionDurationNonnegative", prefix=prefix)
    elif kind == "press":
        key = action.get("key")
        require(isinstance(key, str) and bool(re.fullmatch(r"(?:(?:Meta|Control|Alt|Shift)\+)*[^+\s]+", key)), "actionPressKey", prefix=prefix)
        require("selector" not in action or isinstance(action["selector"], str) and bool(action["selector"].strip()), "actionSelectorNonempty", prefix=prefix)
    elif kind == "eval":
        require(isinstance(action.get("script"), str) and bool(action["script"].strip()), "actionEvalScript", prefix=prefix)
    elif kind == "wait":
        require(isinstance(action.get("ms"), (int, float)) and math.isfinite(action["ms"]) and action["ms"] >= 0,
            "actionWaitNonnegative", prefix=prefix)


def run_json(command: list[str], timeout: float = 300) -> dict[str, Any]:
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    try:
        value = json.loads(lines[-1]) if lines else {}
    except json.JSONDecodeError as exc:
        combined = result.stdout[-1000:] if result.stdout.strip() else result.stderr[-1000:]
        fail("commandNoJSON", command=" ".join(command), line=exc.lineno, column=exc.colno, output=combined)
    if result.returncode != 0 or value.get("ok") is False:
        detail = json.dumps(value, ensure_ascii=False) if value else (result.stderr.strip() or result.stdout.strip())[-1000:]
        fail("commandFailed", command=" ".join(command), result=detail)
    return value


def run_cli(cli: str, *args: str, timeout: float = 300) -> dict[str, Any]:
    return run_json([cli, *map(str, args)], timeout=timeout)


def bind_cli(cli: str, command_runner: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    def run(*args: str, **options: Any) -> dict[str, Any]:
        return command_runner(cli, *args, **options)
    return run


def matches_title(actual_title: Any, match: dict[str, Any]) -> bool:
    if not isinstance(actual_title, str):
        return False
    expected = match.get("title")
    if expected is None:
        return True
    if match.get("exactTitle", False):
        return actual_title == expected
    return expected.casefold() in actual_title.casefold()


_WINDOWS_APP_ALIASES: dict[str, set[str]] = {
    "msedge": {"msedge", "microsoft edge"},
    "microsoft edge": {"msedge", "microsoft edge"},
    "chrome": {"chrome", "google chrome"},
    "google chrome": {"chrome", "google chrome"},
}


def _app_names_match(actual_app: str, expected_app: str) -> bool:
    actual = actual_app.casefold()
    expected = expected_app.casefold()
    if actual == expected:
        return True
    if sys.platform != "win32":
        return False
    actual_stem = actual.removesuffix(".exe")
    expected_stem = expected.removesuffix(".exe")
    if actual_stem == expected_stem:
        return True
    aliases = _WINDOWS_APP_ALIASES.get(expected_stem)
    return bool(aliases and actual_stem in aliases)


def _normalize_window_title(title: str) -> str:
    return title.replace("\u200b", "").strip()


def native_title_matches(source_title: Any, page_title: str) -> bool:
    if not isinstance(source_title, str):
        return False
    if source_title == page_title:
        return True
    if sys.platform != "win32":
        return False
    normalized_source = _normalize_window_title(source_title)
    normalized_page = _normalize_window_title(page_title)
    if normalized_source == normalized_page:
        return True
    return (normalized_source.startswith(f"{normalized_page} - ")
        or normalized_source.startswith(f"{normalized_page} \u2014 "))


def _source_title(item: dict[str, Any]) -> str:
    value = item.get("title")
    if isinstance(value, str) and value:
        return value
    name = item.get("name")
    return name if isinstance(name, str) else ""


def _source_dimensions(item: dict[str, Any]) -> tuple[float, float]:
    width = item.get("width")
    height = item.get("height")
    if isinstance(width, (int, float)) and not isinstance(width, bool) \
            and isinstance(height, (int, float)) and not isinstance(height, bool) \
            and width > 0 and height > 0:
        return float(width), float(height)
    bounds = item.get("bounds")
    if isinstance(bounds, dict):
        bw = bounds.get("width")
        bh = bounds.get("height")
        if isinstance(bw, (int, float)) and not isinstance(bw, bool) \
                and isinstance(bh, (int, float)) and not isinstance(bh, bool):
            return float(bw), float(bh)
    return 0.0, 0.0


def _normalize_selected_source(item: dict[str, Any]) -> dict[str, Any]:
    width, height = _source_dimensions(item)
    title = _source_title(item)
    if item.get("width") == width and item.get("height") == height and item.get("title") == title:
        return item
    normalized = dict(item)
    if width > 0 and height > 0:
        normalized.setdefault("width", width)
        normalized.setdefault("height", height)
    if title and not normalized.get("title"):
        normalized["title"] = title
    return normalized


def matches_source(item: dict[str, Any], match: dict[str, Any]) -> bool:
    return (("sourceId" not in match or item.get("id") == match["sourceId"])
        and ("app" not in match or _app_names_match(str(item.get("app") or ""), match["app"]))
        and matches_title(_source_title(item), match))


def pick_source(sources: list[dict[str, Any]], match: dict[str, Any]) -> dict[str, Any]:
    selected = [item for item in sources if matches_source(item, match)]
    require(len(selected) == 1, "sourceMatchCount", count=len(selected))
    require(selected[0].get("kind") == "window", "sourceWindowOnly")
    width, height = _source_dimensions(selected[0])
    require(width > 0 and height > 0, "sourceDimensions")
    return _normalize_selected_source(selected[0])


def stage_source_match(source_match: dict[str, Any], stage_host: Optional[Any]) -> dict[str, Any]:
    """Bind managed Windows stage-window matching to the launched browser app without overriding explicit source.app."""
    if stage_host is None or sys.platform != "win32":
        return source_match
    browser_app = getattr(stage_host, "browser_app", "")
    if not isinstance(browser_app, str) or not browser_app:
        return source_match
    bound = dict(source_match)
    if "app" not in bound:
        bound["app"] = browser_app
    return bound


def _source_pid(item: dict[str, Any]) -> Optional[int]:
    for key in ("pid", "processId", "processID"):
        value = item.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def pick_source_for_page(sources: list[dict[str, Any]], source_match: dict[str, Any], page_title: str,
                         *, stage_host: Optional[Any] = None) -> dict[str, Any]:
    sources_expose_app = any(isinstance(item.get("app"), str) and item.get("app") for item in sources)
    effective_match = stage_source_match(source_match, stage_host) if sources_expose_app else dict(source_match)
    if sys.platform != "win32":
        return pick_source(sources, source_match_for_page(effective_match, page_title))
    base_match = {k: v for k, v in effective_match.items() if k not in ("title", "exactTitle")}
    browser_app = getattr(stage_host, "browser_app", "") if stage_host is not None else ""
    if isinstance(browser_app, str) and browser_app and "app" in source_match:
        if not _app_names_match(browser_app, str(source_match["app"])):
            require(False, "sourceMatchCount", count=0)
    selected = [item for item in sources if matches_source(item, base_match) and native_title_matches(_source_title(item), page_title)]
    if stage_host is not None:
        proc = getattr(stage_host, "process", None)
        pid = getattr(proc, "pid", None)
        if isinstance(pid, int) and any(_source_pid(item) is not None for item in sources):
            # Strictly enforce process ownership whenever native sources expose PIDs, even for a single candidate.
            selected = [item for item in selected if _source_pid(item) == pid]
    require(len(selected) == 1, "sourceMatchCount", count=len(selected))
    require(selected[0].get("kind") == "window", "sourceWindowOnly")
    width, height = _source_dimensions(selected[0])
    require(width > 0 and height > 0, "sourceDimensions")
    return _normalize_selected_source(selected[0])


def actual_page_title(browser_state: dict[str, Any], source_match: dict[str, Any]) -> str:
    title = browser_state.get("pageTitle")
    require(isinstance(title, str) and bool(title.strip()), "pageTitleMissing")
    require(matches_title(title, source_match), "pageTitleMismatch")
    return title


def source_match_for_page(source_match: dict[str, Any], page_title: str) -> dict[str, Any]:
    return {**source_match, "title": page_title, "exactTitle": True}


def recording_source_match(source: dict[str, Any]) -> dict[str, Any]:
    return {"sourceId": source["id"]}


def active_recording_status(run_cli) -> dict[str, Any]:
    status = run_cli("record", "status")
    require(status.get("state") == "recording", "recordingNotActive", state=status.get("state", "unknown"))
    return status


def recorded_auto_zoom_overlaps(existing: dict[str, Any], desired_zooms: list[dict[str, Any]]) -> bool:
    return any(max(existing["sourceStartMs"], desired["sourceStartMs"])
        < min(existing["sourceEndMs"], desired["sourceEndMs"]) for desired in desired_zooms)


def make_scratch_directory(configured_parent: Optional[str]) -> Path:
    parent = Path(configured_parent).expanduser() if configured_parent else None
    if parent is not None:
        parent = require_outside_project(parent, "browser.scratchDir")
        parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="oil-studio-playbook-", dir=str(parent) if parent else None))


def preflight_ocr_matches(recognized: str, expected_texts: list[str]) -> list[bool]:
    compact = re.sub(r"\s+", "", recognized.casefold())
    return [re.sub(r"\s+", "", text.casefold()) in compact for text in expected_texts]


def preflight_forbidden(recognized: str, forbidden_texts: list[str]) -> list[str]:
    compact = re.sub(r"\s+", "", recognized.casefold())
    return [text for text in forbidden_texts if re.sub(r"\s+", "", text.casefold()) in compact]


def ocr_text(frame: dict[str, Any], visible_top: float = 0) -> str:
    """Recognized text, keeping only lines whose center lies at or below `visible_top`
    (normalized from the top), so browser chrome that the recording crops away is ignored."""
    value = frame.get("text", [])
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        return ""
    frame_height = frame.get("height")
    has_frame_height = isinstance(frame_height, (int, float)) and not isinstance(frame_height, bool) and frame_height > 0
    parts = []
    for item in value:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict):
            text = item.get("text") or item.get("value")
            top, height = item.get("y"), item.get("height")
            if isinstance(top, (int, float)) and isinstance(height, (int, float)):
                if item.get("pixelCoordinates") is True and has_frame_height:
                    top = float(top) / float(frame_height)
                    height = float(height) / float(frame_height)
                if top + height / 2 < visible_top:
                    continue
            if isinstance(text, str):
                parts.append(text)
    return " ".join(parts)


def _stage_cdp_url(stage_host: Optional[Any]) -> Optional[str]:
    if stage_host is None:
        return None
    url = getattr(stage_host, "cdp_url", None)
    return url if isinstance(url, str) and url else None


def _is_screenshot_unsupported_error(detail: str) -> bool:
    lowered = detail.casefold()
    indicators = (
        "unknown_command",
        "unsupported_command",
        "no_such_command",
        "unknown command",
        "unknown subcommand",
        "unrecognized command",
        "unrecognized subcommand",
        "unrecognized argument",
        "invalid subcommand",
        "unsupported subcommand",
        "not implemented",
        "unexpected argument 'screenshot'",
        'unexpected argument "screenshot"',
        '"code": "usage"',
        '"code":"usage"',
    )
    return any(token in lowered for token in indicators)


def open_bridge(host: str, scratch: Path, *, stage_host: Optional[Any] = None, space: Any = None,
    page_ref: str = "p1", cdp_url: Optional[str] = None, first_url: Optional[str] = None) -> BrowserBridge:
    stage_cdp = _stage_cdp_url(stage_host)
    if host == "stage-window" and stage_cdp:
        bridge = BrowserBridge.start("cdp", scratch / "bridge", space=space,
            page=page_ref, stage_url=None, stage_token=None, cdp_url=stage_cdp, first_url=first_url,
            stage_managed=True)
    else:
        bridge = BrowserBridge.start("stage" if host == "stage-window" else host, scratch / "bridge", space=space,
            page=page_ref, stage_url=stage_host.base_url if stage_host else None,
            stage_token=stage_host.token if stage_host else None, cdp_url=cdp_url, first_url=first_url)
    activate_bridge(bridge)
    return bridge


class PlaybookArgumentParser(argparse.ArgumentParser):
    def format_help(self) -> str:
        return self._localized_format(super().format_help())

    def format_usage(self) -> str:
        return self._localized_format(super().format_usage())

    def _localized_format(self, text: str) -> str:
        text = re.sub(r"^usage:", message("usagePrefix"), text, count=1, flags=re.MULTILINE)
        return re.sub(r"^(?:options|optional arguments):$", message("optionsHeading"), text, flags=re.MULTILINE)

    def error(self, detail: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: {message('argumentError')}: {self._localized_error(detail)}\n")

    def _localized_error(self, detail: str) -> str:
        conflicts = {
            "--inspect cannot be combined with --rehearse, --dry-run, or --preflight-only": "inspectConflict",
            "--rehearse cannot be combined with --dry-run, --preflight-only, or --export": "rehearseConflict",
        }
        if detail in conflicts:
            return message(conflicts[detail])
        patterns = (
            (r"the following arguments are required: (.+)", "requiredArguments"),
            (r"unrecognized arguments: (.+)", "unrecognizedArguments"),
        )
        for pattern, key in patterns:
            match = re.fullmatch(pattern, detail)
            if match:
                return message(key, arguments=match.group(1))
        match = re.fullmatch(r"argument (.+): expected one argument", detail)
        if match:
            return message("expectedArgumentValue", argument=match.group(1))
        match = re.fullmatch(r"argument (.+): ignored explicit argument '([^']*)'", detail)
        if match:
            return message("ignoredExplicitArgument", argument=match.group(1), value=match.group(2))
        return message("invalidArguments", detail=detail)


def main() -> int:
    parser = PlaybookArgumentParser(description=message("cliDescription"), add_help=False, allow_abbrev=False)
    parser.add_argument("-h", "--help", action="help", help=message("helpHelp"))
    parser.add_argument("--playbook", type=Path, help=message("helpPlaybook"))
    parser.add_argument("--inspect", metavar="URL", help=message("helpInspect"))
    parser.add_argument("--rehearse", action="store_true", help=message("helpRehearse"))
    parser.add_argument("--out-report", type=Path, help=message("helpOutReport"))
    parser.add_argument("--export", type=Path, help=message("helpExport"))
    parser.add_argument("--dry-run", action="store_true", help=message("helpDryRun"))
    parser.add_argument("--preflight-only", action="store_true", help=message("helpPreflightOnly"))
    parser.add_argument("--cli", default="oilstudio", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.playbook and not args.inspect:
        parser.error("the following arguments are required: --playbook")
    if args.inspect and (args.rehearse or args.dry_run or args.preflight_only):
        parser.error("--inspect cannot be combined with --rehearse, --dry-run, or --preflight-only")
    if args.rehearse and (args.dry_run or args.preflight_only or args.export):
        parser.error("--rehearse cannot be combined with --dry-run, --preflight-only, or --export")
    recording_cli = bind_cli(args.cli, run_cli)
    report: dict[str, Any] = {"ok": False, "playbook": str(args.playbook), "phases": []}
    stage_host: Optional[StageWindowHost | WindowsStageHost] = None
    bridge: Optional[BrowserBridge] = None
    local_server: Optional[LocalAssetServer] = None
    report_path_valid = False
    previous_sigterm = None
    try:
        if threading.current_thread() is threading.main_thread() and hasattr(signal, "SIGTERM"):
            try:
                previous_sigterm = signal.getsignal(signal.SIGTERM)
                signal.signal(signal.SIGTERM, lambda signum, frame: (_ for _ in ()).throw(KeyboardInterrupt(message("interrupted"))))
            except (OSError, ValueError):
                previous_sigterm = None
        validate_report_path(args.out_report)
        report_path_valid = True
        if args.inspect:
            require(args.inspect.startswith(("http://", "https://")), "inspectURL")
            require(shutil.which("node") is not None, "nodeUnavailable")
            with tempfile.TemporaryDirectory(prefix="oil-studio-inspect-") as scratch:
                try:
                    stage_host = start_stage_host(args.inspect, Path(scratch) / "stage-host")
                    bridge = open_bridge("stage-window", Path(scratch), stage_host=stage_host, first_url=args.inspect)
                    result = inspect_page()
                    write_report(args.out_report, result)
                    print(json.dumps(result, ensure_ascii=False, indent=2))
                finally:
                    try:
                        if bridge is not None:
                            bridge.close()
                            bridge = None
                    finally:
                        if stage_host is not None:
                            stage_host.close()
                            stage_host = None
            return 0
        book = load_playbook(args.playbook.expanduser())
        report["beats"] = len(book["beats"])
        report["actions"] = sum(len(beat.get("actions", [])) for beat in book["beats"])
        if args.dry_run:
            report.update({"ok": True, "dryRun": True, "zoomBeats": [beat["id"] for beat in book["beats"] if beat.get("zoom")],
                "subtitleCues": sum(bool(beat.get("subtitle", "").strip()) for beat in book["beats"]) if book.get("settings", {}).get("subtitles", {}).get("enabled") is True else 0, "export": str(args.export) if args.export else None})
            write_report(args.out_report, report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.rehearse:
            rehearse_browser = book.get("browser") or {}
            rehearse_host = "cdp" if (rehearse_browser.get("host") == "cdp" or rehearse_browser.get("cdpURL")) else "stage-window"
            require(shutil.which("node") is not None, "nodeUnavailable")
            if rehearse_browser.get("localServer"):
                ls_cfg = rehearse_browser["localServer"]
                local_server = LocalAssetServer(Path(ls_cfg["root"]), ls_cfg.get("mount", "/demo"))
                base_url = local_server.start()
                resolve_local_server_urls(book, base_url)
                report["localServer"] = {"baseUrl": base_url}
            first_url = book["beats"][0]["actions"][0]["url"]
            rehearse_page = rehearse_browser.get("page", "p1")
            with tempfile.TemporaryDirectory(prefix="oil-studio-rehearse-") as scratch:
                try:
                    if rehearse_host == "stage-window":
                        stage_host = start_stage_host(first_url, Path(scratch) / "stage-host", preferred_app=book["source"].get("app"))
                    bridge = open_bridge(
                        rehearse_host,
                        Path(scratch),
                        stage_host=stage_host,
                        page_ref=rehearse_page,
                        cdp_url=rehearse_browser.get("cdpURL"),
                        first_url=first_url,
                    )
                    if rehearse_host == "cdp":
                        if not comparable_urls_match(browser_call(None, "return await page.url();", page_ref=rehearse_page), first_url):
                            browser_call(None, f'await page.goto({json.dumps(first_url)}); await page.waitForLoadState("domcontentloaded"); return true;',
                                timeout=120, page_ref=rehearse_page)
                    wait_for_render_stability()
                    if rehearse_browser.get("setupScript"):
                        run_isolated_script(None, rehearse_browser["setupScript"], page_ref=rehearse_page)
                    rehearse_tabs = rehearse_browser.get("tabs", [])
                    for tab in rehearse_tabs:
                        open_tab(tab["id"], tab["url"])
                        if tab.get("setupScript"):
                            switch_tab(tab["id"])
                            run_isolated_script(None, tab["setupScript"], page_ref=rehearse_page)
                    if rehearse_tabs:
                        switch_tab("main")
                    source = {"width": 1920, "height": 1080}
                    report["rehearsal"] = []
                    for beat_index, beat in enumerate(book["beats"]):
                        result = {"id": beat["id"], "actions": [], "ok": False}
                        report["rehearsal"].append(result)
                        inject_hud(None, beat.get("hud"))
                        if beat.get("zoom", {}).get("selector"):
                            result["currentStep"] = "zoom"
                            result["zoomPoint"] = selector_point(None, beat["zoom"]["selector"], source, scroll=False)
                        result.pop("currentStep", None)
                        for index, action in enumerate(beat.get("actions", [])):
                            result["currentAction"] = index
                            run_action(args.cli, None, source, beat, index, action,
                                beat_index == 0 and index == 0, lambda *args, **kwargs: {})
                            result["actions"].append({"index": index, "action": action.get("action", action.get("type")), "ok": True})
                        result.pop("currentAction", None)
                        inject_hud(None, None)
                        result["ok"] = True
                    report.update({"ok": True, "rehearsed": True})
                    write_report(args.out_report, report)
                    print(json.dumps(report, ensure_ascii=False, indent=2))
                finally:
                    try:
                        if bridge is not None:
                            bridge.close()
                            bridge = None
                    finally:
                        if stage_host is not None:
                            stage_host.close()
                            stage_host = None
            return 0
        require(shutil.which(args.cli) is not None, "cliNotFound", command=args.cli)
        browser_cfg = book.get("browser") or {}
        host = resolve_host(browser_cfg)
        require(host == "browser" or shutil.which("node") is not None, "nodeUnavailable")
        require(host != "browser" or shutil.which("ego-browser") is not None, "browserAutomationUnavailable")
        attach = book.get("attach")
        require(attach is None or args.export is None, "attachExportUnsupported")
        require(args.export is None or args.export.suffix.lower() == ".mp4", "exportExtension")
        require(args.export is None or not args.export.expanduser().exists(), "exportExists")
        if browser_cfg.get("localServer"):
            ls_cfg = browser_cfg["localServer"]
            local_server = LocalAssetServer(Path(ls_cfg["root"]), ls_cfg.get("mount", "/demo"))
            base_url = local_server.start()
            resolve_local_server_urls(book, base_url)
            report["localServer"] = {"baseUrl": base_url}
        first_url = book["beats"][0]["actions"][0]["url"]
        space = None
        if host == "browser":
            space = browser_cfg.get("space", browser_cfg.get("spaceId")) or f"Web Demo {uuid.uuid4()}"
        page_ref = browser_cfg.get("page", "p1")
        scratch = make_scratch_directory(browser_cfg.get("scratchDir"))
        if host == "stage-window":
            stage_host = start_stage_host(first_url, scratch / "stage-host", preferred_app=book["source"].get("app"))
        bridge = open_bridge(host, scratch, stage_host=stage_host, space=space, page_ref=page_ref,
            cdp_url=browser_cfg.get("cdpURL"), first_url=first_url)
        stage_cdp_url = _stage_cdp_url(stage_host)
        if host != "stage-window":
            # A tab already at the opening address (for example one the user signed in to) is not reloaded.
            if not comparable_urls_match(browser_call(space, "return await page.url();", page_ref=page_ref), first_url):
                browser_call(space, f'await page.goto({json.dumps(first_url)}); await page.waitForLoadState("domcontentloaded"); return true;',
                    timeout=120, page_ref=page_ref)
        elif stage_cdp_url:
            browser_call(space, "await page.waitForLoadState(); return true;", timeout=60, page_ref=page_ref)
        if browser_cfg.get("setupScript"):
            run_isolated_script(space, browser_cfg["setupScript"], page_ref=page_ref)
        browser_state = browser_call(space, '''const metrics = await page.evaluate(() => ({ innerWidth, innerHeight, outerWidth, outerHeight }));
const tabs = await task.tabs();
return { pageTitle: await page.title(), pageUrl: await page.url(), pageLabel: page.label,
  activeTabMatchesPage: tabs.some(tab => tab.active && tab.targetId === page.targetId), metrics };''', timeout=120, page_ref=page_ref)
        require(comparable_urls_match(browser_state.get("pageUrl"), first_url), "pageURLMismatch")
        page_title = actual_page_title(browser_state, book["source"])
        if stage_host is not None:
            require(browser_state.get("activeTabMatchesPage"), "stagePageUnavailable")
        tabs_cfg = browser_cfg.get("tabs", [])
        warmup_tabs = browser_cfg.get("warmupTabs", bool(tabs_cfg))
        for tab in tabs_cfg:
            open_tab(tab["id"], tab["url"])
            if warmup_tabs or tab.get("setupScript"):
                switch_tab(tab["id"])
                if tab.get("setupScript"):
                    run_isolated_script(space, tab["setupScript"], page_ref=page_ref)
                if warmup_tabs:
                    warmup_page(space, page_ref=page_ref)
        if tabs_cfg:
            switch_tab("main")
            if warmup_tabs:
                warmup_page(space, page_ref=page_ref)
        elif browser_cfg.get("warmupTabs") is True:
            warmup_page(space, page_ref=page_ref)
        report["browser"] = {"host": host, "page": browser_state.get("pageLabel"), "url": first_url, "title": page_title,
            "activeTab": browser_state.get("activeTabMatchesPage", False), "tabs": [tab["id"] for tab in tabs_cfg]}
        report["phases"].append("browserPrepared")

        if stage_host is not None and sys.platform == "win32":
            # Allow a brief window for the native Windows --app title to finish syncing with document.title.
            deadline = time.monotonic() + 3.0
            while True:
                try:
                    source = pick_source_for_page(run_cli(args.cli, "record", "sources").get("sources", []), book["source"], page_title, stage_host=stage_host)
                    break
                except PlaybookError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.2)
        else:
            source = pick_source_for_page(run_cli(args.cli, "record", "sources").get("sources", []), book["source"], page_title, stage_host=stage_host)
        require(native_title_matches(source.get("title"), page_title) and browser_state.get("activeTabMatchesPage"), "nativeTitleMismatch")
        report["source"] = {key: source.get(key) for key in ("id", "app", "title", "width", "height")}
        source_match = recording_source_match(source)
        report["phases"].append("nativeWindowTitleMatched")

        settings = book.setdefault("settings", {})
        # A voice-over project's cut transitions belong to the voice-over, not to one attached take.
        transitions = settings.setdefault("transitions", {}) if attach is None else None
        if isinstance(transitions, dict):
            transitions.setdefault("style", "dissolve")
            transitions.setdefault("spanMs", 250)
        run_preflight = preflight_enabled(browser_cfg)
        require(not args.preflight_only or run_preflight, "preflightOnlyNeedsPreflight")
        chrome_spec = resolved_chrome_crop_spec(browser_cfg)
        needs_snapshot = run_preflight or (stage_host is None and chrome_spec == "tab-bar-only")
        preflight_frame: Optional[Path] = None
        snapshot: Optional[dict[str, Any]] = None
        if needs_snapshot:
            # A window snapshot, not a short take: no project is created and the editor keeps what it shows.
            preflight_frame = scratch / f"preflight-{uuid.uuid4().hex}.png"
            try:
                snapshot = run_cli(args.cli, "record", "screenshot", "--source", source["id"], "--text", "--out", str(preflight_frame))
            except PlaybookError as exc:
                if _is_screenshot_unsupported_error(str(exc)):
                    if run_preflight:
                        fail("preflightScreenshotUnavailable")
                    snapshot = None
                else:
                    raise

        visible_top = 0.0
        if stage_host is not None and not stage_cdp_url:
            style = settings.setdefault("style", {})
            require(isinstance(style, dict), "stageStyleObject")
            style["cropNormalized"] = {"x": 0, "y": 0, "width": 1, "height": 1}
            style.setdefault("screenRadius", 12)
            report["stageWindow"] = {"borderless": True, "contentSize": {"width": 1920, "height": 1080},
                "nonActivating": True, "systemMouse": False, "chrome": False}
            report["browserChromeCrop"] = style["cropNormalized"]
        elif stage_host is not None and stage_cdp_url:
            style = settings.setdefault("style", {})
            require(isinstance(style, dict), "stageStyleObject")
            chrome_y, crop_meta = compute_browser_chrome_crop(
                browser_cfg, browser_state["metrics"], snapshot=snapshot, page_url=browser_state.get("pageUrl") or first_url)
            if chrome_y is not None:
                style["cropNormalized"] = {"x": 0, "y": chrome_y, "width": 1, "height": 1 - chrome_y}
                visible_top = chrome_y
            else:
                style["cropNormalized"] = {"x": 0, "y": 0, "width": 1, "height": 1}
            style.setdefault("screenRadius", 12)
            stage_size = getattr(stage_host, "window_size", WindowsStageHost.DEFAULT_WINDOW_SIZE)
            report["stageWindow"] = {"borderless": False, "contentSize": {"width": stage_size[0], "height": stage_size[1]},
                "nonActivating": False, "systemMouse": False, "chrome": "app", "cdpURL": stage_cdp_url}
            report["browserChromeCrop"] = {**style["cropNormalized"], **crop_meta}
        else:
            chrome_y, crop_meta = compute_browser_chrome_crop(
                browser_cfg, browser_state["metrics"], snapshot=snapshot, page_url=browser_state.get("pageUrl") or first_url)
            if chrome_y is not None:
                style = settings.setdefault("style", {})
                require(isinstance(style, dict), "browserStyleObject")
                style["cropNormalized"] = {"x": 0, "y": chrome_y, "width": 1, "height": 1 - chrome_y}
                style.setdefault("screenRadius", 12)
                report["browserChromeCrop"] = {**style["cropNormalized"], **crop_meta}
                visible_top = chrome_y

        if run_preflight and snapshot is not None and preflight_frame is not None:
            recognized = ocr_text(snapshot, visible_top=visible_top)
            preflight_contains = browser_cfg.get("preflightContains", [])
            forbidden = preflight_forbidden(recognized, browser_cfg.get("preflightForbid", DEFAULT_PREFLIGHT_FORBID))
            ocr_matches = preflight_ocr_matches(recognized, preflight_contains)
            report["preflight"] = {"passed": all(ocr_matches) and not forbidden, "frame": str(preflight_frame),
                "ocr": {"contains": preflight_contains, "matches": ocr_matches, "forbidden": forbidden}}
            require(not forbidden, "preflightForbiddenText", texts=" / ".join(forbidden))
            require(all(ocr_matches), "preflightOCRMissing")
            report["phases"].append("preflightPassed")
            if args.preflight_only:
                report.update({"ok": True, "preflightOnly": True})
                report["phases"].append("preflightOnlyComplete")
                write_report(args.out_report, report)
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 0

        auto_zoom_mode = book.get("autoZoom", "replace")
        start_args = record_start_arguments(source["id"], attach)
        if auto_zoom_mode == "off" and cli_supports_option(args.cli, ["record", "start"], "no-auto-zoom"):
            start_args.append("--no-auto-zoom")
        style_cfg = (book.get("settings") or {}).get("style") or {}
        if isinstance(style_cfg, dict):
            default_zoom = style_cfg.get("defaultZoomLevel")
            if isinstance(default_zoom, (int, float)) and not isinstance(default_zoom, bool) \
                    and 1 <= default_zoom <= 3 and cli_supports_option(args.cli, ["record", "start"], "default-zoom-level"):
                start_args += ["--default-zoom-level", str(default_zoom)]
            if attach is None and style_cfg.get("pointerClickVisible") is False \
                    and cli_supports_option(args.cli, ["record", "start"], "no-click-ripple"):
                start_args.append("--no-click-ripple")
        started = run_cli(args.cli, *start_args)
        recording = True
        started_take_id = started.get("takeID") or started.get("takeId")
        started_source_id = source.get("id")
        if isinstance(started.get("plan"), dict):
            report["planProjection"] = started["plan"]
        recorded_status = lambda: active_recording_status(recording_cli)
        time.sleep(0.45)
        report["phases"].append("recording")
        cue_ranges: list[dict[str, Any]] = []
        chapter_rows: list[dict[str, Any]] = []
        zoom_rows: list[dict[str, Any]] = []
        has_recorded_intents = False
        timed_actions: list[dict[str, Any]] = []
        preopened = True
        for beat_index, beat in enumerate(book["beats"]):
            current_source = pick_source(run_cli(args.cli, "record", "sources").get("sources", []), source_match)
            require(current_source.get("id") == source.get("id"), "recordingSourceChanged")
            active_recording_status(recording_cli)
            inject_hud(space, beat.get("hud"), page_ref)
            start = active_recording_status(recording_cli)["durationSourceMs"]
            point = None
            zoom = beat.get("zoom")
            if zoom:
                if zoom.get("mode") == "auto":
                    point = {"u": 0.5, "v": 0.5}
                elif zoom.get("selector"):
                    point = selector_point(space, zoom["selector"], source, scroll=False, page_ref=page_ref)
                else:
                    metrics = page_metrics(space, source, page_ref)
                    target = zoom.get("target") or {"x": 0.5, "y": 0.5}
                    point = to_window_point(metrics, source, target["x"] * metrics["innerWidth"], target["y"] * metrics["innerHeight"])
            for index, action in enumerate(beat.get("actions", [])):
                if action.get("action", action.get("type")) in POINTER_ACTIONS:
                    has_recorded_intents = True
                timed = "atMs" in action
                # A timed pointer action is measured (and scrolled into view) before the wait, so only
                # the declaration and the page action remain once its moment arrives.
                measured = action_point(space, action, source, page_ref) \
                    if timed and action.get("action", action.get("type")) in POINTER_ACTIONS else None
                if timed:
                    wait_until_recorded_ms(action["atMs"], recorded_status)
                else:
                    active_recording_status(recording_cli)
                declared = run_action(args.cli, space, source, beat, index, action,
                    preopened and beat_index == 0 and index == 0, run_cli, page_ref,
                    ensure_recording_active=lambda: active_recording_status(recording_cli), point=measured)
                if timed:
                    timed_actions.append({"beat": beat["id"], "actionIndex": index, "atMs": action["atMs"],
                        "declaredMs": declared.get("durationSourceMs") if isinstance(declared, dict) else None})
                if beat_index == 0 and index == 0:
                    preopened = False
            end = active_recording_status(recording_cli)["durationSourceMs"]
            require(end > start, "beatZeroDuration", identifier=beat["id"])
            if beat.get("subtitle", "").strip():
                cue_ranges.append({"id": beat["id"], "sourceStartMs": start, "sourceEndMs": end, "text": beat["subtitle"]})
            if isinstance(beat.get("chapter"), str) and beat["chapter"].strip():
                chapter_rows.append({"title": beat["chapter"].strip(), "sourceStartMs": 0 if beat_index == 0 else start})
            if point is not None:
                zoom = beat["zoom"]
                zoom_mode = zoom.get("mode", "manual")
                zoom_rows.append({"action": "add", "sourceStartMs": start, "sourceEndMs": end,
                    "level": zoom["level"], "mode": zoom_mode, "target": {"x": point["u"], "y": point["v"]},
                    "transition": zoom.get("transition", "smooth"), "reason": beat.get("subtitle", "") or beat["id"]})
            active_recording_status(recording_cli)
            inject_hud(space, None, page_ref)
        if attach is not None and "durationMs" in attach:
            wait_until_recorded_ms(attach["durationMs"], recorded_status)
        pre_stop_status = active_recording_status(recording_cli)
        pre_stop_take_id = pre_stop_status.get("takeID") or pre_stop_status.get("takeId")
        pre_stop_source = pre_stop_status.get("source")
        pre_stop_source_id = pre_stop_source.get("id") if isinstance(pre_stop_source, dict) else (pre_stop_source if isinstance(pre_stop_source, str) else None)
        if isinstance(started_take_id, str) and started_take_id and isinstance(pre_stop_take_id, str) and pre_stop_take_id:
            require(pre_stop_take_id == started_take_id, "recordingStoppedUnexpectedly", stopped_by="other-agent")
        elif not (isinstance(started_take_id, str) and started_take_id) and isinstance(started_source_id, str) and started_source_id and isinstance(pre_stop_source_id, str) and pre_stop_source_id:
            require(pre_stop_source_id == started_source_id, "recordingSourceChanged")
        stop_args = ["record", "stop"]
        if isinstance(started_take_id, str) and started_take_id and cli_supports_option(args.cli, ["record", "stop"], "take-id"):
            stop_args += ["--take-id", started_take_id]
        stop = run_cli(args.cli, *stop_args)
        recording = False
        require(stop.get("stoppedBy") == "agent", "recordingStoppedUnexpectedly",
            stopped_by=stop.get("stoppedBy", "unknown"))
        project = stop.get("path")
        require(isinstance(project, str) and project.endswith(".oilstudio"), "projectMissing")
        report["project"] = project
        report["recordingDurationMs"] = stop.get("durationMs")
        report["phases"].append("recordingSaved")
        if attach is not None:
            # Beat times are take-relative; the clip's recording sits later on the project's source clock.
            clip = stop.get("screenClip")
            require(isinstance(clip, dict) and is_nonnegative_number(clip.get("sourceStartMs")), "screenClipMissing")
            report["screenClip"] = clip
            # Planned versus declared take-relative times, so the Agent can check alignment without frames.
            report["timedActions"] = timed_actions
            for row in zoom_rows:
                row["sourceStartMs"] += clip["sourceStartMs"]
                row["sourceEndMs"] += clip["sourceStartMs"]
            # The voice-over owns the subtitles, chapters and cuts; this take only supplies a picture.
            cue_ranges, chapter_rows = [], []
        with tempfile.TemporaryDirectory(prefix="oil-studio-playbook-") as temporary:
            temp = Path(temporary)
            pending = False
            # Apply settings BEFORE idle refinement so rebuilt auto-zooms inherit defaultZoomLevel and style.
            if book.get("settings"):
                settings_file = temp / "settings.json"
                settings_file.write_text(json.dumps({"schemaVersion": 1, "settings": book["settings"]}, ensure_ascii=False), encoding="utf-8")
                result = run_cli(args.cli, "settings", "apply", project, str(settings_file))
                report["settings"] = result
                pending |= result.get("autoApplied") is False and result.get("changed", True) is not False
            if has_recorded_intents and attach is None:
                idle_result = run_cli(args.cli, "idle", project, "--threshold", "1000", "--keep", "350", "--submit", timeout=600)
                report["idleSubmission"] = idle_result
                pending |= idle_result.get("autoApplied") is False and bool(idle_result.get("pauses"))
            plan_zooms: list[dict[str, Any]] = []
            if zoom_rows or auto_zoom_mode == "off":
                context_file = temp / "context.json"
                run_cli(args.cli, "context", project, "--no-pauses", "--out", str(context_file))
                context = json.loads(context_file.read_text(encoding="utf-8"))
                removed_auto_zoom_ids = []
                take_start = clip.get("sourceStartMs") if attach is not None else None
                take_end = clip.get("sourceEndMs") if attach is not None else None
                for existing in context.get("zooms", []):
                    is_auto = (
                        existing.get("mode") == "auto"
                        or existing.get("origin") in ("auto", "generated")
                    )
                    in_take = (
                        take_start is None
                        or take_end is None
                        or (existing["sourceStartMs"] >= take_start - 1 and existing["sourceEndMs"] <= take_end + 1)
                    )
                    if auto_zoom_mode == "off" and is_auto and in_take:
                        plan_zooms.append({"action": "remove", "id": existing["id"],
                            "reason": message("autoZoomOffReason")})
                        removed_auto_zoom_ids.append(existing["id"])
                    elif auto_zoom_mode == "replace" and is_auto and recorded_auto_zoom_overlaps(existing, zoom_rows):
                        plan_zooms.append({"action": "remove", "id": existing["id"],
                            "reason": message("autoZoomRemovalReason")})
                        removed_auto_zoom_ids.append(existing["id"])
                    elif zoom_rows:
                        overlap = any(max(0, min(existing["sourceEndMs"], desired["sourceEndMs"])
                            - max(existing["sourceStartMs"], desired["sourceStartMs"])) > 0 for desired in zoom_rows)
                        require(not overlap, "manualZoomOverlap")
                plan_zooms.extend(zoom_rows)
                if plan_zooms:
                    plan = {"schemaVersion": 1, "projectFingerprint": context["projectFingerprint"],
                        "contextFingerprint": context["contextFingerprint"], "summary": message("zoomPlanSummary"),
                        "decisions": [], "zooms": plan_zooms}
                    plan_file = temp / "plan.json"
                    plan_file.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
                    report["planValidation"] = run_cli(args.cli, "plan", "validate", str(plan_file))
                    result = run_cli(args.cli, "plan", "submit", str(plan_file))
                    report["planSubmission"] = result
                    report["replacedAutoZoomIds"] = removed_auto_zoom_ids
                    pending |= result.get("autoApplied") is False
                else:
                    report["replacedAutoZoomIds"] = []
            subtitles_enabled = bool(cue_ranges) and book.get("settings", {}).get("subtitles", {}).get("enabled") is True
            if subtitles_enabled:
                subtitles_file = temp / "subtitles.json"
                subtitles_file.write_text(json.dumps({"schemaVersion": 1, "cues": cue_ranges}, ensure_ascii=False), encoding="utf-8")
                result = run_cli(args.cli, "subtitles", "apply", project, str(subtitles_file))
                report["subtitleSubmission"] = result
                pending |= result.get("autoApplied") is False
            if chapter_rows:
                chapters_file = temp / "chapters.json"
                chapters_file.write_text(json.dumps({"schemaVersion": 1, "chapters": chapter_rows}, ensure_ascii=False), encoding="utf-8")
                chapter_result = run_cli(args.cli, "chapters", "apply", project, str(chapters_file))
                report["chapterSubmission"] = chapter_result
                pending |= chapter_result.get("autoApplied") is False
            report["cues"] = cue_ranges
            report["zooms"] = plan_zooms
            if args.export:
                if pending:
                    report["export"] = {"skipped": True, "reason": message("exportPendingReason")}
                else:
                    export_path = str(args.export.expanduser())
                    # Never pass --overwrite unconditionally: protect both concurrent MP4 creation
                    # and any existing sibling .srt file from being clobbered.
                    report["export"] = run_cli(args.cli, "export", project, "--out", export_path, "--subtitles", "burn" if subtitles_enabled else "none", timeout=3600)
        keep_label = browser_state.get("pageLabel")
        browser_call(space, f'await page.evaluate(() => document.querySelector("[data-oilstudio-playbook-hud]")?.remove()); await task.finish({{ keep: [{json.dumps(keep_label)}] }}); return true;', page_ref=page_ref)
        report["ok"] = True
        report["phases"].append("complete")
        write_report(args.out_report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except (PlaybookError, subprocess.TimeoutExpired, OSError, KeyError, TypeError, ValueError, KeyboardInterrupt) as exc:
        report["error"] = message("interrupted") if isinstance(exc, KeyboardInterrupt) else error_text(exc)
        if "recording" in locals() and recording:
            try:
                can_discard = True
                skip_reason = None
                status_interrupted = False
                try:
                    current_status = run_cli(args.cli, "record", "status", timeout=30)
                except KeyboardInterrupt:
                    current_status = None
                    status_interrupted = True
                except Exception:
                    current_status = None
                has_host_take_guard = (
                    "started_take_id" in locals()
                    and isinstance(started_take_id, str)
                    and bool(started_take_id)
                    and cli_supports_option(args.cli, ["record", "stop"], "take-id")
                )
                if current_status is None and not status_interrupted and not has_host_take_guard:
                    can_discard = False
                    skip_reason = "statusUnavailable"
                if isinstance(current_status, dict):
                    state = current_status.get("state")
                    started_by = current_status.get("startedBy")
                    active_take_id = current_status.get("takeID") or current_status.get("takeId")
                    active_source = current_status.get("source")
                    active_source_id = active_source.get("id") if isinstance(active_source, dict) else (active_source if isinstance(active_source, str) else None)
                    if state not in ("recording", "paused"):
                        can_discard = False
                        skip_reason = f"state={state}"
                    elif started_by not in (None, "agent"):
                        can_discard = False
                        skip_reason = f"startedBy={started_by}"
                    elif "started_take_id" in locals() and isinstance(started_take_id, str) and started_take_id \
                            and isinstance(active_take_id, str) and active_take_id and active_take_id != started_take_id:
                        can_discard = False
                        skip_reason = "takeIdentityChanged"
                    elif not ("started_take_id" in locals() and isinstance(started_take_id, str) and started_take_id) \
                            and "started_source_id" in locals() and isinstance(started_source_id, str) and started_source_id \
                            and isinstance(active_source_id, str) and active_source_id and active_source_id != started_source_id:
                        can_discard = False
                        skip_reason = "sourceIdentityChanged"
                if can_discard:
                    discard_args = ["record", "stop", "--discard"]
                    if "started_take_id" in locals() and isinstance(started_take_id, str) and started_take_id \
                            and cli_supports_option(args.cli, ["record", "stop"], "take-id"):
                        discard_args += ["--take-id", started_take_id]
                    run_cli(args.cli, *discard_args, timeout=180)
                    report["recordingDiscarded"] = True
                else:
                    report["recordingDiscarded"] = False
                    report["discardSkippedReason"] = skip_reason
            except Exception as stop_error:  # Preserve the primary failure; a partial take may need app inspection.
                report["stopError"] = error_text(stop_error)
        if "space" in locals():
            try:
                browser_call(space, 'await page.evaluate(() => document.querySelector("[data-oilstudio-playbook-hud]")?.remove()); return true;', page_ref=page_ref)
            except Exception:
                pass
        if report_path_valid:
            try:
                write_report(args.out_report, report)
            except (OSError, PlaybookError):
                pass
        print(json.dumps(report, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    finally:
        try:
            try:
                if bridge is not None:
                    bridge.close()
            finally:
                if stage_host is not None:
                    stage_host.close()
                if local_server is not None:
                    local_server.close()
        finally:
            if previous_sigterm is not None and hasattr(signal, "SIGTERM"):
                try:
                    signal.signal(signal.SIGTERM, previous_sigterm)
                except (OSError, ValueError):
                    pass


def validate_report_path(path: Optional[Path]) -> None:
    if path is None:
        return
    destination = path.expanduser()
    resolved = destination.resolve()
    if (destination.is_symlink() or destination.exists()
            or any(part.lower().endswith(".oilstudio") for part in destination.absolute().parts)
            or any(part.lower().endswith(".oilstudio") for part in resolved.parts)):
        fail("unsafeReport", path=destination)


def write_report(path: Optional[Path], report: dict[str, Any]) -> None:
    if path is None:
        return
    validate_report_path(path)
    destination = path.expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8") as output:
        output.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
