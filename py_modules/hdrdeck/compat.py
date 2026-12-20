"""Other Decky plugins that change how a game starts, and what that means for HDR.

MAKO, lsfg-vk and Decky Framegen put their own launcher in front of
%command% in a game's launch options. MAKO and lsfg-vk can hide HDR from the
game (then RenoDX has nothing to output to), and Decky Framegen replaces
proxy DLLs such as dxgi.dll at every start. Their settings files are only
read here, never changed: what to change is told to the user.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from . import launchopts

MAKO_DIR = os.path.join(".config", "mako-render")
LSFG_DIR = os.path.join(".config", "lsfg-vk")
MAKO_DEFAULT_PROFILE = "mako"
# Decky Framegen's fgmod script backs up or deletes these at every start, then
# copies OptiScaler in as dxgi.dll: ReShade under any of these names is gone.
FGMOD_PROXIES = ("dxgi.dll", "winmm.dll", "dbghelp.dll", "version.dll", "wininet.dll", "winhttp.dll")
# Launch-option variables that switch HDR off for a game.
HDR_OFF_ENV = (("DXVK_HDR", "0"), ("ENABLE_GAMESCOPE_WSI", "0"), ("DISABLE_GAMESCOPE_WSI", "1"))

FGMOD_32BIT = (
    "Decky Framegen replaces ReShade's DLL at every start, and its OptiScaler cannot load ReShade in 32-bit games. "
    "Remove Decky Framegen from the launch options to use ReShade in this game."
)

LAUNCHER_NAMES = {
    "mako": "MAKO",
    "lsfg": "lsfg-vk",
    "fgmod": "Decky Framegen",
    "fgmod-uninstaller": "Decky Framegen",
}


def _read_json(path: str) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def mako_hdr(home: str, appid: int) -> Optional[bool]:
    """Whether MAKO lets the game see HDR (its per-game "Enable HDR"); None if unknown.

    MAKO keeps the switch as `disable_hdr_exposure` (default true: HDR hidden)
    in profile-wrapper-settings.json, per profile; profile-metadata.json maps
    profiles to Steam app ids. Games without a profile of their own use the
    default profile.
    """
    base = os.path.join(home, MAKO_DIR)
    settings = _read_json(os.path.join(base, "profile-wrapper-settings.json"))
    if not isinstance(settings, dict) or settings.get("version") != 1 or not isinstance(settings.get("profiles"), dict):
        return None
    meta = _read_json(os.path.join(base, "profile-metadata.json"))
    profile = MAKO_DEFAULT_PROFILE
    if isinstance(meta, dict) and meta.get("version") == 1 and isinstance(meta.get("profiles"), dict):
        by_process = False
        for name, entry in meta["profiles"].items():
            if not isinstance(entry, dict):
                continue
            if str(entry.get("steam_app_id") or "").strip() == str(appid):
                profile = name
                by_process = False
                break
            if entry.get("captured_processes"):
                by_process = True
        if by_process:
            return None  # a profile may match the game by its process name, which is not known here
    entry = settings["profiles"].get(profile)
    if entry is None:
        return False  # MAKO's default for a profile without saved launcher settings
    value = entry.get("disable_hdr_exposure", True) if isinstance(entry, dict) else None
    return (not value) if isinstance(value, bool) else None


def lsfg_hdr_off(home: str, appid: int) -> Optional[List[str]]:
    """lsfg-vk's workarounds that switch HDR off for the game ([] if none); None if unknown."""
    path = os.path.join(home, LSFG_DIR, "workarounds.json")
    if not os.path.exists(path):
        return []  # no per-game workarounds: lsfg-vk's launcher leaves HDR alone
    doc = _read_json(path)
    if not isinstance(doc, dict) or not isinstance(doc.get("apps"), dict):
        return None
    entry = doc["apps"].get(str(appid))
    if entry is None:
        return []
    state = entry.get("state") if isinstance(entry, dict) else None
    if not isinstance(state, dict):
        return None
    labels = {"disableHdr": "Disable HDR", "disableGamescopeWsi": "Disable Gamescope WSI"}
    return [label for key, label in labels.items() if state.get(key) is True]


