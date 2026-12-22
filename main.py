"""Decky backend for HDRDeck.

The frontend calls the async methods of `Plugin` via @decky/api `callable`.
All heavy lifting lives in py_modules/hdrdeck.
"""

import asyncio
import os
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import decky

from hdrdeck import cleanup, compat, gameinfo, ini, launchopts, logcheck, luma, protonlog, shortcuts, steam
from hdrdeck.anticheatdb import AntiCheatList
from hdrdeck.installer import GameContext, InstallError, InstallOptions, Installer
from hdrdeck.net import Http
from hdrdeck.news import News, mod_update
from hdrdeck.renodx import CatalogStore, Match, match_game
from hdrdeck.reshade import ReShadeError, ReShadeManager, version_key
from hdrdeck.selfupdate import UpdateChecker
from hdrdeck.util import find_case_insensitive, load_json, normalize_name, save_json

SCAN_VERSION = 7
RESHADE_CHECK_TTL = 6 * 3600
# Earlier versions could add DXVK_HDR=1; Steam sets it itself when HDR is on.
LEGACY_ENV = ("DXVK_HDR",)
DEFAULT_SETTINGS: Dict[str, Any] = {
    "manage_launch_options": True,
    "use_rhi_manifest": True,
    "show_all_games": False,
    # GamepadNavigation=1 in ReShade.ini: L1 + R1 + Start opens the ReShade menu.
    "reshade_gamepad": True,
    # A toast for new mods, mod updates and installs a game update broke.
    "notify_news": True,
    # Luma mods and non-Steam games. Whatever is installed keeps working without it.
    "experimental": False,
}
# Names ReShade exports entry points for (there is no d3d8 proxy).
# Proton installs these as native DLLs (DXVK, VKD3D-Proton), and Windows load
# order finds the game folder's copy first: ReShade under these names loads
# without a WINEDLLOVERRIDES entry. Other names (dinput8, opengl32, winmm, ...)
# are Wine built-ins and need "=n,b". So does everything under WineD3D.
PROTON_NATIVE_DLLS = {"dxgi", "d3d8", "d3d9", "d3d10core", "d3d11", "d3d12", "d3d12core"}
DLL_CHOICES = ["dxgi.dll", "d3d11.dll", "d3d12.dll", "d3d10.dll", "d3d9.dll", "opengl32.dll", "dinput8.dll"]


def _mtime(path: Optional[str]) -> Optional[int]:
    try:
        return os.stat(path).st_mtime_ns if path else None
    except OSError:
        return None


def _is_ue_extended_file(name: Optional[str]) -> bool:
    return bool(name) and name.lower().startswith("renodx-ue-extended.")


def _scan_from_dict(data: Dict[str, Any]) -> gameinfo.GameScan:
    data = dict(data)
    data.pop("engine_label", None)
    candidates = [gameinfo.ExeCandidate(**c) for c in data.pop("candidates", [])]
    scan = gameinfo.GameScan(**data)
    scan.candidates = candidates
    return scan


def _is_luma_choice(choice: Optional[str]) -> bool:
    return bool(choice) and str(choice).startswith((luma.CHOICE_PREFIX, luma.GENERIC_PREFIX))


