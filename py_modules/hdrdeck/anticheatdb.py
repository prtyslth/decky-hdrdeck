"""Anti-cheat per game from AreWeAntiCheatYet's public list.

Adds to what the folder scan finds (and to gameinfo.KNOWN_ANTICHEAT); it never
clears a warning. The list's "status" says how a game runs on Linux, not whether
mods get you banned, so it is not used.
"""

import json
import os
import time
from typing import Any, Dict, List, Optional

from hdrdeck.net import Http
from hdrdeck.util import load_json, normalize_name, save_json

LIST_URL = "https://raw.githubusercontent.com/AreWeAntiCheatYet/AreWeAntiCheatYet/master/games.json"
MAX_AGE = 7 * 24 * 3600
RETRY_AFTER = 6 * 3600

# Checks that do not look at the game's process (server side) or that do not ban for ReShade.
IGNORED = {"vac", "fairfight", "unknown"}
# Their names, as the folder scan reports them, so a game does not list one twice.
SAME_AS = {
    "easy anti-cheat": "Easy Anti-Cheat",
    "easyanticheat": "Easy Anti-Cheat",
    "battleye": "BattlEye",
    "ea anticheat": "EA Javelin Anti-Cheat",
    "ea javelin": "EA Javelin Anti-Cheat",
}


def _key(name: str) -> str:
    return " ".join(name.lower().replace("-", " ").split())


def canonical(name: str) -> str:
    return SAME_AS.get(_key(name), name.strip())


def parse(body: str) -> Dict[str, List[str]]:
    """{key: [anti-cheat names]} from the list's games.json. Keys are the Steam appid and,
    for copies from other stores, "name:" and the game's name in letters and digits."""
    out: Dict[str, List[str]] = {}
    for game in json.loads(body):
        if not isinstance(game, dict):
            continue
        appid = str((game.get("storeIds") or {}).get("steam") or "").strip()
        title = normalize_name(str(game.get("name") or ""))
        names: List[str] = []
        for raw in game.get("anticheats") or []:
            if not isinstance(raw, str) or not raw.strip() or _key(raw) in IGNORED:
                continue
            name = canonical(raw)
            if name not in names:
                names.append(name)
        if names and appid.isdigit():
            out[appid] = names
        if names and title:
            out["name:" + title] = names
    return out


class AntiCheatList:
    def __init__(self, cache_dir: str, http: Http, logger=None) -> None:
        self.path = os.path.join(cache_dir, "anticheat.json")
        self.http = http
        self.logger = logger
        data = load_json(self.path, {})
        self.games: Dict[str, List[str]] = data.get("games") or {} if isinstance(data, dict) else {}
        self.fetched_at: float = float(data.get("fetched_at") or 0) if isinstance(data, dict) else 0.0
        self._attempt = 0.0
        if not any(k.startswith("name:") for k in self.games):
            self.fetched_at = 0.0  # saved by a version without names: get it again

    def by_name(self, name: str) -> List[str]:
        return list(self.games.get("name:" + normalize_name(name)) or [])

    def names(self, appid: int) -> List[str]:
        return list(self.games.get(str(int(appid))) or [])

    def stale(self, now: Optional[float] = None) -> bool:
        now = time.time() if now is None else now
        return now - self.fetched_at > MAX_AGE and now - self._attempt > RETRY_AFTER

    async def refresh(self, force: bool = False) -> bool:
        """Downloads the list when it is old; keeps the cached one when that fails."""
        if not force and not self.stale():
            return False
        self._attempt = time.time()
        try:
            status, body = await self.http.get_text(LIST_URL, timeout=30)
            if status != 200:
                raise OSError(f"HTTP {status}")
            games = parse(body)
            if not games:
                raise ValueError("empty list")
        except Exception as err:  # offline, moved, malformed: keep what we have
            if self.logger:
                self.logger.warning("Anti-cheat list update failed: %s", err)
            return False
        self.games, self.fetched_at = games, time.time()
        save_json(self.path, {"fetched_at": self.fetched_at, "games": games})
        return True

    def summary(self) -> Dict[str, Any]:
        return {"games": sum(k.isdigit() for k in self.games), "fetched_at": self.fetched_at}
