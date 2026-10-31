"""Decky backend for "ReShade + RenoDX".

The frontend calls the async methods of `Plugin` via @decky/api `callable`.
All heavy lifting lives in py_modules/rdxdeck.
"""

import asyncio
import os
import time
from dataclasses import asdict
from typing import Any, Dict, List, Optional

import decky

from rdxdeck import gameinfo, launchopts, pe, steam
from rdxdeck.installer import GameContext, InstallError, InstallOptions, Installer
from rdxdeck.net import Http
from rdxdeck.renodx import CatalogStore, match_game
from rdxdeck.reshade import ReShadeError, ReShadeManager
from rdxdeck.util import load_json, save_json

SCAN_VERSION = 3
DEFAULT_SETTINGS: Dict[str, Any] = {
    "manage_launch_options": True,
    "dxvk_hdr": False,
    "use_rhi_manifest": True,
    "show_all_games": False,
}
DLL_CHOICES = ["dxgi.dll", "d3d11.dll", "d3d12.dll", "d3d10.dll", "d3d9.dll", "d3d8.dll", "opengl32.dll", "dinput8.dll"]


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
        self.http = Http()
        self.reshade = ReShadeManager(os.path.join(self.runtime_dir, "reshade"), self.http, [self.downloads_dir], decky.logger)
        self.catalog = CatalogStore(os.path.join(self.runtime_dir, "catalog"), self.http, decky.logger)
        self.installer = Installer(
            os.path.join(self.settings_dir, "installs.json"), self.runtime_dir, self.reshade, self.http, decky.logger
        )
        self.settings_path = os.path.join(self.settings_dir, "settings.json")
        self.settings: Dict[str, Any] = {**DEFAULT_SETTINGS, **load_json(self.settings_path, {})}
        self.settings.setdefault("games", {})
        self.scan_cache_path = os.path.join(self.runtime_dir, "scan-cache.json")
        self.scan_cache: Dict[str, Any] = load_json(self.scan_cache_path, {})
        self.apps: Dict[int, steam.SteamApp] = {}
        self.lock = asyncio.Lock()
        self.latest_reshade: Optional[str] = None
        self.busy: Optional[str] = None

    # ------------------------------------------------------------------ utils
    async def _progress(self, appid: int, message: str, fraction: Optional[float] = None) -> None:
        self.busy = message
        try:
            await decky.emit("rdx_progress", {"appid": appid, "message": message, "fraction": fraction})
        except Exception:
            pass

    def _save_settings(self) -> None:
        save_json(self.settings_path, self.settings)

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
        if not force and cached and cached.get("key") == key:
            try:
                return _scan_from_dict(cached["scan"])
            except TypeError:
                pass
        scan = await self._run(
            lambda: gameinfo.scan_game(
                app.install_path, app.name, app.installdir, inputs["subpath"], inputs["api"], inputs["bits"]
            )
        )
        self.scan_cache[str(app.appid)] = {"key": key, "scan": scan.to_dict()}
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
        status = self.installer.status(app.appid)
        return {
            "appid": app.appid,
            "name": app.name,
            "engine": scan.engine_label,
            "api": scan.api_label,
            "has_exe": scan.has_windows_exe,
            "mod_kind": ctx.match.kind,
            "mod_title": ctx.match.title,
            "mod_status": ctx.match.status,
            "mod_downloadable": ctx.match.downloadable,
            "installed": status.get("installed", False),
            "addon_installed": bool(status.get("addon_file")),
            "warnings": len(scan.warnings),
        }

    # ------------------------------------------------------------ lifecycle
    async def _main(self) -> None:
        decky.logger.info("ReShade + RenoDX backend started")
        try:
            if self.catalog.stale():
                await self.catalog.refresh(use_rhi_manifest=self.settings["use_rhi_manifest"])
        except Exception as err:
            decky.logger.warning("Initial catalog refresh failed: %s", err)

    async def _unload(self) -> None:
        save_json(self.scan_cache_path, self.scan_cache)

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
            "busy": self.busy if self.lock.locked() else None,
        }

    async def set_settings(self, values: Dict[str, Any]) -> Dict[str, Any]:
        for key, value in (values or {}).items():
            if key in DEFAULT_SETTINGS:
                self.settings[key] = type(DEFAULT_SETTINGS[key])(value)
        self._save_settings()
        return await self.get_overview()

    async def list_games(self, force: bool = False) -> List[Dict[str, Any]]:
        if self.catalog.stale():
            try:
                await self.catalog.refresh(use_rhi_manifest=self.settings["use_rhi_manifest"])
            except Exception as err:
                decky.logger.warning("Catalog refresh failed: %s", err)
        apps = await self._load_apps()
        result = []
        for index, app in enumerate(apps):
            if self.catalog.overrides.blacklisted(app.name):
                continue
            if force or str(app.appid) not in self.scan_cache:
                await self._progress(0, f"Scanning {app.name} ({index + 1}/{len(apps)})", (index + 1) / max(1, len(apps)))
            try:
                scan = await self._scan(app, force)
            except Exception as err:
                decky.logger.warning("Scan of %s failed: %s", app.name, err)
                continue
            if not scan.has_windows_exe and not self.settings["show_all_games"]:
                continue
            result.append(self._summary(app, scan, self._context(app, scan)))
        save_json(self.scan_cache_path, self.scan_cache)
        self.busy = None
        return result

    async def get_game(self, appid: int, rescan: bool = False) -> Dict[str, Any]:
        app = await self._app(appid)
        scan = await self._scan(app, rescan)
        if rescan:
            save_json(self.scan_cache_path, self.scan_cache)
        ctx = self._context(app, scan)
        ov = self.catalog.overrides
        notes = []
        for field_name, label in (("reshadeGameInfo", "ReShade"),):
            text = ov.note(field_name, app.name)
            if text:
                notes.append(f"{label}: {text}")
        warnings = list(scan.warnings)
        install_warnings = ov.get("installWarnings", app.name)
        if isinstance(install_warnings, dict):
            for key in ("reshade", "renodx"):
                if install_warnings.get(key):
                    warnings.append(str(install_warnings[key]))
        status = self.installer.status(app.appid)
        foreign = {
            name: kind
            for name, kind in scan.existing_proxies.items()
            if not (status.get("installed") and name.lower() == (status.get("dll_name") or "").lower())
        }
        return {
            "appid": app.appid,
            "name": app.name,
            "install_path": app.install_path,
            "scan": scan.to_dict(),
            "dll_name": self._effective_dll(app, scan),
            "dll_choices": DLL_CHOICES,
            "match": ctx.match.to_dict(),
            "status": status,
            "prefs": self._prefs(app.appid),
            "pinned_reshade": ctx.reshade_version,
            "notes": notes,
            "warnings": warnings,
            "foreign_proxies": foreign,
            "dir_choices": sorted({os.path.dirname(c.rel) or "." for c in scan.candidates}),
        }

    async def set_game_prefs(self, appid: int, prefs: Dict[str, Any]) -> Dict[str, Any]:
        current = self._prefs(appid)
        for key in ("mod_choice", "dll_name", "subpath"):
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
        return await self.get_game(appid, rescan="subpath" in (prefs or {}))

    async def get_mod_choices(self) -> List[Dict[str, str]]:
        return self.catalog.mod_choices()

    async def _do_install(self, appid: int, opts: InstallOptions) -> Dict[str, Any]:
        if self.lock.locked():
            return {"ok": False, "error": f"Busy: {self.busy or 'another operation is running'}"}
        async with self.lock:
            try:
                app = await self._app(appid)
                scan = await self._scan(app, force=True)
                ctx = self._context(app, scan)
                if opts.dll_name is None:
                    opts.dll_name = self._effective_dll(app, scan)

                async def progress(message: str, fraction: Optional[float]) -> None:
                    await self._progress(app.appid, message, fraction)

                result = await self.installer.install(ctx, opts, progress)
                result["message"] = self._install_message(ctx, result)
                return result
            except (InstallError, ReShadeError) as err:
                return {"ok": False, "error": str(err)}
            except Exception as err:
                decky.logger.exception("Install failed")
                return {"ok": False, "error": f"Unexpected error: {err}"}
            finally:
                save_json(self.scan_cache_path, self.scan_cache)
                self.busy = None

    @staticmethod
    def _install_message(ctx: GameContext, result: Dict[str, Any]) -> str:
        status = result.get("status") or {}
        parts = [f"ReShade {status.get('reshade_version')} as {status.get('dll_name')}"]
        if status.get("addon_file"):
            parts.append(status["addon_file"])
        return "Installed " + " + ".join(parts)

    async def install(self, appid: int, renodx: bool = True, local_addon: Optional[str] = None) -> Dict[str, Any]:
        return await self._do_install(int(appid), InstallOptions(reshade=True, renodx=bool(renodx or local_addon), local_addon=local_addon))

    async def install_addon_only(self, appid: int, local_addon: Optional[str] = None) -> Dict[str, Any]:
        return await self._do_install(int(appid), InstallOptions(reshade=False, renodx=True, local_addon=local_addon))

    async def update(self, appid: int) -> Dict[str, Any]:
        status = self.installer.status(int(appid))
        if not status.get("installed"):
            return {"ok": False, "error": "Not installed"}
        keep_addon = bool(status.get("addon_file")) and status.get("addon_kind") != "local"
        return await self._do_install(int(appid), InstallOptions(reshade=True, renodx=keep_addon))

    async def remove_addon(self, appid: int) -> Dict[str, Any]:
        async with self.lock:
            return await self.installer.remove_addon(int(appid))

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
        await self.catalog.refresh(force=True, use_rhi_manifest=self.settings["use_rhi_manifest"])
        return self.catalog.summary()

    async def check_reshade(self) -> Dict[str, Any]:
        try:
            self.latest_reshade, _ = await self.reshade.latest()
            error = ""
        except ReShadeError as err:
            error = str(err)
        return {"latest": self.latest_reshade, "cached": self.reshade.cached_versions(), "error": error}

    async def update_reshade(self) -> Dict[str, Any]:
        async with self.lock:
            try:
                version = await self.reshade.ensure(None, lambda m, f: self._progress(0, m, f))
                return {"ok": True, "version": version, "cached": self.reshade.cached_versions()}
            except ReShadeError as err:
                return {"ok": False, "error": str(err)}
            finally:
                self.busy = None

    async def update_all(self) -> Dict[str, Any]:
        """Re-installs ReShade (latest) and re-downloads addons for every installed game."""
        results = []
        for appid in list(self.installer.state.keys()):
            res = await self.update(int(appid))
            results.append({"appid": int(appid), "ok": res.get("ok"), "error": res.get("error")})
        return {"ok": all(r["ok"] for r in results), "results": results}

    # ---------------------------------------------------- launch options
    async def launch_options_add(self, current: str, dll: str) -> str:
        env = {"DXVK_HDR": "1"} if self.settings.get("dxvk_hdr") else {}
        return launchopts.add_overrides(current or "", [dll], env)

    async def launch_options_remove(self, current: str, dll: str) -> str:
        env_keys = ["DXVK_HDR"] if self.settings.get("dxvk_hdr") else []
        return launchopts.remove_overrides(current or "", [dll], env_keys)

    async def launch_options_check(self, current: str, dll: str) -> bool:
        return launchopts.has_override(current or "", dll)
