"""Reads ReShade's log of the last launch and says what went wrong.

ReShade writes ReShade.log next to its ReShade.ini on every launch (or
ReShade.log1, .log2, ... when another ReShade holds the first file). The
patterns below are taken from ReShade's source (dll_main.cpp,
addon_manager.cpp, dll_log.cpp), so they match its own wording:

    13:22:05:123 [ 4242] | INFO  | Initializing crosire's ReShade version '6.6.2.2093' (64-bit) loaded from 'Z:\\...\\dxgi.dll' into 'Z:\\...\\Game.exe' (0x1A2B3C4D) ...
    13:22:05:200 [ 4242] | WARN  | Another ReShade instance was already loaded from '...'! Aborting initialization ...
    13:22:06:010 [ 4242] | INFO  | Loading add-on from 'Z:\\...\\renodx-game.addon64' ...
    13:22:06:020 [ 4242] | ERROR | Failed to load add-on from '...' with error code 193!
    13:22:06:020 [ 4242] | WARN  | > Add-on failed to initialize or is disabled. Skipped.
    13:22:06:030 [ 4242] | INFO  | Registered add-on "RenoDX" v0.1.0.0 using ReShade API version 18.
    13:22:06:040 [ 4242] | WARN  | Skipped loading add-on from '...' because this build of ReShade has only limited add-on functionality.

The log is game-folder content: it is only parsed, never acted on.
"""

from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from . import ini
from .util import find_case_insensitive

LOG_NAMES = ["ReShade.log"] + [f"ReShade.log{i}" for i in range(1, 11)]
MAX_BYTES = 8 * 1024 * 1024
# Logs written within this many seconds of the newest one belong to the same launch.
SAME_LAUNCH = 120

_LINE = re.compile(r"^\S+ \[\s*\d+\] \| (ERROR|WARN |INFO |DEBUG) \| (.*)$")
_INIT = re.compile(r"Initializing crosire's ReShade version '([^']+)' \((32|64)-bit\) loaded from '([^']*)' into '([^']*)'")
_OTHER = re.compile(r"Another ReShade instance was already loaded from '([^']*)'")
_LOADING = re.compile(r"Loading add-on (?:from '([^']*)'|module \"([^\"]*)\") \.\.\.")
_FAILED_CODE = re.compile(r"Failed to load add-on from '([^']*)' with error code (\d+)")
_FAILED_INIT = re.compile(r"Failed to load add-on (?:from '([^']*)'|\"([^\"]*)\") because initialization was not successful")
_SKIPPED_INIT = "> Add-on failed to initialize or is disabled. Skipped."
_REGISTERED = re.compile(r"Registered add-on \"([^\"]*)\" v([\d.]+)")
_LIMITED = re.compile(r"Skipped loading add-on from '([^']*)' because this build of ReShade has only limited add-on functionality")
_APIS = (
    ("D3D12CreateDevice", "DirectX 12"),
    ("D3D11CreateDevice", "DirectX 11"),
    ("D3D10CreateDevice", "DirectX 10"),
    ("Direct3DCreate9", "DirectX 9"),
    ("vkCreateDevice", "Vulkan"),
    ("wglCreateContext", "OpenGL"),
)

# Windows error codes LoadLibrary reports, in words.
ERROR_CODES = {
    2: "the file was not found",
    5: "access was denied",
    126: "a DLL it needs is missing",
    127: "it needs a newer ReShade",
    193: "it is built for the other bitness (32-bit vs 64-bit)",
    1114: "its start-up code failed",
}


def _basename(win_path: str) -> str:
    return win_path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def find_logs(directory: str) -> List[Tuple[str, float]]:
    """ReShade logs in `directory`, newest first, as (path, mtime)."""
    found = []
    for name in LOG_NAMES:
        path = find_case_insensitive(directory, name)
        if path and os.path.isfile(path):
            try:
                found.append((path, os.path.getmtime(path)))
            except OSError:
                pass
    return sorted(found, key=lambda x: -x[1])


