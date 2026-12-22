"""Inspects a game folder: engine, main executable, bitness and graphics API.

The goal is to find the folder ReShade's proxy DLL and the RenoDX addon must
be placed in (next to the real game executable) and which DLL name ReShade has
to use (dxgi.dll for DX10-12, d3d9.dll for DX9, ...).
"""

from __future__ import annotations

import math
import os
import re
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import pe
from .util import find_case_insensitive, name_tokens, normalize_name

MAX_DEPTH = 5
MAX_DIRS = 4000

SKIP_DIRS = {
    "_commonredist", "commonredist", "redist", "_redist", "redistributable", "redistributables",
    "directx", "vcredist", "dotnet", "__installer", "installer", "installers", "support",
    "prerequisites", "prereqs", "artbook", "art book", "artbooks", "digitalartbook", "soundtrack",
    "ost", "music", "manual", "manuals", "docs", "documentation", "bonus", "bonuscontent",
    "bonus content", "extras", "wallpapers", "wallpaper", ".git", "__pycache__", "shadercache",
    "movies", "videos", "cinematics", "localization", "content", "mono", "monobleedingedge", "jre",
    "java", "easyanticheat", "easyanticheat_eos", "battleye", "reshade-shaders",
}

# Anti-cheat that leaves no file to find, by Steam app ID.
KNOWN_ANTICHEAT = {
    2483190: "Forza Horizon 6 anti-cheat",  # built in; bans for software running alongside the game
}


def anticheat_warning(names: List[str]) -> str:
    return (
        "Anti-cheat detected (" + ", ".join(names) + "). ReShade with add-on support can get you banned online "
        "and is often blocked. Use in offline/single-player only."
    )


# The same by name, for a copy from another store.
KNOWN_ANTICHEAT_NAMES = {"forzahorizon6": KNOWN_ANTICHEAT[2483190]}


def anticheat_in(folders: List[str]) -> List[str]:
    """Anti-cheat files right inside these folders (not below them)."""
    found: List[str] = []
    for folder in folders:
        try:
            names = [n.lower() for n in os.listdir(folder)]
        except OSError:
            continue
        for name in names:
            label = ANTICHEAT_DIRS.get(name) or ANTICHEAT_FILES.get(name)
            if label or name.startswith("easyanticheat"):
                _add_unique(found, label or "Easy Anti-Cheat")
    return found


def add_known_anticheat(scan: "GameScan", appid: int, listed: Optional[List[str]] = None) -> "GameScan":
    """Adds anti-cheat known for this game that the folder scan cannot see: the built-in
    list and `listed` (from AreWeAntiCheatYet, see anticheatdb)."""
    extra = [KNOWN_ANTICHEAT[int(appid)]] if int(appid) in KNOWN_ANTICHEAT else []
    seen = {n.lower() for n in scan.anticheat}
    new = []
    for name in extra + list(listed or []):
        if name.lower() not in seen:
            seen.add(name.lower())
            new.append(name)
    if new:
        scan.warnings = [w for w in scan.warnings if not w.startswith("Anti-cheat detected")]
        scan.anticheat = scan.anticheat + new
        scan.warnings.append(anticheat_warning(scan.anticheat))
    return scan


ANTICHEAT_DIRS = {"easyanticheat": "Easy Anti-Cheat", "easyanticheat_eos": "Easy Anti-Cheat", "battleye": "BattlEye"}
ANTICHEAT_FILES = {
    "start_protected_game.exe": "Easy Anti-Cheat",
    "easyanticheat_x64.dll": "Easy Anti-Cheat",
    "easyanticheat_x86.dll": "Easy Anti-Cheat",
    "easyanticheat_eos_setup.exe": "Easy Anti-Cheat",
    "beclient_x64.dll": "BattlEye",
    "beclient.dll": "BattlEye",
    "beservice_x64.exe": "BattlEye",
    "eaanticheat.gameservicelauncher.exe": "EA Javelin Anti-Cheat",
}

