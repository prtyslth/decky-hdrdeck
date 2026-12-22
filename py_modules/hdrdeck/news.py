"""What changed since the last look: games that got a mod, mods with a newer
download, installs a game update broke. Each item is announced (toasted) once.

The state lives in news.json:
  {"no_mod": [appids seen without a mod],
   "announced": {"new": [appids], "updates": {appid: length}, "broken": {appid: "issues"}},
   "updates_checked_at": float, "updates": {appid: {"from": size, "length": size}}}
"""

import time
from typing import Any, Dict, Iterable, List, Optional

from hdrdeck.util import load_json, save_json

UPDATE_CHECK_TTL = 12 * 3600


def mod_update(stored: Optional[Dict[str, str]], remote: Optional[Dict[str, str]]) -> bool:
    """True when the download is a different file than the installed one.

    The size is the signal: hosts like GitHub Pages give every file a new date
    and ETag on each deploy, which would make every mod look updated. A same
    ETag means the same file. Without a size on both sides there is no news.
    """
    if not stored or not remote:
        return False
    if stored.get("etag") and _etag(stored) == _etag(remote):
        return False
    old, new = stored.get("size"), remote.get("length")
    return bool(old and new and old != new)


def _etag(info: Dict[str, str]) -> str:
    # The compressed variant of a file has the same tag, marked as weak.
    return (info.get("etag") or "").replace("W/", "", 1)


class News:
    def __init__(self, path: str) -> None:
        self.path = path
        data = load_json(path, {})
        self.data: Dict[str, Any] = data if isinstance(data, dict) else {}
        self.data.setdefault("no_mod", [])
        self.data.setdefault("announced", {})
        for key, empty in (("new", []), ("updates", {}), ("broken", {})):
            self.data["announced"].setdefault(key, empty)
        self.data.setdefault("updates", {})

    def save(self) -> None:
        save_json(self.path, self.data)

    # -- games that got a mod ------------------------------------------------
    def new_mods(self, games: List[Dict[str, Any]], catalog_ok: bool) -> List[Dict[str, Any]]:
        """Games that had no mod at an earlier look and have one now.

        So the first look only records which games have none. Nothing is recorded
        from a mod list that failed to load, or the next good one would look
        like news for every game.
        """
        if not catalog_ok:
            return []
        known_without = {int(a) for a in self.data["no_mod"]}
        found = [g for g in games if g["mod_kind"] != "none" and not g["installed"] and g["appid"] in known_without]
        # Games that are not there now (SD card out) keep their entry; news stays until
        # the mod is installed or the user clears the list.
        gone = known_without - {g["appid"] for g in games}
        without = {g["appid"] for g in games if g["mod_kind"] == "none"}
        self.data["no_mod"] = sorted(gone | without | {g["appid"] for g in found})
        # A game that lost its mod again is news again the next time.
        self.data["announced"]["new"] = [a for a in self.data["announced"]["new"] if a not in without]
        return [{"appid": g["appid"], "name": g["name"], "mod": g.get("mod_title")} for g in found]

    def clear_new(self, games: List[Dict[str, Any]]) -> None:
        """The user cleared the list: games that have a mod now are no news any more."""
        have = {g["appid"] for g in games if g["mod_kind"] != "none"}
        self.data["no_mod"] = [a for a in self.data["no_mod"] if a not in have]

    def forget(self, appids: Iterable[int]) -> None:
        """These games have a mod because of a setting, not because one came out."""
        gone = set(appids)
        self.data["no_mod"] = [a for a in self.data["no_mod"] if a not in gone]

    # -- mod updates ---------------------------------------------------------
    def updates_due(self, now: Optional[float] = None) -> bool:
        now = time.time() if now is None else now
        return now - float(self.data.get("updates_checked_at") or 0) > UPDATE_CHECK_TTL

    def set_updates(self, found: Dict[int, Dict[str, Any]], now: Optional[float] = None) -> None:
        self.data["updates"] = {str(k): v for k, v in found.items()}
        self.data["updates_checked_at"] = time.time() if now is None else now

    def updates(self, stored: Dict[int, Dict[str, str]]) -> Dict[int, Dict[str, Any]]:
        """The updates found last. `stored`: the installed downloads' info now, so
        games uninstalled or updated since drop out."""
        return {
            int(k): v for k, v in self.data["updates"].items()
            if int(k) in stored and stored[int(k)].get("size") == v.get("from")
        }

    # -- announcing once -----------------------------------------------------
    def unannounced(self, new: List[Dict[str, Any]], updates: List[Dict[str, Any]], broken: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        ann = self.data["announced"]
        out = {
            "new_mods": [g for g in new if g["appid"] not in ann["new"]],
            "mod_updates": [g for g in updates if ann["updates"].get(str(g["appid"])) != g.get("length")],
            "broken": [g for g in broken if ann["broken"].get(str(g["appid"])) != " ".join(g["issues"])],
        }
        ann["new"] = sorted(set(ann["new"]) | {g["appid"] for g in new})
        ann["updates"] = {str(g["appid"]): g.get("length") for g in updates}
        # A fixed install may break again later and is announced again then.
        ann["broken"] = {str(g["appid"]): " ".join(g["issues"]) for g in broken}
        return out