def read_text(path: str) -> str:
    """The log, or its start and end when it is very large."""
    with open(path, "rb") as fh:
        size = os.fstat(fh.fileno()).st_size
        if size <= MAX_BYTES:
            data = fh.read()
        else:
            data = fh.read(MAX_BYTES // 2)
            fh.seek(size - MAX_BYTES // 2)
            data += b"\n" + fh.read()
    return data.decode("utf-8", errors="replace")


def parse(text: str) -> Dict[str, Any]:
    """What one launch's log says, without judging it."""
    out: Dict[str, Any] = {
        "version": None, "bits": None, "dll": None, "exe": None, "other_instance": None,
        "apis": [], "addons": [], "registered": [], "limited": [], "errors": [],
        "started": _start_seconds(text),  # time of day of the first line, in seconds
    }
    loading: Optional[Dict[str, Any]] = None  # the add-on ReShade is loading right now
    for raw in text.splitlines():
        m = _LINE.match(raw.strip())
        if not m:
            continue
        level, msg = m.group(1).strip(), m.group(2).strip()
        init = _INIT.search(msg)
        if init and out["version"] is None:
            out.update(version=init.group(1), bits=int(init.group(2)), dll=init.group(3), exe=init.group(4))
            continue
        other = _OTHER.search(msg)
        if other:
            out["other_instance"] = other.group(1)
            continue
        load = _LOADING.search(msg)
        if load:
            path = load.group(1) or load.group(2)
            loading = {"file": _basename(path), "path": path, "ok": True, "reason": None, "name": None}
            out["addons"].append(loading)
            continue
        failed = _FAILED_CODE.search(msg)
        if failed:
            entry = _addon(out, failed.group(1))
            code = int(failed.group(2))
            entry.update(ok=False, reason=ERROR_CODES.get(code, f"Windows error {code}"), code=code)
            loading = None
            continue
        failed_init = _FAILED_INIT.search(msg)
        if failed_init:
            entry = _addon(out, failed_init.group(1) or failed_init.group(2) or "")
            entry.update(ok=False, reason="its start-up code failed")
            loading = None
            continue
        if msg == _SKIPPED_INIT and loading is not None:
            loading.update(ok=False, reason="it failed to start or is turned off in ReShade's add-on list")
            loading = None
            continue
        reg = _REGISTERED.search(msg)
        if reg:
            out["registered"].append(reg.group(1))
            if loading is not None and loading["name"] is None:
                loading["name"] = reg.group(1)
            continue
        limited = _LIMITED.search(msg)
        if limited:
            out["limited"].append(_basename(limited.group(1)))
            continue
        if "Redirecting " in msg:
            for needle, api in _APIS:
                if needle in msg and api not in out["apis"]:
                    out["apis"].append(api)
            continue
        if level == "ERROR" and msg not in out["errors"]:
            out["errors"].append(msg)
    return out


_TIME = re.compile(r"^(?:\d{4}-\d{2}-\d{2}T)?(\d{2}):(\d{2}):(\d{2}):\d{3} \[")


def _start_seconds(text: str) -> Optional[int]:
    """Time of day of the log's first line (ReShade writes no date), in seconds."""
    for raw in text.splitlines()[:5]:
        m = _TIME.match(raw.strip())
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    return None


def _addon(parsed: Dict[str, Any], path: str) -> Dict[str, Any]:
    """The add-on entry for `path` (by file name), created if the load line was missed."""
    name = _basename(path).lower()
    for entry in reversed(parsed["addons"]):
        if entry["file"].lower() == name:
            return entry
    entry = {"file": _basename(path), "path": path, "ok": True, "reason": None, "name": None}
    parsed["addons"].append(entry)
    return entry


def _ago(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 90:
        return "just now"
    if seconds < 90 * 60:
        return f"{round(seconds / 60)} minutes ago"
    if seconds < 36 * 3600:
        return f"{round(seconds / 3600)} hours ago"
    return f"{round(seconds / 86400)} days ago"


def _finding(level: str, title: str, text: str) -> Dict[str, str]:
    return {"level": level, "title": title, "text": text}


def check(directories: List[str], ctx: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    """Findings for the last launch.

    `ctx`: "installed" (bool), "dll" (ReShade's file name HDRDeck installed),
    "bits", "addon_file", "addon_kind" ("RenoDX"/"Luma"), "changed_at" (last
    install or update, epoch seconds), "last_played" (Steam's, epoch seconds or
    0), "loader" (e.g. "OptiScaler" when it loads ReShade).
    """
    now = time.time() if now is None else now
    logs: List[Tuple[str, float]] = []
    seen = set()
    for directory in directories:
        if directory and os.path.isdir(directory) and os.path.realpath(directory) not in seen:
            seen.add(os.path.realpath(directory))
            logs += find_logs(directory)
    logs.sort(key=lambda x: -x[1])
    installed = bool(ctx.get("installed"))
    changed_at = float(ctx.get("changed_at") or 0)
    last_played = float(ctx.get("last_played") or 0)
    played_since = installed and last_played > changed_at + 5
    findings: List[Dict[str, str]] = []
    result: Dict[str, Any] = {"log": None, "log_time": None, "when": None, "reshade": None, "apis": [], "findings": findings}
    loader = ctx.get("loader")
    loaded_by = f"{loader} did not load ReShade" if loader else "Steam probably loaded Wine's own " + str(ctx.get("dll") or "DLL") + " instead"

    if not logs or (installed and logs[0][1] < changed_at):
        old = bool(logs)
        if not installed:
            findings.append(_finding("info", "No ReShade log", "ReShade has not written a log in this game."))
        elif _logging_off(directories):
            findings.append(_finding("info", "Logging is off", "ReShade.ini turns ReShade's log off, so there is nothing to check."))
        elif played_since:
            findings.append(_finding(
                "error",
                "ReShade did not start",
                ("Its log is older than the last install or update, but " if old else "There is no ReShade log, but ")
                + f"the game ran since then. {loaded_by}. "
                + ("Press Update." if loader else 'Use "Fix launch options", or try another DLL name under Advanced options.'),
            ))
        else:
            findings.append(_finding(
                "info",
                "No launch since the install",
                ("The log is older than the last install or update. " if old else "There is no ReShade log yet. ")
                + "Start the game once, then check again. If it has run since, ReShade is not loading.",
            ))
        if logs:
            result.update(log=logs[0][0], log_time=logs[0][1])
        return result

    path, mtime = logs[0]
    result.update(log=path, log_time=mtime)
    try:
        parsed = parse(read_text(path))
    except OSError as err:
        findings.append(_finding("error", "Could not read the log", str(err)))
        return result
    result["apis"] = parsed["apis"]
    when = _ago(now - mtime)
    result["when"] = when
    if parsed["version"]:
        result["reshade"] = {"version": parsed["version"], "bits": parsed["bits"], "dll": _basename(parsed["dll"] or ""), "exe": _basename(parsed["exe"] or "")}

    # A second ReShade (it writes its own log next to the first one's).
    # The ReShade that stops writes its own log (ReShade.log1, ...) right at the start, while
    # the one that runs keeps writing until the game exits: match them by when the launch began.
    other = parsed["other_instance"]
    for p, t in logs[1:]:
        if other:
            break
        try:
            text = read_text(p)
        except OSError:
            continue
        if last_played:
            same = t >= last_played - SAME_LAUNCH
        else:
            a, b = parsed["started"], _start_seconds(text)
            same = a is not None and b is not None and min(abs(a - b), 86400 - abs(a - b)) <= SAME_LAUNCH and mtime - t < 86400
        if same:
            other = parse(text)["other_instance"]
    if other:
        findings.append(_finding(
            "error",
            "Two ReShades",
            f"Another ReShade ({_basename(other)}) was already running, so one of them stopped. "
            "Remove the other one: Reset game, under Advanced options, removes it. Then install again.",
        ))

    expected = (ctx.get("dll") or "").lower()
    if installed and parsed["dll"] and expected and _basename(parsed["dll"]).lower() != expected:
        findings.append(_finding(
            "warning",
            "A different ReShade ran",
            f"The log comes from {_basename(parsed['dll'])}, not from the {ctx.get('dll')} HDRDeck installed. "
            "Another tool brings its own ReShade.",
        ))
    if installed and parsed["bits"] and ctx.get("bits") in (32, 64) and parsed["bits"] != ctx.get("bits"):
        findings.append(_finding("warning", "Other ReShade bitness", f"The ReShade that ran is {parsed['bits']}-bit, HDRDeck installed the {ctx['bits']}-bit one."))

    if parsed["limited"]:
        findings.append(_finding(
            "error",
            "ReShade without add-on support",
            "This ReShade build cannot load add-ons like RenoDX and Luma ("
            + ", ".join(parsed["limited"][:3]) + " was skipped). Press Update to install the build with add-on support.",
        ))

    addon_file = (ctx.get("addon_file") or "").lower()
    kind = ctx.get("addon_kind") or "HDR"
    ours = [a for a in parsed["addons"] if a["file"].lower() == addon_file] if addon_file else []
    if addon_file and not other and not parsed["limited"]:
        if not ours:
            if _disabled(directories, addon_file):
                findings.append(_finding(
                    "error",
                    f"The {kind} mod is turned off",
                    f"{ctx.get('addon_file')} is unticked in ReShade's Add-ons tab. Open ReShade in the game and tick it again.",
                ))
            elif parsed["apis"]:
                findings.append(_finding(
                    "error",
                    f"The {kind} mod was not loaded",
                    f"ReShade ran but never tried to load {ctx.get('addon_file')}. It loads add-ons from the folder of ReShade.ini "
                    "(or AddonPath in it). Press Update to put the mod back next to ReShade.",
                ))
            else:
                findings.append(_finding(
                    "warning",
                    "The game stopped early",
                    "ReShade started, but the game closed before it set up its graphics, so no mod was loaded yet. "
                    "If the game crashed at start, try Uninstall to see if it starts without mods.",
                ))
        elif not ours[-1]["ok"]:
            findings.append(_finding(
                "error",
                f"The {kind} mod failed to load",
                f"ReShade could not load {ours[-1]['file']}: {ours[-1]['reason']}."
                + (" The mod may not support this version of the game." if ours[-1].get("code") is None else ""),
            ))
        else:
            name = ours[-1]["name"]
            findings.append(_finding("ok", f"The {kind} mod loaded", f"{ours[-1]['file']}" + (f' registered as "{name}"' if name else "") + "."))

    for entry in parsed["addons"]:
        if not entry["ok"] and entry["file"].lower() != addon_file:
            findings.append(_finding("warning", f"Add-on {entry['file']} failed", f"It did not load: {entry['reason']}."))

    # Add-on load failures are reported above, per add-on.
    errors = [e for e in parsed["errors"] if not e.startswith("Failed to load add-on")]
    if errors:
        shown = errors[:3]
        findings.append(_finding(
            "warning",
            f"{len(errors)} error{'s' if len(errors) != 1 else ''} in the log",
            " • ".join(e[:200] for e in shown) + (f" (and {len(errors) - 3} more)" if len(errors) > 3 else ""),
        ))

    if not parsed["version"]:
        findings.append(_finding("warning", "Unexpected log", "The log has no ReShade start line. It may be cut off or come from another tool."))
    if not any(f["level"] in ("error", "warning") for f in findings):
        findings.insert(0, _finding("ok", "No problems found", f"ReShade started normally in the launch {when}."))
    return result


def _ini_value(directories: List[str], section: str, key: str) -> Optional[str]:
    for directory in directories:
        path = find_case_insensitive(directory, "ReShade.ini") if directory and os.path.isdir(directory) else None
        if not path:
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                value = ini.IniFile(fh.read()).get(section, key)
        except OSError:
            continue
        if value is not None:
            return value
    return None


def _logging_off(directories: List[str]) -> bool:
    value = _ini_value(directories, "INSTALL", "Logging")
    return value is not None and value.strip().lower() in ("0", "false")


def _disabled(directories: List[str], addon_file: str) -> bool:
    """Is the add-on unticked in ReShade's add-on list? (DisabledAddons=name@file,...)"""
    value = _ini_value(directories, "ADDON", "DisabledAddons") or ""
    return any(item.strip().rsplit("@", 1)[-1].lower() == addon_file for item in value.split(",") if "@" in item)
