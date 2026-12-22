"""Finds the files of mod tools in a game folder, and removes them again.

Used for "Reset game to original state": ReShade (any install), ReShade
add-ons (RenoDX, Luma, ...), OptiScaler / HelixSR Scaler, DXVK, VKD3D-Proton,
dgVoodoo, Special K, ENBSeries and ASI loaders.

Only files that can be attributed to a tool are touched: a proxy DLL counts
when its contents name the tool, config files only by their tool-specific
names. Files a tool replaced in the game (rather than added) are fixed by
Steam's "Verify integrity of game files", which the frontend starts after a
reset. Removed files are moved to a quarantine folder, not deleted.
"""

from __future__ import annotations

import os
import shutil
import time
from dataclasses import asdict, dataclass
from typing import Dict, Iterable, List, Optional, Set

from . import gameinfo
from .util import find_case_insensitive

# DLL names mod tools use to get loaded (proxy DLLs, wrappers, translation layers).
TOOL_DLLS = gameinfo.KNOWN_PROXY_DLLS + (
    "d3d10core.dll", "d3d10_1.dll", "d3d12core.dll", "dsound.dll", "xinput1_3.dll", "xinput1_4.dll",
    "d3dimm.dll", "glide.dll", "glide2x.dll", "glide3x.dll",
    "reshade64.dll", "reshade32.dll", "specialk64.dll", "specialk32.dll",
)
ADDON_EXTS = (".addon", ".addon64", ".addon32")

# Tool-specific files and folders (matched case-insensitively), by tool.
NAMED_FILES: Dict[str, tuple] = {
    "ReShade": ("ReShade.ini", "ReShadePreset.ini", "ReShade.log", "ReShade.log.old", "ReShade32.json", "ReShade64.json"),
    "OptiScaler": (
        "OptiScaler.ini", "OptiScaler.log", "setup_windows.bat", "setup_linux.sh", "remove_optiscaler.bat",
        "remove_optiscaler.sh", "dlssg_to_fsr3_amd_is_better.dll", "fakenvapi.ini", "fakenvapi.log",
    ),
    "HelixSR": (gameinfo.HELIXSR_SCALER_FILES,),
    "DXVK": ("dxvk.conf",),
    "dgVoodoo": ("dgVoodoo.conf", "dgVoodooCpl.exe"),
    "Special K": ("SpecialK.ini", "SpecialK.log", "SpecialK64.dll", "SpecialK32.dll"),
    "ENBSeries": ("enbseries.ini", "enblocal.ini", "enbadaptation.fx", "enbbloom.fx", "enbeffect.fx", "enbeffectprepass.fx", "enblens.fx"),
}
NAMED_DIRS: Dict[str, tuple] = {
    "ReShade": ("reshade-shaders", "reshade-presets"),
    "OptiScaler": ("D3D12_Optiscaler", "OptiScaler"),
    "HelixSR": ("HelixSR",),
    "Special K": ("SK_Res",),
    "ENBSeries": ("enbseries", "enbcache"),
}
# What only a user adds. Some copies of older games ship the other tools themselves (dgVoodoo,
# DXVK, ASI loaders), and outside Steam nothing can put a file back.
HDR_TOOLS = {"ReShade", "ReShade add-on", "RenoDX", "Luma", "OptiScaler", "HelixSR"}
HELIXSR_BACKUP = "HelixSR-Scaler-backup"  # originals HelixSR Scaler replaced, at their relative paths
ASI_DIRS = (".", "scripts", "plugins")

# Labels of identify_dll() that are tools; "unknown" DLLs are never touched.
_DLL_TOOLS = {"OptiScaler", "Special K", "ENBSeries", "Ultimate ASI Loader", "Display Commander", "ReShade", "DXVK", "VKD3D-Proton", "dgVoodoo"}


@dataclass
class ModFile:
    rel: str  # relative to the game root, "/" separated
    tool: str
    is_dir: bool = False
    reason: str = ""  # why the file was attributed to the tool, shown in the details

    def to_dict(self) -> Dict:
        return asdict(self)


def _rel(path: str, root: str) -> str:
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    return "" if rel == "." else rel


def _inside(path: str, root: str) -> bool:
    real, real_root = os.path.realpath(path), os.path.realpath(root)
    return real == real_root or real.startswith(real_root + os.sep)


def _entry_inside(path: str, root: str) -> bool:
    """Is the directory entry `path` inside `root`? A symlink counts where the link is, not
    where it points: other tools link their files into the game (moving the link is safe)."""
    if os.path.islink(path):
        return _inside(os.path.dirname(path), root)
    return _inside(path, root)


def addon_tool(name: str) -> str:
    lower = name.lower()
    if lower.startswith("renodx"):
        return "RenoDX"
    if lower.startswith("luma"):
        return "Luma"
    if "display_commander" in lower:
        return "Display Commander"
    return "ReShade add-on"