def notes(
    home: str, appid: int, options: Optional[str], status: Dict[str, Any], optiscaler: bool, is64: bool = True
) -> Dict[str, Any]:
    """What other launchers and launch options mean for this game.

    `status` is the installer status, `optiscaler` whether OptiScaler or
    HelixSR Scaler is in the game folder now, `is64` the game's bitness. Each
    note is {"id", "level": "warning" | "info", "title", "text"}.
    """
    opts = options or ""
    found = launchopts.launchers(opts)
    result: List[Dict[str, str]] = []

    def add(note_id: str, level: str, title: str, text: str) -> None:
        result.append({"id": note_id, "level": level, "title": title, "text": text})

    for key, value in HDR_OFF_ENV:
        if launchopts.env_value(opts, key) == value:
            add(
                "env-hdr-off", "warning", "HDR is turned off",
                f"{key}={value} in the launch options turns HDR off for this game, so RenoDX cannot show HDR. "
                "Remove it from the launch options.",
            )
            break

    if "mako" in found:
        hdr = mako_hdr(home, appid)
        if hdr is True:
            add("mako", "info", "Starts through MAKO", "MAKO's Enable HDR is on for this game, so RenoDX can show HDR.")
        elif hdr is False:
            add(
                "mako", "warning", "MAKO hides HDR",
                "This game starts through MAKO, and MAKO hides HDR from it. In MAKO, turn on Enable HDR (Restart) "
                "for this game, then restart the game. Otherwise RenoDX cannot show HDR.",
            )
        else:
            add(
                "mako", "warning", "Starts through MAKO",
                "MAKO hides HDR from games unless Enable HDR (Restart) is on in MAKO for the game. "
                "Check it there, or RenoDX cannot show HDR.",
            )

    if "lsfg" in found:
        off = lsfg_hdr_off(home, appid)
        if off:
            add(
                "lsfg", "warning", "lsfg-vk turns HDR off",
                f"This game starts through lsfg-vk with {' and '.join(off)} on. Turn "
                f"{'them' if len(off) > 1 else 'it'} off in lsfg-vk for this game, or RenoDX cannot show HDR.",
            )
        elif off is None:
            add(
                "lsfg", "warning", "Starts through lsfg-vk",
                "lsfg-vk can turn HDR off per game (Disable HDR, Disable Gamescope WSI). Check its settings "
                "for this game, or RenoDX may not show HDR.",
            )

    if "fgmod" in found:
        dll = status.get("dll_name") or ""
        if not is64:
            add("fgmod", "warning", "Decky Framegen and ReShade clash", FGMOD_32BIT)
        elif status.get("installed") and status.get("mode") == "optiscaler":
            add("fgmod", "info", "Starts through Decky Framegen", "Its OptiScaler loads ReShade in this game.")
        elif status.get("installed"):
            aside = f" and moves {dll} aside, so ReShade does not load" if dll.lower() in FGMOD_PROXIES else ""
            add(
                "fgmod", "warning", "Decky Framegen and ReShade clash",
                f"Decky Framegen puts OptiScaler in as dxgi.dll at every start{aside}. Start the game once, "
                "then press Update: ReShade then loads through OptiScaler.",
            )
        elif optiscaler:
            add("fgmod", "info", "Starts through Decky Framegen", "ReShade will load through its OptiScaler.")
        else:
            add(
                "fgmod", "warning", "Start the game once first",
                "Decky Framegen copies OptiScaler into this game when it starts. Start the game once, then install: "
                "ReShade then loads through OptiScaler instead of fighting it over dxgi.dll.",
            )
    elif "fgmod-uninstaller" in found:
        add(
            "fgmod", "info", "Decky Framegen removes OptiScaler",
            "The launch options remove Decky Framegen's OptiScaler at the next start. If ReShade loads through it, "
            "press Update afterwards.",
        )

    names = [LAUNCHER_NAMES[k] for k in found if k in LAUNCHER_NAMES]
    return {"launchers": list(dict.fromkeys(names)), "notes": result}


def fgmod_blocks(loader: bool, is64: bool = True) -> Optional[str]:
    """Why ReShade cannot go into a game that starts through Decky Framegen yet, or None.

    Decky Framegen backs up or deletes every proxy DLL in FGMOD_PROXIES at each
    start and puts OptiScaler in as dxgi.dll, so ReShade only survives when
    OptiScaler loads it (as ReShade64.dll, 64-bit games only).
    """
    if not is64:
        return FGMOD_32BIT
    if loader:
        return None
    return (
        "This game starts through Decky Framegen, which copies OptiScaler into the game when it starts. "
        "Start the game once, then install: ReShade then loads through OptiScaler."
    )
