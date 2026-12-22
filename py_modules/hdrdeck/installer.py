"""Installs / updates / removes ReShade + a RenoDX or Luma mod in a game folder.

Every file the plugin writes is recorded in installs.json so an uninstall
removes exactly those files and restores anything that was moved aside.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

from . import compat, gameinfo, ini, luma, pe
from .net import Http, HttpError, same_remote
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
# Hidden ReShade option (read, never written by ReShade): the controller moves
# around the ReShade menu, and L1 + R1 + Start opens it. The Deck has no Home key.
GAMEPAD_SECTION, GAMEPAD_KEY = "INPUT", "GamepadNavigation"


class InstallError(Exception):
    pass


def _load_reshade(ini_path: str) -> Optional[str]:
    """Value of [Plugins] LoadReshade in an OptiScaler.ini (lower-case), None if unset or unreadable."""
    try:
        with open(ini_path, "r", encoding="utf-8", errors="replace", newline="") as fh:
            value = ini.IniFile(fh.read()).get("Plugins", "LoadReshade")
    except OSError:
        return None
    return value.strip().lower() if value is not None else None


def _ini_value(path: str, section: str, key: str) -> Optional[str]:
    """A value in an ini file; None if the file or the key does not exist."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
            return ini.IniFile(fh.read()).get(section, key)
    except OSError:
        return None


# Files of a mod that nothing rewrites while playing (its settings files may change).
BINARY_EXTENSIONS = (".dll", ".exe", ".asi", ".addon", ".addon32", ".addon64")


def _replaced_luma_files(target: str, luma_rec: Dict[str, Any]) -> List[str]:
    """Binaries of a Luma mod that are not the installed ones any more."""
    out = []
    for entry in luma_rec.get("files") or []:
        path = os.path.join(target, entry["rel"])
        if (entry.get("sha256") and entry["rel"].lower().endswith(BINARY_EXTENSIONS)
                and os.path.isfile(path) and _sha256(path) != entry["sha256"]):
            out.append(entry["rel"])
    return out


def _sha256(path: str) -> Optional[str]:
    try:
        return sha256_file(path)
    except OSError:
        return None


def _set_load_reshade(ini_path: str, value: str) -> None:
    ini.update_file(ini_path, {"Plugins": {"LoadReshade": value}}, overwrite=True)


@dataclass
class GameContext:
    appid: int
    name: str
    root: str
    scan: gameinfo.GameScan
    match: Any  # renodx.Match
    reshade_version: Optional[str] = None  # pinned version (RHI legacyReShadeVersions)
    ini_overrides: Dict[str, str] = field(default_factory=dict)
    # Why the mod cannot be installed here (e.g. a Luma mod that needs dgVoodoo); None if it can.
    blocked: Optional[str] = None


@dataclass
class InstallOptions:
    reshade: bool = True
    renodx: bool = True
    dll_name: Optional[str] = None
    local_addon: Optional[str] = None
    # Delete files of other installs instead of keeping them as backups.
    discard_conflicts: bool = False
    # Let the controller open and use the ReShade menu (GamepadNavigation=1 unless the user set it).
    gamepad: bool = True
    # Launchers in front of %command% (launchopts.launchers), e.g. "fgmod".
    launchers: List[str] = field(default_factory=list)
    # Update: leave the game alone when the download is what is installed already.
    only_if_newer: bool = False


def _same_mod(previous: Dict[str, Any], file: str) -> bool:
    return (previous.get("file") or "").lower() == file.lower()