class Plugin:
    def __init__(self) -> None:
        self.home = decky.DECKY_USER_HOME
        self.settings_dir = decky.DECKY_PLUGIN_SETTINGS_DIR
        self.runtime_dir = decky.DECKY_PLUGIN_RUNTIME_DIR
        os.makedirs(self.settings_dir, exist_ok=True)
        os.makedirs(self.runtime_dir, exist_ok=True)
        self.downloads_dir = os.path.join(self.home, "Downloads")

        self.settings_path = os.path.join(self.settings_dir, "settings.json")
        self.settings: Dict[str, Any] = {**DEFAULT_SETTINGS, **load_json(self.settings_path, {})}
        self.settings.setdefault("games", {})
        self.settings.pop("seen_version", None)  # removed with the dialogs that opened by themselves
        self.settings.pop("dxvk_hdr", None)  # setting removed: Steam sets DXVK_HDR itself

        self.http = Http()
        self.reshade = ReShadeManager(os.path.join(self.runtime_dir, "reshade"), self.http, [self.downloads_dir], decky.logger)
        self.catalog = CatalogStore(
            os.path.join(self.runtime_dir, "catalog"), self.http, decky.logger, bool(self.settings["use_rhi_manifest"])
        )
        self.anticheat = AntiCheatList(os.path.join(self.runtime_dir, "catalog"), self.http, decky.logger)
        self.installer = Installer(
            os.path.join(self.settings_dir, "installs.json"), self.runtime_dir, self.reshade, self.http, decky.logger
        )
        self.news = News(os.path.join(self.settings_dir, "news.json"))
        self.scan_cache_path = os.path.join(self.runtime_dir, "scan-cache.json")
        self.scan_cache: Dict[str, Any] = load_json(self.scan_cache_path, {})
        self._scan_dirty = False
        self.apps: Dict[int, steam.SteamApp] = {}
        self.lock = asyncio.Lock()
        self.latest_reshade: Optional[str] = None
        self.busy: Optional[str] = None
        self._batch: Optional[Tuple[int, int]] = None  # (index, total) during "Update all"
        self._refresh_task: Optional["asyncio.Task[Any]"] = None
        self.updates = UpdateChecker(self.http, getattr(decky, "DECKY_PLUGIN_VERSION", "dev"))

    # ------------------------------------------------------------------ utils
    async def _emit(self, event: str, payload: Dict[str, Any]) -> None:
        try:
            await decky.emit(event, payload)
        except Exception:  # the UI may simply not be listening
            pass

    async def _progress(self, appid: int, message: str, fraction: Optional[float] = None) -> None:
        if self._batch and self._batch[1] > 1:
            # Part of "Update all": "(2/7) …" and the bar covers the whole batch.
            index, total = self._batch
            message = f"({index + 1}/{total}) {message}"
            fraction = (index + min(1.0, max(0.0, fraction or 0.0))) / total
        self.busy = message
        await self._emit("hdrdeck_progress", {"appid": appid, "message": message, "fraction": fraction})

    def _save_settings(self) -> None:
        save_json(self.settings_path, self.settings)

    def _save_scan_cache(self) -> None:
        if not self._scan_dirty:
            return
        try:
            save_json(self.scan_cache_path, self.scan_cache)
            self._scan_dirty = False
        except OSError as err:  # only a cache; never fail an action over it
            decky.logger.warning("Could not save the scan cache: %s", err)

    def _prefs(self, appid: int) -> Dict[str, Any]:
        return dict(self.settings["games"].get(str(appid)) or {})

    async def _run(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(None, fn, *args)

    async def _load_apps(self) -> List[steam.SteamApp]:
        def work() -> List[steam.SteamApp]:
            apps = steam.installed_apps(self.home)
            try:
                found = shortcuts.shortcut_games(self.home, apps)
                # Without the setting, only those HDRDeck is installed in, to update or uninstall.
                apps += [a for a in found if self.settings["experimental"] or self.installer.record(a.appid)]
            except Exception:  # never lose the Steam games over these
                decky.logger.exception("Could not read the non-Steam games")
            return sorted(apps, key=lambda a: a.name.lower())

        apps = await self._run(work)
        # During the download after a switch to Proton, Steam can list a game as not installed.
        found_ids = {a.appid for a in apps}
        apps += [a for a in self.apps.values() if a.appid not in found_ids and self._becoming_windows(a)]
        apps.sort(key=lambda a: a.name.lower())
        self.apps = {a.appid: a for a in apps}
        return apps

    def _becoming_windows(self, app: steam.SteamApp) -> bool:
        """The Linux version was there at the last look, and Steam is not done with an update since."""
        cached = self.scan_cache.get(str(app.appid))
        if app.shortcut or not cached or cached["scan"].get("has_windows_exe"):
            return False
        manifest = os.path.join(app.library, "steamapps", f"appmanifest_{app.appid}.acf")
        if not os.path.isfile(manifest):
            return False  # uninstalled
        now = steam.read_app_manifest(manifest, app.library)
        return now is None or now.updating

    async def _app(self, appid: int) -> steam.SteamApp:
        appid = int(appid)
        if appid not in self.apps:
            await self._load_apps()
        if appid not in self.apps:
            raise InstallError("This game is not installed (any more).")
        return self.apps[appid]

    # ------------------------------------------------------------- catalog
    async def _refresh_catalog(self, force: bool = False, notify: bool = True) -> bool:
        listed = await self.anticheat.refresh(force)
        try:
            changed = await self.catalog.refresh(force)
        except Exception as err:
            decky.logger.warning("Catalog refresh failed: %s", err)
            changed = False
        changed = changed or listed
        if changed and notify:
            await self._emit("hdrdeck_catalog", self.catalog.summary())
        return changed

    def _refreshing(self) -> bool:
        return self._refresh_task is not None and not self._refresh_task.done()

    async def _ensure_catalog(self) -> None:
        """Makes sure a mod list is loaded without making the UI wait for it.

        With a cached list the call returns at once and a stale list is renewed
        in the background (announced by an "hdrdeck_catalog" event). Only the
        very first run, with nothing cached, waits for the download.
        """
        loop = asyncio.get_running_loop()
        if self.catalog.catalog.mods:
            if not self._refreshing() and (self.catalog.should_refresh() or self.anticheat.stale()):
                self._refresh_task = loop.create_task(self._refresh_catalog())
            return
        if not self._refreshing():
            if not self.catalog.should_refresh():
                return
            self._refresh_task = loop.create_task(self._refresh_catalog(notify=False))
        await asyncio.shield(self._refresh_task)

    # ---------------------------------------------------------------- scan
    def _scan_inputs(self, app: steam.SteamApp) -> Dict[str, Any]:
        ov = self.catalog.overrides
        prefs = self._prefs(app.appid)
        return {
            "subpath": prefs.get("subpath") or ov.get("installPathOverrides", app.name) or None,
            "api": ov.get("graphicsApiOverrides", app.name) or None,
            "bits": ov.bits(app.name),
        }

    async def _scan(self, app: steam.SteamApp, force: bool = False) -> gameinfo.GameScan:
        inputs = self._scan_inputs(app)
        key = f"{SCAN_VERSION}|{app.install_path}|{app.buildid}|{app.last_updated}|{inputs}"
        cached = self.scan_cache.get(str(app.appid))
        if self._becoming_windows(app):
            key, force = cached["key"], False  # an .exe can be there before the rest of the game
            cached = {**cached, "mtime": _mtime(cached["scan"].get("target_dir"))}
        # Another tool (e.g. HelixSR) adding files to the game folder changes its
        # modification time, so the cached scan is not trusted after that.
        if not force and cached and cached.get("key") == key and cached.get("mtime") == _mtime(cached["scan"].get("target_dir")):
            try:
                return self._with_known_anticheat(_scan_from_dict(cached["scan"]), app)
            except (TypeError, KeyError):
                pass
        def work() -> gameinfo.GameScan:
            result = gameinfo.scan_game(
                app.install_path, app.name, app.installdir, inputs["subpath"], inputs["api"], inputs["bits"]
            )
            result.mods = [f.to_dict() for f in cleanup.find_mods(app.install_path, self._mod_dirs(app, result))]
            return result

        scan = await self._run(work)
        self.scan_cache[str(app.appid)] = {"key": key, "scan": scan.to_dict(), "mtime": _mtime(scan.target_dir)}
        self._scan_dirty = True
        return self._with_known_anticheat(scan, app)

    def _with_known_anticheat(self, scan: gameinfo.GameScan, app: steam.SteamApp) -> gameinfo.GameScan:
        listed = self.anticheat.names(app.appid)
        if app.shortcut:
            # Only the .exe is known, so the game's folder may be an inner one like bin/x64.
            listed = gameinfo.anticheat_in(shortcuts.parent_dirs(app, self.home))
            for name in (app.name, app.installdir):
                known = gameinfo.KNOWN_ANTICHEAT_NAMES.get(normalize_name(name))
                listed += self.anticheat.by_name(name) + ([known] if known else [])
        return gameinfo.add_known_anticheat(scan, app.appid, listed)

    @staticmethod
    def _reset_files(app: steam.SteamApp, scan: gameinfo.GameScan) -> List[Dict[str, Any]]:
        """What "Reset game" removes. Steam cannot put files back in a non-Steam game, so
        there only tools go that never come with a game."""
        return [m for m in scan.mods if not app.shortcut or m["tool"] in cleanup.HDR_TOOLS]

    @staticmethod
    def _mod_dirs(app: steam.SteamApp, scan: gameinfo.GameScan) -> List[str]:
        """Folders mod tools are looked for in: the install folder and those of the game's executables."""
        dirs = [scan.target_dir] if scan.target_dir else []
        dirs += [os.path.join(app.install_path, os.path.dirname(c.rel)) for c in scan.candidates]
        return dirs

    def _other_mods(self, app: steam.SteamApp, scan: gameinfo.GameScan) -> List[Dict[str, Any]]:
        """Mod files in the game that HDRDeck did not install."""
        rec = self.installer.record(app.appid) or {}
        ours = set()
        if rec.get("target_dir"):
            def rel(name: str) -> str:
                return os.path.relpath(os.path.join(rec["target_dir"], name), app.install_path).replace(os.sep, "/").lower()

            for name in cleanup.NAMED_FILES["ReShade"]:
                ours.add(rel(name))
            for name in ((rec.get("reshade") or {}).get("file"), (rec.get("addon") or {}).get("file"), (rec.get("ini") or {}).get("file")):
                if name:
                    ours.add(rel(name))
            lum = rec.get("luma") or {}
            for name in list(lum.get("dirs") or []) + [e["rel"] for e in lum.get("files") or []]:
                ours.add(rel(name))
        return [m for m in scan.mods if m["rel"].lower() not in ours]

    def _pick(self, app: steam.SteamApp, scan: gameinfo.GameScan) -> Dict[str, Any]:
        """The mod for a game: {"match", "alternative" (the other kind, or None), "alternative_id",
        "hidden_luma" (its only mod, while experimental features are off)}.

        Automatic keeps the kind of mod that is installed, so an update never swaps
        RenoDX for Luma or back. Otherwise RenoDX comes first (luma.prefer).
        """
        ov = self.catalog.overrides
        choice = self._mod_choice(app.appid)
        luma_choice = _is_luma_choice(choice)
        renodx_match = match_game(app.name, app.installdir, scan.engine, self.catalog.catalog, ov, None if luma_choice else choice)
        if not self._luma_on(app.appid):
            hidden = None
            if renodx_match.kind == "none" and not renodx_match.manual:
                hidden = luma.match_game(app.name, app.installdir, self.catalog.luma, ov)
            return {"match": renodx_match, "alternative": None, "alternative_id": None, "hidden_luma": hidden}
        installed = self._addon_record(app.appid)
        luma_match: Optional[Match] = None
        if luma_choice:
            luma_match = luma.match_game(app.name, app.installdir, self.catalog.luma, ov, choice)
        elif choice in (None, "", "auto") and installed.get("kind") == "luma":
            luma_match = luma.match_game(app.name, app.installdir, self.catalog.luma, ov)
            if not luma_match or (luma_match.mod_name, luma_match.generic_id) != (installed.get("mod_name"), installed.get("generic_id")):
                luma_match = self._installed_luma(app, installed)
        else:
            luma_match = luma.match_game(app.name, app.installdir, self.catalog.luma, ov)

        if luma_choice and luma_match and luma_match.manual:
            match = luma_match
        elif choice not in (None, "", "auto"):
            match = renodx_match
        elif installed.get("kind") == "luma" and luma_match:
            match = luma_match
        elif installed.get("kind") in ("named", "generic", "local"):
            match = renodx_match
        else:
            blocker = self._luma_blocker(app, scan, luma_match) if luma_match else None
            match = luma_match if luma_match and luma.prefer(renodx_match, luma_match, blocker) else renodx_match

        alternative: Optional[Match] = None
        alternative_id: Optional[str] = None
        if match is renodx_match and luma_match:
            alternative = luma_match
            alternative_id = (luma.GENERIC_PREFIX + luma_match.generic_id) if luma_match.generic_id else luma.CHOICE_PREFIX + str(luma_match.mod_name)
        elif match is not renodx_match and renodx_match.kind in ("named", "generic"):
            alternative = renodx_match
            alternative_id = f"generic:{renodx_match.generic_id}" if renodx_match.kind == "generic" else f"named:{renodx_match.mod_name}"
        return {"match": match, "alternative": alternative, "alternative_id": alternative_id, "hidden_luma": None}

    def _luma_on(self, appid: int) -> bool:
        """Luma mods are an experimental feature; an installed one stays, whatever the setting says."""
        return bool(self.settings["experimental"]) or self._addon_record(appid).get("kind") == "luma"

    def _mod_choice(self, appid: int) -> Optional[str]:
        """The mod the user picked. A Luma mod counts as Automatic while Luma is off."""
        choice = self._prefs(appid).get("mod_choice")
        return None if _is_luma_choice(choice) and not self._luma_on(appid) else choice

    def _luma_blocker(self, app: steam.SteamApp, scan: gameinfo.GameScan, match: Match) -> Optional[str]:
        loader = bool(scan.optiscaler and scan.optiscaler.get("dll"))
        return luma.auto_blocker(match, self.catalog.overrides, app.name, scan.dll_name, scan.is64 is not False, loader)

    def _luma_caution(self, app: steam.SteamApp, scan: gameinfo.GameScan, match: Match) -> Optional[str]:
        """What to know before installing this Luma mod."""
        return luma.CAUTIONS.get(self._luma_blocker(app, scan, match) or "") if match.kind == "luma" else None

    def _wrapper(self, app: steam.SteamApp, scan: gameinfo.GameScan, match: Match) -> Optional[Dict[str, str]]:
        """A DirectX wrapper the mod asks for: {"tool", "title", "text"}."""
        if match.kind == "luma" and luma.needs_dgvoodoo(self.catalog.overrides, app.name):
            return {"tool": "dgVoodoo", "title": "Needs dgVoodoo", "text":
                    f"The Luma mod for {app.name} needs dgVoodoo, which turns the game's DirectX 9 into DirectX 11. "
                    "HDRDeck does not install dgVoodoo."}
        if match.kind == "luma" and scan.dll_name == "d3d9.dll":
            return {"tool": "dgVoodoo", "title": "May need dgVoodoo", "text":
                    "This game looks like a DirectX 9 one, and Luma works with DirectX 11. The mod may need a wrapper like "
                    "dgVoodoo, which HDRDeck does not install. The mod's page says what it needs."}
        if match.generic_id == "sourceengine" or (match.kind in ("named", "generic") and "dxvk" in match.notes.lower()):
            return {"tool": "DXVK", "title": "DXVK: nothing to add", "text":
                    "The mod's instructions ask for DXVK, but that is for Windows: Proton already uses it. "
                    "If HDR doesn't work, the RenoDX wiki suggests a Proton version like GE-Proton."}
        return None

    def _installed_luma(self, app: steam.SteamApp, installed: Dict[str, Any]) -> Optional[Match]:
        """The installed Luma mod, which Automatic keeps: one picked by hand, or one no longer on the wiki."""
        if installed.get("generic_id"):
            sticky = luma.GENERIC_PREFIX + installed["generic_id"]
        else:
            sticky = luma.CHOICE_PREFIX + str(installed.get("mod_name") or "")
        found = luma.match_game(app.name, app.installdir, self.catalog.luma, self.catalog.overrides, sticky)
        if found and found.manual:  # found by that name, not matched some other way
            found.manual, found.reason = False, "installed"
            return found
        url = installed.get("url")
        if not url:
            return None
        # Gone from the wiki, or the list could not be read: keep updating from where it came from.
        bits = ((self.installer.record(app.appid) or {}).get("reshade") or {}).get("bits")
        return Match(
            kind="luma",
            title=str(installed.get("title") or "Luma mod"),
            mod_name=installed.get("mod_name"),
            generic_id=installed.get("generic_id"),
            url64=None if bits == 32 else url,
            url32=url if bits == 32 else None,
            reason="installed",
        )

    def _context(self, app: steam.SteamApp, scan: gameinfo.GameScan) -> GameContext:
        ov = self.catalog.overrides
        picked = self._pick(app, scan)
        match = picked["match"]
        is_luma = match.kind == "luma"
        pinned = ov.get("legacyReShadeVersions", app.name)
        ini_overrides = ov.get("renodxIniOverrides", app.name)
        blocked = None
        if is_luma and luma.needs_dgvoodoo(ov, app.name):
            blocked = (self._wrapper(app, scan, match) or {}).get("text")
        elif is_luma and match.downloadable and not (match.url32 if scan.is64 is False else match.url64):
            has, needs = (64, 32) if scan.is64 is False else (32, 64)
            blocked = f"{match.title} is only available as a {has}-bit Luma mod, but the game is {needs}-bit."
        return GameContext(
            appid=app.appid,
            name=app.name,
            root=app.install_path,
            scan=scan,
            match=match,
            reshade_version=pinned if isinstance(pinned, str) and not is_luma else None,
            ini_overrides=ini_overrides if isinstance(ini_overrides, dict) and not is_luma else {},
            blocked=blocked,
        )

    def _effective_dll(self, app: steam.SteamApp, scan: gameinfo.GameScan) -> Optional[str]:
        prefs = self._prefs(app.appid)
        if prefs.get("dll_name"):
            return prefs["dll_name"]
        manifest = self.catalog.overrides.get("dllNameOverrides", app.name)
        if luma.needs_dgvoodoo(self.catalog.overrides, app.name) and not any(m["tool"] == "dgVoodoo" for m in scan.mods):
            manifest = None  # RHI's name is for the game with dgVoodoo; without it, DirectX 9 loads another one
        if isinstance(manifest, dict) and manifest.get("reshade"):
            return str(manifest["reshade"])
        return scan.dll_name

    def _install_plan(
        self, app: steam.SteamApp, scan: gameinfo.GameScan, status: Dict[str, Any], is_luma: bool
    ) -> Tuple[Optional[str], Optional[Dict[str, Any]], List[str], List[str]]:
        """What an install would do: ReShade's DLL name, the loader that loads it (OptiScaler or
        HelixSR Scaler, which stay as they are), and the files of other installs it would move to
        the backups (restored on uninstall)."""
        installed_dll = (status.get("dll_name") or "").lower()
        foreign = {name: kind for name, kind in scan.existing_proxies.items() if name.lower() != installed_dll}
        dll_name = self._effective_dll(app, scan)
        loader = scan.optiscaler if scan.optiscaler and scan.optiscaler.get("dll") and scan.is64 is not False else None
        if loader:
            # ReShade goes next to it as ReShade64.dll and is loaded by it (see installer).
            dll_name = gameinfo.RESHADE_VIA_OPTISCALER
            foreign.pop(loader["dll"], None)
        keep = [n for n in (status.get("dll_name"), loader["dll"] if loader else None) if n]
        moves_reshade = set(gameinfo.foreign_reshade(scan.target_dir, keep))
        if dll_name:
            moves_reshade |= {name for name in foreign if name.lower() == dll_name.lower()}
        keep_addon = [status["addon_file"]] if status.get("addon_file") else []
        moves_addons = gameinfo.renodx_addons(scan.target_dir, keep_addon) + gameinfo.luma_addons(scan.target_dir, keep_addon)
        if is_luma and not status.get("luma_dirs") and scan.target_dir:
            # Another Luma install's folder is moved aside with it.
            folder = find_case_insensitive(scan.target_dir, "Luma")
            if folder and os.path.isdir(folder):
                moves_addons.append(os.path.basename(folder) + "/")
        if self._prefs(app.appid).get("mod_choice") == "keep":
            moves_addons = []  # the user keeps their own RenoDX mod
        return dll_name, loader, sorted(moves_reshade), moves_addons

    def _summary(self, app: steam.SteamApp, scan: gameinfo.GameScan, ctx: GameContext) -> Dict[str, Any]:
        rec = self.installer.record(app.appid) or {}
        return {
            "appid": app.appid,
            "name": app.name,
            "has_exe": scan.has_windows_exe,
            "mod_kind": ctx.match.kind,
            "mod_downloadable": ctx.match.downloadable,
            "installed": bool(rec),
            "addon_installed": bool(rec.get("addon")),
            "addon_kind": (rec.get("addon") or {}).get("kind"),
            "reshade_version": (rec.get("reshade") or {}).get("version"),
            "needs_dgvoodoo": ctx.match.kind == "luma" and luma.needs_dgvoodoo(self.catalog.overrides, app.name),
            "caution": None if rec else self._luma_caution(app, scan, ctx.match),
            "other_mods": cleanup.tools(cleanup.ModFile(**m) for m in self._other_mods(app, scan)),
            "mod_title": ctx.match.title if ctx.match.kind != "none" else None,
            "anticheat": list(scan.anticheat),
            # ReShade can go in (a DLL name for its API, nothing blocking the mod).
            "can_install": scan.has_windows_exe and bool(scan.dll_name) and not ctx.blocked,
            **self._bulk_info(app, scan, ctx, bool(rec)),
        }

    def _bulk_info(self, app: steam.SteamApp, scan: gameinfo.GameScan, ctx: GameContext, installed: bool) -> Dict[str, Any]:
        """For "Install on several games": what loads ReShade, what an install would move,
        and the notes the game page shows (the mod's notes, RHI's warnings, the HDR setting)."""
        info: Dict[str, Any] = {"loader": None, "will_move": [], "notes": [], "mod_page": None}
        if installed or ctx.match.kind == "none":
            return info
        match = ctx.match
        if not match.downloadable:
            info["mod_page"] = (match.nexus if match.kind == "luma" else None) or match.page
        ov = self.catalog.overrides
        notes: List[str] = []
        warnings = ov.get("installWarnings", app.name)
        if isinstance(warnings, dict):
            for key in ("reshade", "luma" if match.kind == "luma" else "renodx"):
                if warnings.get(key):
                    notes.append(str(warnings[key]))
        if match.notes:
            notes.append(match.notes)
        reshade_note = ov.note("reshadeGameInfo", app.name)
        if reshade_note:
            notes.append(f"ReShade: {reshade_note}")
        if match.generic_id == "ue-extended":
            plan = self._hdr_plan(app)
            hdr = "on" if plan["path"] == "game" else "off"
            notes.append(f"Turn HDR {hdr} in the game's display settings. " + str(plan.get("comment") or "").strip())
        info["notes"] = [n.strip() for n in notes if n and n.strip()]
        if scan.target_dir and os.path.isdir(scan.target_dir):
            try:
                _, loader, moves_reshade, moves_addons = self._install_plan(app, scan, {}, match.kind == "luma")
            except OSError:
                return info
            info["loader"] = loader["label"] if loader else None
            info["will_move"] = moves_reshade + moves_addons
        return info

    # ------------------------------------------------------------ lifecycle
    async def _main(self) -> None:
        decky.logger.info("HDRDeck backend started")
        try:
            # Installs made before the setting existed get it too (entries the user set stay).
            async with self.lock:
                await self._run(self.installer.apply_gamepad, bool(self.settings["reshade_gamepad"]))
        except Exception:
            decky.logger.exception("Could not apply the controller setting to ReShade.ini")

    async def _unload(self) -> None:
        if self._refreshing():
            self._refresh_task.cancel()
        self._save_scan_cache()

    async def _uninstall(self) -> None:
        # Game files are left alone on purpose: uninstalling the plugin must not
        # break games. installs.json stays in the settings dir for a reinstall.
        pass

    # ------------------------------------------------------------- frontend
    async def get_overview(self) -> Dict[str, Any]:
        return {
            "version": getattr(decky, "DECKY_PLUGIN_VERSION", "dev"),
            "settings": {k: v for k, v in self.settings.items() if k not in ("games", "proton_logs")},
            "catalog": self.catalog.summary(),
            "reshade": {"cached": self.reshade.cached_versions(), "latest": self.latest_reshade},
            "downloads_dir": self.downloads_dir,
            "installed_count": len(self.installer.state),
            "backups": self.installer.backup_info(),
            "busy": (self.busy or "Working…") if self.lock.locked() else None,
            "plugin_update": self.updates.cached(),
        }

    async def set_settings(self, values: Dict[str, Any]) -> Dict[str, Any]:
        gamepad = self.settings["reshade_gamepad"]
        turned_on = bool((values or {}).get("experimental")) and not self.settings["experimental"]
        without = await self._without_mod() if turned_on else set()
        for key, value in (values or {}).items():
            if key in DEFAULT_SETTINGS:
                self.settings[key] = bool(value)
        self.catalog.use_manifest = bool(self.settings["use_rhi_manifest"])
        self._save_settings()
        if turned_on:
            # Their Luma mods are not new, they were only hidden.
            self.news.forget(without - await self._without_mod())
            self.news.save()
        if self.settings["reshade_gamepad"] != gamepad:
            async with self.lock:  # not while an install writes the same ReShade.ini
                await self._run(self.installer.apply_gamepad, bool(self.settings["reshade_gamepad"]))
        return await self.get_overview()

    async def _without_mod(self) -> Set[int]:
        return {g["appid"] for g in await self.list_games() if g["mod_kind"] == "none"}

    async def list_games(self, force: bool = False) -> List[Dict[str, Any]]:
        """Installed games with their match/install state (scans are cached)."""
        await self._ensure_catalog()
        apps = await self._load_apps()
        result = []
        for index, app in enumerate(apps):
            if self.catalog.overrides.blacklisted(app.name):
                continue
            if force or str(app.appid) not in self.scan_cache:
                await self._emit(
                    "hdrdeck_progress",
                    {"appid": 0, "message": f"Scanning {app.name}", "fraction": (index + 1) / max(1, len(apps))},
                )
            try:
                scan = await self._scan(app, force)
            except Exception as err:
                decky.logger.warning("Scan of %s failed: %s", app.name, err)
                continue
            ctx = self._context(app, scan)
            if not scan.has_windows_exe and not self.settings["show_all_games"]:
                # A Linux version: listed when switching to the Windows one gets it a mod made for it
                # (a generic one is only a guess), or when HDRDeck was installed before a switch back.
                made_for_it = ctx.match.kind in ("named", "luma") and not ctx.blocked
                if not made_for_it and not self.installer.record(app.appid):
                    continue
            if not scan.has_windows_exe and not force:
                scan = await self._scan(app, True)  # the Windows version may have arrived meanwhile
                ctx = self._context(app, scan)
            result.append(self._summary(app, scan, ctx))
        self._save_scan_cache()
        return result

    async def windows_ready(self, appid: int) -> bool:
        """After a switch to Proton: Steam is done with the download, and the game has a Windows .exe."""
        app = await self._app(appid)
        if not app.shortcut and not os.path.isfile(os.path.join(app.library, "steamapps", f"appmanifest_{app.appid}.acf")):
            return False
        return (await self._scan(app, True)).has_windows_exe

    async def get_game(self, appid: int, rescan: bool = False) -> Dict[str, Any]:
        await self._ensure_catalog()
        app = await self._app(appid)
        scan = await self._scan(app, rescan)
        if not rescan and not scan.has_windows_exe:
            scan = await self._scan(app, True)  # the Windows version may have arrived meanwhile
        self._save_scan_cache()
        picked = self._pick(app, scan)
        ctx = self._context(app, scan)
        ov = self.catalog.overrides
        is_luma = ctx.match.kind == "luma"
        warnings = list(scan.warnings)
        install_warnings = ov.get("installWarnings", app.name)
        if isinstance(install_warnings, dict):
            keys = ("reshade", "luma" if is_luma else "renodx")
            warnings.extend(str(install_warnings[key]) for key in keys if install_warnings.get(key))
        wrapper = self._wrapper(app, scan, ctx.match)
        if ctx.blocked and ctx.blocked != (wrapper or {}).get("text"):
            warnings.append(ctx.blocked)
        caution = self._luma_caution(app, scan, ctx.match)
        if caution and caution != luma.CAUTIONS["warning"] and not self.installer.record(app.appid):
            warnings.append(caution + ".")  # RHI's own warning is in the list already
        reshade_note = ov.note("reshadeGameInfo", app.name)
        status = self.installer.status(app.appid)
        warnings.extend(status.get("problems") or [])
        dll_name, loader, moves_reshade, moves_addons = self._install_plan(app, scan, status, is_luma)
        latest = self.latest_reshade
        return {
            "appid": app.appid,
            "name": app.name,
            "install_path": app.install_path,
            "scan": scan.to_dict(),
            "dll_name": dll_name,
            "dll_choices": DLL_CHOICES,
            "loader": loader,
            "match": ctx.match.to_dict(),
            "status": status,
            "prefs": {**self._prefs(app.appid), "mod_choice": self._mod_choice(app.appid)},
            "pinned_reshade": ctx.reshade_version,
            "reshade_update": bool(
                status.get("installed")
                and latest
                and not ctx.reshade_version
                # A Luma mod needs the ReShade it came with.
                and not (status.get("reshade_source") == "luma" and status.get("addon_kind") == "luma")
                and version_key(latest) > version_key(status.get("reshade_version") or "0")
            ),
            "alternative": picked["alternative"].to_dict() if picked["alternative"] else None,
            "alternative_id": picked["alternative_id"],
            "blocked": ctx.blocked,
            "wrapper": wrapper,
            "hidden_luma": picked["hidden_luma"].title if picked["hidden_luma"] else None,
            "notes": [f"ReShade: {reshade_note}"] if reshade_note else [],
            "warnings": warnings,
            "foreign_proxies": {
                name: kind
                for name, kind in scan.existing_proxies.items()
                if name.lower() != (status.get("dll_name") or "").lower() and not (loader and name == loader["dll"])
            },
            "will_move": {"reshade": moves_reshade, "addons": moves_addons},
            "dir_choices": sorted({os.path.dirname(c.rel) or "." for c in scan.candidates}),
            "launch_hint": self._launch_options(app.appid, "", None, commit=False)["options"] if status.get("installed") else "",
            "hdr": self._sync_hdr_path(app, ctx),
            # Files of other mod tools, and everything "Reset game" would remove.
            "other_mods": self._other_mods(app, scan),
            "reset_files": self._reset_files(app, scan),
            "backups": self.installer.backup_info(app.appid),
        }

    async def set_game_prefs(self, appid: int, prefs: Dict[str, Any]) -> Dict[str, Any]:
        current = self._prefs(appid)
        for key in ("mod_choice", "dll_name", "subpath", "hdr_path"):
            if key in (prefs or {}):
                value = prefs[key]
                if value in (None, "", "auto"):
                    current.pop(key, None)
                else:
                    current[key] = str(value)
        if current:
            self.settings["games"][str(appid)] = current
        else:
            self.settings["games"].pop(str(appid), None)
        self._save_settings()
        if "hdr_path" in (prefs or {}) and self.installer.record(int(appid)):
            app = await self._app(appid)
            scan = await self._scan(app)
            self._apply_hdr_path(app, self._context(app, scan), fresh=True)  # takes effect on the next game start
        return await self.get_game(appid, rescan="subpath" in (prefs or {}))

    async def get_mod_choices(self) -> List[Dict[str, str]]:
        return [c for c in self.catalog.mod_choices() if self.settings["experimental"] or not _is_luma_choice(c["id"])]

    # ------------------------------------------------------------- actions
    async def _do_install(self, appid: int, opts: InstallOptions) -> Dict[str, Any]:
        if self.lock.locked():
            return {"ok": False, "error": f"Busy: {self.busy or 'another operation is running'}"}
        async with self.lock:
            self.busy = "Working…"
            try:
                await self._ensure_catalog()
                app = await self._app(appid)
                scan = await self._scan(app, force=True)
                if not scan.has_windows_exe:
                    raise InstallError("No Windows version of the game is installed. Switch it to Proton first.")
                ctx = self._context(app, scan)
                if opts.renodx and not opts.local_addon and ctx.match.kind == "luma":
                    opts.reshade = True  # a Luma mod comes with the ReShade it was built for
                if opts.dll_name is None:
                    opts.dll_name = self._effective_dll(app, scan)
                opts.gamepad = bool(self.settings["reshade_gamepad"])

                async def progress(message: str, fraction: Optional[float]) -> None:
                    await self._progress(app.appid, message, fraction)

                before = self.installer.record(app.appid) or {}
                had_ue_extended = _is_ue_extended_file((before.get("addon") or {}).get("file"))
                result = await self.installer.install(ctx, opts, progress)
                self._apply_hdr_path(app, ctx, fresh=not had_ue_extended)
                status = result.get("status") or {}
                maker = "Luma's ReShade" if status.get("reshade_source") == "luma" else "ReShade"
                parts = [f"{maker} {status.get('reshade_version')} as {status.get('dll_name')}"]
                if status.get("addon_file"):
                    parts.append(status["addon_file"])
                result["message"] = f"{app.name}: " + ("already up to date (" + " + ".join(parts) + ")" if result.get("up_to_date") else " + ".join(parts))
                if result.get("replaced"):
                    result["message"] += (f". Replaced the game's {', '.join(result['replaced'])} "
                                          "(kept as a backup; uninstall puts it back)")
                return result
            except (InstallError, ReShadeError) as err:
                return {"ok": False, "error": str(err)}
            except Exception as err:
                decky.logger.exception("Install failed")
                return {"ok": False, "error": f"Unexpected error: {err}"}
            finally:
                self._save_scan_cache()
                self.busy = None

    async def install(
        self,
        appid: int,
        renodx: bool = True,
        local_addon: Optional[str] = None,
        discard: bool = False,
        launch_options: Optional[str] = None,
    ) -> Dict[str, Any]:
        """`launch_options`: the game's current launch options, to spot other launchers (Decky Framegen)."""
        opts = InstallOptions(
            reshade=True,
            renodx=bool(renodx or local_addon),
            local_addon=local_addon or None,
            discard_conflicts=bool(discard),
            launchers=launchopts.launchers(launch_options or ""),
        )
        return await self._do_install(int(appid), opts)

    async def install_addon_only(self, appid: int, local_addon: Optional[str] = None, discard: bool = False) -> Dict[str, Any]:
        opts = InstallOptions(reshade=False, renodx=True, local_addon=local_addon or None, discard_conflicts=bool(discard))
        return await self._do_install(int(appid), opts)

    async def update(self, appid: int, discard: bool = False, launch_options: Optional[str] = None) -> Dict[str, Any]:
        status = self.installer.status(int(appid))
        if not status.get("installed"):
            return {"ok": False, "error": "Not installed"}
        keep_addon = bool(status.get("addon_file")) and status.get("addon_kind") != "local"
        opts = InstallOptions(
            reshade=True,
            renodx=keep_addon,
            discard_conflicts=bool(discard),
            launchers=launchopts.launchers(launch_options or ""),
            only_if_newer=True,
        )
        return await self._do_install(int(appid), opts)

    async def hdr_answered(self, appid: int) -> Dict[str, Any]:
        """The user answered "Did HDR work?"."""
        self.installer.hdr_answered(int(appid))
        return {"ok": True}

    async def check_log(self, appid: int, last_played: float = 0) -> Dict[str, Any]:
        """Reads ReShade's log of the last launch and lists what went wrong.

        `last_played` is Steam's last-played time (epoch seconds) from the frontend, to
        tell "not started since the install" apart from "ReShade did not load".
        """
        app = await self._app(int(appid))
        status = self.installer.status(app.appid)
        scan = await self._scan(app)
        dirs = [d for d in (status.get("target_dir"), scan.target_dir) if d]
        if scan.exe:
            dirs.append(os.path.dirname(os.path.join(scan.root, scan.exe)))
        installed = bool(status.get("installed"))
        loader = status.get("loader") if status.get("mode") == "optiscaler" else None
        ctx = {
            "installed": installed,
            "dll": gameinfo.RESHADE_VIA_OPTISCALER if loader else status.get("dll_name"),
            "bits": status.get("bits"),
            "addon_file": status.get("addon_file"),
            "addon_kind": {"luma": "Luma"}.get(status.get("addon_kind") or "", "RenoDX") if status.get("addon_file") else None,
            "changed_at": max(float(status.get("installed_at") or 0), float(status.get("updated_at") or 0)),
            "last_played": float(last_played or 0),
            "loader": loader,
        }
        result = await self._run(logcheck.check, dirs, ctx)
        if result.get("log"):
            result["log"] = os.path.relpath(result["log"], app.install_path).replace(os.sep, "/")
        result["proton"] = await self._check_proton_log(app, ctx, result["findings"])
        return result

    async def _check_proton_log(self, app: steam.SteamApp, ctx: Dict[str, Any], findings: List[Dict[str, str]]) -> Optional[Dict[str, Any]]:
        """Adds what Proton's log says to `findings`, when there is one of the last launch.

        "stop": HDRDeck turned the log on for this launch, so the frontend turns it off again.
        """
        path = protonlog.log_path(self.home, app.appid)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0.0
        asked_at = float(self._proton_logs().get(str(app.appid)) or 0)
        # An older launch's log says nothing about this install.
        if not ctx["installed"] or mtime < max(ctx["changed_at"], asked_at, ctx["last_played"] - logcheck.SAME_LAUNCH):
            if asked_at:
                findings.append({"level": "info", "title": "The detailed log is on", "text": "Start the game once, then check again."})
            return None
        try:
            parsed = await self._run(protonlog.parse, path)
        except OSError as err:
            findings.append({"level": "warning", "title": "Could not read Proton's log", "text": str(err)})
            return None
        findings += protonlog.findings(parsed, ctx["dll"], ctx["addon_file"])
        if any(f["level"] in ("error", "warning") for f in findings):
            findings[:] = [f for f in findings if f["title"] != "No problems found"]
        return {"log": path, "version": parsed["proton"], "stop": self._forget_proton_log(app.appid)}

    def _proton_logs(self) -> Dict[str, float]:
        """{appid: when HDRDeck turned Proton's log on for the next launch}"""
        return self.settings.setdefault("proton_logs", {})

    def _forget_proton_log(self, appid: int) -> bool:
        """True if HDRDeck had turned Proton's log on for this game."""
        if self._proton_logs().pop(str(appid), None) is None:
            return False
        self._save_settings()
        return True

    async def record_proton_log(self, appid: int, current: str) -> Dict[str, Any]:
        """Launch options that make Proton log the next launch. One the user set themselves stays theirs."""
        if launchopts.has_env(current or "", "PROTON_LOG") and str(int(appid)) not in self._proton_logs():
            return {"options": current, "changed": False}
        self._proton_logs()[str(int(appid))] = time.time()
        self._save_settings()
        options = launchopts.add_overrides(current or "", [], {"PROTON_LOG": "1"})
        return {"options": options, "changed": options != current}

    async def get_compat(self, appid: int, options: Optional[str] = None) -> Dict[str, Any]:
        """Other launchers in the game's launch options (MAKO, lsfg-vk, Decky Framegen) and what they mean for HDR."""
        app = await self._app(int(appid))
        status = self.installer.status(app.appid)
        scan = await self._scan(app)
        target = status.get("target_dir") or scan.target_dir
        found = gameinfo.detect_optiscaler(target) if target and os.path.isdir(target) else None
        is64 = status["bits"] == 64 if status.get("bits") in (32, 64) else scan.is64 is not False
        return compat.notes(self.home, app.appid, options, status, bool(found and found.get("dll")), is64)

    async def delete_backups(self, appid: Optional[int] = None) -> Dict[str, Any]:
        """Deletes backed-up files of other installs and files removed by "Reset game"."""
        if self.lock.locked():
            return {"ok": False, "error": "Busy, try again in a moment"}
        async with self.lock:
            await self._progress(int(appid or 0), "Deleting backups…")
            try:
                info = await self._run(self.installer.delete_backups, None if appid is None else int(appid))
            finally:
                self.busy = None
            return {"ok": True, **info}

    async def check_news(self, announce: bool = False, force: bool = False) -> Dict[str, Any]:
        """Games that got a mod, mods with a newer download, and installs that broke.

        With `announce`, "announce" holds what was not announced before (for the toast).
        `force` asks the servers for mod updates now instead of twice a day.
        """
        empty: Dict[str, Any] = {"new_mods": [], "mod_updates": [], "broken": []}
        if self.lock.locked():  # an install in progress looks broken
            return {**empty, "announce": empty, "busy": True}
        games = await self.list_games()
        # Games whose mod the user picked or turned off say nothing about the mod list.
        listed = [g for g in games if (self._prefs(g["appid"]).get("mod_choice") or "auto") == "auto"]
        catalog_ok = bool(self.catalog.catalog.mods) and not self.catalog.summary().get("error")
        # Only games that are there: with the SD card out, nothing is broken.
        installed = [int(key) for key in list(self.installer.state) if int(key) in self.apps]
        if force or self.news.updates_due():
            await self._check_mod_updates(installed)
        issues = {appid: await self._run(self.installer.health, appid) for appid in installed}
        if self.lock.locked():  # started meanwhile: what was read may be half an install
            return {**empty, "announce": empty, "busy": True}

        def item(appid: int, **extra: Any) -> Dict[str, Any]:
            return {"appid": appid, "name": self.apps[appid].name, **extra}

        broken = [item(a, issues=i) for a, i in issues.items() if i and a in self.apps]
        found = self.news.updates({a: self._download_info(a) for a in installed})
        updates = [
            item(a, mod=self._addon_record(a).get("title"), length=v.get("length")) for a, v in found.items() if a in self.apps
        ]
        new = self.news.new_mods(listed, catalog_ok)
        result: Dict[str, Any] = {"new_mods": new, "mod_updates": updates, "broken": broken, "announce": empty}
        if announce and self.settings["notify_news"]:
            result["announce"] = self.news.unannounced(new, updates, broken)
        try:
            self.news.save()
        except OSError as err:
            decky.logger.warning("Could not save the news: %s", err)
        return result

    def _addon_record(self, appid: int) -> Dict[str, Any]:
        return (self.installer.record(appid) or {}).get("addon") or {}

    def _download_info(self, appid: int) -> Dict[str, str]:
        """Server info and size of the installed mod's download; empty when unknown."""
        rec = self._addon_record(appid)
        info = dict(rec.get("remote") or {})
        if not rec.get("url") or rec.get("kind") == "local":
            return {}
        if not info.get("size") and rec.get("kind") != "luma" and rec.get("file"):
            # Installed by an older version. A RenoDX mod is copied as downloaded (a Luma mod is a ZIP).
            target = (self.installer.record(appid) or {}).get("target_dir") or ""
            path = find_case_insensitive(target, rec["file"])
            try:
                info["size"] = str(os.path.getsize(path)) if path else ""
            except OSError:
                pass
        return info

    async def _check_mod_updates(self, appids: List[int]) -> None:
        """Asks the servers (no downloads) whether the installed mods changed."""
        info = {a: self._download_info(a) for a in appids}
        addons = {a: self._addon_record(a)["url"] for a in appids if info[a].get("size")}
        urls = set(addons.values())

        async def ask(url: str) -> Tuple[str, Optional[Dict[str, str]]]:
            try:
                return url, await self.http.remote_info(url, {"Accept-Encoding": "identity"})  # the real size
            except Exception as err:
                decky.logger.info("Could not check %s: %s", url, err)
                return url, None

        remote = dict(await asyncio.gather(*(ask(u) for u in sorted(urls))))
        if urls and not any(remote.values()):
            return  # offline: ask again next time
        self.news.set_updates({
            a: {"from": info[a]["size"], "length": (remote[url] or {}).get("length")}
            for a, url in addons.items()
            if mod_update(info[a], remote[url])
        })

    async def clear_new_mods(self) -> Dict[str, Any]:
        """Empties the list of games that got a mod."""
        self.news.clear_new(await self.list_games())
        self.news.save()
        return {"ok": True}

    async def update_all(self, only: Optional[List[int]] = None) -> Dict[str, Any]:
        """Updates ReShade and the downloaded addon of every game that is still installed (or of `only`)."""
        await self._load_apps()
        results = []
        # Games currently not installed (or on an SD card that is out) are skipped.
        appids = [int(key) for key in list(self.installer.state.keys()) if int(key) in self.apps]
        if only is not None:
            wanted = {int(a) for a in only}
            appids = [a for a in appids if a in wanted]
        for index, appid in enumerate(appids):
            self._batch = (index, len(appids))
            try:
                await self._progress(appid, f"Checking {self.apps[appid].name}…")
                res = await self.update(appid)
            finally:
                self._batch = None
            results.append({
                "appid": appid, "name": self.apps[appid].name, "ok": bool(res.get("ok")),
                "error": res.get("error"), "up_to_date": bool(res.get("up_to_date")),
            })
        return {"ok": all(r["ok"] for r in results), "results": results}

    async def remove_addon(self, appid: int) -> Dict[str, Any]:
        if self.lock.locked():
            return {"ok": False, "error": "Busy, try again in a moment"}
        async with self.lock:
            kind = self.installer.status(int(appid)).get("addon_kind")
            result = await self.installer.remove_addon(int(appid))
            result["message"] = "Luma mod removed" if kind == "luma" else "RenoDX mod removed"
            return result

    async def uninstall(self, appid: int) -> Dict[str, Any]:
        if self.lock.locked():
            return {"ok": False, "error": "Busy, try again in a moment"}
        async with self.lock:
            try:
                result = await self.installer.uninstall(int(appid))
                result["proton_log"] = bool(result.get("ok")) and self._forget_proton_log(int(appid))
                return result
            except InstallError as err:
                return {"ok": False, "error": str(err)}
            except Exception as err:
                decky.logger.exception("Uninstall failed")
                return {"ok": False, "error": f"Unexpected error: {err}"}

    async def reset_game(self, appid: int) -> Dict[str, Any]:
        """Removes HDRDeck's install and every other mod tool found in the game.

        Files are moved to <data>/reset/<appid>/<time>/, not deleted. The
        frontend cleans the launch options and asks Steam to verify the game
        files, which puts back anything a tool replaced.
        """
        if self.lock.locked():
            return {"ok": False, "error": "Busy, try again in a moment"}
        async with self.lock:
            try:
                app = await self._app(appid)
                await self._progress(app.appid, f"Resetting {app.name}…")
                launch_dlls: List[str] = []
                launch_env: List[str] = []
                removed: List[str] = []
                restored: List[str] = []
                if self.installer.record(app.appid):
                    res = await self.installer.uninstall(app.appid)
                    removed += res.get("removed") or []
                    restored += res.get("restored") or []
                    if res.get("launch_dll"):
                        launch_dlls.append(res["launch_dll"])
                    launch_env += res.get("launch_env") or []
                scan = await self._scan(app, force=True)
                files = [cleanup.ModFile(**m) for m in self._reset_files(app, scan)]
                result = await self._run(
                    cleanup.reset, app.install_path, files, os.path.join(self.runtime_dir, "reset", str(app.appid))
                )
                removed += result["removed"]
                restored += result["restored"]
                launch_dlls += cleanup.dll_stems(result["removed"])
                await self._scan(app, force=True)
                return {
                    "ok": not result["failed"],
                    "error": ("Could not remove " + ", ".join(result["failed"])) if result["failed"] else None,
                    "removed": removed,
                    "restored": restored,
                    "launch_dlls": sorted({d.lower() for d in launch_dlls}),
                    "launch_env": launch_env,
                    "proton_log": self._forget_proton_log(app.appid),
                    "quarantine": result["quarantine"] if result["removed"] else None,
                }
            except InstallError as err:
                return {"ok": False, "error": str(err)}
            except Exception as err:
                decky.logger.exception("Reset failed")
                return {"ok": False, "error": f"Unexpected error: {err}"}
            finally:
                self._save_scan_cache()
                self.busy = None

    async def reset_candidates(self) -> List[Dict[str, Any]]:
        """Every installed Steam game, for "Reset all games". `modded`: HDRDeck or another
        mod tool is installed (the frontend resets launch options and compatibility
        tools of the others too, when asked to)."""
        apps = await self._load_apps()
        result = []
        for app in apps:
            if app.shortcut:
                continue  # its launch options and Proton version may be what makes it start
            files = 0
            try:
                files = len((await self._scan(app)).mods)
            except Exception as err:
                decky.logger.warning("Scan of %s failed: %s", app.name, err)
            modded = bool(files or self.installer.record(app.appid))
            result.append({"appid": app.appid, "name": app.name, "files": files, "modded": modded})
        self._save_scan_cache()
        return result

    async def refresh_catalog(self) -> Dict[str, Any]:
        if self._refreshing():
            await asyncio.shield(self._refresh_task)
        await self._refresh_catalog(force=True, notify=False)
        return self.catalog.summary()

    async def check_plugin_update(self, force: bool = False) -> Dict[str, Any]:
        """Is a newer HDRDeck release on GitHub? (cached for a few hours)"""
        return await self.updates.check(bool(force))

    async def check_reshade(self, force: bool = False) -> Dict[str, Any]:
        error = ""
        try:
            self.latest_reshade, _ = await self.reshade.latest(max_age=0 if force else RESHADE_CHECK_TTL)
        except ReShadeError as err:
            error = str(err)
        return {"latest": self.latest_reshade, "cached": self.reshade.cached_versions(), "error": error}

    async def update_reshade(self) -> Dict[str, Any]:
        if self.lock.locked():
            return {"ok": False, "error": "Busy, try again in a moment"}
        async with self.lock:
            self.busy = "Checking ReShade…"
            try:
                version = await self.reshade.ensure(None, lambda m, f: self._progress(0, m, f))
                self.latest_reshade = self.latest_reshade or version
                return {"ok": True, "version": version, "cached": self.reshade.cached_versions()}
            except ReShadeError as err:
                return {"ok": False, "error": str(err)}
            finally:
                self.busy = None

    # ----------------------------------------------- Unreal Engine Extended
    def _uses_ue_extended(self, app: steam.SteamApp, ctx: GameContext) -> bool:
        rec = self.installer.record(app.appid) or {}
        addon = rec.get("addon") or {}
        if addon:
            return _is_ue_extended_file(addon.get("file"))
        return ctx.match.generic_id == "ue-extended"

    def _hdr_plan(self, app: steam.SteamApp, use_choice: bool = True) -> Dict[str, Any]:
        """Which "Upgrade Path" the Unreal Engine Extended mod should use, and why.

        Automatic is always the mod's own SDR to HDR path (in-game HDR off): a
        game's own HDR output goes through Proton and gamescope, and RHI's
        "native HDR" advice is made for Windows (Hogwarts Legacy looks washed
        out on the Deck that way). RHI's advice is still reported as "rhi".
        """
        choice = self._prefs(app.appid).get("hdr_path") if use_choice else None
        setup = self.catalog.overrides.ue_extended_setup(app.name)
        rhi = setup["path"] if setup else None
        comment = (setup or {}).get("comment", "")
        path = choice if choice in ("game", "sdr") else "sdr"
        settings = {"Set_Path": "0" if path == "game" else "1"}
        if setup and setup["path"] == path:
            settings = dict(setup["settings"])  # keep RHI's per-game upgrades for the same path
        source = "you" if choice in ("game", "sdr") else ("RHI database" if rhi == "sdr" else "mod default")
        return {"path": path, "source": source, "settings": settings, "comment": comment, "rhi": rhi}

    def _reshade_ini(self, app: steam.SteamApp) -> Optional[str]:
        rec = self.installer.record(app.appid) or {}
        if not rec.get("target_dir"):
            return None
        name = (rec.get("ini") or {}).get("file") or "ReShade.ini"
        return find_case_insensitive(rec["target_dir"], name) or os.path.join(rec["target_dir"], name)

    def _apply_hdr_path(self, app: steam.SteamApp, ctx: GameContext, fresh: bool) -> None:
        """Writes Set_Path (and RHI's upgrades) into [renodx] of ReShade.ini.

        Done when the mod is newly installed, when the user picks a path, and on
        updates once HDRDeck manages it. An older install that HDRDeck never
        configured is left as it is, so a setup that works keeps working.
        """
        rec = self.installer.record(app.appid)
        if not rec or not _is_ue_extended_file((rec.get("addon") or {}).get("file")):
            return
        if not (fresh or rec.get("hdr_path_managed")):
            return
        path = self._reshade_ini(app)
        if not path:
            return
        plan = self._hdr_plan(app)
        try:
            ini.update_file(path, {"renodx": plan["settings"]}, overwrite=True)
        except OSError as err:
            decky.logger.warning("Could not write the HDR path for %s: %s", app.name, err)
            return
        self.installer.set_extra(app.appid, "hdr_path_managed", True)

    def _sync_hdr_path(self, app: steam.SteamApp, ctx: GameContext) -> Optional[Dict[str, Any]]:
        """_hdr_info(), after bringing a managed ReShade.ini in line with the plan
        (e.g. when what "Automatic" means has changed since the install)."""
        info = self._hdr_info(app, ctx)
        rec = self.installer.record(app.appid) or {}
        if info and rec.get("hdr_path_managed") and info["path"] != info["planned"]:
            self._apply_hdr_path(app, ctx, fresh=False)
            info = self._hdr_info(app, ctx)
        return info

    def _hdr_info(self, app: steam.SteamApp, ctx: GameContext) -> Optional[Dict[str, Any]]:
        if not self._uses_ue_extended(app, ctx):
            return None
        plan = self._hdr_plan(app)
        current = None
        path = self._reshade_ini(app)
        if path and os.path.isfile(path):
            with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
                value = ini.IniFile(fh.read()).get("renodx", "Set_Path")
            # The mod's own default is "SDR to HDR" (1) when the key is not set.
            current = "game" if (value or "1").strip().startswith("0") else "sdr"
        return {
            "path": current or plan["path"],
            "planned": plan["path"],
            "source": plan["source"] if current in (None, plan["path"]) else "ReShade.ini",
            "comment": plan["comment"],
            "choice": self._prefs(app.appid).get("hdr_path") or "auto",
            "auto": {k: v for k, v in self._hdr_plan(app, use_choice=False).items() if k in ("path", "source")},
            "rhi": plan["rhi"],
        }

    # ---------------------------------------------------- launch options
    def _launch_options(self, appid: int, current: str, previous_dll: Optional[str], commit: bool) -> Dict[str, Any]:
        """What the Steam launch options should be for an installed game.

        Only the plugin's own entries are touched: the DLL override, and
        environment variables an earlier version added (removed again). When OptiScaler /
        HelixSR Scaler loads ReShade, the override it needs (if it is not
        dxgi.dll) is made sure of too, but never removed again: it is its own.
        """
        current = current or ""
        rec = self.installer.record(int(appid)) or {}
        if not rec:
            return {"options": current, "changed": False}
        launch = rec.get("launch") or {}
        wined3d = launchopts.has_env(current, "PROTON_USE_WINED3D")

        def needs_override(stem: str) -> bool:
            return wined3d or stem.lower() not in PROTON_NATIVE_DLLS

        if commit and launch.get("dll") and "preexisting" not in launch:
            # An override HDRDeck does not add (because Proton needs none) is not removed on uninstall either.
            keep_on_uninstall = launchopts.has_override(current, launch["dll"]) or not needs_override(launch["dll"])
            self.installer.note_launch_preexisting(int(appid), keep_on_uninstall)
        need: List[str] = [launch["dll"]] if launch.get("dll") and needs_override(launch["dll"]) else []
        keep = {launch["dll"].lower()} if launch.get("dll") else set()
        loader = rec.get("loader") if rec.get("mode") == "optiscaler" else None
        if loader and loader.get("dll"):
            stem = os.path.splitext(loader["dll"])[0]
            keep.add(stem.lower())
            if needs_override(stem):
                need.append(stem)
        opts = current
        if previous_dll and previous_dll.lower() not in keep:
            opts = launchopts.remove_overrides(opts, [previous_dll])
        env_added = set(launch.get("env") or [])
        stale = [key for key in LEGACY_ENV if key in env_added]
        if stale:  # only ever the plugin's own entries: a value the user set is not in env_added
            opts = launchopts.remove_overrides(opts, [], stale)
            env_added.difference_update(stale)
        missing = [d for d in need if not launchopts.has_override(opts, d)]
        if missing:
            opts = launchopts.add_overrides(opts, missing)
        if commit:
            self.installer.set_launch_env(int(appid), sorted(env_added))
        return {"options": opts, "changed": opts != current.strip()}

    async def launch_options_apply(self, appid: int, current: str, previous_dll: Optional[str] = None) -> Dict[str, Any]:
        return self._launch_options(appid, current, previous_dll, commit=True)

    async def launch_options_ok(self, appid: int, current: str) -> bool:
        return not self._launch_options(appid, current, None, commit=False)["changed"]

    async def launch_options_clear(self, current: str, dll: Any, env: Optional[List[str]] = None) -> str:
        dlls = [d for d in (dll if isinstance(dll, list) else [dll]) if d]
        return launchopts.remove_overrides(current or "", dlls, env or [])
