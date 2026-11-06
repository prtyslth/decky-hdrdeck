"""Finds installed Steam games by reading the Steam library manifests."""

from __future__ import annotations

import glob
import os
import re
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional

from . import vdf

STEAM_ROOT_CANDIDATES = (
    ".local/share/Steam",
    ".steam/steam",
    ".steam/root",
    ".var/app/com.valvesoftware.Steam/.local/share/Steam",
)

# Proton builds, runtimes and redistributables show up as "apps" too.
TOOL_NAME_RE = re.compile(
    r"^(proton\b|steam linux runtime|steamworks common redistributables|steamvr\b|"
    r"proton easyanticheat runtime|proton battleye runtime|steam audio|steam controller configs)",
    re.IGNORECASE,
)
TOOL_APPIDS = {
    228980,   # Steamworks Common Redistributables
    1070560,  # Steam Linux Runtime 1.0 (scout)
    1391110,  # Steam Linux Runtime 2.0 (soldier)
    1628350,  # Steam Linux Runtime 3.0 (sniper)
    1493710,  # Proton Experimental
    2180100,  # Proton Hotfix
    1826330,  # Proton EasyAntiCheat Runtime
    1161040,  # Proton BattlEye Runtime
    250820,   # SteamVR
}

STATE_FULLY_INSTALLED = 4


@dataclass
class SteamApp:
    appid: int
    name: str
    installdir: str
    library: str
    install_path: str
    buildid: str
    last_updated: int
    size_on_disk: int

    def to_dict(self) -> Dict:
        return asdict(self)


def find_steam_roots(home: str) -> List[str]:
    roots: List[str] = []
    seen = set()
    for rel in STEAM_ROOT_CANDIDATES:
        path = os.path.join(home, rel)
        if not os.path.isdir(os.path.join(path, "steamapps")):
            continue
        real = os.path.realpath(path)
        if real in seen:
            continue
        seen.add(real)
        roots.append(real)
    return roots


def library_paths(steam_root: str) -> List[str]:
    """All library folders registered with this Steam install (incl. SD cards)."""
    paths = [steam_root]
    data = {}
    for candidate in ("steamapps/libraryfolders.vdf", "config/libraryfolders.vdf"):
        file = os.path.join(steam_root, candidate)
        if os.path.isfile(file):
            data = vdf.load(file)
            break
    folders = vdf.get(data, "libraryfolders", default=None) or vdf.get(data, "LibraryFolders", default={})
    if isinstance(folders, dict):
        for key, value in folders.items():
            if not key.isdigit():
                continue
            path = value if isinstance(value, str) else vdf.get(value, "path")
            if isinstance(path, str) and path:
                paths.append(path)
    result: List[str] = []
    seen = set()
    for path in paths:
        if not os.path.isdir(os.path.join(path, "steamapps")):
            continue
        real = os.path.realpath(path)
        if real not in seen:
            seen.add(real)
            result.append(real)
    return result


def _int(value: object, default: int = 0) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return default


def read_app_manifest(path: str, library: str) -> Optional[SteamApp]:
    try:
        state = vdf.get(vdf.load(path), "AppState", default={})
    except OSError:
        return None
    appid = _int(vdf.get(state, "appid"), -1)
    name = vdf.get(state, "name") or ""
    installdir = vdf.get(state, "installdir") or ""
    if appid < 0 or not installdir:
        return None
    if not _int(vdf.get(state, "StateFlags")) & STATE_FULLY_INSTALLED:
        return None
    return SteamApp(
        appid=appid,
        name=name or installdir,
        installdir=installdir,
        library=library,
        install_path=os.path.join(library, "steamapps", "common", installdir),
        buildid=str(vdf.get(state, "buildid") or ""),
        last_updated=_int(vdf.get(state, "LastUpdated")),
        size_on_disk=_int(vdf.get(state, "SizeOnDisk")),
    )


def is_tool(app: SteamApp) -> bool:
    return app.appid in TOOL_APPIDS or bool(TOOL_NAME_RE.match(app.name))


def installed_apps(home: str) -> List[SteamApp]:
    """Installed, fully downloaded apps from every library, tools excluded."""
    apps: Dict[int, SteamApp] = {}
    for root in find_steam_roots(home):
        for library in library_paths(root):
            for manifest in glob.glob(os.path.join(library, "steamapps", "appmanifest_*.acf")):
                app = read_app_manifest(manifest, library)
                if app is None or is_tool(app) or not os.path.isdir(app.install_path):
                    continue
                apps.setdefault(app.appid, app)
    return sorted(apps.values(), key=lambda a: a.name.lower())


def compat_tool_mapping(home: str) -> Dict[int, str]:
    """Per-game compatibility tool chosen in Steam (e.g. "proton_experimental")."""
    result: Dict[int, str] = {}
    for root in find_steam_roots(home):
        cfg = os.path.join(root, "config", "config.vdf")
        if not os.path.isfile(cfg):
            continue
        mapping = vdf.get(vdf.load(cfg), "InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping", default={})
        if not isinstance(mapping, dict):
            continue
        for key, value in mapping.items():
            if key.isdigit() and isinstance(value, dict):
                name = vdf.get(value, "name") or ""
                if name:
                    result[int(key)] = name
    return result
