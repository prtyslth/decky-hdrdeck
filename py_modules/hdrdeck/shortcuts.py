"""Finds non-Steam games: Windows games the user added to Steam themselves.

Steam keeps them in userdata/<account>/config/shortcuts.vdf (binary KeyValues).
Only entries that start an .exe directly are games HDRDeck can help with: for
Heroic, Lutris, Flatpaks and store launchers the entry says nothing about where
the game is.

There is no game folder in the file, only the .exe, and HDRDeck scans the folder
and moves mod files in it on a reset. So the folder is the one of the .exe (or
the Unreal project around it), and never one that holds other things too.
"""

from __future__ import annotations

import binascii
import glob
import os
import re
from typing import Any, Dict, Iterable, List, Optional

from . import vdf
from .steam import SteamApp, find_steam_roots

# Steam gives shortcuts ids with the top bit set; real apps are far below.
FIRST_ID = 0x80000000

# Store launchers, and installers left in the library after the setup.
_NOT_A_GAME = re.compile(
    r"^(epicgameslauncher|galaxyclient|goggalaxy|eadesktop|ealauncher|origin|upc|ubisoftconnect|uplay|"
    r"battle\.net( launcher)?|agent|amazon games( ui)?|itch|legacygameslauncher|rockstarservice|steam|"
    r"heroic|playnite.*|(un)?ins(tall|taller)?\d*|setup.*|.*[-_ ]?(setup|installer)|unins\d+)\.exe$",
    re.IGNORECASE,
)
# Folders that hold many games or the user's own files.
_SHARED_DIRS = {
    "home", "deck", "downloads", "desktop", "documents", "my documents", "my games", "games", "game", "applications",
    "pictures", "videos", "music", "public", "users", "steamuser", "drive_c", "program files", "program files (x86)",
    "windows", "system32", "syswow64", "steamapps", "common", "compatdata", "pfx", "gog games", "epic games", "xboxgames",
    "non-steam games", "nonsteam", "non-steam", "pc games", "roms", "emulation", "emulators", "bin", "tmp",
}
# Folders inside a game: they say nothing about its name.
_INNER_DIRS = {"bin", "bin64", "bin32", "x64", "x86", "win64", "win32", "wingdk", "binaries", "retail", "release", "game"}
# A game's own "bin" or "Game" folder is fine as long as it is inside a game, not next to others.
_INNER_OK = {"bin", "game"}


def most_recent_accounts(root: str) -> List[str]:
    """userdata folder names, only the account signed in last when Steam says which."""
    accounts = [d for d in sorted(glob.glob(os.path.join(root, "userdata", "*"))) if os.path.basename(d).isdigit()]
    try:
        users = vdf.get(vdf.load(os.path.join(root, "config", "loginusers.vdf")), "users", default={})
    except OSError:
        users = {}
    for steamid, user in (users.items() if isinstance(users, dict) else ()):
        if steamid.isdigit() and str(vdf.get(user, "MostRecent")) == "1":
            own = os.path.join(root, "userdata", str(int(steamid) & 0xFFFFFFFF))
            if own in accounts:
                return [own]
    return accounts


def _exe_path(raw: str) -> str:
    """The program of an Exe field: quoted (maybe with arguments behind it) or a bare path."""
    raw = (raw or "").strip()
    if raw.startswith('"'):
        return raw[1:].split('"', 1)[0]
    return raw


def is_shared_dir(path: str, home: str) -> bool:
    """True if `path` may hold more than one game: nothing may be scanned or reset there."""
    real = os.path.realpath(path)
    home = os.path.realpath(home)
    if real == os.sep or home == real or home.startswith(real + os.sep) or os.path.ismount(real):
        return True
    parts = real.strip(os.sep).split(os.sep)
    if parts[:2] == ["run", "media"] and (len(parts) <= 3 or (len(parts) == 4 and parts[2] == os.path.basename(home))):
        return True  # an SD card: /run/media/<card> or /run/media/<user>/<card>
    name = parts[-1].lower()
    if name in _INNER_OK and not is_shared_dir(os.path.dirname(real), home):
        return False
    return name in _SHARED_DIRS or (os.path.dirname(real) == home and name.startswith("."))