def _helixsr_listed(directory: str) -> List[str]:
    """Files HelixSR Scaler's install list names (real names, existing only)."""
    path = find_case_insensitive(directory, gameinfo.HELIXSR_SCALER_FILES)
    found: List[str] = []
    if not path or not os.path.isfile(path):
        return found
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return found
    for line in lines:
        line = line.strip()
        if not line or line.startswith(("#", ";", "[")):
            continue
        if "=" in line:
            key, _, value = line.partition("=")
            if key.strip().lower() != "name":
                continue
            line = value.strip()
        rel = line.replace("\\", "/").strip("/")
        if not rel or rel.startswith("..") or os.path.isabs(rel):
            continue
        current: Optional[str] = directory
        for part in rel.split("/"):
            current = find_case_insensitive(current, part) if current else None
        if current and os.path.lexists(current) and _inside(current, directory):
            found.append(current)
    return found


def _scan_dir(directory: str, root: str, out: Dict[str, ModFile]) -> None:
    try:
        entries = os.listdir(directory)
    except OSError:
        return
    lower = {e.lower(): e for e in entries}

    optiscaler = gameinfo.detect_optiscaler(directory)
    helixsr = bool(optiscaler and optiscaler["label"] == "HelixSR Scaler")

    def add(name: str, tool: str, reason: str) -> None:
        if helixsr and tool == "OptiScaler":
            tool = "HelixSR"  # HelixSR Scaler is HelixSR's build of OptiScaler
        _add_path(os.path.join(directory, name), root, tool, out, reason)

    # Proxy DLLs and wrappers, by their contents.
    proxy_tools: Dict[str, str] = {}
    for name in TOOL_DLLS:
        real = lower.get(name)
        if not real or not os.path.isfile(os.path.join(directory, real)):
            continue
        if optiscaler and real == optiscaler.get("dll"):
            tool, reason = ("HelixSR" if helixsr else "OptiScaler"), "loaded by OptiScaler.ini"
        elif name.startswith("specialk"):
            tool, reason = "Special K", "file name"
        else:
            tool, needle = gameinfo.identify_dll_signature(os.path.join(directory, real))
            reason = f'contains "{needle}"'
        if tool in _DLL_TOOLS or tool == "HelixSR":
            proxy_tools[real] = tool
            add(real, tool, reason)

    # Decky Framegen moves proxy DLLs it replaces to "<name>.b" and its uninstaller
    # puts them back; tool copies among them are removed with the rest.
    for name in TOOL_DLLS:
        real = lower.get(name + ".b")
        if not real or not os.path.isfile(os.path.join(directory, real)):
            continue
        tool, needle = gameinfo.identify_dll_signature(os.path.join(directory, real))
        if tool in _DLL_TOOLS:
            add(real, tool, f'contains "{needle}", moved aside by Decky Framegen')

    # fakenvapi (shipped with OptiScaler) only when its config is there too.
    if "fakenvapi.ini" in lower and "nvapi64.dll" in lower:
        add(lower["nvapi64.dll"], "OptiScaler", "next to fakenvapi.ini")

    for tool, names in NAMED_FILES.items():
        for name in names:
            real = lower.get(name.lower())
            if real and os.path.isfile(os.path.join(directory, real)):
                add(real, tool, "file name")
    for tool, names in NAMED_DIRS.items():
        for name in names:
            real = lower.get(name.lower())
            if real and os.path.isdir(os.path.join(directory, real)):
                add(real, tool, "folder name")
    if helixsr:
        for path in _helixsr_listed(directory):
            _add_path(path, root, "HelixSR", out, "listed in " + gameinfo.HELIXSR_SCALER_FILES)

    # Special K keeps its settings in "<proxy name>.ini" (dxgi.ini, d3d11.ini, ...).
    for real, tool in proxy_tools.items():
        if tool == "Special K":
            ini_name = lower.get(os.path.splitext(real)[0].lower() + ".ini")
            if ini_name:
                add(ini_name, "Special K", "Special K settings")

    # ReShade add-ons.
    for entry in entries:
        if entry.lower().endswith(ADDON_EXTS) and os.path.isfile(os.path.join(directory, entry)):
            add(entry, addon_tool(entry), "ReShade add-on")
    # Luma keeps its shaders next to its add-on.
    if any(addon_tool(e) == "Luma" for e in entries if e.lower().endswith(ADDON_EXTS)) and "luma" in lower:
        if os.path.isdir(os.path.join(directory, lower["luma"])):
            add(lower["luma"], "Luma", "next to the Luma add-on")

    # ASI loader plugins (only when a loader DLL is present).
    if "Ultimate ASI Loader" in proxy_tools.values():
        for sub in ASI_DIRS:
            sub_dir = directory if sub == "." else find_case_insensitive(directory, sub)
            if not sub_dir or not os.path.isdir(sub_dir):
                continue
            try:
                names = os.listdir(sub_dir)
            except OSError:
                continue
            for name in names:
                path = os.path.join(sub_dir, name)
                if name.lower().endswith(".asi") and os.path.isfile(path):
                    _add_path(path, root, "Ultimate ASI Loader", out, "ASI plugin")

    # DXVK's shader caches are only worth removing with DXVK itself.
    if "DXVK" in proxy_tools.values():
        for entry in entries:
            if entry.lower().endswith(".dxvk-cache"):
                add(entry, "DXVK", "DXVK shader cache")