class Installer:
    def __init__(self, state_path: str, data_dir: str, reshade: ReShadeManager, http: Http, logger=None) -> None:
        self.state_path = state_path
        self.data_dir = data_dir
        self.reshade = reshade
        self.http = http
        self.log = logger
        # What the server said about each mod download (net.Download.remote), for the install record.
        self._remote: Dict[str, Dict[str, str]] = {}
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
        lum = rec.get("luma") or {}
        missing = [
            f for f in [rs.get("file"), addon.get("file")] if f and not os.path.isfile(os.path.join(target, f))
        ]
        missing += [d + "/" for d in lum.get("dirs") or [] if not os.path.isdir(os.path.join(target, d))]
        missing += [e["rel"] for e in lum.get("files") or [] if not os.path.isfile(os.path.join(target, e["rel"]))]
        return {
            "installed": True,
            "target_dir": target,
            "target_rel": rec.get("target_rel", "."),
            "reshade_version": rs.get("version"),
            # "luma": the ReShade build that came with the Luma mod
            "reshade_source": rs.get("source") or "reshade.me",
            "dll_name": rs.get("file"),
            "bits": rs.get("bits"),
            "addon_file": addon.get("file"),
            "addon_title": addon.get("title"),
            "addon_kind": addon.get("kind"),
            "addon_choice": addon.get("choice"),
            # "Did HDR work?" is asked once, after a launch later than this (epoch seconds); None: answered
            "ask_hdr": addon.get("ask_hdr"),
            # Game files a Luma mod replaced (backed up, put back on uninstall), and its folders
            "replaced": list(lum.get("replaced") or []),
            "luma_dirs": list(lum.get("dirs") or []),
            "launch_dll": (rec.get("launch") or {}).get("dll"),
            "launch_env": list((rec.get("launch") or {}).get("env") or []),
            "installed_at": rec.get("installed_at"),
            "updated_at": rec.get("updated_at"),
            "missing_files": missing,
            "mode": rec.get("mode") or "proxy",
            "loader": (rec.get("loader") or {}).get("label"),
            "problems": self._problems(rec),
        }

    def health(self, appid: int) -> List[str]:
        """What broke the install since it was made, in words; empty when it is fine.

        Besides missing files this compares the installed files with what was
        installed: a game update or Steam's file check can put a game file back
        over a Luma mod's file, and a game may ship a DLL under ReShade's name.
        """
        rec = self.record(appid)
        if not rec or not os.path.isdir(rec["target_dir"]):
            return []
        status = self.status(appid)
        issues = []
        if status.get("missing_files"):
            issues.append(f"Missing: {', '.join(status['missing_files'])}.")
        target = rec["target_dir"]
        changed = []
        for part in (rec.get("reshade") or {}, rec.get("addon") or {}):
            if part.get("file") and part.get("sha256"):
                path = find_case_insensitive(target, part["file"])
                if path and os.path.isfile(path) and _sha256(path) != part["sha256"]:
                    changed.append(part["file"])
        changed += [rel for rel in _replaced_luma_files(target, rec.get("luma") or {}) if rel not in changed]
        if changed:
            issues.append(f"Replaced: {', '.join(changed)}.")
        return issues + list(status.get("problems") or [])

    def _problems(self, rec: Dict[str, Any]) -> List[str]:
        """Things that changed in the game folder since the install; "Update" fixes each."""
        target = rec["target_dir"]
        found = gameinfo.detect_optiscaler(target) if os.path.isdir(target) else None
        if rec.get("mode") == "optiscaler":
            label = (rec.get("loader") or {}).get("label") or "OptiScaler"
            if not found or not found["dll"]:
                return [f"{label} was removed, so nothing loads ReShade any more. Press Update to install ReShade on its own."]
            if _load_reshade(os.path.join(target, found["ini"])) != "true":
                return [f"{label}'s OptiScaler.ini no longer loads ReShade (an update of {label} may have replaced it). "
                        "Press Update to fix."]
            return []
        if found and found["dll"] and (rec.get("reshade") or {}).get("bits") == 64:
            return [f"{found['label']} is installed in this game now. Press Update so it loads ReShade, "
                    "instead of both hooking the game on their own."]
        return []

    def _find_loader(self, target: str, old: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """OptiScaler / HelixSR Scaler that should load ReShade in `target`, or None."""
        found = gameinfo.detect_optiscaler(target)
        if not found:
            return None
        if found["dll"]:
            return found
        # Older versions of this plugin moved OptiScaler's dxgi.dll to the backups
        # and put ReShade there; the backup is restored when the install is moved.
        for backup in (old or {}).get("backups") or []:
            path = backup.get("backup")
            if path and os.path.isfile(path) and gameinfo.identify_dll(path) == "OptiScaler":
                return {**found, "dll": backup["original"]}
        return None

    # -- helpers -------------------------------------------------------------
    def _backup(self, appid: int, path: str, rec: Dict[str, Any]) -> Dict[str, str]:
        backup_dir = os.path.join(self.data_dir, "backups", str(appid))
        os.makedirs(backup_dir, exist_ok=True)
        stamp, name = int(time.time()), os.path.basename(path)
        dest = os.path.join(backup_dir, f"{stamp}-{name}")
        n = 1
        while os.path.lexists(dest):  # never overwrite (or move into) an earlier backup
            dest = os.path.join(backup_dir, f"{stamp}.{n}-{name}")
            n += 1
        shutil.move(path, dest)
        entry = {"original": os.path.basename(path), "backup": dest}
        rec.setdefault("backups", []).append(entry)
        if self.log:
            self.log.info("Backed up %s -> %s", path, dest)
        return entry

    @staticmethod
    def _stage(src: str, dest: str) -> str:
        """Copies `src` next to `dest` under a temporary name; os.replace() then swaps it in."""
        tmp = dest + ".hdrdeck-tmp"
        try:
            shutil.copyfile(src, tmp)
        except OSError:
            Installer._remove(tmp)
            raise
        return tmp

    @staticmethod
    def _remove(path: Optional[str]) -> bool:
        """Deletes a file, link or folder; False if there was nothing to delete or it failed."""
        if path and os.path.lexists(path):
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
                return True
            except OSError:
                return False
        return False

    async def _fetch_addon(self, url: str, progress: Optional[Progress], what: str = "the RenoDX mod") -> str:
        name = os.path.basename(urllib.parse.unquote(urllib.parse.urlparse(url).path)) or "renodx.addon64"
        dest = os.path.join(self.data_dir, "downloads", name)

        async def on_chunk(done: int, total: int) -> None:
            if progress:
                await progress(f"Downloading {name}…", min(1.0, done / total) if total else None)

        if progress:
            await progress(f"Downloading {name}…", None)
        try:
            download = await self.http.download(url, dest, progress=on_chunk, max_bytes=512 * 1024 * 1024)
            # The real size: Content-Length is missing or the compressed size on some hosts.
            self._remote[url] = {**download.remote, "size": str(download.size)}
        except HttpError as err:
            if err.status == 404 and what == "the Luma mod":
                raise InstallError(
                    f"Luma's latest release has no {name}, although the wiki links to it. "
                    "The mod page may have another download."
                ) from err
            raise InstallError(f"Downloading {what} failed: {err}") from err
        return dest

    async def _unchanged_before_download(
        self,
        appid: int,
        old: Dict[str, Any],
        opts: InstallOptions,
        target: str,
        dll_name: str,
        loader: Optional[Dict[str, Any]],
        version: Optional[str],
        match: Any,
        is64: bool,
        is_luma: bool,
    ) -> bool:
        """Can an update be skipped without downloading the mod? Asks the server (HEAD) whether
        the mod file is still the version that was installed. When unsure, the update downloads."""
        if opts.renodx:
            if opts.local_addon:
                return False
            old_addon = old.get("addon") or {}
            url = getattr(match, "url64" if is64 else "url32", None)
            if not url or old_addon.get("url") != url or not old_addon.get("remote"):
                return False
            if not same_remote(old_addon["remote"], await self.http.remote_info(url)):
                return False
        return self._up_to_date(appid, old, opts, target, dll_name, loader, version, None, None, same_download=True, is_luma=is_luma)

    def _up_to_date(
        self,
        appid: int,
        old: Dict[str, Any],
        opts: InstallOptions,
        target: str,
        dll_name: str,
        loader: Optional[Dict[str, Any]],
        version: Optional[str],
        addon_source: Optional[str],
        pkg: Optional[luma.Package],
        same_download: bool = False,
        is_luma: bool = False,
    ) -> bool:
        """Would an update change nothing? Same place, ReShade version and mod file, nothing missing.

        RenoDX mods have no version number, so the downloaded file is compared with the installed one.
        """
        old_rs = old.get("reshade") or {}
        old_addon = old.get("addon") or {}
        if os.path.realpath(old.get("target_dir") or "") != os.path.realpath(target):
            return False
        if opts.reshade:
            if (old_rs.get("file") or "").lower() != dll_name.lower():
                return False
            if (old.get("mode") == "optiscaler") != bool(loader):
                return False
            if same_download and is_luma:
                # The same Luma download brings the same ReShade.
                if old_rs.get("source") != "luma":
                    return False
            else:
                source = "luma" if pkg else "reshade.me"
                new_version = (pkg.reshade_version or "bundled") if pkg else version
                if old_rs.get("version") != new_version or (old_rs.get("source") or "reshade.me") != source:
                    return False
        if opts.renodx and same_download:
            if not (old_addon.get("file") and old_addon.get("sha256")):
                return False
        elif opts.renodx:
            if not addon_source or not old_addon.get("sha256"):
                return False
            new_name = pkg.addon if pkg else os.path.basename(addon_source)
            if (old_addon.get("file") or "").lower() != new_name.lower() or sha256_file(addon_source) != old_addon["sha256"]:
                return False
        # The files in the game must still be the ones installed (another mod may have replaced one).
        for rec_part in (old_rs, old_addon):
            if rec_part.get("file") and rec_part.get("sha256"):
                current = find_case_insensitive(target, rec_part["file"])
                if not current or not os.path.isfile(current) or sha256_file(current) != rec_part["sha256"]:
                    return False
        # Luma's files too (Steam's file check puts game files back over them).
        if _replaced_luma_files(target, old.get("luma") or {}):
            return False
        status = self.status(appid)
        return not status.get("missing_files") and not status.get("problems")

    def _is_ours(self, path: str, rec: Dict[str, Any]) -> bool:
        """True if `path` is the ReShade DLL this plugin installed (or any ReShade DLL)."""
        rs = rec.get("reshade") or {}
        if not rs.get("file") or os.path.basename(path).lower() != rs["file"].lower():
            return False
        try:
            if sha256_file(path) == rs.get("sha256"):
                return True
        except OSError:
            return False
        return gameinfo.identify_dll(path) == "ReShade"

    # -- install -------------------------------------------------------------
    async def install(self, game: GameContext, opts: InstallOptions, progress: Optional[Progress] = None) -> Dict[str, Any]:
        """Installs/updates ReShade and/or the RenoDX addon.

        Everything that can fail for outside reasons (downloads, validation)
        happens before the game folder is touched, and the record is saved
        after each step, so a failure never leaves untracked files behind.
        """
        scan = game.scan
        old = self.record(game.appid)
        target = scan.target_dir
        is64 = True if scan.is64 is None else scan.is64
        if not opts.reshade:
            if not old or not old.get("reshade"):
                raise InstallError("ReShade is not installed for this game yet.")
            # Adding/replacing only the addon: it must sit next to the existing ReShade DLL.
            target = old["target_dir"]
            bits = old["reshade"].get("bits")
            if bits in (32, 64):
                is64 = bits == 64
        if not os.path.isdir(target):
            raise InstallError(f"Game folder not found: {target}")
        if not os.access(target, os.W_OK):
            raise InstallError(f"Game folder is not writable: {target}")

        dll_name = os.path.basename((opts.dll_name or scan.dll_name or "").strip())
        warnings: List[str] = []
        loader: Optional[Dict[str, Any]] = None
        if opts.reshade:
            loader = self._find_loader(target, old)
            if loader and not is64:
                warnings.append(f"{loader['label']} only loads 64-bit ReShade; ReShade was installed on its own.")
                loader = None
            if loader:
                # OptiScaler / HelixSR Scaler owns the proxy DLL and loads ReShade itself.
                dll_name = gameinfo.RESHADE_VIA_OPTISCALER
        if opts.reshade and not dll_name:
            raise InstallError("ReShade cannot hook this game's graphics API. You can force a DLL name under Advanced.")
        if opts.reshade and "fgmod" in opts.launchers:
            # Decky Framegen swaps proxy DLLs at every start; only its OptiScaler can load ReShade.
            blocked = compat.fgmod_blocks(bool(loader), is64)
            if blocked:
                raise InstallError(blocked)
        if scan.is64 is None and opts.reshade:
            warnings.append("Could not detect whether the game is 32- or 64-bit; assumed 64-bit.")

        # ---- Phase 1: fetch and validate (no changes to the game yet) --------
        match = game.match
        is_luma = opts.renodx and not opts.local_addon and getattr(match, "kind", "") == "luma"
        if is_luma and not opts.reshade:
            raise InstallError("A Luma mod comes with its own ReShade, so both are installed together.")
        version: Optional[str] = None
        if opts.reshade and not is_luma:  # a Luma mod brings the ReShade it was built for
            if progress:
                await progress("Preparing ReShade…", None)
            try:
                version = await self.reshade.ensure(game.reshade_version, progress)
            except ReShadeError as err:
                raise InstallError(str(err)) from err

        if opts.only_if_newer and old and await self._unchanged_before_download(game.appid, old, opts, target, dll_name, loader, version, match, is64, is_luma):
            # Same mod on the server as installed, nothing missing: no download at all.
            return {"ok": True, "up_to_date": True, "status": self.status(game.appid), "warnings": warnings}

        addon_source: Optional[str] = None
        addon_url: Optional[str] = None
        addon_title = ""
        pkg: Optional[luma.Package] = None
        if opts.renodx:
            if opts.local_addon:
                addon_source = opts.local_addon
                if not os.path.isfile(addon_source):
                    raise InstallError(f"File not found: {addon_source}")
                addon_title = os.path.basename(addon_source)
            else:
                addon_url = match.url64 if is64 else match.url32
                if is_luma and game.blocked:
                    raise InstallError(game.blocked)
                if not addon_url:
                    if match.url32 if is64 else match.url64:
                        raise InstallError(
                            f"{match.title} is only available as a {'32' if is64 else '64'}-bit "
                            f"{'Luma mod' if is_luma else 'addon'}, but the game is {'64' if is64 else '32'}-bit."
                        )
                    if is_luma:
                        raise InstallError(
                            f"{match.title} has no download HDRDeck can use; it only installs Luma mods from "
                            "GitHub. The mod page has the download."
                        )
                    raise InstallError(
                        f"{match.title} has no direct download. Get the .addon file from the mod page "
                        "and use 'Install addon from file' under Advanced."
                    )
                if is_luma:
                    zip_path = await self._fetch_addon(addon_url, progress, "the Luma mod")
                    if progress:
                        await progress("Unpacking the Luma mod…", None)
                    staging = os.path.join(self.data_dir, "downloads", f"luma-{game.appid}")
                    try:
                        pkg = await asyncio.get_running_loop().run_in_executor(None, luma.unpack, zip_path, staging, is64)
                    except luma.LumaError as err:
                        shutil.rmtree(staging, ignore_errors=True)
                        raise InstallError(str(err)) from err
                    except OSError as err:
                        shutil.rmtree(staging, ignore_errors=True)
                        raise InstallError(f"Could not unpack the Luma mod ({err.strerror or err}). Is the disk full?") from err
                    finally:
                        self._remove(zip_path)
                    addon_source = os.path.join(pkg.root, pkg.addon)
                    version = pkg.reshade_version or "bundled"
                else:
                    addon_source = await self._fetch_addon(addon_url, progress)
                addon_title = match.title
            try:
                info = pe.parse(addon_source)
                if info is None or not info.is_dll:
                    raise InstallError(f"{os.path.basename(addon_source)} is not a valid ReShade addon.")
                if info.is64 != is64:
                    raise InstallError(
                        f"{os.path.basename(addon_source)} is a {'64' if info.is64 else '32'}-bit addon but the game is "
                        f"{'64' if is64 else '32'}-bit."
                    )
            except InstallError:
                if addon_url:
                    self._remove(addon_source)
                if pkg:
                    shutil.rmtree(pkg.root, ignore_errors=True)
                raise

        if opts.only_if_newer and old and self._up_to_date(game.appid, old, opts, target, dll_name, loader, version, addon_source, pkg):
            if addon_url and addon_source:
                self._remove(addon_source)
                # The same file, maybe with a new date: the next update can ask the server instead of downloading.
                rec_addon = (self.state.get(str(game.appid)) or {}).get("addon")
                if rec_addon is not None and self._remote.get(addon_url):
                    rec_addon["remote"] = self._remote[addon_url]
                    self._save()
            if pkg:
                shutil.rmtree(pkg.root, ignore_errors=True)
            return {"ok": True, "up_to_date": True, "status": self.status(game.appid), "warnings": warnings}

        # ---- Phase 2: write to the game folder --------------------------------
        if progress:
            await progress("Installing…", None)
        old_launch = (old or {}).get("launch") or {}
        # An override the user had before installing is theirs: never hand it out for removal.
        previous_launch_dll = None if old_launch.get("preexisting") else old_launch.get("dll")
        previous_env = list(old_launch.get("env") or [])
        carried_addon: Optional[Dict[str, Any]] = None
        addon_before = dict((old or {}).get("addon") or {})
        replaced: List[str] = []
        try:
            if old and opts.reshade and (
                os.path.realpath(old["target_dir"]) != os.path.realpath(target)
                or ((old.get("reshade") or {}).get("file") or "").lower() != dll_name.lower()
            ):
                # Folder or DLL name changed: move the installation. An addon that is
                # not being re-downloaded (e.g. one picked from a file) moves along.
                prev_addon = old.get("addon") or {}
                if addon_source is None and prev_addon.get("file"):
                    current = find_case_insensitive(old["target_dir"], prev_addon["file"])
                    if current:
                        addon_source = os.path.join(self.data_dir, "downloads", prev_addon["file"])
                        os.makedirs(os.path.dirname(addon_source), exist_ok=True)
                        shutil.copyfile(current, addon_source)
                        carried_addon = dict(prev_addon)
                same_folder = os.path.realpath(old["target_dir"]) == os.path.realpath(target)
                kept_ini = old.get("ini") if same_folder else None
                await self.uninstall(game.appid, keep_config=same_folder)
                old = {
                    "backups": [],
                    "installed_at": old.get("installed_at") or time.time(),
                    "ini": kept_ini,
                    "hdr_path_managed": old.get("hdr_path_managed", False),
                } if kept_ini else None
            rec: Dict[str, Any] = dict(old) if old else {"backups": [], "installed_at": time.time()}
            rec.update({"appid": game.appid, "name": game.name, "root": game.root, "target_dir": target})
            rec["target_rel"] = os.path.relpath(target, game.root) if target != game.root else "."
            backups_before = list(rec.get("backups") or [])

            if opts.reshade and version:
                dest = os.path.join(target, dll_name)
                source = pkg.reshade if pkg else self.reshade.dll_path(version, is64)
                staged = self._stage(source, dest)  # fails before anything is replaced
                existing = find_case_insensitive(target, dll_name)
                moved_aside: Optional[Dict[str, str]] = None
                try:
                    if existing:
                        if self._is_ours(existing, rec):
                            os.unlink(existing)
                        else:
                            moved_aside = self._backup(game.appid, existing, rec)
                    os.replace(staged, dest)
                except OSError:
                    self._remove(staged)
                    if moved_aside:  # put the other tool's file back where it was
                        try:
                            shutil.move(moved_aside["backup"], os.path.join(target, moved_aside["original"]))
                            rec["backups"].remove(moved_aside)
                        except OSError:
                            if self.log:
                                self.log.error("Could not restore %s from %s", moved_aside["original"], moved_aside["backup"])
                    raise
                rec["reshade"] = {
                    "version": version,
                    "file": dll_name,
                    "bits": 64 if is64 else 32,
                    "sha256": sha256_file(dest),
                    "source": "luma" if pkg else "reshade.me",
                }
                if loader:
                    ini_file = os.path.join(target, loader["ini"])
                    prev_loader = rec.get("loader") or {}
                    previous = prev_loader["previous"] if "previous" in prev_loader else _load_reshade(ini_file)
                    if previous == "true":
                        previous = None  # already on before us: nothing to undo
                    _set_load_reshade(ini_file, "true")
                    rec["mode"] = "optiscaler"
                    rec["loader"] = {"label": loader["label"], "dll": loader["dll"], "ini": loader["ini"], "previous": previous}
                    rec["launch"] = {"dll": None, "env": previous_env}
                else:
                    rec["mode"] = "proxy"
                    rec.pop("loader", None)
                    launch_dll = dll_name[:-4] if dll_name.lower().endswith(".dll") else dll_name
                    rec["launch"] = {"dll": launch_dll, "env": previous_env}
                    if old_launch.get("dll") == launch_dll and "preexisting" in old_launch:
                        rec["launch"]["preexisting"] = old_launch["preexisting"]
                rec["updated_at"] = time.time()
                self.state[str(game.appid)] = rec
                self._save()
                # A second ReShade under another name (d3d11.dll, dinput8.dll, ...) would load twice.
                keep = [dll_name] + ([loader["dll"]] if loader else [])
                self._backup_all(game.appid, rec, target, gameinfo.foreign_reshade(target, keep))

                ini_path = find_case_insensitive(target, INI_NAME) or os.path.join(target, INI_NAME)
                created = not os.path.exists(ini_path)
                values = {k: dict(v) for k, v in INI_DEFAULTS.items()}
                prev_ini = rec.get("ini") or {}
                gamepad = bool(prev_ini.get("gamepad"))
                if opts.gamepad and _ini_value(ini_path, GAMEPAD_SECTION, GAMEPAD_KEY) is None:
                    values[GAMEPAD_SECTION] = {GAMEPAD_KEY: "1"}
                    gamepad = True
                if game.ini_overrides:
                    values["renodx"] = {k: str(v) for k, v in game.ini_overrides.items()}
                ini.update_file(ini_path, values, overwrite=False)
                rec["ini"] = {
                    "file": os.path.basename(ini_path),
                    "created": bool(prev_ini.get("created") or created),
                    "gamepad": gamepad,
                }

            if addon_source:
                name = os.path.basename(addon_source)
                dest = os.path.join(target, name)
                staged = self._stage(addon_source, dest)
                prev = rec.get("addon") or {}
                existing = find_case_insensitive(target, name)
                if existing:
                    ours = (prev.get("file") or "").lower() == name.lower() and sha256_file(existing) == prev.get("sha256")
                    if ours:
                        if existing != dest:
                            os.unlink(existing)  # same file name in different case
                    else:
                        # Same name, but not the file we put there: the user's copy, kept as a backup.
                        self._backup_all(game.appid, rec, target, [os.path.basename(existing)])
                os.replace(staged, dest)
                if prev.get("file") and prev["file"].lower() != name.lower():
                    self._remove(find_case_insensitive(target, prev["file"]))
                # Other RenoDX or Luma game mods would load next to this one; RenoDX tools stay.
                others = gameinfo.renodx_addons(target, [name]) + gameinfo.luma_addons(target, [name])
                self._backup_all(game.appid, rec, target, others)
                if addon_url or carried_addon:
                    self._remove(addon_source)
                rec["addon"] = {
                    **(carried_addon or {
                        "url": addon_url,
                        "remote": self._remote.get(addon_url or "") or {},
                        "title": addon_title,
                        "kind": "local" if opts.local_addon else game.match.kind,
                        "mod_name": getattr(game.match, "mod_name", None),
                        "generic_id": getattr(game.match, "generic_id", None),
                    }),
                    "file": name,
                    "sha256": sha256_file(dest),
                    # An update of the same mod does not ask again.
                    "ask_hdr": addon_before.get("ask_hdr") if _same_mod(addon_before, name) else time.time(),
                }
            if pkg:
                replaced = self._install_luma(game.appid, rec, target, pkg)
            elif rec.get("luma"):
                # A RenoDX mod or HDRDeck's ReShade takes over: the Luma mod goes with its files
                # (its add-on was built for the ReShade it came with).
                self._remove_luma(rec, target, restore=True)
                prev = rec.get("addon") or {}
                if not addon_source and prev.get("kind") == "luma":
                    self._remove(find_case_insensitive(target, prev["file"]))
                    rec["addon"] = None
        except OSError as err:
            raise InstallError(f"Could not write to the game folder ({err.strerror or err}). Is the disk full or read-only?") from err
        finally:
            if pkg:
                shutil.rmtree(pkg.root, ignore_errors=True)
        rec["updated_at"] = time.time()
        if opts.discard_conflicts:
            # Backed up above so a failed install could put them back; now they can go.
            # Game files a Luma mod replaced always stay backed up.
            fresh = [e for e in rec.get("backups") or [] if not any(e is b for b in backups_before)]
            dropped = [e for e in fresh if not e.get("game_file")]
            for entry in dropped:
                self._remove(entry.get("backup"))
            rec["backups"] = [e for e in rec.get("backups") or [] if not any(e is d for d in dropped)]
            gone = {e.get("original") for e in dropped}
            rec["moved_aside"] = [n for n in rec.get("moved_aside") or [] if n not in gone]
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
            "replaced": replaced,
        }

    def _backup_all(self, appid: int, rec: Dict[str, Any], target: str, names: List[str]) -> List[str]:
        """Moves files of other installs aside (restored on uninstall) and saves the record."""
        moved = []
        for name in names:
            path = find_case_insensitive(target, name)
            if path and (os.path.isfile(path) or os.path.isdir(path)):
                self._backup(appid, path, rec)
                moved.append(os.path.basename(path))
        if moved:
            rec.setdefault("moved_aside", [])
            rec["moved_aside"] = sorted(set(rec["moved_aside"]) | set(moved))
            self.state[str(appid)] = rec
            self._save()
        return moved

    def _restore(self, rec: Dict[str, Any], target: str, entries: List[Dict[str, Any]]) -> List[str]:
        """Puts backed-up files (or folders) back where nothing is in their place now.

        A file that is in place wins, e.g. one a game update brought; its backup
        stays in the data folder. Restored entries leave the record.
        """
        restored: List[str] = []
        for backup in reversed(entries):  # newest first
            src, original = backup.get("backup"), backup.get("original")
            if not (src and original and os.path.lexists(src)) or not os.path.isdir(target):
                continue
            if find_case_insensitive(target, original):
                continue
            try:
                shutil.move(src, os.path.join(target, original))
            except OSError:
                if self.log:
                    self.log.error("Could not restore %s from %s", original, src)
                continue
            restored.append(original)
            backups = rec.get("backups") or []
            if any(b is backup for b in backups):
                rec["backups"] = [b for b in backups if b is not backup]
        if restored:
            rec["moved_aside"] = [n for n in rec.get("moved_aside") or [] if n not in restored]
        return restored

    def _remove_luma(self, rec: Dict[str, Any], target: str, restore: bool) -> List[str]:
        """Removes the Luma files of this plugin's install and returns what was removed.

        Its folders go entirely (HDRDeck created them). Other files go only if they
        are still the ones it put there: a game update may have brought its own
        nvngx_dlss.dll since. With `restore`, the game files the mod replaced come back.
        """
        lum = rec.pop("luma", None) or {}
        removed: List[str] = []
        for d in lum.get("dirs") or []:
            path = os.path.join(target, d)
            if os.path.isdir(path) and not os.path.islink(path) and self._remove(path):
                removed.append(d + "/")
        for entry in lum.get("files") or []:
            path = os.path.join(target, entry["rel"])
            if os.path.isfile(path) and _sha256(path) == entry.get("sha256") and self._remove(path):
                removed.append(entry["rel"])
        if restore:
            self._restore(rec, target, [b for b in rec.get("backups") or [] if b.get("luma")])
        return removed

    def _install_luma(self, appid: int, rec: Dict[str, Any], target: str, pkg: luma.Package) -> List[str]:
        """Copies the Luma folder and the zip's other files (upscaler DLLs, ...) into the game.

        Files the zip replaces at the top of the game folder are game files (e.g.
        the game's own nvngx_dlss.dll): they are always backed up, even with
        "Delete them", and put back on uninstall. A Luma folder that is already
        there belongs to another Luma install and is moved aside as a whole.
        Returns the names of the game files replaced now.
        """
        self._remove_luma(rec, target, restore=False)  # the previous version; replaced game files stay backed up
        dirs = sorted({rel.split("/")[0] for rel in pkg.files if "/" in rel})
        roots = [rel for rel in pkg.files if "/" not in rel]
        rec["luma"] = {"files": [], "dirs": [], "replaced": []}
        self.state[str(appid)] = rec
        for d in dirs:
            existing = find_case_insensitive(target, d)
            if existing:
                self._backup_all(appid, rec, target, [os.path.basename(existing)])
            rec["luma"]["dirs"].append(d)
            self._save()  # recorded before copying: a failure midway leaves nothing untracked
            prefix = d + "/"
            for rel in pkg.files:
                if rel.startswith(prefix):
                    dest = os.path.join(target, *rel.split("/"))
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    shutil.copyfile(os.path.join(pkg.root, *rel.split("/")), dest)
        replaced: List[str] = []
        for rel in roots:
            dest = os.path.join(target, rel)
            staged = self._stage(os.path.join(pkg.root, rel), dest)
            existing = find_case_insensitive(target, rel)
            if existing:
                entry = self._backup(appid, existing, rec)
                entry.update({"luma": True, "game_file": True})
                replaced.append(os.path.basename(existing))
            os.replace(staged, dest)
            rec["luma"]["files"].append({"rel": rel, "sha256": sha256_file(dest)})
            self._save()
        # Game files an earlier version replaced, but this one does not, come back.
        self._restore(rec, target, [b for b in rec.get("backups") or [] if b.get("luma")])
        rec["luma"]["replaced"] = sorted({b["original"] for b in rec.get("backups") or [] if b.get("luma")})
        self._save()
        return replaced

    def _backup_dirs(self, appid: Optional[int]) -> List[str]:
        """Folders with backups of replaced files and files removed by a game reset."""
        dirs = []
        for kind in ("backups", "reset"):
            base = os.path.join(self.data_dir, kind)
            if appid is None:
                dirs.append(base)
            else:
                dirs.append(os.path.join(base, str(appid)))
        return [d for d in dirs if os.path.isdir(d)]

    def _kept_backups(self, appid: Optional[int]) -> Set[str]:
        """Backups of game files a Luma mod replaced: kept while it is installed, uninstall needs them."""
        kept: Set[str] = set()
        for key, rec in self.state.items():
            if appid is None or key == str(appid):
                for entry in rec.get("backups") or []:
                    if entry.get("game_file") and entry.get("backup"):
                        kept.add(os.path.realpath(entry["backup"]))
        return kept

    def backup_info(self, appid: Optional[int] = None) -> Dict[str, int]:
        """{"files": count, "bytes": size} of the backups of one game (or all games) that can be deleted."""
        files = size = 0
        kept = self._kept_backups(appid)
        for directory in self._backup_dirs(appid):
            for base, dirs, names in os.walk(directory):
                dirs[:] = [d for d in dirs if os.path.realpath(os.path.join(base, d)) not in kept]
                for name in names:
                    path = os.path.join(base, name)
                    if os.path.realpath(path) in kept:
                        continue
                    files += 1
                    try:
                        size += os.lstat(path).st_size
                    except OSError:
                        pass
        return {"files": files, "bytes": size}

    def _delete_except(self, path: str, kept: Set[str]) -> None:
        """Deletes a file or folder, except the kept backups inside it."""
        real = os.path.realpath(path)
        if real in kept:
            return
        if os.path.isdir(path) and not os.path.islink(path) and any(k.startswith(real + os.sep) for k in kept):
            for entry in os.listdir(path):
                self._delete_except(os.path.join(path, entry), kept)
            try:
                os.rmdir(path)
            except OSError:
                pass  # still holds kept backups
        elif os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            self._remove(path)

    def delete_backups(self, appid: Optional[int] = None) -> Dict[str, int]:
        """Deletes the backups of one game (or all games). Uninstall then has nothing to restore.

        The game's own files that an installed Luma mod replaced stay: without
        them, uninstalling the mod would leave the game without those files.
        """
        info = self.backup_info(appid)
        kept = self._kept_backups(appid)
        for directory in self._backup_dirs(appid):
            self._delete_except(directory, kept)
        for key, rec in self.state.items():
            if appid is None or key == str(appid):
                rec["backups"] = [e for e in rec.get("backups") or [] if e.get("game_file")]
                left = {e.get("original") for e in rec["backups"]}
                rec["moved_aside"] = [n for n in rec.get("moved_aside") or [] if n in left]
        self._save()
        return info

    def apply_gamepad(self, enabled: bool) -> int:
        """Turns controller access to the ReShade menu on or off in every install.

        On: GamepadNavigation=1 where the ini has no such entry. Off: removes the
        entries this plugin added (a value the user set stays). Returns the number
        of games changed.
        """
        changed = 0
        for rec in list(self.state.values()):  # an install may add a record meanwhile
            ini_rec = rec.get("ini")
            target = rec.get("target_dir")
            if not ini_rec or not target or not rec.get("reshade"):
                continue
            path = find_case_insensitive(target, ini_rec.get("file") or INI_NAME)
            if not path or not os.path.isfile(path):
                continue
            try:
                with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
                    doc = ini.IniFile(fh.read())
                current = doc.get(GAMEPAD_SECTION, GAMEPAD_KEY)
                if enabled and current is None:
                    doc.set(GAMEPAD_SECTION, GAMEPAD_KEY, "1")
                    ini_rec["gamepad"] = True
                elif not enabled and ini_rec.get("gamepad") and current == "1":
                    doc.remove(GAMEPAD_SECTION, GAMEPAD_KEY)
                    ini_rec["gamepad"] = False
                else:
                    continue
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    fh.write(doc.text())
                changed += 1
            except OSError as err:
                if self.log:
                    self.log.warning("Could not update %s: %s", path, err)
        if changed:
            self._save()
        return changed

    def set_launch_env(self, appid: int, env: List[str]) -> None:
        """Remembers which environment variables the plugin added to the launch options."""
        rec = self.record(appid)
        if rec is None:
            return
        launch = rec.setdefault("launch", {})
        if sorted(launch.get("env") or []) != sorted(env):
            launch["env"] = sorted(env)
            self._save()

    def set_extra(self, appid: int, key: str, value: Any) -> None:
        """Stores a plugin-level flag in the game's record."""
        rec = self.record(appid)
        if rec is not None and rec.get(key) != value:
            rec[key] = value
            self._save()

    def note_launch_preexisting(self, appid: int, preexisting: bool) -> None:
        """Remembers, once per DLL name, whether its override was in the launch options before us."""
        rec = self.record(appid)
        launch = (rec or {}).get("launch") or {}
        if rec is None or not launch.get("dll") or "preexisting" in launch:
            return
        launch["preexisting"] = bool(preexisting)
        self._save()

    def hdr_answered(self, appid: int) -> None:
        """"Did HDR work?" was answered; it is not asked again for this mod."""
        addon = (self.record(appid) or {}).get("addon")
        if addon and addon.get("ask_hdr"):
            addon["ask_hdr"] = None
            self._save()

    async def remove_addon(self, appid: int) -> Dict[str, Any]:
        rec = self.record(appid)
        if not rec or not rec.get("addon"):
            return {"ok": True, "status": self.status(appid)}
        self._remove(find_case_insensitive(rec["target_dir"], rec["addon"]["file"]))
        self._remove_luma(rec, rec["target_dir"], restore=True)
        rec["addon"] = None
        rec["updated_at"] = time.time()
        self._save()
        return {"ok": True, "status": self.status(appid)}

    async def uninstall(self, appid: int, keep_config: bool = False) -> Dict[str, Any]:
        """Removes everything the plugin installed. `keep_config` keeps ReShade.ini
        (and with it the RenoDX settings) when the install is only being moved."""
        rec = self.record(appid)
        if not rec:
            raise InstallError("ReShade was not installed by this plugin for this game.")
        target = rec["target_dir"]
        removed: List[str] = []
        loader = rec.get("loader") or {}
        if rec.get("mode") == "optiscaler" and loader.get("ini"):
            ini_file = find_case_insensitive(target, loader["ini"])
            if ini_file and _load_reshade(ini_file) == "true" and loader.get("previous") != "true":
                _set_load_reshade(ini_file, loader.get("previous") or "auto")
        rs = rec.get("reshade") or {}
        if rs.get("file"):
            path = find_case_insensitive(target, rs["file"])
            if path and self._is_ours(path, rec) and self._remove(path):
                removed.append(os.path.basename(path))
            # Decky Framegen moves a proxy DLL it replaces to "<name>.b": that copy is ours too.
            aside = find_case_insensitive(target, rs["file"] + ".b")
            if aside and rs.get("sha256") and _sha256(aside) == rs["sha256"] and self._remove(aside):
                removed.append(os.path.basename(aside))
        addon = rec.get("addon") or {}
        if addon.get("file") and self._remove(find_case_insensitive(target, addon["file"])):
            removed.append(addon["file"])
        removed += self._remove_luma(rec, target, restore=False)  # its backups come back below
        ini_rec = rec.get("ini") or {}
        ini_path = find_case_insensitive(target, ini_rec.get("file") or INI_NAME)
        if not keep_config and ini_rec.get("created") and self._remove(ini_path):
            removed.append(ini_rec.get("file") or INI_NAME)
        elif not keep_config and ini_path and ini_rec.get("gamepad"):
            # Someone else's ini: take back only the controller entry this plugin added.
            try:
                with open(ini_path, "r", encoding="utf-8", errors="replace", newline="") as fh:
                    doc = ini.IniFile(fh.read())
                if doc.get(GAMEPAD_SECTION, GAMEPAD_KEY) == "1" and doc.remove(GAMEPAD_SECTION, GAMEPAD_KEY):
                    with open(ini_path, "w", encoding="utf-8", newline="") as fh:
                        fh.write(doc.text())
            except OSError:
                pass
        for log in RESHADE_LOGS:
            if self._remove(find_case_insensitive(target, log)):
                removed.append(log)
        restored = self._restore(rec, target, list(rec.get("backups") or []))
        launch = rec.get("launch") or {}
        del self.state[str(appid)]
        self._save()
        return {
            "ok": True,
            "removed": removed,
            "restored": restored,
            "launch_dll": None if launch.get("preexisting") else launch.get("dll"),
            "launch_env": list(launch.get("env") or []),
            "loader_dll": loader.get("dll") if rec.get("mode") == "optiscaler" else None,
        }
