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
ASSET = "decky-hdrdeck.zip"
INSTALL_URL = f"https://github.com/{REPO}/releases/latest/download/{ASSET}"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
CHECK_TTL = 6 * 3600

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-build\.(\d+))?$")


def parse_version(text: str) -> Optional[Tuple[int, int, int, int]]:
    """(major, minor, patch, build) of "0.4.0" / "v0.4.0-build.5", or None (e.g. "dev")."""
    match = _VERSION_RE.match((text or "").strip())
    if not match:
        return None
    return tuple(int(g or 0) for g in match.groups())  # type: ignore[return-value]


def package(release: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """{"url", "sha256"} of the release's plugin zip for Decky's own installer, or None.

    Decky removes the old plugin before it checks the hash, so a wrong pair would leave
    none installed: both must come from the same release and the hash must be known.
    """
    for asset in release.get("assets") or []:
        if not isinstance(asset, dict) or asset.get("name") != ASSET:
            continue
        url = str(asset.get("browser_download_url") or "")
        digest = re.fullmatch(r"sha256:([0-9a-f]{64})", str(asset.get("digest") or "").lower())
        if digest and url.startswith(DOWNLOADS):
            return {"url": url, "sha256": digest.group(1)}
    return None


class UpdateChecker:
    def __init__(self, http: Http, current: str) -> None:
        self.http = http
        self.current = current
        self._result: Optional[Dict[str, Any]] = None
        self._checked_at = 0.0

    def cached(self) -> Dict[str, Any]:
        return self._result or self._make(None, "", None)

    def _make(self, latest: Optional[str], error: str, pkg: Optional[Dict[str, str]]) -> Dict[str, Any]:
        cur, new = parse_version(self.current), parse_version(latest or "")
        return {
            "current": self.current,
            "latest": latest,
            "update_available": bool(cur and new and new > cur),
            "install_url": INSTALL_URL,
            "package": pkg,
            "checked_at": self._checked_at,
            "error": error,
        }

    async def check(self, force: bool = False) -> Dict[str, Any]:
        if self._result and not force and time.time() - self._checked_at < CHECK_TTL:
            return self._result
        latest, error, pkg = None, "", None
        try:
            _, body = await self.http.get_text(LATEST_API, headers={"Accept": "application/vnd.github+json"}, timeout=20)
            release = json.loads(body)
            latest = str(release.get("tag_name") or "").lstrip("v") or None
            pkg = package(release)
            if not latest:
                error = "no release found"
        except Exception as err:  # offline, rate limited, ...
            error = str(err)
        self._checked_at = time.time()
        # Keep the last good answer when a later check fails.
        if latest is None and self._result and self._result.get("latest"):
            latest, pkg = self._result["latest"], self._result["package"]
        self._result = self._make(latest, error, pkg)
        return self._result
