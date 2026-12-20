"""Downloads ReShade with full add-on support and stages ReShade64/32.dll.

The official "ReShade_Setup_X.Y.Z_Addon.exe" is a Windows installer with a
ZIP archive appended to it. Python's zipfile copes with the leading EXE stub,
so the two DLLs can be extracted directly without running the installer.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import time
import zipfile
from typing import Awaitable, Callable, List, Optional, Tuple

from . import pe
from .net import Http, HttpError
from .util import sha256_file

RESHADE_HOME = "https://reshade.me"
DOWNLOAD_URL = RESHADE_HOME + "/downloads/ReShade_Setup_{version}_Addon.exe"
GITHUB_TAGS = "https://api.github.com/repos/crosire/reshade/tags?per_page=30"
_LINK_RE = re.compile(r"/downloads/ReShade_Setup_(\d+(?:\.\d+){1,3})_Addon\.exe", re.IGNORECASE)
_INSTALLER_RE = re.compile(r"^ReShade_Setup_(\d+(?:\.\d+){1,3})_Addon\.exe$", re.IGNORECASE)
_VERSION_RE = re.compile(r"^\d+(?:\.\d+){1,3}$")

LATEST_TTL = 600  # seconds a looked-up "latest version" stays valid

DLL64 = "ReShade64.dll"
DLL32 = "ReShade32.dll"

Progress = Optional[Callable[[str, Optional[float]], Awaitable[None]]]


class ReShadeError(Exception):
    pass


def version_key(version: str) -> Tuple[int, ...]:
    return tuple(int(p) for p in version.split(".") if p.isdigit())


def extract_installer(installer: str, dest_dir: str) -> None:
    """Extracts ReShade64.dll / ReShade32.dll from an *_Addon.exe installer."""
    wanted = {DLL64.lower(): DLL64, DLL32.lower(): DLL32}
    os.makedirs(dest_dir, exist_ok=True)
    found = set()
    try:
        with zipfile.ZipFile(installer) as zf:
            for info in zf.infolist():
                base = os.path.basename(info.filename).lower()
                if base in wanted and base not in found:
                    target = os.path.join(dest_dir, wanted[base] + ".part")
                    with zf.open(info) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    found.add(base)
    except zipfile.BadZipFile as err:
        raise ReShadeError(f"{os.path.basename(installer)} does not contain a ReShade archive") from err
    if len(found) != 2:
        raise ReShadeError(f"{os.path.basename(installer)} is missing ReShade64.dll or ReShade32.dll")
    for name, expect64 in ((DLL64, True), (DLL32, False)):
        part = os.path.join(dest_dir, name + ".part")
        info = pe.parse(part)
        if info is None or info.is64 != expect64:
            os.unlink(part)
            raise ReShadeError(f"{name} inside the installer is not a valid {'64' if expect64 else '32'}-bit DLL")
        os.replace(part, os.path.join(dest_dir, name))


class ReShadeManager:
    def __init__(self, cache_dir: str, http: Http, search_dirs: Optional[List[str]] = None, logger=None) -> None:
        self.cache_dir = cache_dir
        self.http = http
        self.search_dirs = search_dirs or []
        self.log = logger
        self._latest: Optional[Tuple[str, str, float]] = None
        os.makedirs(cache_dir, exist_ok=True)

    # -- cache ---------------------------------------------------------------
    def version_dir(self, version: str) -> str:
        return os.path.join(self.cache_dir, version)

    def dll_path(self, version: str, is64: bool) -> str:
        return os.path.join(self.version_dir(version), DLL64 if is64 else DLL32)

    def has(self, version: str) -> bool:
        return all(os.path.isfile(self.dll_path(version, b)) for b in (True, False))

    def cached_versions(self) -> List[str]:
        versions = []
        try:
            for entry in os.listdir(self.cache_dir):
                if _VERSION_RE.match(entry) and self.has(entry):
                    versions.append(entry)
        except OSError:
            pass
        return sorted(versions, key=version_key, reverse=True)

    def newest_cached(self) -> Optional[str]:
        versions = self.cached_versions()
        return versions[0] if versions else None

    def _write_meta(self, version: str, source: str) -> None:
        meta = {
            "version": version,
            "source": source,
            "sha256": {n: sha256_file(os.path.join(self.version_dir(version), n)) for n in (DLL64, DLL32)},
        }
        with open(os.path.join(self.version_dir(version), "version.json"), "w", encoding="utf-8") as fh:
            json.dump(meta, fh, indent=2)

    # -- discovery -----------------------------------------------------------
    async def latest(self, max_age: float = 0) -> Tuple[str, str]:
        """(version, download url) of the newest ReShade add-on build.

        A result younger than `max_age` seconds is reused, so "update all"
        does not ask reshade.me once per game.
        """
        if self._latest and time.time() - self._latest[2] < max_age:
            return self._latest[0], self._latest[1]
        version, url = await self._lookup_latest()
        self._latest = (version, url, time.time())
        return version, url

    async def _lookup_latest(self) -> Tuple[str, str]:
        errors = []
        try:
            # reshade.me sometimes answers 5xx while still rendering the page.
            _, html = await self.http.get_text(RESHADE_HOME, accept_error_body=True, timeout=20)
            versions = sorted({m.group(1) for m in _LINK_RE.finditer(html)}, key=version_key, reverse=True)
            if versions:
                return versions[0], DOWNLOAD_URL.format(version=versions[0])
            errors.append("no download link on reshade.me")
        except Exception as err:  # network errors of any kind
            errors.append(f"reshade.me: {err}")
        try:
            _, body = await self.http.get_text(GITHUB_TAGS, headers={"Accept": "application/vnd.github+json"}, timeout=20)
            tags = [t.get("name", "") for t in json.loads(body)]
            versions = sorted({t.lstrip("v") for t in tags if re.match(r"^v?\d+(\.\d+){1,3}$", t)}, key=version_key, reverse=True)
            if versions:
                return versions[0], DOWNLOAD_URL.format(version=versions[0])
            errors.append("no version tags on GitHub")
        except Exception as err:
            errors.append(f"GitHub: {err}")
        raise ReShadeError("Could not determine the latest ReShade version (" + "; ".join(errors) + ")")

    def local_installers(self) -> List[Tuple[str, str]]:
        """(version, path) for ReShade_Setup_*_Addon.exe files the user downloaded."""
        found = []
        for directory in self.search_dirs:
            for path in glob.glob(os.path.join(directory, "*.exe")):
                m = _INSTALLER_RE.match(os.path.basename(path))
                if m:
                    found.append((m.group(1), path))
        return sorted(found, key=lambda f: version_key(f[0]), reverse=True)

    def import_local(self) -> List[str]:
        imported = []
        for version, path in self.local_installers():
            if self.has(version):
                continue
            try:
                extract_installer(path, self.version_dir(version))
                self._write_meta(version, path)
                imported.append(version)
            except ReShadeError as err:
                if self.log:
                    self.log.warning("Ignoring %s: %s", path, err)
        return imported

    # -- staging -------------------------------------------------------------
    async def ensure(self, version: Optional[str] = None, progress: Progress = None) -> str:
        """Makes sure DLLs for `version` (default: latest) are cached; returns the version."""
        if version and self.has(version):
            return version
        self.import_local()
        if version is None:
            try:
                version, _ = await self.latest(max_age=LATEST_TTL)
            except ReShadeError:
                cached = self.newest_cached()
                if cached:
                    return cached
                raise
        if self.has(version):
            return version
        if not _VERSION_RE.match(version):
            raise ReShadeError(f"Invalid ReShade version '{version}'")

        url = DOWNLOAD_URL.format(version=version)
        installer = os.path.join(self.cache_dir, "downloads", f"ReShade_Setup_{version}_Addon.exe")
        if progress:
            await progress(f"Downloading ReShade {version}…", 0.0)

        async def on_chunk(done: int, total: int) -> None:
            if progress:
                await progress(f"Downloading ReShade {version}…", min(1.0, done / total) if total else None)

        try:
            await self.http.download(url, installer, headers={"Referer": RESHADE_HOME + "/"}, progress=on_chunk)
            with open(installer, "rb") as fh:
                if fh.read(2) != b"MZ":
                    raise ReShadeError("reshade.me did not return an installer (blocked or rate limited?)")
            if progress:
                await progress(f"Extracting ReShade {version}…", None)
            extract_installer(installer, self.version_dir(version))
            self._write_meta(version, url)
        except HttpError as err:
            raise ReShadeError(
                f"Download of ReShade {version} failed ({err}). You can also download "
                f"ReShade_Setup_{version}_Addon.exe manually into ~/Downloads."
            ) from err
        finally:
            if os.path.exists(installer):
                os.unlink(installer)
        return version