_SKIP_EXE = re.compile(
    r"^(unins\d*|uninstall.*|.*crash[ _-]?(report|handler|pad|sender|dump|uploader).*|bugsplat.*|"
    r".*redist.*|vc_?redist.*|dxsetup|dxwebsetup|dotnet.*|ndp\d.*|ue\d?prereqsetup.*|.*prereq.*|"
    r"easyanticheat.*|start_protected_game|beservice.*|battleye.*|.*bugreport.*|.*errorreport.*|"
    r"qtwebengineprocess|cefsharp.*|.*webhelper.*|7z\w*|python\w*|javaw?|dxdiag|physx.*|oalinst|"
    r"directx.*|.*_be|eaanticheat.*|cefprocess|zfgamebrowser|.*cleanup.*|vrwebhelper|"
    r"luma[-_].*)\.exe$",  # tools a Luma mod brings along (Luma-Upscaler.exe)
    re.IGNORECASE,
)
_PENALIZE_EXE = re.compile(
    r"(launcher|config|settings|setup|server|editor|tool|benchmark|helper|updater|patcher|"
    r"report|sandbox|modmanager|registration|activation|redprelauncher)",
    re.IGNORECASE,
)

KNOWN_PROXY_DLLS = (
    "dxgi.dll", "d3d9.dll", "d3d8.dll", "d3d10.dll", "d3d11.dll", "d3d12.dll", "opengl32.dll",
    "dinput8.dll", "winmm.dll", "version.dll", "ddraw.dll", "dbghelp.dll", "wininet.dll", "winhttp.dll",
)

# OptiScaler (and HelixSR Scaler, HelixSR's build of it) can load ReShade itself:
# ReShade then lives next to it as ReShade64.dll and OptiScaler.ini says LoadReshade=true.
OPTISCALER_INI = "OptiScaler.ini"
RESHADE_VIA_OPTISCALER = "ReShade64.dll"
HELIXSR_SCALER_FILES = "HelixSR-Scaler.files"  # HelixSR's install list ("name=winmm.dll" when not dxgi.dll)
_HELIXSR_SECTION = re.compile(r"(?mi)^\s*\[HelixSR\]\s*$")

# Checked in order; tools that embed other tools' names come first.
_DLL_SIGNATURES = (
    ("OptiScaler", "OptiScaler"),
    ("SpecialK", "Special K"),
    ("Special K", "Special K"),
    ("ENBSeries", "ENBSeries"),
    ("Ultimate-ASI-Loader", "Ultimate ASI Loader"),
    ("ThirteenAG", "Ultimate ASI Loader"),
    ("display_commander", "Display Commander"),
    ("crosire", "ReShade"),
    ("dxvk.conf", "DXVK"),
    ("vkd3d-proton", "VKD3D-Proton"),
    ("dgVoodoo", "dgVoodoo"),
)

ENGINE_LABELS = {
    "unreal": "Unreal Engine 4/5",
    "unreal-legacy": "Unreal Engine 3",
    "unity": "Unity",
    "re-engine": "RE Engine",
    "source": "Source",
    "unknown": "Unknown",
}


@dataclass
class ExeCandidate:
    rel: str
    size: int
    is64: Optional[bool]
    apis: List[str]
    score: float


@dataclass
class GameScan:
    root: str
    engine: str = "unknown"
    target_dir: str = ""
    target_rel: str = "."
    exe: Optional[str] = None
    is64: Optional[bool] = None
    apis: List[str] = field(default_factory=list)
    api_label: str = "Unknown"
    dll_name: Optional[str] = "dxgi.dll"
    candidates: List[ExeCandidate] = field(default_factory=list)
    anticheat: List[str] = field(default_factory=list)
    existing_proxies: Dict[str, str] = field(default_factory=dict)
    existing_addons: List[str] = field(default_factory=list)
    has_windows_exe: bool = False
    warnings: List[str] = field(default_factory=list)
    # OptiScaler / HelixSR Scaler in the target folder: {"label", "dll", "ini"} (dll may be None if not found)
    optiscaler: Optional[Dict[str, Any]] = None
    # Files of mod tools in the game (filled in by the plugin, see cleanup.find_mods).
    mods: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def engine_label(self) -> str:
        return ENGINE_LABELS.get(self.engine, self.engine)

    def to_dict(self) -> Dict:
        data = asdict(self)
        data["engine_label"] = self.engine_label
        return data


