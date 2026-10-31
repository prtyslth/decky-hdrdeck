"""Installs / updates / removes ReShade + a RenoDX addon in a game folder.

Every file the plugin writes is recorded in installs.json so an uninstall
removes exactly those files and restores anything that was moved aside.
"""

from __future__ import annotations

import os
import shutil
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from . import gameinfo, ini, pe
from .net import Http, HttpError
from .reshade import ReShadeError, ReShadeManager
from .util import find_case_insensitive, load_json, save_json, sha256_file

Progress = Callable[[str, Optional[float]], Awaitable[None]]

INI_NAME = "ReShade.ini"
INI_DEFAULTS: Dict[str, Dict[str, str]] = {
    # Same defaults RHI ships: built-in depth/sync add-ons off, no tutorial.
    "ADDON": {"DisabledAddons": "Generic Depth,Effect Runtime Sync"},
    "GENERAL": {
        "EffectSearchPaths": ".\\reshade-shaders\\Shaders\\**",
        "TextureSearchPaths": ".\\reshade-shaders\\Textures\\**",
    },
    "OVERLAY": {"TutorialProgress": "4", "VariableListUseTabs": "1"},
}
RESHADE_LOGS = ("ReShade.log", "ReShade.log.old")


class InstallError(Exception):
    pass


@dataclass
class GameContext:
    appid: int
    name: str
    root: str
    scan: gameinfo.GameScan
    match: Any  # renodx.Match
    reshade_version: Optional[str] = None  # pinned version (RHI legacyReShadeVersions)
    ini_overrides: Dict[str, str] = field(default_factory=dict)


@dataclass
class InstallOptions:
    reshade: bool = True
    renodx: bool = True
    dll_name: Optional[str] = None
    local_addon: Optional[str] = None


