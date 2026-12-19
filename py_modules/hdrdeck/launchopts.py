"""Edits Steam launch options to load ReShade's proxy DLL under Proton.

Wine only picks up a game-folder dxgi.dll/d3d9.dll/... when the DLL override
says "native first": WINEDLLOVERRIDES="dxgi=n,b" %command%.
Existing user launch options are preserved; only our entries are touched.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Tuple

COMMAND = "%command%"
MODE = "n,b"
_WDO_RE = re.compile(r"(?<!\S)WINEDLLOVERRIDES=(\"[^\"]*\"|'[^']*'|\S*)")

Entry = Tuple[List[str], str]


def _split(opts: str) -> Tuple[str, str, bool]:
    opts = (opts or "").strip()
    idx = opts.find(COMMAND)
    if idx < 0:
        return "", opts, False
    return opts[:idx].strip(), opts[idx + len(COMMAND):].strip(), True


def _parse_value(raw: str) -> List[Entry]:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    entries: List[Entry] = []
    for part in value.split(";"):
        if not part.strip():
            continue
        if "=" in part:
            keys, mode = part.split("=", 1)
        else:
            keys, mode = part, ""
        names = [k.strip() for k in keys.split(",") if k.strip()]
        if names:
            entries.append((names, mode.strip()))
    return entries


def _serialize(entries: List[Entry]) -> str:
    return ";".join(",".join(keys) + ("=" + mode if mode else "=") for keys, mode in entries)


def _dll_key(dll: str) -> str:
    dll = dll.strip().lower()
    return dll[:-4] if dll.endswith(".dll") else dll


def _without(entries: List[Entry], dlls: Iterable[str]) -> List[Entry]:
    drop = {_dll_key(d) for d in dlls}
    result: List[Entry] = []
    for keys, mode in entries:
        kept = [k for k in keys if _dll_key(k) not in drop]
        if kept:
            result.append((kept, mode))
    return result


def _render(prefix: str, suffix: str) -> str:
    prefix = re.sub(r"\s+", " ", prefix).strip()
    if not prefix:
        return suffix
    return f"{prefix} {COMMAND}" + (f" {suffix}" if suffix else "")


def add_overrides(opts: str, dlls: Iterable[str], env: Optional[Dict[str, str]] = None) -> str:
    """Returns `opts` with "<dll>=n,b" in WINEDLLOVERRIDES and `env` set."""
    dlls = [_dll_key(d) for d in dlls if d]
    prefix, suffix, _ = _split(opts)
    match = _WDO_RE.search(prefix)
    entries = _parse_value(match.group(1)) if match else []
    entries = _without(entries, dlls) + [([d], MODE) for d in dlls]
    assignment = f'WINEDLLOVERRIDES="{_serialize(entries)}"'
    if match:
        prefix = prefix[: match.start()] + assignment + prefix[match.end():]
    elif dlls:
        prefix = f"{assignment} {prefix}"
    for key, value in (env or {}).items():
        pattern = re.compile(rf"(?<!\S){re.escape(key)}=\S*")
        if pattern.search(prefix):
            prefix = pattern.sub(f"{key}={value}", prefix, count=1)
        else:
            prefix = f"{key}={value} {prefix}"
    return _render(prefix, suffix)


def remove_overrides(opts: str, dlls: Iterable[str], env_keys: Iterable[str] = ()) -> str:
    """Undoes add_overrides for the given DLLs / environment variables."""
    prefix, suffix, had_command = _split(opts)
    if not had_command:
        return (opts or "").strip()
    match = _WDO_RE.search(prefix)
    if match:
        entries = _without(_parse_value(match.group(1)), dlls)
        replacement = f'WINEDLLOVERRIDES="{_serialize(entries)}"' if entries else ""
        prefix = prefix[: match.start()] + replacement + prefix[match.end():]
    for key in env_keys:
        prefix = re.sub(rf"(?<!\S){re.escape(key)}=\S*", "", prefix)
    return _render(prefix, suffix)


def has_env(opts: str, key: str) -> bool:
    """True if `KEY=...` is set before %command%."""
    prefix, _, had_command = _split(opts)
    return had_command and re.search(rf"(?<!\S){re.escape(key)}=", prefix) is not None


def has_override(opts: str, dll: str) -> bool:
    prefix, _, had_command = _split(opts)
    if not had_command:
        return False
    match = _WDO_RE.search(prefix)
    if not match:
        return False
    key = _dll_key(dll)
    return any(key in [_dll_key(k) for k in keys] and mode.replace(" ", "").startswith("n") for keys, mode in _parse_value(match.group(1)))
