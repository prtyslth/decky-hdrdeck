"""Decky backend for HDRDeck.

The frontend calls the async methods of `Plugin` via @decky/api `callable`.
All heavy lifting lives in py_modules/hdrdeck.
"""

import asyncio
import os
from typing import Any, Dict, List, Optional

import decky

from hdrdeck import gameinfo, ini, launchopts, steam
from hdrdeck.installer import GameContext, InstallError, InstallOptions, Installer
from hdrdeck.net import Http
from hdrdeck.renodx import CatalogStore, match_game
from hdrdeck.reshade import ReShadeError, ReShadeManager, version_key
from hdrdeck.util import find_case_insensitive, load_json, save_json

SCAN_VERSION = 5
RESHADE_CHECK_TTL = 6 * 3600
# Earlier versions could add DXVK_HDR=1; Steam sets it itself when HDR is on.
LEGACY_ENV = ("DXVK_HDR",)
DEFAULT_SETTINGS: Dict[str, Any] = {
    "manage_launch_options": True,
    "use_rhi_manifest": True,
    "show_all_games": False,
}
# Names ReShade exports entry points for (there is no d3d8 proxy).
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
        self.settings.pop("dxvk_hdr", None)  # setting removed: Steam sets DXVK_HDR itself

        self.http = Http()
        self.reshade = ReShadeManager(os.path.join(self.runtime_dir, "reshade"), self.http, [self.downloads_dir], decky.logger)
        self.catalog = CatalogStore(
            os.path.join(self.runtime_dir, "catalog"), self.http, decky.logger, bool(self.settings["use_rhi_manifest"])
        )
        self.installer = Installer(
            os.path.join(self.settings_dir, "installs.json"), self.runtime_dir, self.reshade, self.http, decky.logger
        )
        self.scan_cache_path = os.path.join(self.runtime_dir, "scan-cache.json")
        self.scan_cache: Dict[str, Any] = load_json(self.scan_cache_path, {})
        self._scan_dirty = False
        self.apps: Dict[int, steam.SteamApp] = {}
        self.lock = asyncio.Lock()
        self.latest_reshade: Optional[str] = None
        self.busy: Optional[str] = None
        self._refresh_task: Optional["asyncio.Task[Any]"] = None

    # ------------------------------------------------------------------ utils
    async def _emit(self, event: str, payload: Dict[str, Any]) -> None:
        try:
            await decky.emit(event, payload)
        except Exception:  # the UI may simply not be listening
            pass

    async def _progress(self, appid: int, message: str, fraction: Optional[float] = None) -> None:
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
        apps = await self._run(steam.installed_apps, self.home)
        self.apps = {a.appid: a for a in apps}
        return apps

    async def _app(self, appid: int) -> steam.SteamApp:
        appid = int(appid)
        if appid not in self.apps:
            await self._load_apps()
        if appid not in self.apps:
            raise InstallError(f"Steam app {appid} is not installed.")
        return self.apps[appid]

    # ------------------------------------------------------------- catalog
    async def _refresh_catalog(self, force: bool = False, notify: bool = True) -> bool:
        try:
            changed = await self.catalog.refresh(force)
        except Exception as err:
            decky.logger.warning("Catalog refresh failed: %s", err)
            return False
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
            if not self._refreshing() and self.catalog.should_refresh():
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
        # Another tool (e.g. HelixSR) adding files to the game folder changes its
        # modification time, so the cached scan is not trusted after that.
        if not force and cached and cached.get("key") == key and cached.get("mtime") == _mtime(cached["scan"].get("target_dir")):
            try:
                return _scan_from_dict(cached["scan"])
            except (TypeError, KeyError):
                pass
        scan = await self._run(
            lambda: gameinfo.scan_game(
                app.install_path, app.name, app.installdir, inputs["subpath"], inputs["api"], inputs["bits"]
            )
        )
        self.scan_cache[str(app.appid)] = {"key": key, "scan": scan.to_dict(), "mtime": _mtime(scan.target_dir)}
        self._scan_dirty = True
        return scan

    def _context(self, app: steam.SteamApp, scan: gameinfo.GameScan) -> GameContext:
        ov = self.catalog.overrides
        prefs = self._prefs(app.appid)
        match = match_game(app.name, app.installdir, scan.engine, self.catalog.catalog, ov, prefs.get("mod_choice"))
        pinned = ov.get("legacyReShadeVersions", app.name)
        ini_overrides = ov.get("renodxIniOverrides", app.name)
        return GameContext(
            appid=app.appid,
            name=app.name,
            root=app.install_path,
            scan=scan,
            match=match,
            reshade_version=pinned if isinstance(pinned, str) else None,
            ini_overrides=ini_overrides if isinstance(ini_overrides, dict) else {},
        )

    def _effective_dll(self, app: steam.SteamApp, scan: gameinfo.GameScan) -> Optional[str]:
        prefs = self._prefs(app.appid)
        if prefs.get("dll_name"):
            return prefs["dll_name"]
        manifest = self.catalog.overrides.get("dllNameOverrides", app.name)
        if isinstance(manifest, dict) and manifest.get("reshade"):
            return str(manifest["reshade"])
        return scan.dll_name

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
        }

    # ------------------------------------------------------------ lifecycle
    async def _main(self) -> None:
        decky.logger.info("HDRDeck backend started")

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
            "settings": {k: v for k, v in self.settings.items() if k != "games"},
            "catalog": self.catalog.summary(),
            "reshade": {"cached": self.reshade.cached_versions(), "latest": self.latest_reshade},
            "downloads_dir": self.downloads_dir,
            "installed_count": len(self.installer.state),
            "busy": (self.busy or "Working…") if self.lock.locked() else None,
        }

    async def set_settings(self, values: Dict[str, Any]) -> Dict[str, Any]:
        for key, value in (values or {}).items():
            if key in DEFAULT_SETTINGS:
                self.settings[key] = bool(value)
        self.catalog.use_manifest = bool(self.settings["use_rhi_manifest"])
        self._save_settings()
        return await self.get_overview()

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
            if not scan.has_windows_exe and not self.settings["show_all_games"]:
                continue
            result.append(self._summary(app, scan, self._context(app, scan)))
        self._save_scan_cache()
        return result

    async def get_game(self, appid: int, rescan: bool = False) -> Dict[str, Any]:
        await self._ensure_catalog()
        app = await self._app(appid)
        scan = await self._scan(app, rescan)
        self._save_scan_cache()
        ctx = self._context(app, scan)
        ov = self.catalog.overrides
        warnings = list(scan.warnings)
        install_warnings = ov.get("installWarnings", app.name)
        if isinstance(install_warnings, dict):
            warnings.extend(str(install_warnings[key]) for key in ("reshade", "renodx") if install_warnings.get(key))
        reshade_note = ov.note("reshadeGameInfo", app.name)
        status = self.installer.status(app.appid)
        installed_dll = (status.get("dll_name") or "").lower()
        foreign = {name: kind for name, kind in scan.existing_proxies.items() if name.lower() != installed_dll}
        dll_name = self._effective_dll(app, scan)
        loader = scan.optiscaler if scan.optiscaler and scan.optiscaler.get("dll") and scan.is64 is not False else None
        if loader:
            # ReShade goes next to it as ReShade64.dll and is loaded by it (see installer).
            dll_name = gameinfo.RESHADE_VIA_OPTISCALER
            foreign.pop(loader["dll"], None)
        warnings.extend(status.get("problems") or [])
        # Files of other installs that an install would move to the backups (restored on uninstall).
        keep = [n for n in (status.get("dll_name"), loader["dll"] if loader else None) if n]
        moves_reshade = set(gameinfo.foreign_reshade(scan.target_dir, keep))
        if dll_name:
            moves_reshade |= {name for name in foreign if name.lower() == dll_name.lower()}
        moves_addons = gameinfo.renodx_addons(scan.target_dir, [status["addon_file"]] if status.get("addon_file") else [])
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
            "prefs": self._prefs(app.appid),
            "pinned_reshade": ctx.reshade_version,
            "reshade_update": bool(
                status.get("installed")
                and latest
                and not ctx.reshade_version
                and version_key(latest) > version_key(status.get("reshade_version") or "0")
            ),
            "notes": [f"ReShade: {reshade_note}"] if reshade_note else [],
            "warnings": warnings,
            "foreign_proxies": foreign,
            "will_move": {"reshade": sorted(moves_reshade), "addons": moves_addons},
            "dir_choices": sorted({os.path.dirname(c.rel) or "." for c in scan.candidates}),
            "launch_hint": self._launch_options(app.appid, "", None, commit=False)["options"] if status.get("installed") else "",
            "hdr": self._hdr_info(app, ctx),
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
        return self.catalog.mod_choices()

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
                ctx = self._context(app, scan)
                if opts.dll_name is None:
                    opts.dll_name = self._effective_dll(app, scan)

                async def progress(message: str, fraction: Optional[float]) -> None:
                    await self._progress(app.appid, message, fraction)

                before = self.installer.record(app.appid) or {}
                had_ue_extended = _is_ue_extended_file((before.get("addon") or {}).get("file"))
                result = await self.installer.install(ctx, opts, progress)
                self._apply_hdr_path(app, ctx, fresh=not had_ue_extended)
                status = result.get("status") or {}
                parts = [f"ReShade {status.get('reshade_version')} as {status.get('dll_name')}"]
                if status.get("addon_file"):
                    parts.append(status["addon_file"])
                result["message"] = f"{app.name}: " + " + ".join(parts)
                return result
            except (InstallError, ReShadeError) as err:
                return {"ok": False, "error": str(err)}
            except Exception as err:
                decky.logger.exception("Install failed")
                return {"ok": False, "error": f"Unexpected error: {err}"}
            finally:
                self._save_scan_cache()
                self.busy = None

    async def install(self, appid: int, renodx: bool = True, local_addon: Optional[str] = None) -> Dict[str, Any]:
        opts = InstallOptions(reshade=True, renodx=bool(renodx or local_addon), local_addon=local_addon or None)
        return await self._do_install(int(appid), opts)

    async def install_addon_only(self, appid: int, local_addon: Optional[str] = None) -> Dict[str, Any]:
        return await self._do_install(int(appid), InstallOptions(reshade=False, renodx=True, local_addon=local_addon or None))

    async def update(self, appid: int) -> Dict[str, Any]:
        status = self.installer.status(int(appid))
        if not status.get("installed"):
            return {"ok": False, "error": "Not installed"}
        keep_addon = bool(status.get("addon_file")) and status.get("addon_kind") != "local"
        return await self._do_install(int(appid), InstallOptions(reshade=True, renodx=keep_addon))

    async def update_all(self) -> Dict[str, Any]:
        """Updates ReShade and the downloaded addon of every game that is still installed."""
        await self._load_apps()
        results = []
        for key in list(self.installer.state.keys()):
            appid = int(key)
            if appid not in self.apps:
                continue  # game currently not installed (or its SD card is out)
            res = await self.update(appid)
            results.append({"appid": appid, "name": self.apps[appid].name, "ok": bool(res.get("ok")), "error": res.get("error")})
        return {"ok": all(r["ok"] for r in results), "results": results}

    async def remove_addon(self, appid: int) -> Dict[str, Any]:
        if self.lock.locked():
            return {"ok": False, "error": "Busy, try again in a moment"}
        async with self.lock:
            result = await self.installer.remove_addon(int(appid))
            result["message"] = "RenoDX mod removed"
            return result

    async def uninstall(self, appid: int) -> Dict[str, Any]:
        if self.lock.locked():
            return {"ok": False, "error": "Busy, try again in a moment"}
        async with self.lock:
            try:
                return await self.installer.uninstall(int(appid))
            except InstallError as err:
                return {"ok": False, "error": str(err)}
            except Exception as err:
                decky.logger.exception("Uninstall failed")
                return {"ok": False, "error": f"Unexpected error: {err}"}

    async def refresh_catalog(self) -> Dict[str, Any]:
        if self._refreshing():
            await asyncio.shield(self._refresh_task)
        await self._refresh_catalog(force=True, notify=False)
        return self.catalog.summary()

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
        """Which "Upgrade Path" the Unreal Engine Extended mod should use, and why."""
        choice = self._prefs(app.appid).get("hdr_path") if use_choice else None
        setup = self.catalog.overrides.ue_extended_setup(app.name)
        if choice in ("game", "sdr"):
            settings = {"Set_Path": "0" if choice == "game" else "1"}
            if setup and setup["path"] == choice:
                settings = dict(setup["settings"])  # keep RHI's per-game upgrades for the same path
            return {"path": choice, "source": "you", "settings": settings, "comment": (setup or {}).get("comment", "")}
        if setup:
            return {"path": setup["path"], "source": "RHI database", "settings": setup["settings"], "comment": setup["comment"]}
        return {"path": "sdr", "source": "mod default", "settings": {"Set_Path": "1"}, "comment": ""}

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
        if commit and launch.get("dll") and "preexisting" not in launch:
            self.installer.note_launch_preexisting(int(appid), launchopts.has_override(current, launch["dll"]))
        need: List[str] = [launch["dll"]] if launch.get("dll") else []
        keep = {d.lower() for d in need}
        loader = rec.get("loader") if rec.get("mode") == "optiscaler" else None
        if loader and loader.get("dll"):
            stem = os.path.splitext(loader["dll"])[0]
            keep.add(stem.lower())
            if stem.lower() != "dxgi":  # Proton loads a game-folder dxgi.dll without an override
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

    async def launch_options_clear(self, current: str, dll: str, env: Optional[List[str]] = None) -> str:
        return launchopts.remove_overrides(current or "", [dll] if dll else [], env or [])