class Installer:
    def __init__(self, state_path: str, data_dir: str, reshade: ReShadeManager, http: Http, logger=None) -> None:
        self.state_path = state_path
        self.data_dir = data_dir
        self.reshade = reshade
        self.http = http
        self.log = logger
        self.state: Dict[str, Dict[str, Any]] = load_json(state_path, {})

    # -- state ---------------------------------------------------------------
    def record(self, appid: int) -> Optional[Dict[str, Any]]:
        return self.state.get(str(appid))

    def _save(self) -> None:
        save_json(self.state_path, self.state)

    def status(self, appid: int) -> Dict[str, Any]:
        rec = self.record(appid)
        if not rec:
            return {"installed": False}
        target = rec["target_dir"]
        rs = rec.get("reshade") or {}
        addon = rec.get("addon") or {}
        missing = [
            f for f in [rs.get("file"), addon.get("file")] if f and not os.path.isfile(os.path.join(target, f))
        ]
        return {
            "installed": True,
            "target_dir": target,
            "target_rel": rec.get("target_rel", "."),
            "reshade_version": rs.get("version"),
            "dll_name": rs.get("file"),
            "bits": rs.get("bits"),
            "addon_file": addon.get("file"),
            "addon_title": addon.get("title"),
            "addon_kind": addon.get("kind"),
            "addon_choice": addon.get("choice"),
            "launch_dll": (rec.get("launch") or {}).get("dll"),
            "installed_at": rec.get("installed_at"),
            "updated_at": rec.get("updated_at"),
            "missing_files": missing,
        }

    # -- helpers -------------------------------------------------------------
    def _backup(self, appid: int, path: str, rec: Dict[str, Any]) -> None:
        backup_dir = os.path.join(self.data_dir, "backups", str(appid))
        os.makedirs(backup_dir, exist_ok=True)
        dest = os.path.join(backup_dir, f"{int(time.time())}-{os.path.basename(path)}")
        shutil.move(path, dest)
        rec.setdefault("backups", []).append({"original": os.path.basename(path), "backup": dest})
        if self.log:
            self.log.info("Backed up %s -> %s", path, dest)

    @staticmethod
    def _remove(path: Optional[str]) -> bool:
        if path and os.path.lexists(path):
            try:
                os.unlink(path)
                return True
            except OSError:
                return False
        return False

    async def _fetch_addon(self, url: str, progress: Optional[Progress]) -> str:
        name = os.path.basename(urllib.parse.unquote(urllib.parse.urlparse(url).path)) or "renodx.addon64"
        dest = os.path.join(self.data_dir, "downloads", name)

        async def on_chunk(done: int, total: int) -> None:
            if progress and total:
                await progress(f"Downloading {name}…", done / total)

        try:
            await self.http.download(url, dest, progress=on_chunk, max_bytes=256 * 1024 * 1024)
        except HttpError as err:
            raise InstallError(f"Downloading the RenoDX mod failed: {err}") from err
        return dest

    # -- install -------------------------------------------------------------
    async def install(self, game: GameContext, opts: InstallOptions, progress: Optional[Progress] = None) -> Dict[str, Any]:
        scan = game.scan
        old = self.record(game.appid)
        target = scan.target_dir
        is64 = True if scan.is64 is None else scan.is64
        if not opts.reshade and old:
            # Adding/replacing only the addon: it must sit next to the existing ReShade DLL.
            target = old["target_dir"]
            bits = (old.get("reshade") or {}).get("bits")
            if bits in (32, 64):
                is64 = bits == 64
        if not os.path.isdir(target):
            raise InstallError(f"Game folder not found: {target}")
        if not os.access(target, os.W_OK):
            raise InstallError(f"Game folder is not writable: {target}")

        dll_name = (opts.dll_name or scan.dll_name or "").strip()
        if opts.reshade and not dll_name:
            raise InstallError("No usable ReShade DLL name for this game (Vulkan only?). Pick one under Advanced.")
        warnings: List[str] = []
        if scan.is64 is None:
            warnings.append("Could not detect the game's bitness; assumed 64-bit.")

        previous_launch_dll = ((old or {}).get("launch") or {}).get("dll")
        if old and opts.reshade and (
            os.path.realpath(old["target_dir"]) != os.path.realpath(target)
            or ((old.get("reshade") or {}).get("file") or "").lower() != dll_name.lower()
        ):
            await self.uninstall(game.appid)
            old = None
        rec: Dict[str, Any] = dict(old) if old else {"backups": [], "installed_at": time.time()}
        rec.update({"appid": game.appid, "name": game.name, "root": game.root, "target_dir": target})
        rec["target_rel"] = os.path.relpath(target, game.root) if target != game.root else "."

        # 1. ReShade -----------------------------------------------------------
        if opts.reshade:
            if progress:
                await progress("Preparing ReShade…", None)
            try:
                version = await self.reshade.ensure(game.reshade_version, progress)
            except ReShadeError as err:
                raise InstallError(str(err)) from err
            src = self.reshade.dll_path(version, is64)
            existing = find_case_insensitive(target, dll_name)
            ours = (rec.get("reshade") or {}).get("file")
            if existing:
                if ours and os.path.basename(existing).lower() == ours.lower():
                    os.unlink(existing)
                else:
                    self._backup(game.appid, existing, rec)
            dest = os.path.join(target, dll_name)
            shutil.copyfile(src, dest)
            rec["reshade"] = {"version": version, "file": dll_name, "bits": 64 if is64 else 32, "sha256": sha256_file(dest)}
            rec["launch"] = {"dll": dll_name[:-4] if dll_name.lower().endswith(".dll") else dll_name}

            ini_path = find_case_insensitive(target, INI_NAME) or os.path.join(target, INI_NAME)
            created = not os.path.exists(ini_path)
            values = {k: dict(v) for k, v in INI_DEFAULTS.items()}
            if game.ini_overrides:
                values["renodx"] = {k: str(v) for k, v in game.ini_overrides.items()}
            ini.update_file(ini_path, values, overwrite=False)
            prev_ini = rec.get("ini") or {}
            rec["ini"] = {"file": os.path.basename(ini_path), "created": bool(prev_ini.get("created") or created)}
        elif not rec.get("reshade"):
            raise InstallError("ReShade is not installed for this game yet.")

        # 2. RenoDX ------------------------------------------------------------
        if opts.renodx:
            match = game.match
            if opts.local_addon:
                source = opts.local_addon
                if not os.path.isfile(source):
                    raise InstallError(f"File not found: {source}")
                title = os.path.basename(source)
                url = None
            else:
                url = match.url64 if is64 else match.url32
                if not url:
                    other = match.url32 if is64 else match.url64
                    if other:
                        raise InstallError(
                            f"{match.title} is only available as a {'32' if is64 else '64'}-bit addon, "
                            f"but the game is {'64' if is64 else '32'}-bit."
                        )
                    raise InstallError(
                        f"{match.title} has no direct download. Get the .addon file from the mod page, "
                        "put it into ~/Downloads and use 'Install addon from Downloads'."
                    )
                source = await self._fetch_addon(url, progress)
                title = match.title
            info = pe.parse(source)
            if info is None or not info.is_dll:
                raise InstallError(f"{os.path.basename(source)} is not a valid ReShade addon (not a DLL).")
            if info.is64 != is64:
                raise InstallError(
                    f"{os.path.basename(source)} is a {'64' if info.is64 else '32'}-bit addon but the game is "
                    f"{'64' if is64 else '32'}-bit."
                )
            name = os.path.basename(source)
            prev = rec.get("addon") or {}
            if prev.get("file") and prev["file"].lower() != name.lower():
                self._remove(find_case_insensitive(target, prev["file"]))
            existing = find_case_insensitive(target, name)
            if existing and existing != os.path.join(target, name):
                os.unlink(existing)
            dest = os.path.join(target, name)
            shutil.copyfile(source, dest)
            if url:
                self._remove(source)
            rec["addon"] = {
                "file": name,
                "url": url,
                "title": title,
                "kind": "local" if opts.local_addon else match.kind,
                "mod_name": getattr(match, "mod_name", None),
                "generic_id": getattr(match, "generic_id", None),
                "sha256": sha256_file(dest),
            }
        rec["updated_at"] = time.time()
        self.state[str(game.appid)] = rec
        self._save()
        if progress:
            await progress("Done", 1.0)
        launch_dll = (rec.get("launch") or {}).get("dll")
        return {
            "ok": True,
            "status": self.status(game.appid),
            "launch_dll": launch_dll,
            "previous_launch_dll": previous_launch_dll if previous_launch_dll != launch_dll else None,
            "warnings": warnings,
        }

    async def remove_addon(self, appid: int) -> Dict[str, Any]:
        rec = self.record(appid)
        if not rec or not rec.get("addon"):
            return {"ok": True, "status": self.status(appid)}
        self._remove(find_case_insensitive(rec["target_dir"], rec["addon"]["file"]))
        rec["addon"] = None
        rec["updated_at"] = time.time()
        self._save()
        return {"ok": True, "status": self.status(appid)}

    async def uninstall(self, appid: int) -> Dict[str, Any]:
        rec = self.record(appid)
        if not rec:
            raise InstallError("ReShade was not installed by this plugin for this game.")
        target = rec["target_dir"]
        removed: List[str] = []
        rs = rec.get("reshade") or {}
        if rs.get("file"):
            path = find_case_insensitive(target, rs["file"])
            if path and (sha256_file(path) == rs.get("sha256") or gameinfo.identify_dll(path) == "ReShade"):
                if self._remove(path):
                    removed.append(os.path.basename(path))
        addon = rec.get("addon") or {}
        if addon.get("file"):
            path = find_case_insensitive(target, addon["file"])
            if self._remove(path):
                removed.append(addon["file"])
        ini_rec = rec.get("ini") or {}
        if ini_rec.get("created") and self._remove(find_case_insensitive(target, ini_rec.get("file") or INI_NAME)):
            removed.append(ini_rec.get("file") or INI_NAME)
        for log in RESHADE_LOGS:
            if self._remove(find_case_insensitive(target, log)):
                removed.append(log)
        restored: List[str] = []
        for backup in rec.get("backups") or []:
            src, original = backup.get("backup"), backup.get("original")
            if src and original and os.path.isfile(src) and os.path.isdir(target) and not find_case_insensitive(target, original):
                shutil.move(src, os.path.join(target, original))
                restored.append(original)
        launch = rec.get("launch") or {}
        del self.state[str(appid)]
        self._save()
        return {"ok": True, "removed": removed, "restored": restored, "launch_dll": launch.get("dll")}
