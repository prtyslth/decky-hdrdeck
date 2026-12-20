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

from . import compat, gameinfo, ini, pe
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
            "launch_env": list((rec.get("launch") or {}).get("env") or []),
            "installed_at": rec.get("installed_at"),
            "updated_at": rec.get("updated_at"),
            "missing_files": missing,
            "mode": rec.get("mode") or "proxy",
            "loader": (rec.get("loader") or {}).get("label"),
            "problems": self._problems(rec),
        }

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
        dest = os.path.join(backup_dir, f"{int(time.time())}-{os.path.basename(path)}")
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

        if progress:
            await progress(f"Downloading {name}…", None)
        try:
            await self.http.download(url, dest, progress=on_chunk, max_bytes=256 * 1024 * 1024)
        except HttpError as err:
            raise InstallError(f"Downloading the RenoDX mod failed: {err}") from err
        return dest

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
        version: Optional[str] = None
        if opts.reshade:
            if progress:
                await progress("Preparing ReShade…", None)
            try:
                version = await self.reshade.ensure(game.reshade_version, progress)
            except ReShadeError as err:
                raise InstallError(str(err)) from err

        addon_source: Optional[str] = None
        addon_url: Optional[str] = None
        addon_title = ""
        if opts.renodx:
            match = game.match
            if opts.local_addon:
                addon_source = opts.local_addon
                if not os.path.isfile(addon_source):
                    raise InstallError(f"File not found: {addon_source}")
                addon_title = os.path.basename(addon_source)
            else:
                addon_url = match.url64 if is64 else match.url32
                if not addon_url:
                    if match.url32 if is64 else match.url64:
                        raise InstallError(
                            f"{match.title} is only available as a {'32' if is64 else '64'}-bit addon, "
                            f"but the game is {'64' if is64 else '32'}-bit."
                        )
                    raise InstallError(
                        f"{match.title} has no direct download. Get the .addon file from the mod page "
                        "and use 'Install addon from file' under Advanced."
                    )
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
                raise

        # ---- Phase 2: write to the game folder --------------------------------
        if progress:
            await progress("Installing…", None)
        old_launch = (old or {}).get("launch") or {}
        # An override the user had before installing is theirs: never hand it out for removal.
        previous_launch_dll = None if old_launch.get("preexisting") else old_launch.get("dll")
        previous_env = list(old_launch.get("env") or [])
        carried_addon: Optional[Dict[str, Any]] = None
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
            backups_before = len(rec.get("backups") or [])

            if opts.reshade and version:
                dest = os.path.join(target, dll_name)
                staged = self._stage(self.reshade.dll_path(version, is64), dest)  # fails before anything is replaced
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
                rec["reshade"] = {"version": version, "file": dll_name, "bits": 64 if is64 else 32, "sha256": sha256_file(dest)}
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
                # Other RenoDX game mods would load next to this one; RenoDX tools stay.
                self._backup_all(game.appid, rec, target, gameinfo.renodx_addons(target, [name]))
                if addon_url or carried_addon:
                    self._remove(addon_source)
                rec["addon"] = {
                    **(carried_addon or {
                        "url": addon_url,
                        "title": addon_title,
                        "kind": "local" if opts.local_addon else game.match.kind,
                        "mod_name": getattr(game.match, "mod_name", None),
                        "generic_id": getattr(game.match, "generic_id", None),
                    }),
                    "file": name,
                    "sha256": sha256_file(dest),
                }
        except OSError as err:
            raise InstallError(f"Could not write to the game folder ({err.strerror or err}). Is the disk full or read-only?") from err
        rec["updated_at"] = time.time()
        if opts.discard_conflicts:
            # Backed up above so a failed install could put them back; now they can go.
            fresh = (rec.get("backups") or [])[backups_before:]
            for entry in fresh:
                self._remove(entry.get("backup"))
            rec["backups"] = (rec.get("backups") or [])[:backups_before]
            gone = {e.get("original") for e in fresh}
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
        }

    def _backup_all(self, appid: int, rec: Dict[str, Any], target: str, names: List[str]) -> List[str]:
        """Moves files of other installs aside (restored on uninstall) and saves the record."""
        moved = []
        for name in names:
            path = find_case_insensitive(target, name)
            if path and os.path.isfile(path):
                self._backup(appid, path, rec)
                moved.append(os.path.basename(path))
        if moved:
            rec.setdefault("moved_aside", [])
            rec["moved_aside"] = sorted(set(rec["moved_aside"]) | set(moved))
            self.state[str(appid)] = rec
            self._save()
        return moved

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

    def backup_info(self, appid: Optional[int] = None) -> Dict[str, int]:
        """{"files": count, "bytes": size} of the backups of one game (or all games)."""
        files = size = 0
        for directory in self._backup_dirs(appid):
            for base, _dirs, names in os.walk(directory):
                for name in names:
                    files += 1
                    try:
                        size += os.lstat(os.path.join(base, name)).st_size
                    except OSError:
                        pass
        return {"files": files, "bytes": size}

    def delete_backups(self, appid: Optional[int] = None) -> Dict[str, int]:
        """Deletes the backups of one game (or all games). Uninstall then has nothing to restore."""
        info = self.backup_info(appid)
        for directory in self._backup_dirs(appid):
            shutil.rmtree(directory, ignore_errors=True)
        for key, rec in self.state.items():
            if appid is None or key == str(appid):
                rec["backups"] = []
                rec["moved_aside"] = []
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

    async def remove_addon(self, appid: int) -> Dict[str, Any]:
        rec = self.record(appid)
        if not rec or not rec.get("addon"):
            return {"ok": True, "status": self.status(appid)}
        self._remove(find_case_insensitive(rec["target_dir"], rec["addon"]["file"]))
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
        restored: List[str] = []
        for backup in reversed(rec.get("backups") or []):  # newest first
            src, original = backup.get("backup"), backup.get("original")
            if not (src and original and os.path.isfile(src)):
                continue
            # A file that is (still) in place wins; its backup stays in the data folder.
            if os.path.isdir(target) and not find_case_insensitive(target, original):
                shutil.move(src, os.path.join(target, original))
                restored.append(original)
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