def game_root(exe: str, home: str) -> Optional[str]:
    """The game's folder, or None if it cannot be told apart from other files."""
    folder = os.path.dirname(exe)
    parent = os.path.dirname(folder)
    if os.path.basename(folder).lower() in ("win64", "win32", "wingdk") and os.path.basename(parent).lower() == "binaries":
        # Unreal: <game>/<Project>/Binaries/Win64/<Project>-Win64-Shipping.exe
        project = os.path.dirname(parent)
        game = os.path.dirname(project)
        if os.path.isdir(os.path.join(game, "Engine")) and not is_shared_dir(game, home):
            return game
        folder = project
    return None if is_shared_dir(folder, home) else folder


def _folder_name(root: str, home: str) -> str:
    """The folder's name for matching mods; a game's inner "x64" says less than the folder around it."""
    path = root
    while os.path.basename(path).lower() in _INNER_DIRS:
        path = os.path.dirname(path)
        if is_shared_dir(path, home):
            return os.path.basename(root)
    return os.path.basename(path)


def read_shortcut(entry: Dict[str, Any], home: str) -> Optional[SteamApp]:
    raw_exe = str(vdf.get(entry, "Exe") or "")
    raw_name = str(vdf.get(entry, "AppName") or "")
    exe = _exe_path(raw_exe)
    if not exe.lower().endswith(".exe") or not os.path.isabs(exe) or _NOT_A_GAME.match(os.path.basename(exe)):
        return None
    appid = vdf.get(entry, "appid")
    if not isinstance(appid, int) or not appid:
        # Old entries have no id; Steam derives it like this.
        appid = binascii.crc32((raw_exe + raw_name).encode("utf-8")) | FIRST_ID
    appid &= 0xFFFFFFFF  # stored as a signed number
    try:
        changed = int(os.stat(exe).st_mtime)
    except OSError:
        return None  # deleted, or on an SD card that is out
    root = game_root(exe, home)
    if appid < FIRST_ID or not os.path.isfile(exe) or not root:
        return None
    # Steam names a new entry after its file.
    name = re.sub(r"\.exe$", "", raw_name.strip(), flags=re.IGNORECASE).strip()
    return SteamApp(
        appid=appid,
        name=name or os.path.splitext(os.path.basename(exe))[0],
        installdir=_folder_name(root, home),
        library=root,
        install_path=root,
        buildid="",
        last_updated=changed,
        size_on_disk=0,
        shortcut=True,
    )


def shortcut_games(home: str, steam_apps: Iterable[SteamApp]) -> List[SteamApp]:
    """The non-Steam Windows games, without ones that are a Steam game's own files."""
    steam_dirs = [os.path.realpath(a.install_path) for a in steam_apps]
    games: Dict[int, SteamApp] = {}
    for steam_root in find_steam_roots(home):
        for account in most_recent_accounts(steam_root):
            try:
                data = vdf.load_binary(os.path.join(account, "config", "shortcuts.vdf"))
            except (OSError, ValueError):
                continue
            entries = vdf.get(data, "shortcuts", default={})
            for entry in entries.values() if isinstance(entries, dict) else ():
                app = read_shortcut(entry, home) if isinstance(entry, dict) else None
                if app is not None:
                    games.setdefault(app.appid, app)
    dirs = {appid: os.path.realpath(app.install_path) for appid, app in games.items()}
    result: List[SteamApp] = []
    used = set()
    for appid, app in games.items():
        real = dirs[appid]
        # One folder is one game: two entries for it would install over each other.
        if real in used or any(real == s or _inside(real, s) for s in steam_dirs):
            continue
        # Another game further down: this folder is not only this one's, so nothing may be reset in it.
        if any(_inside(other, real) for other in [*steam_dirs, *dirs.values()]):
            continue
        used.add(real)
        result.append(app)
    return result


def _inside(path: str, folder: str) -> bool:
    return path.startswith(folder + os.sep)


def parent_dirs(app: SteamApp, home: str, levels: int = 3) -> List[str]:
    """Folders above the game's that still belong to it, nearest first."""
    result: List[str] = []
    path = app.install_path
    while len(result) < levels:
        inner = os.path.basename(path).lower() in _INNER_DIRS
        path = os.path.dirname(path)
        if not inner or is_shared_dir(path, home):
            break
        result.append(path)
    return result