def _add_path(path: str, root: str, tool: str, out: Dict[str, ModFile], reason: str = "") -> None:
    rel = _rel(path, root)
    if rel and rel.lower() not in out:
        out[rel.lower()] = ModFile(rel, tool, os.path.isdir(path) and not os.path.islink(path), reason)


def find_mods(root: str, dirs: Iterable[str]) -> List[ModFile]:
    """Mod files in the game root and the given folders (absolute paths inside root)."""
    out: Dict[str, ModFile] = {}
    seen: Set[str] = set()
    for directory in [root, *dirs]:
        if not directory or not os.path.isdir(directory) or not _inside(directory, root):
            continue
        key = os.path.realpath(directory)
        if key in seen:
            continue
        seen.add(key)
        _scan_dir(directory, root, out)
        backup = find_case_insensitive(directory, HELIXSR_BACKUP)
        if backup and os.path.isdir(backup):
            _add_path(backup, root, "HelixSR", out, "HelixSR's backup folder")
    # Files inside a folder that is removed as a whole need no entry of their own.
    dir_rels = [f.rel.lower() + "/" for f in out.values() if f.is_dir]
    files = [f for f in out.values() if not any(f.rel.lower().startswith(d) for d in dir_rels)]
    return sorted(files, key=lambda f: (f.tool, f.rel.lower()))


def tools(files: Iterable[ModFile]) -> List[str]:
    """Distinct tool names, ReShade add-ons summed up under their own names."""
    return sorted({f.tool for f in files})


def _restore_helixsr_backup(backup: str, target: str) -> List[str]:
    """Puts the files HelixSR Scaler replaced back (its backup mirrors the folder)."""
    restored: List[str] = []
    for base, _dirs, names in os.walk(backup):
        for name in names:
            src = os.path.join(base, name)
            rel = os.path.relpath(src, backup)
            dest = os.path.join(target, rel)
            if not _inside(dest, target):
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.lexists(dest) and not os.path.isdir(dest):
                os.unlink(dest)
            shutil.move(src, dest)
            restored.append(rel.replace(os.sep, "/"))
    return restored


def reset(root: str, files: Iterable[ModFile], quarantine_root: str) -> Dict[str, List[str]]:
    """Moves `files` (from find_mods) out of the game into a quarantine folder.

    HelixSR Scaler's backup of replaced game files is put back first. Returns
    {"removed": [...], "restored": [...], "failed": [...], "quarantine": path}.
    """
    quarantine = os.path.join(quarantine_root, time.strftime("%Y%m%d-%H%M%S"))
    removed: List[str] = []
    restored: List[str] = []
    failed: List[str] = []
    items = list(files)
    # Restore backups before the files that replaced them are moved away.
    for item in [i for i in items if os.path.basename(i.rel).lower() == HELIXSR_BACKUP.lower()]:
        backup = os.path.join(root, item.rel)
        if os.path.isdir(backup):
            target = os.path.dirname(backup)
            # The replacements must go first, or they would be overwritten in the quarantine.
            for rel in _restore_helixsr_backup_safely(backup, target, root, items, quarantine, removed, failed):
                restored.append(_rel(os.path.join(target, rel), root))
    done = {r.lower() for r in removed + restored}
    for item in items:
        path = os.path.join(root, item.rel)
        if item.rel.lower() in done or not os.path.lexists(path):
            continue
        if not _entry_inside(path, root):
            failed.append(f"{item.rel} (outside the game folder)")
            continue
        dest = os.path.join(quarantine, item.rel)
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.move(path, dest)  # a symlink is moved as a link, its target stays
            removed.append(item.rel)
        except OSError as err:
            failed.append(f"{item.rel} ({(err.strerror or str(err)).lower()})")
    return {"removed": removed, "restored": restored, "failed": failed, "quarantine": quarantine}


def _restore_helixsr_backup_safely(
    backup: str, target: str, root: str, items: List[ModFile], quarantine: str, removed: List[str], failed: List[str]
) -> List[str]:
    for base, _dirs, names in os.walk(backup):
        for name in names:
            rel_in_target = os.path.relpath(os.path.join(base, name), backup)
            current = os.path.join(target, rel_in_target)
            rel = _rel(current, root)
            if not os.path.isfile(current) or not any(i.rel.lower() == rel.lower() for i in items):
                continue
            dest = os.path.join(quarantine, rel)
            try:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.move(current, dest)
                removed.append(rel)
            except OSError:
                failed.append(rel)
    try:
        restored = _restore_helixsr_backup(backup, target)
        shutil.rmtree(backup, ignore_errors=True)
        return restored
    except OSError:
        failed.append(_rel(backup, root))
        return []


def dll_stems(removed: Iterable[str]) -> List[str]:
    """Names (without ".dll") of proxy DLLs among removed files, for cleaning up launch options."""
    names = {os.path.basename(r).lower() for r in removed if r.lower().endswith(".dll")}
    return sorted(n[:-4] for n in names if n in TOOL_DLLS)