@dataclass
class _Walk:
    exes: List[Tuple[str, int]] = field(default_factory=list)
    unity_players: List[str] = field(default_factory=list)
    unity_data_dirs: List[str] = field(default_factory=list)
    ue_bin_dirs: List[str] = field(default_factory=list)
    re_engine: bool = False
    source_engine: bool = False
    gameinfo_txt: bool = False
    anticheat: List[str] = field(default_factory=list)


def _walk(root: str) -> _Walk:
    w = _Walk()
    queue = deque([(root, 0, False)])
    visited = 0
    while queue and visited < MAX_DIRS:
        directory, depth, in_engine = queue.popleft()
        visited += 1
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            lname = entry.name.lower()
            try:
                is_dir = entry.is_dir()
            except OSError:
                continue
            if is_dir:
                if lname in ANTICHEAT_DIRS or lname.startswith("easyanticheat"):
                    _add_unique(w.anticheat, ANTICHEAT_DIRS.get(lname, "Easy Anti-Cheat"))
                if lname.endswith("_data") and _is_unity_data(entry.path):
                    w.unity_data_dirs.append(entry.path)
                    continue
                if lname in ("win64", "wingdk", "win32") and os.path.basename(directory).lower() == "binaries" and not in_engine:
                    w.ue_bin_dirs.append(entry.path)
                if lname in SKIP_DIRS or depth >= MAX_DEPTH:
                    continue
                queue.append((entry.path, depth + 1, in_engine or (lname == "engine" and depth <= 1)))
                continue
            if lname in ANTICHEAT_FILES:
                _add_unique(w.anticheat, ANTICHEAT_FILES[lname])
            if lname.endswith(".exe"):
                if not in_engine and not _SKIP_EXE.match(entry.name):
                    w.exes.append((entry.path, depth))
            elif lname == "unityplayer.dll":
                w.unity_players.append(directory)
            elif lname == "re_chunk_000.pak" and depth <= 2:
                w.re_engine = True
            elif lname == "engine.dll" and os.path.basename(directory).lower() in ("bin", "x64"):
                w.source_engine = True
            elif lname == "gameinfo.txt" and depth <= 2:
                w.gameinfo_txt = True
    return w


def _add_unique(items: List[str], value: str) -> None:
    if value not in items:
        items.append(value)


def _is_unity_data(path: str) -> bool:
    for marker in ("Managed", "il2cpp_data", "globalgamemanagers", "data.unity3d", "Resources/unity_builtin_extra"):
        if os.path.exists(os.path.join(path, marker)):
            return True
    return False


def _score(path: str, depth: int, info: Optional[pe.PeInfo], game_name: str, installdir: str) -> float:
    name = os.path.splitext(os.path.basename(path))[0]
    score = 0.0
    if pe.graphics_apis(info):
        score += 50
    if "shipping" in name.lower():
        score += 40
    if info is not None and info.gui:
        score += 5
    try:
        size_mb = os.path.getsize(path) / (1024 * 1024)
    except OSError:
        size_mb = 0
    score += min(30.0, 12 * math.log10(size_mb + 1))
    exe_norm = normalize_name(name.replace("-Win64-Shipping", "").replace("-WinGDK-Shipping", ""))
    for ref in (game_name, installdir):
        ref_norm = normalize_name(ref)
        if exe_norm and ref_norm and (exe_norm in ref_norm or ref_norm in exe_norm):
            score += 20
            break
        ref_tokens = name_tokens(ref)
        if exe_norm and ref_tokens and "".join(t[0] for t in ref_tokens if t) == exe_norm:
            score += 15  # acronym, e.g. "ffxvi"
            break
    if _PENALIZE_EXE.search(name):
        score -= 40
    if info is None:
        score -= 30
    elif info.is_dll:
        score -= 100
    score -= 4 * depth
    return score


def _relpath(path: str, root: str) -> str:
    rel = os.path.relpath(path, root)
    return "." if rel in ("", ".") else rel


def _apis_label(apis: List[str]) -> str:
    labels = []
    has_dxgi_only = "dxgi" in apis and not ({"dx10", "dx11", "dx12"} & set(apis))
    order = [("dx12", "DX12"), ("dx11", "DX11"), ("dx10", "DX10"), ("dx9", "DX9"), ("dx8", "DX8"), ("opengl", "OpenGL"), ("vulkan", "Vulkan")]
    for key, label in order:
        if key in apis:
            labels.append(label)
    if has_dxgi_only:
        labels.insert(0, "DX11/12")
    return " + ".join(labels) if labels else "Unknown"


