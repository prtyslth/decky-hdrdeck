"""Reads Proton's own log of a launch (PROTON_LOG=1) for "Check last launch".

ReShade's log only exists when ReShade ran. Proton's log also says why it did
not: which DLL files the game loaded, which library was missing, whether the
game crashed. Proton writes it to ~/steam-<appid>.log and starts it anew on each
launch. The wording is from Proton's script and Wine's loader (ntdll/loader.c,
kernelbase/debug.c):

    1234.5:0120:0124:trace:loaddll:build_module Loaded L"Z:\\\\...\\\\dxgi.dll" at 6FFF: native
    1234.5:0120:0124:err:module:import_dll Library foo.dll (which is needed by L"Z:\\\\...\\\\x.dll") not found
    wine: Unhandled page fault on read access to 0 at address 1 (thread 0124), starting debugger...

The log is only parsed, never acted on.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, Iterator, List, Optional

# These logs can grow to gigabytes. DLLs load at the start, a crash is at the end.
HEAD_BYTES = 48 * 1024 * 1024
TAIL_BYTES = 8 * 1024 * 1024

_LOADED = re.compile(rb':loaddll:\S+ Loaded L"([^"]*)" at [^:]*: (native|builtin)')
_MISSING = re.compile(rb'Library (\S+) \(which is needed by L"([^"]*)"\) not found')
_CRASH = re.compile(rb"wine: (Unhandled .*?) \(thread [0-9a-fA-F]+\)")
_SYSTEM_DIRS = ("\\windows\\system32\\", "\\windows\\syswow64\\")


def log_path(home: str, appid: int) -> str:
    """Proton names the log after SteamGameId. For a non-Steam game that is a 64-bit id
    made from its appid; the plain one is accepted too, and the newer file wins."""
    ids = [int(appid)]
    if ids[0] >= 0x80000000:
        ids.insert(0, ids[0] << 32 | 0x02000000)
    paths = [os.path.join(home, f"steam-{i}.log") for i in ids]
    return max(paths, key=lambda p: os.path.getmtime(p) if os.path.isfile(p) else 0)


def _lines(path: str) -> Iterator[bytes]:
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        read = 0
        for line in fh:
            yield line
            read += len(line)
            if read >= HEAD_BYTES:
                break
        if size > read:
            fh.seek(max(read, size - TAIL_BYTES))
            if size - TAIL_BYTES > read:
                fh.readline()  # the rest of a cut line
            yield from fh


def _win_path(raw: bytes) -> str:
    return raw.decode("utf-8", "replace").replace("\\\\", "\\")


def _name(path: str) -> str:
    return path.rsplit("\\", 1)[-1]


def parse(path: str) -> Dict[str, Any]:
    """{"proton": version, "loaded": [paths], "missing": [(library, needed by)], "crash": text or None}"""
    out: Dict[str, Any] = {"proton": None, "loaded": [], "missing": [], "crash": None}
    for line in _lines(path):
        if b"loaddll" in line:
            match = _LOADED.search(line)
            if match:
                out["loaded"].append(_win_path(match.group(1)))
        elif b"which is needed by" in line:
            match = _MISSING.search(line)
            if match:
                item = (match.group(1).decode("utf-8", "replace"), _win_path(match.group(2)))
                if item not in out["missing"]:
                    out["missing"].append(item)
        elif b"wine: Unhandled" in line:
            match = _CRASH.search(line)
            if match:
                out["crash"] = match.group(1).decode("utf-8", "replace")[:200]
        elif out["proton"] is None and line.startswith(b"Proton: "):
            out["proton"] = line[8:].decode("utf-8", "replace").strip()
    return out


def findings(parsed: Dict[str, Any], dll: Optional[str], addon: Optional[str]) -> List[Dict[str, str]]:
    """What the log says about ReShade's file `dll` and the mod's file `addon`."""
    out: List[Dict[str, str]] = []

    def add(level: str, title: str, text: str) -> None:
        out.append({"level": level, "title": title, "text": text})

    loaded = parsed["loaded"]
    if dll and loaded:
        same = [p for p in loaded if _name(p).lower() == dll.lower()]
        if any(not any(d in p.lower() for d in _SYSTEM_DIRS) for p in same):
            add("ok", "Proton loaded ReShade", f"{dll} was loaded from the game folder.")
        elif same:
            add("error", "Proton used its own file", f"The game loaded Proton's {dll} instead of ReShade's. "
                'Use "Fix launch options" if it is shown, or try another DLL name under Advanced options.')
        else:
            add("error", "The game never loaded ReShade", f"Nothing asked for {dll}. The game may use another graphics API, "
                "or start from another folder. Try another DLL name or folder under Advanced options.")
    ours = {n.lower() for n in (dll, addon) if n}
    for library, needed_by in parsed["missing"]:
        if _name(needed_by).lower() in ours:
            add("error", f"{library} is missing", f"{_name(needed_by)} needs it and could not load.")
    if parsed["crash"]:
        add("warning", "The game crashed", f"{parsed['crash']}. If it also crashes after Uninstall, the mods are not the cause.")
    return out
