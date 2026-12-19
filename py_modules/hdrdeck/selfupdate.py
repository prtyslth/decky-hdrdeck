"""Checks GitHub for a newer HDRDeck release.

Releases are tagged "v<version>-build.<n>" (see .github/workflows/build.yml),
and the packaged plugin carries the same "<version>-build.<n>" as its version.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, Optional, Tuple

from .net import Http

REPO = "prtyslth/decky-hdrdeck"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
INSTALL_URL = f"https://github.com/{REPO}/releases/latest/download/decky-hdrdeck.zip"
CHECK_TTL = 6 * 3600

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-build\.(\d+))?$")


def parse_version(text: str) -> Optional[Tuple[int, int, int, int]]:
    """(major, minor, patch, build) of "0.4.0" / "v0.4.0-build.5", or None (e.g. "dev")."""
    match = _VERSION_RE.match((text or "").strip())
    if not match:
        return None
    return tuple(int(g or 0) for g in match.groups())  # type: ignore[return-value]


class UpdateChecker:
    def __init__(self, http: Http, current: str) -> None:
        self.http = http
        self.current = current
        self._result: Optional[Dict[str, Any]] = None
        self._checked_at = 0.0

    def cached(self) -> Dict[str, Any]:
        return self._result or self._make(None, "")

    def _make(self, latest: Optional[str], error: str) -> Dict[str, Any]:
        cur, new = parse_version(self.current), parse_version(latest or "")
        return {
            "current": self.current,
            "latest": latest,
            "update_available": bool(cur and new and new > cur),
            "install_url": INSTALL_URL,
            "checked_at": self._checked_at,
            "error": error,
        }

    async def check(self, force: bool = False) -> Dict[str, Any]:
        if self._result and not force and time.time() - self._checked_at < CHECK_TTL:
            return self._result
        latest, error = None, ""
        try:
            _, body = await self.http.get_text(LATEST_API, headers={"Accept": "application/vnd.github+json"}, timeout=20)
            latest = str(json.loads(body).get("tag_name") or "").lstrip("v") or None
            if not latest:
                error = "no release found"
        except Exception as err:  # offline, rate limited, ...
            error = str(err)
        self._checked_at = time.time()
        # Keep the last good answer when a later check fails.
        if latest is None and self._result and self._result.get("latest"):
            latest = self._result["latest"]
        self._result = self._make(latest, error)
        return self._result