def choose_dll(apis: List[str], engine: str) -> Optional[str]:
    """The proxy DLL name ReShade should be installed as. None = unsupported.

    ReShade can act as dxgi/d3d9/d3d10/d3d11/d3d12/opengl32/dinput8, but has
    no d3d8 entry points, and its Vulkan layer is not loaded under Proton.
    """
    s = set(apis)
    if s & {"dx10", "dx11", "dx12", "dxgi"}:
        return "dxgi.dll"
    if "dx9" in s:
        return "d3d9.dll"
    if "opengl" in s:
        return "opengl32.dll"
    if s and s <= {"vulkan", "dx8", "ddraw"} and engine not in ("unreal", "unity"):
        return None
    return "dxgi.dll"


def parse_api_override(value: str) -> List[str]:
    """RHI manifest style: "DX12", "DX11, VLK", "OpenGL"."""
    mapping = {"dx8": "dx8", "dx9": "dx9", "dx10": "dx10", "dx11": "dx11", "dx12": "dx12", "vulkan": "vulkan", "vlk": "vulkan", "opengl": "opengl", "ogl": "opengl"}
    apis = []
    for part in re.split(r"[,\s/+]+", value or ""):
        api = mapping.get(part.strip().lower())
        if api and api not in apis:
            apis.append(api)
    return apis


def identify_dll_signature(path: str, limit: int = 96 * 1024 * 1024) -> Tuple[str, str]:
    """(tool, the text that gave it away) for a proxy DLL; ("unknown", "") if none."""
    try:
        if os.path.getsize(path) > limit:
            return "unknown", ""
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return "unknown", ""
    for needle, label in _DLL_SIGNATURES:
        if needle.encode("ascii") in data or needle.encode("utf-16-le") in data:
            return label, needle
    return "unknown", ""


def identify_dll(path: str, limit: int = 96 * 1024 * 1024) -> str:
    """Best-effort guess which tool a proxy DLL belongs to."""
    return identify_dll_signature(path, limit)[0]


# RenoDX add-ons that are tools, meant to run next to a game's RenoDX mod.
RENODX_UTILITY_ADDONS = {"renodx-devkit", "renodx-dlssfix", "renodx-fpslimiter"}


def foreign_reshade(directory: str, keep: Optional[List[str]] = None) -> List[str]:
    """ReShade DLLs under any proxy name in `directory`, except the names in `keep`.

    A second ReShade under another name (e.g. d3d11.dll next to our dxgi.dll)
    would load twice, so these are moved aside on install.
    """
    skip = {k.lower() for k in keep or []}
    found = []
    for real in _existing_files(directory, KNOWN_PROXY_DLLS + (RESHADE_VIA_OPTISCALER,)).values():
        if real.lower() not in skip and identify_dll(os.path.join(directory, real)) == "ReShade":
            found.append(real)
    return sorted(found)


def renodx_addons(directory: str, keep: Optional[List[str]] = None) -> List[str]:
    """RenoDX game mods (renodx-*.addon64/32) in `directory`, without tools and the names in `keep`."""
    skip = {k.lower() for k in keep or []}
    found = []
    try:
        entries = os.listdir(directory)
    except OSError:
        return []
    for entry in entries:
        stem, ext = os.path.splitext(entry)
        if ext.lower() not in (".addon64", ".addon32") or not stem.lower().startswith("renodx-"):
            continue
        if stem.lower() in RENODX_UTILITY_ADDONS or entry.lower() in skip:
            continue
        if os.path.isfile(os.path.join(directory, entry)):
            found.append(entry)
    return sorted(found)


def luma_addons(directory: str, keep: Optional[List[str]] = None) -> List[str]:
    """Luma mods (Luma-*.addon, .addon64, .addon32) in `directory`, without the names in `keep`."""
    skip = {k.lower() for k in keep or []}
    try:
        entries = os.listdir(directory)
    except OSError:
        return []
    return sorted(
        e for e in entries
        if e.lower().startswith("luma") and e.lower().endswith((".addon", ".addon64", ".addon32"))
        and e.lower() not in skip and os.path.isfile(os.path.join(directory, e))
    )


def detect_optiscaler(directory: str) -> Optional[Dict[str, Any]]:
    """OptiScaler or HelixSR Scaler installed in `directory`, or None.

    Returns {"label": "HelixSR Scaler" | "OptiScaler", "dll": its proxy DLL's
    real file name (None if it could not be found), "ini": OptiScaler.ini's
    real file name}.
    """
    ini_path = find_case_insensitive(directory, OPTISCALER_INI)
    if not ini_path or not os.path.isfile(ini_path):
        return None
    try:
        with open(ini_path, "r", encoding="utf-8", errors="replace") as fh:
            ini_text = fh.read()
    except OSError:
        ini_text = ""
    helixsr = bool(_HELIXSR_SECTION.search(ini_text))
    dll: Optional[str] = None
    files = find_case_insensitive(directory, HELIXSR_SCALER_FILES)
    if files and os.path.isfile(files):
        helixsr = True
        dll = "dxgi.dll"  # HelixSR's list only names the DLL when it is not dxgi.dll
        try:
            with open(files, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if line.lower().startswith("name=") and line[5:].strip():
                        dll = os.path.basename(line[5:].strip())
        except OSError:
            pass
        real = find_case_insensitive(directory, dll)
        dll = os.path.basename(real) if real else None
    if dll is None:
        for real in _existing_files(directory, KNOWN_PROXY_DLLS).values():
            if identify_dll(os.path.join(directory, real)) == "OptiScaler":
                dll = real
                break
    return {"label": "HelixSR Scaler" if helixsr else "OptiScaler", "dll": dll, "ini": os.path.basename(ini_path)}


def scan_game(
    root: str,
    game_name: str,
    installdir: str = "",
    subpath_override: Optional[str] = None,
    api_override: Optional[str] = None,
    bits_override: Optional[int] = None,
) -> GameScan:
    scan = GameScan(root=root)
    w = _walk(root)
    scan.anticheat = w.anticheat

    infos: Dict[str, Optional[pe.PeInfo]] = {}
    candidates: List[Tuple[float, str]] = []
    for path, depth in w.exes:
        info = pe.parse(path)
        infos[path] = info
        if info is None or info.is_dll:
            continue
        candidates.append((_score(path, depth, info, game_name, installdir or os.path.basename(root)), path))
    candidates.sort(key=lambda c: -c[0])
    scan.has_windows_exe = bool(candidates)

    def best_in(directory: str) -> Optional[str]:
        for _, path in candidates:
            if os.path.dirname(path) == directory:
                return path
        return None

    exe: Optional[str] = None
    target: Optional[str] = None

    ue_dirs = [d for d in w.ue_bin_dirs if best_in(d)]
    ue_shipping = [d for d in ue_dirs if any("shipping" in os.path.basename(p).lower() for _, p in candidates if os.path.dirname(p) == d)]
    unity_dirs = list(dict.fromkeys(w.unity_players + [os.path.dirname(d) for d in w.unity_data_dirs]))

    if unity_dirs:
        scan.engine = "unity"
        target = min(unity_dirs, key=lambda d: d.count(os.sep))
        data_names = {os.path.basename(d)[:-5].lower() for d in w.unity_data_dirs if os.path.dirname(d) == target}
        for _, path in candidates:
            if os.path.dirname(path) == target and os.path.splitext(os.path.basename(path))[0].lower() in data_names:
                exe = path
                break
        exe = exe or best_in(target)
    elif ue_shipping or ue_dirs:
        pool = ue_shipping or ue_dirs
        target = max(pool, key=lambda d: max(s for s, p in candidates if os.path.dirname(p) == d))
        exe = best_in(target)
        has_paks = any(
            os.path.isdir(os.path.join(os.path.dirname(os.path.dirname(d)), "Content", "Paks")) for d in pool
        )
        scan.engine = "unreal" if (ue_shipping or has_paks) else "unreal-legacy"
    else:
        if w.re_engine:
            scan.engine = "re-engine"
        elif w.source_engine and w.gameinfo_txt:
            scan.engine = "source"
        if candidates:
            exe = candidates[0][1]
            target = os.path.dirname(exe)

    if subpath_override:
        override_dir = _resolve_subpath(root, subpath_override)
        if override_dir:
            target = override_dir
            exe = best_in(target) or (exe if exe and os.path.dirname(exe) == target else None)

    scan.target_dir = target or root
    scan.target_rel = _relpath(scan.target_dir, root)
    scan.exe = _relpath(exe, root) if exe else None

    info = infos.get(exe) if exe else None
    scan.is64 = info.is64 if info else None
    if bits_override in (32, 64):
        scan.is64 = bits_override == 64

    apis = pe.graphics_apis(info)
    if apis and set(apis) <= {"vulkan"}:
        for _, path in candidates:
            if path == exe or os.path.dirname(path) != scan.target_dir or _PENALIZE_EXE.search(os.path.basename(path)):
                continue
            for api in pe.graphics_apis(infos.get(path)):
                if api != "vulkan" and api not in apis:
                    apis.append(api)
    if any(os.path.isdir(os.path.join(scan.target_dir, d)) for d in ("D3D12", "d3d12")) or find_case_insensitive(scan.target_dir, "D3D12Core.dll"):
        if "dx12" not in apis:
            apis.append("dx12")
    if api_override:
        parsed = parse_api_override(api_override)
        if parsed:
            apis = parsed
    if not apis and scan.engine in ("unreal", "unity", "re-engine"):
        apis = ["dxgi"]
    scan.apis = apis
    scan.api_label = _apis_label(apis)
    scan.dll_name = choose_dll(apis, scan.engine)

    scan.candidates = [
        ExeCandidate(
            rel=_relpath(path, root),
            size=_safe_size(path),
            is64=infos[path].is64 if infos.get(path) else None,
            apis=pe.graphics_apis(infos.get(path)),
            score=round(score, 1),
        )
        for score, path in candidates[:12]
    ]

    scan.optiscaler = detect_optiscaler(scan.target_dir)
    for real in _existing_files(scan.target_dir, KNOWN_PROXY_DLLS + (RESHADE_VIA_OPTISCALER,)).values():
        if scan.optiscaler and real == scan.optiscaler["dll"]:
            scan.existing_proxies[real] = scan.optiscaler["label"]
        else:
            scan.existing_proxies[real] = identify_dll(os.path.join(scan.target_dir, real))
    try:
        scan.existing_addons = sorted(
            e for e in os.listdir(scan.target_dir) if e.lower().endswith((".addon64", ".addon32", ".addon"))
        )
    except OSError:
        scan.existing_addons = []

    if not scan.has_windows_exe:
        scan.warnings.append("No Windows executable found. Native Linux builds cannot use ReShade; force Proton in the game's compatibility settings.")
    if scan.dll_name is None:
        if "vulkan" in apis:
            scan.warnings.append("This game appears to use Vulkan only. ReShade's Vulkan layer is not loaded under Proton, so ReShade/RenoDX will most likely not work.")
        else:
            scan.warnings.append("This game uses DirectX 8 or older, which ReShade cannot hook directly.")
    elif "vulkan" in apis:
        scan.warnings.append("This game also has a Vulkan renderer. ReShade only works with the DirectX one, so start the game in DirectX mode.")
    if scan.optiscaler and scan.is64 is False:
        scan.warnings.append(
            f"{scan.optiscaler['label']} is installed, but this is a 32-bit game: it can only load 64-bit ReShade, "
            "so ReShade would be installed on its own next to it."
        )
    if scan.anticheat:
        scan.warnings.append(anticheat_warning(scan.anticheat))
    if scan.engine == "unreal-legacy":
        scan.warnings.append("Unreal Engine 3 game: the generic Unreal RenoDX mod does not support UE3.")
    return scan


def _safe_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _existing_files(directory: str, names) -> Dict[str, str]:
    found: Dict[str, str] = {}
    wanted = {n.lower() for n in names}
    try:
        for entry in os.listdir(directory):
            if entry.lower() in wanted:
                found[entry.lower()] = entry
    except OSError:
        pass
    return found


def _resolve_subpath(root: str, subpath: str) -> Optional[str]:
    """Resolves a relative path (Windows or POSIX separators) case-insensitively."""
    current = root
    for part in re.split(r"[\\/]+", subpath.strip()):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        nxt = find_case_insensitive(current, part)
        if not nxt or not os.path.isdir(nxt):
            return None
        current = nxt
    real_root = os.path.realpath(root)
    real = os.path.realpath(current)
    if real != real_root and not real.startswith(real_root + os.sep):
        return None
    return current
