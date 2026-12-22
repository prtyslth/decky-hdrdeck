"""End-to-end: main.Plugin against a fake Steam library and fake internet."""

import importlib
import json
import os
import sys
import tempfile
import unittest

from helpers import ROOT, FakeHttp, acf, add_game, addon, build_pe, fixture, install_decky_stub, make_steam, reshade_installer, signed, write, write_shortcuts

from hdrdeck import anticheatdb, launchopts, pe, renodx
from hdrdeck.renodx import RHI_DB_URL, RHI_MANIFEST_URL, RHI_UNREAL_URL, WIKI_URL
from hdrdeck.reshade import DOWNLOAD_URL, RESHADE_HOME

MB = 1024 * 1024
ELDEN_URL = None  # filled from the fixture


class PluginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = self.tmp.name
        self.home = os.path.join(base, "home")
        self.decky = install_decky_stub(self.home, os.path.join(base, "settings"), os.path.join(base, "data"))
        libs = make_steam(self.home, sdcard=os.path.join(base, "sdcard"))
        self.elden = add_game(libs["root"], 1245620, "ELDEN RING", "ELDEN RING", {
            "Game/eldenring.exe": build_pe(True, imports=["dxgi.dll", "d3d12.dll"], padding=2 * MB),
            "Game/start_protected_game.exe": build_pe(True),
            "Game/dxgi.dll": build_pe(True, dll=True, marker=b"some other mod"),
        })
        self.lies = add_game(libs["sdcard"], 1627720, "Lies of P", "Lies of P", {
            "LiesofP.exe": build_pe(True),
            "LiesofP/Binaries/Win64/LOP-Win64-Shipping.exe": build_pe(True, padding=2 * MB),
            "LiesofP/Content/Paks/": b"",
        })
        self.alice = add_game(libs["root"], 19680, "Alice: Madness Returns", "Alice Madness Returns", {
            "Binaries/Win32/AliceMadnessReturns.exe": build_pe(False, imports=["d3d9.dll"], padding=MB),
        })
        add_game(libs["root"], 1145360, "Hades", "Hades", {"Hades.x86_64": b"\x7fELF"})  # native Linux, with a mod
        self.hades = os.path.join(libs["root"], "steamapps", "common", "Hades")
        add_game(libs["root"], 504230, "Celeste", "Celeste", {"Celeste.bin.x86_64": b"\x7fELF"})  # native Linux, no mod
        add_game(libs["root"], 231330, "3DMark", "3DMark", {"3DMark.exe": build_pe(True)})  # RHI blacklist

        from hdrdeck.renodx import parse_wiki

        catalog = parse_wiki(fixture("wiki-Mods.md"))
        self.elden_url = catalog.find_mod("ELDEN RING").url64
        self.alice_url32 = catalog.find_mod("Alice: Madness Returns").url32
        self.http = FakeHttp({
            WIKI_URL: fixture("wiki-Mods.md"),
            RHI_MANIFEST_URL: fixture("rhi-manifest.json"),
            RHI_UNREAL_URL: fixture("RenoDXdb-unreal.json"),
            anticheatdb.LIST_URL: json.dumps([
                {"name": "ELDEN RING", "anticheats": ["Easy Anti-Cheat"], "storeIds": {"steam": "1245620"}},
                {"name": "Lies of P", "anticheats": ["Denuvo Anti-Cheat", "VAC"], "storeIds": {"steam": "1627720"}},
                {"name": "No anti-cheat", "anticheats": [], "storeIds": {"steam": "19680"}},
            ]),
            RHI_DB_URL: fixture("RenoDXdb.json"),
            RESHADE_HOME: '<a href="/downloads/ReShade_Setup_6.6.2_Addon.exe">',
            DOWNLOAD_URL.format(version="6.6.2"): reshade_installer(),
            self.elden_url: addon(True, b"elden"),
            self.alice_url32: addon(False, b"alice"),
            catalog.generics["ue-extended"].url64: addon(True, b"ue-ext"),
        })
        sys.path.insert(0, ROOT)
        main = importlib.import_module("main")
        main = importlib.reload(main)
        self.plugin = main.Plugin()
        for obj in (self.plugin, self.plugin.reshade, self.plugin.catalog, self.plugin.installer, self.plugin.anticheat):
            obj.http = self.http
        await self.plugin._main()

    async def asyncTearDown(self):
        await self.plugin._unload()
        self.tmp.cleanup()

    def game_dir(self):
        return os.path.join(self.elden, "Game")

    async def test_anticheat_from_the_shared_list(self):
        games = {g["name"]: g for g in await self.plugin.list_games()}  # the first run downloads the list
        self.assertEqual(games["Lies of P"]["anticheat"], ["Denuvo Anti-Cheat"])  # VAC is left out
        self.assertEqual(games["ELDEN RING"]["anticheat"], ["Easy Anti-Cheat"])  # not twice
        self.assertEqual(games["Alice: Madness Returns"]["anticheat"], [])
        detail = await self.plugin.get_game(1627720)
        self.assertEqual(len([w for w in detail["warnings"] if w.startswith("Anti-cheat detected")]), 1)

    async def test_bulk_summary_installs_next_to_helixsr(self):
        self.add_helixsr()
        games = {g["name"]: g for g in await self.plugin.list_games()}
        elden = games["ELDEN RING"]
        self.assertEqual(elden["loader"], "HelixSR Scaler")
        self.assertEqual(elden["will_move"], [])  # HelixSR's dxgi.dll stays; it loads ReShade64.dll
        self.assertIn("HelixSR", elden["other_mods"][0])

    async def test_bulk_summary_lists_files_an_install_moves(self):
        write(os.path.join(self.game_dir(), "d3d12.dll"), build_pe(True, dll=True, marker=b"ReShade by crosire"))
        elden = {g["name"]: g for g in await self.plugin.list_games()}["ELDEN RING"]
        self.assertIsNone(elden["loader"])
        self.assertEqual(elden["will_move"], [n for n in elden["will_move"] if n.lower() in ("d3d12.dll", "dxgi.dll")])

    async def test_bulk_summary_has_the_notes_and_manual_downloads(self):
        await self.plugin.list_games()
        self.plugin.catalog._manifest_overrides = renodx.Overrides({
            "gameNotes": {"ELDEN RING": {"notes": "Turn off the in-game HDR first."}},
            "installWarnings": {"ELDEN RING": {"renodx": "Needs the latest patch."}},
            "forceExternalOnly": {"Alice: Madness Returns": {"url": "https://www.nexusmods.com/alice"}},
        })
        games = {g["name"]: g for g in await self.plugin.list_games()}
        self.assertIn("Needs the latest patch.", games["ELDEN RING"]["notes"])
        self.assertTrue(any("Turn off the in-game HDR first." in n for n in games["ELDEN RING"]["notes"]))
        alice = games["Alice: Madness Returns"]
        self.assertFalse(alice["mod_downloadable"])
        self.assertEqual(alice["mod_page"], "https://www.nexusmods.com/alice")
        lies = games["Lies of P"]  # Unreal Engine Extended: the HDR setting to use
        self.assertTrue(any(n.startswith("Turn HDR off") for n in lies["notes"]), lies["notes"])

    async def test_a_non_steam_game(self):
        appid = 3_000_000_001
        steam_root = os.path.join(self.home, ".local", "share", "Steam")
        folder = os.path.join(self.home, "Games", "ELDEN RING")
        exe = write(os.path.join(folder, "eldenring.exe"), build_pe(True, imports=["dxgi.dll", "d3d12.dll"], padding=MB))
        shipped = write(os.path.join(folder, "D3D9.dll"), build_pe(True, dll=True, marker=b"dgVoodoo"))
        write_shortcuts(steam_root, [{"appid": signed(appid), "AppName": "eldenring.exe", "Exe": f'"{exe}"'}])
        self.assertNotIn(appid, {g["appid"] for g in await self.plugin.list_games()})  # experimental
        await self.plugin.set_settings({"experimental": True})
        await self.plugin.check_news()
        games = {g["appid"]: g for g in await self.plugin.list_games()}
        self.assertEqual((games[appid]["name"], games[appid]["mod_kind"]), ("eldenring", "named"))  # found by its folder's name
        self.assertEqual(games[appid]["anticheat"], ["Easy Anti-Cheat"])  # the shared list, by name
        self.assertEqual((await self.plugin.check_news())["new_mods"], [])
        self.assertTrue((await self.plugin.install(appid))["ok"])
        self.assertTrue(os.path.isfile(os.path.join(folder, "dxgi.dll")))
        await self.plugin.set_settings({"experimental": False})
        games = {g["appid"]: g for g in await self.plugin.list_games()}
        self.assertTrue(games[appid]["installed"])  # stays listed, to update or uninstall it
        self.assertTrue((await self.plugin.update(appid))["ok"])
        detail = await self.plugin.get_game(appid)
        self.assertIn("dgVoodoo", {m["tool"] for m in detail["other_mods"]})
        self.assertNotIn("dgVoodoo", {m["tool"] for m in detail["reset_files"]})
        self.assertNotIn(appid, {g["appid"] for g in await self.plugin.reset_candidates()})
        res = await self.plugin.reset_game(appid)
        self.assertTrue(res["ok"], res)
        self.assertEqual(sorted(os.listdir(folder)), ["D3D9.dll", "eldenring.exe"])  # what the game came with stays
        self.assertTrue(os.path.isfile(shipped))

    async def test_did_hdr_work_is_asked_once_per_mod(self):
        appid = 1245620
        self.assertTrue((await self.plugin.install(appid, renodx=False))["ok"])
        self.assertIsNone((await self.plugin.get_game(appid))["status"]["ask_hdr"])  # no mod, no question
        self.assertTrue((await self.plugin.install(appid))["ok"])
        asked = (await self.plugin.get_game(appid))["status"]["ask_hdr"]
        self.assertGreater(asked, 0)
        self.http.routes[self.elden_url] = addon(True, b"elden 2")
        self.assertTrue((await self.plugin.update(appid))["ok"])
        self.assertEqual((await self.plugin.get_game(appid))["status"]["ask_hdr"], asked)  # still to be asked
        await self.plugin.hdr_answered(appid)
        self.assertIsNone((await self.plugin.get_game(appid))["status"]["ask_hdr"])
        self.http.routes[self.elden_url] = addon(True, b"elden 3")
        self.assertFalse((await self.plugin.update(appid)).get("up_to_date"))
        self.assertIsNone((await self.plugin.get_game(appid))["status"]["ask_hdr"])  # an update does not ask again
        await self.plugin.set_game_prefs(appid, {"dll_name": "d3d12.dll"})
        self.assertTrue((await self.plugin.update(appid))["ok"])
        self.assertIsNone((await self.plugin.get_game(appid))["status"]["ask_hdr"])  # nor does another DLL name
        self.assertEqual(await self.plugin.hdr_answered(999), {"ok": True})  # not installed: nothing to do

    async def test_update_all_reports_the_step(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        self.assertTrue((await self.plugin.install(19680))["ok"])
        self.decky.events.clear()
        await self.plugin.update_all()
        messages = [a[0]["message"] for name, a in self.decky.events if name == "hdrdeck_progress"]
        self.assertTrue(any(m.startswith("(1/2) ") for m in messages), messages)
        self.assertTrue(any(m.startswith("(2/2) ") for m in messages), messages)
        fractions = [a[0]["fraction"] for name, a in self.decky.events if name == "hdrdeck_progress"]
        self.assertTrue(all(0 <= f <= 1 for f in fractions))
        self.assertEqual(fractions, sorted(fractions))  # the bar never goes back
        self.assertIsNone(self.plugin._batch)

    async def test_list_games(self):
        games = {g["name"]: g for g in await self.plugin.list_games()}
        self.assertEqual(sorted(games), ["Alice: Madness Returns", "ELDEN RING", "Hades", "Lies of P"])
        self.assertEqual(games["ELDEN RING"]["mod_kind"], "named")
        self.assertEqual(games["Lies of P"]["mod_kind"], "generic")
        self.assertFalse(games["ELDEN RING"]["installed"])
        lies = await self.plugin.get_game(1627720)
        self.assertEqual(lies["match"]["title"], "Generic: Unreal Engine Extended")
        self.assertEqual((await self.plugin.get_game(19680))["scan"]["api_label"], "DX9")
        await self.plugin.set_settings({"show_all_games": True})
        names = [g["name"] for g in await self.plugin.list_games()]
        self.assertIn("Celeste", names)
        self.assertNotIn("3DMark", names)
        # Turning RHI's fixes off drops its blacklist immediately.
        await self.plugin.set_settings({"use_rhi_manifest": False})
        self.assertIn("3DMark", [g["name"] for g in await self.plugin.list_games()])

    async def test_linux_version_with_a_mod(self):
        hades = {g["name"]: g for g in await self.plugin.list_games()}["Hades"]
        self.assertEqual((hades["has_exe"], hades["mod_kind"], hades["can_install"]), (False, "named", False))
        self.assertEqual((await self.plugin.check_news())["new_mods"], [])
        result = await self.plugin.install(1145360)
        self.assertFalse(result["ok"])
        self.assertIn("Proton", result["error"])
        self.assertEqual(os.listdir(self.hades), ["Hades.x86_64"])
        # Steam downloads the Windows version into a folder below: seen without a manual rescan.
        write(os.path.join(self.hades, "x64", "Hades.exe"), build_pe(True, imports=["d3d11.dll"], padding=MB))
        self.assertTrue({g["name"]: g for g in await self.plugin.list_games()}["Hades"]["can_install"])
        self.assertTrue((await self.plugin.get_game(1145360))["scan"]["has_windows_exe"])

    async def test_windows_ready_waits_for_the_whole_download(self):
        await self.plugin.list_games()
        manifest = os.path.join(self.hades, "..", "..", "appmanifest_1145360.acf")
        self.assertFalse(await self.plugin.windows_ready(1145360))  # still the Linux version
        write(os.path.join(self.hades, "Hades.exe"), build_pe(True, imports=["d3d11.dll"], padding=MB))
        for flags in (6, 1026, 1030, 518):
            write(manifest, acf(1145360, "Hades", "Hades", flags))
            self.assertFalse(await self.plugin.windows_ready(1145360), flags)
        os.remove(manifest)
        self.assertFalse(await self.plugin.windows_ready(1145360))
        write(manifest, acf(1145360, "Hades", "Hades"))
        self.assertTrue(await self.plugin.windows_ready(1145360))

    async def test_an_unfinished_download_is_still_the_linux_version(self):
        async def seen():
            listed = {g["name"]: g for g in await self.plugin.list_games()}
            return listed["Hades"]["has_exe"], (await self.plugin.get_game(1145360))["scan"]["has_windows_exe"]

        self.assertEqual(await seen(), (False, False))
        manifest = os.path.join(self.hades, "..", "..", "appmanifest_1145360.acf")
        write(os.path.join(self.hades, "Hades.exe"), build_pe(True, imports=["d3d11.dll"], padding=MB))
        for flags in (6, 1026, 1030):  # 1026: Steam does not call it installed meanwhile
            write(manifest, acf(1145360, "Hades", "Hades", flags))
            self.assertEqual(await seen(), (False, False), flags)
        self.assertFalse((await self.plugin.install(1145360))["ok"])
        write(manifest, acf(1145360, "Hades", "Hades"))
        self.assertEqual(await seen(), (True, True))
        os.remove(manifest)  # uninstalled
        self.assertNotIn("Hades", [g["name"] for g in await self.plugin.list_games()])

    async def test_get_game_loads_catalog_on_first_use(self):
        detail = await self.plugin.get_game(1245620)  # no list_games() before
        self.assertEqual(detail["match"]["mod_name"], "ELDEN RING")
        self.assertEqual(self.plugin.catalog.summary()["source"], "wiki")

    async def test_install_update_uninstall_named_mod(self):
        detail = await self.plugin.get_game(1245620)
        self.assertEqual(detail["dll_name"], "dxgi.dll")
        self.assertEqual(detail["foreign_proxies"], {"dxgi.dll": "unknown"})
        self.assertTrue(any("Anti-cheat" in w for w in detail["warnings"]))
        self.assertEqual(detail["launch_hint"], "")

        result = await self.plugin.install(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["launch_dll"], "dxgi")
        game_dir = self.game_dir()
        files = sorted(os.listdir(game_dir))
        addon_name = os.path.basename(self.elden_url)
        self.assertIn(addon_name, files)
        self.assertIn("ReShade.ini", files)
        self.assertTrue(pe.parse(os.path.join(game_dir, "dxgi.dll")).is64)
        with open(os.path.join(game_dir, "dxgi.dll"), "rb") as fh:
            self.assertIn(b"crosire-64", fh.read())
        with open(os.path.join(game_dir, "ReShade.ini")) as fh:
            self.assertIn("TutorialProgress=4", fh.read())

        detail = await self.plugin.get_game(1245620)
        status = detail["status"]
        self.assertEqual((status["reshade_version"], status["dll_name"], status["addon_file"]), ("6.6.2", "dxgi.dll", addon_name))
        self.assertEqual(detail["foreign_proxies"], {})
        self.assertEqual(detail["launch_hint"], "")  # Proton loads a game-folder dxgi.dll by itself
        self.assertTrue((await self.plugin.list_games())[1]["installed"])

        self.assertTrue(await self.plugin.launch_options_ok(1245620, "-skipintro"))
        applied = await self.plugin.launch_options_apply(1245620, "-skipintro")
        self.assertEqual(applied, {"options": "-skipintro", "changed": False})
        # Under WineD3D, dxgi is Wine's built-in and the override is needed.
        wined3d = await self.plugin.launch_options_apply(1245620, "PROTON_USE_WINED3D=1 %command%")
        self.assertTrue(launchopts.has_override(wined3d["options"], "dxgi"), wined3d)
        self.assertFalse(await self.plugin.launch_options_ok(1245620, "PROTON_USE_WINED3D=1 %command%"))

        # Update keeps things in place and is idempotent.
        self.assertTrue((await self.plugin.update(1245620))["ok"])
        self.assertEqual(len(self.plugin.installer.state["1245620"]["backups"]), 1)

        result = await self.plugin.uninstall(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["restored"], ["dxgi.dll"])
        self.assertEqual((result["launch_dll"], result["launch_env"]), (None, []))  # HDRDeck added no override
        self.assertEqual(sorted(os.listdir(game_dir)), ["dxgi.dll", "eldenring.exe", "start_protected_game.exe"])
        with open(os.path.join(game_dir, "dxgi.dll"), "rb") as fh:
            self.assertIn(b"some other mod", fh.read())
        self.assertEqual(await self.plugin.launch_options_clear('WINEDLLOVERRIDES="dxgi=n,b" %command% -skipintro', "dxgi", []), "-skipintro")
        self.assertFalse((await self.plugin.uninstall(1245620))["ok"])

    async def test_failed_mod_download_leaves_game_untouched(self):
        before = sorted(os.listdir(self.game_dir()))
        del self.http.routes[self.elden_url]
        result = await self.plugin.install(1245620)
        self.assertFalse(result["ok"])
        self.assertIn("RenoDX", result["error"])
        self.assertEqual(sorted(os.listdir(self.game_dir())), before)
        with open(os.path.join(self.game_dir(), "dxgi.dll"), "rb") as fh:
            self.assertIn(b"some other mod", fh.read())
        self.assertNotIn("1245620", self.plugin.installer.state)
        self.assertFalse(os.path.isdir(os.path.join(self.plugin.runtime_dir, "backups")))
        self.assertIsNone((await self.plugin.get_overview())["busy"])

    async def test_update_only_changes_what_is_newer(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        downloads = len([u for u, _ in self.http.requests if u == self.elden_url])
        game = self.game_dir()
        files = {f: os.path.getmtime(os.path.join(game, f)) for f in os.listdir(game)}
        os.utime(os.path.join(game, "dxgi.dll"), (1000, 1000))
        files["dxgi.dll"] = 1000
        result = await self.plugin.update(1245620)
        self.assertTrue(result["ok"] and result["up_to_date"], result)
        self.assertIn("already up to date", result["message"])
        self.assertEqual({f: os.path.getmtime(os.path.join(game, f)) for f in os.listdir(game)}, files)  # nothing rewritten
        self.assertNotIn("dxgi.dll.part", os.listdir(os.path.join(self.plugin.installer.data_dir, "downloads")))
        # The server was asked whether the mod changed; it was not downloaded again.
        self.assertIn(self.elden_url, self.http.heads)
        self.assertEqual(len([u for u, _ in self.http.requests if u == self.elden_url]), downloads)

        # A new build of the mod is installed.
        self.http.routes[self.elden_url] = addon(True, b"elden v2")
        result = await self.plugin.update(1245620)
        self.assertTrue(result["ok"], result)
        self.assertFalse(result.get("up_to_date"))
        addon_file = self.plugin.installer.status(1245620)["addon_file"]
        self.assertIn(b"elden v2", self.read(os.path.join(game, addon_file)))
        all_results = (await self.plugin.update_all())["results"]
        self.assertEqual([(r["name"], r["up_to_date"]) for r in all_results], [("ELDEN RING", True)])

    async def test_news_about_a_newer_mod(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        self.assertEqual((await self.plugin.check_news(True, True))["mod_updates"], [])
        downloads = len([u for u, _ in self.http.requests if u == self.elden_url])
        self.http.routes[self.elden_url] = addon(True, b"elden v2") + b"a longer build"
        self.assertEqual((await self.plugin.check_news(True))["mod_updates"], [])  # asked a moment ago
        news = await self.plugin.check_news(True, True)
        self.assertEqual([g["name"] for g in news["mod_updates"]], ["ELDEN RING"])
        self.assertEqual(len(news["announce"]["mod_updates"]), 1)
        news = await self.plugin.check_news(True)
        self.assertEqual((len(news["mod_updates"]), news["announce"]["mod_updates"]), (1, []))
        self.assertEqual(len([u for u, _ in self.http.requests if u == self.elden_url]), downloads)  # only asked
        self.http.routes.pop(self.elden_url)  # offline: the last answer stays
        self.assertEqual(len((await self.plugin.check_news(False, True))["mod_updates"]), 1)
        self.http.routes[self.elden_url] = addon(True, b"elden v2") + b"a longer build"
        self.assertTrue((await self.plugin.update_all([1245620]))["ok"])
        self.assertEqual((await self.plugin.check_news())["mod_updates"], [])

    async def test_news_for_an_install_without_server_info(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        self.plugin.installer.state["1245620"]["addon"].pop("remote")
        self.assertEqual((await self.plugin.check_news(False, True))["mod_updates"], [])
        self.http.routes[self.elden_url] = addon(True, b"elden v2") + b"a longer build"
        self.assertEqual(len((await self.plugin.check_news(False, True))["mod_updates"]), 1)

    async def test_news_about_a_broken_install(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        self.assertTrue((await self.plugin.install(19680))["ok"])
        self.assertEqual((await self.plugin.check_news())["broken"], [])
        ini = os.path.join(self.game_dir(), "ReShade.ini")
        write(ini, self.read(ini) + b"\n[OVERLAY]\nTutorialProgress=4\n")  # ReShade writes its settings
        self.assertEqual((await self.plugin.check_news())["broken"], [])
        write(os.path.join(self.game_dir(), "dxgi.dll"), build_pe(True, dll=True, marker=b"the game's own"))
        news = await self.plugin.check_news(True)
        self.assertEqual([(g["name"], g["issues"]) for g in news["broken"]], [("ELDEN RING", ["Replaced: dxgi.dll."])])
        self.assertEqual(len(news["announce"]["broken"]), 1)
        self.assertEqual([r["name"] for r in (await self.plugin.update_all([1245620]))["results"]], ["ELDEN RING"])
        self.assertEqual((await self.plugin.check_news())["broken"], [])
        # Uninstall puts back the file the game update brought.
        self.assertTrue((await self.plugin.uninstall(1245620))["ok"])
        self.assertIn(b"the game's own", self.read(os.path.join(self.game_dir(), "dxgi.dll")))

    async def test_news_with_the_game_gone_busy_or_turned_off(self):
        self.assertTrue((await self.plugin.install(19680))["ok"])
        rec = self.plugin.installer.state["19680"]
        os.unlink(os.path.join(rec["target_dir"], rec["reshade"]["file"]))
        await self.plugin.set_settings({"notify_news": False})
        news = await self.plugin.check_news(True)
        self.assertEqual((len(news["broken"]), news["announce"]["broken"]), (1, []))
        async with self.plugin.lock:
            self.assertTrue((await self.plugin.check_news(True))["busy"])
        os.unlink(os.path.join(os.path.dirname(os.path.dirname(self.alice)), "appmanifest_19680.acf"))
        self.assertEqual((await self.plugin.check_news(True))["broken"], [])  # SD card out

    async def test_update_backs_up_a_replaced_dll(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        dll = os.path.join(self.game_dir(), "dxgi.dll")
        write(dll, build_pe(True, dll=True, marker=b"OptiScaler from a later mod"))
        self.assertEqual((await self.plugin.get_game(1245620, True))["foreign_proxies"], {})  # same name as ours
        self.assertTrue((await self.plugin.update(1245620))["ok"])
        self.assertEqual(len(self.plugin.installer.state["1245620"]["backups"]), 2)
        result = await self.plugin.uninstall(1245620)
        self.assertEqual(result["restored"], ["dxgi.dll"])
        with open(dll, "rb") as fh:
            self.assertIn(b"OptiScaler from a later mod", fh.read())  # newest backup wins

    async def test_dxvk_hdr_from_earlier_versions_is_cleaned_up(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        # An earlier version (with the HDR toggle) added DXVK_HDR=1 and recorded it.
        self.plugin.installer.set_launch_env(1245620, ["DXVK_HDR"])
        old = 'DXVK_HDR=1 WINEDLLOVERRIDES="dxgi=n,b" mangohud %command%'
        self.assertFalse(await self.plugin.launch_options_ok(1245620, old))
        applied = await self.plugin.launch_options_apply(1245620, old)
        self.assertEqual(applied["options"], 'WINEDLLOVERRIDES="dxgi=n,b" mangohud %command%')
        self.assertEqual(self.plugin.installer.status(1245620)["launch_env"], [])
        # A DXVK_HDR the user set themselves is never touched.
        own = 'DXVK_HDR=1 WINEDLLOVERRIDES="dxgi=n,b" %command%'
        self.assertTrue(await self.plugin.launch_options_ok(1245620, own))
        self.assertEqual((await self.plugin.launch_options_apply(1245620, own))["options"], own)
        self.assertNotIn("dxvk_hdr", (await self.plugin.get_overview())["settings"])

    async def test_generic_unreal_into_binaries(self):
        result = await self.plugin.install(1627720)
        self.assertTrue(result["ok"], result)
        target = os.path.join(self.lies, "LiesofP", "Binaries", "Win64")
        self.assertTrue(os.path.isfile(os.path.join(target, "dxgi.dll")))
        self.assertTrue(os.path.isfile(os.path.join(target, "renodx-ue-extended.addon64")))
        self.assertFalse(os.path.exists(os.path.join(self.lies, "dxgi.dll")))

        # Removing and re-adding only the addon keeps it next to ReShade,
        # even if the install-folder preference changed in the meantime.
        self.assertTrue((await self.plugin.remove_addon(1627720))["ok"])
        self.assertFalse(os.path.exists(os.path.join(target, "renodx-ue-extended.addon64")))
        detail = await self.plugin.set_game_prefs(1627720, {"subpath": "."})
        self.assertEqual(detail["scan"]["target_rel"], ".")
        result = await self.plugin.install_addon_only(1627720)
        self.assertTrue(result["ok"], result)
        self.assertTrue(os.path.isfile(os.path.join(target, "renodx-ue-extended.addon64")))
        self.assertFalse(os.path.exists(os.path.join(self.lies, "renodx-ue-extended.addon64")))

    async def test_addon_only_needs_reshade(self):
        result = await self.plugin.install_addon_only(1245620)
        self.assertFalse(result["ok"])
        self.assertIn("not installed", result["error"])
        self.assertFalse(any(f.endswith(".addon64") for f in os.listdir(self.game_dir())))

    async def test_32bit_dx9_game(self):
        result = await self.plugin.install(19680)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["launch_dll"], "d3d9")
        target = os.path.join(self.alice, "Binaries", "Win32")
        self.assertFalse(pe.parse(os.path.join(target, "d3d9.dll")).is64)
        self.assertTrue(os.path.isfile(os.path.join(target, os.path.basename(self.alice_url32))))

    async def test_prefs_reshade_only_and_switching_dll(self):
        detail = await self.plugin.set_game_prefs(1245620, {"mod_choice": "none", "dll_name": "d3d12.dll"})
        self.assertEqual(detail["match"]["kind"], "none")
        self.assertEqual(detail["dll_name"], "d3d12.dll")
        result = await self.plugin.install(1245620, False)
        self.assertTrue(result["ok"], result)
        game_dir = self.game_dir()
        self.assertTrue(os.path.isfile(os.path.join(game_dir, "d3d12.dll")))
        self.assertFalse(any(f.endswith(".addon64") for f in os.listdir(game_dir)))
        # Switching the DLL name cleanly replaces the previous install.
        await self.plugin.set_game_prefs(1245620, {"dll_name": "auto", "mod_choice": "auto"})
        result = await self.plugin.install(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["previous_launch_dll"], "d3d12")
        self.assertFalse(os.path.exists(os.path.join(game_dir, "d3d12.dll")))
        applied = await self.plugin.launch_options_apply(1245620, 'WINEDLLOVERRIDES="d3d12=n,b" %command% -x', "d3d12")
        self.assertFalse(launchopts.has_override(applied["options"], "d3d12"), applied)  # the old entry goes
        self.assertFalse(launchopts.has_override(applied["options"], "dxgi"), applied)  # and none is needed
        self.assertIn("-x", applied["options"])

    # -- existing manual installs -----------------------------------------------
    async def test_manual_reshade_under_another_name_is_moved_aside(self):
        game = self.game_dir()
        os.unlink(os.path.join(game, "dxgi.dll"))
        write(os.path.join(game, "d3d11.dll"), build_pe(True, dll=True, marker=b"crosire manual 6.1"))
        write(os.path.join(game, "ReShade.ini"), "[GENERAL]\nPresetPath=.\\MyPreset.ini\n")
        detail = await self.plugin.get_game(1245620)
        self.assertEqual(detail["will_move"], {"reshade": ["d3d11.dll"], "addons": []})
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        files = os.listdir(game)
        self.assertIn("dxgi.dll", files)
        self.assertNotIn("d3d11.dll", files)  # would otherwise load a second ReShade
        with open(os.path.join(game, "ReShade.ini")) as fh:
            self.assertIn("PresetPath=.\\MyPreset.ini", fh.read())  # user's settings kept
        self.assertEqual((await self.plugin.get_game(1245620))["will_move"], {"reshade": [], "addons": []})
        result = await self.plugin.uninstall(1245620)
        self.assertEqual(result["restored"], ["d3d11.dll"])
        self.assertIn(b"crosire manual 6.1", self.read(os.path.join(game, "d3d11.dll")))
        self.assertTrue(os.path.isfile(os.path.join(game, "ReShade.ini")))  # not ours, so not deleted

    async def test_other_renodx_mods_are_moved_aside_but_tools_stay(self):
        game = self.game_dir()
        name = os.path.basename(self.elden_url)
        write(os.path.join(game, "renodx-eldenring-nexus.addon64"), addon(True, b"older nexus build"))
        write(os.path.join(game, name), addon(True, b"user's own copy"))  # same name as the download
        write(os.path.join(game, "renodx-fpslimiter.addon64"), addon(True, b"tool"))
        detail = await self.plugin.get_game(1245620)
        self.assertEqual(detail["will_move"]["addons"], sorted([name, "renodx-eldenring-nexus.addon64"]))
        # ReShade only: addons are left alone
        self.assertTrue((await self.plugin.install(1245620, False))["ok"])
        self.assertTrue(os.path.isfile(os.path.join(game, "renodx-eldenring-nexus.addon64")))
        await self.plugin.uninstall(1245620)

        self.assertTrue((await self.plugin.install(1245620))["ok"])
        files = os.listdir(game)
        self.assertNotIn("renodx-eldenring-nexus.addon64", files)
        self.assertIn("renodx-fpslimiter.addon64", files)
        self.assertIn(b"elden", self.read(os.path.join(game, name)))  # the downloaded mod
        # Update: our own file is replaced in place, not backed up again
        backups = len(self.plugin.installer.state["1245620"]["backups"])
        self.assertTrue((await self.plugin.update(1245620))["ok"])
        self.assertEqual(len(self.plugin.installer.state["1245620"]["backups"]), backups)

        result = await self.plugin.uninstall(1245620)
        self.assertIn("renodx-eldenring-nexus.addon64", result["restored"])
        self.assertIn(name, result["restored"])
        self.assertIn(b"user's own copy", self.read(os.path.join(game, name)))  # not lost
        self.assertIn(b"older nexus build", self.read(os.path.join(game, "renodx-eldenring-nexus.addon64")))
        self.assertIn(b"tool", self.read(os.path.join(game, "renodx-fpslimiter.addon64")))

    async def test_other_mods_and_reset_game(self):
        game = self.game_dir()
        os.unlink(os.path.join(game, "dxgi.dll"))
        write(os.path.join(game, "d3d11.dll"), build_pe(True, dll=True, marker=b"crosire manual"))
        write(os.path.join(game, "renodx-eldenring-nexus.addon64"), addon(True, b"own"))
        write(os.path.join(game, "dxvk.conf"), "dxgi.enableHDR = True\n")
        summary = {g["name"]: g for g in await self.plugin.list_games(True)}["ELDEN RING"]
        self.assertEqual(summary["other_mods"], ["DXVK", "ReShade", "RenoDX"])
        detail = await self.plugin.get_game(1245620)
        self.assertEqual({m["rel"] for m in detail["other_mods"]}, {"Game/d3d11.dll", "Game/renodx-eldenring-nexus.addon64", "Game/dxvk.conf"})

        self.assertTrue((await self.plugin.install(1245620))["ok"])
        detail = await self.plugin.get_game(1245620)
        self.assertEqual([m["rel"] for m in detail["other_mods"]], ["Game/dxvk.conf"])  # HDRDeck's own files are not "other"
        self.assertGreater(detail["backups"]["files"], 0)

        result = await self.plugin.reset_game(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["launch_dlls"], ["d3d11", "dxgi"])
        self.assertIn("d3d11.dll", result["restored"])  # uninstalled first, then removed as a mod
        self.assertEqual(sorted(os.listdir(game)), ["eldenring.exe", "start_protected_game.exe"])
        self.assertIsNone(self.plugin.installer.record(1245620))
        detail = await self.plugin.get_game(1245620)
        self.assertEqual((detail["other_mods"], detail["reset_files"]), ([], []))
        self.assertTrue(os.path.isfile(os.path.join(result["quarantine"], "Game", "d3d11.dll")))
        self.assertEqual([c["name"] for c in await self.plugin.reset_candidates() if c["modded"]], [])

        deleted = await self.plugin.delete_backups(1245620)
        self.assertTrue(deleted["ok"] and deleted["files"] >= 3, deleted)
        self.assertEqual((await self.plugin.get_game(1245620))["backups"], {"files": 0, "bytes": 0})

    async def test_keep_own_renodx_mod(self):
        game = self.game_dir()
        write(os.path.join(game, "renodx-eldenring-nexus.addon64"), addon(True, b"own"))
        detail = await self.plugin.set_game_prefs(1245620, {"mod_choice": "keep"})
        self.assertEqual((detail["match"]["kind"], detail["match"]["reason"]), ("none", "keeping your own"))
        self.assertEqual(detail["will_move"]["addons"], [])
        self.assertTrue((await self.plugin.install(1245620, False))["ok"])
        self.assertTrue((await self.plugin.update(1245620))["ok"])
        self.assertIn(b"own", self.read(os.path.join(game, "renodx-eldenring-nexus.addon64")))

    async def test_conflicting_files_can_be_deleted(self):
        game = self.game_dir()
        write(os.path.join(game, "renodx-eldenring-nexus.addon64"), addon(True, b"own"))
        self.assertTrue((await self.plugin.install(1245620, True, None, True))["ok"])
        rec = self.plugin.installer.state["1245620"]
        self.assertEqual((rec["backups"], rec["moved_aside"]), ([], []))
        self.assertNotIn("renodx-eldenring-nexus.addon64", os.listdir(game))
        self.assertEqual((await self.plugin.get_overview())["backups"], {"files": 0, "bytes": 0})
        result = await self.plugin.uninstall(1245620)
        self.assertEqual(result["restored"], [])
        self.assertNotIn("dxgi.dll", os.listdir(game))  # "some other mod" was deleted, not backed up

    async def test_launch_override_that_existed_before_is_kept(self):
        own = 'WINEDLLOVERRIDES="dxgi=n,b" %command% -windowed'
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        applied = await self.plugin.launch_options_apply(1245620, own)
        self.assertEqual(applied, {"options": own, "changed": False})
        self.assertTrue((await self.plugin.update(1245620))["ok"])  # remembered across updates
        result = await self.plugin.uninstall(1245620)
        self.assertIsNone(result["launch_dll"])  # the frontend leaves the launch options alone

        # Without a prior override the plugin's own entry is removed again
        # (dinput8 is a Wine built-in, so ReShade under that name needs one).
        await self.plugin.set_game_prefs(1245620, {"dll_name": "dinput8.dll"})
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        applied = await self.plugin.launch_options_apply(1245620, "-windowed")
        self.assertEqual(applied["options"], 'WINEDLLOVERRIDES="dinput8=n,b" %command% -windowed')
        self.assertTrue((await self.plugin.update(1245620))["ok"])
        result = await self.plugin.uninstall(1245620)
        self.assertEqual(result["launch_dll"], "dinput8")
        self.assertEqual(await self.plugin.launch_options_clear(applied["options"], "dinput8", []), "-windowed")

    # -- Unreal Engine Extended: HDR path ------------------------------------------
    def add_hogwarts(self):
        libs = os.path.join(self.home, ".local", "share", "Steam")
        return add_game(libs, 990080, "Hogwarts Legacy", "Hogwarts Legacy", {
            "Phoenix/Binaries/Win64/HogwartsLegacy.exe": build_pe(True, padding=2 * MB),
            "Phoenix/Content/Paks/": b"",
        })

    def renodx_ini(self, game_dir):
        from hdrdeck import ini as ini_mod

        with open(os.path.join(game_dir, "ReShade.ini"), newline="") as fh:
            return ini_mod.IniFile(fh.read())

    async def test_ue_extended_hdr_path_from_rhi_database(self):
        root = self.add_hogwarts()
        target = os.path.join(root, "Phoenix", "Binaries", "Win64")
        detail = await self.plugin.get_game(990080)
        self.assertEqual(detail["match"]["generic_id"], "ue-extended")
        # RHI says "native HDR" (made for Windows); on the Deck Automatic is the SDR to HDR path.
        hdr = detail["hdr"]
        self.assertEqual((hdr["path"], hdr["source"], hdr["rhi"]), ("sdr", "mod default", "game"))
        self.assertTrue((await self.plugin.install(990080))["ok"])
        self.assertEqual(self.renodx_ini(target).get("renodx", "Set_Path"), "1")  # in-game HDR off
        hdr = (await self.plugin.get_game(990080))["hdr"]
        self.assertEqual((hdr["path"], hdr["comment"]), ("sdr", "Native HDR must be on."))

        # The user switches to the game's HDR: written right away, kept on update
        detail = await self.plugin.set_game_prefs(990080, {"hdr_path": "game"})
        self.assertEqual((detail["hdr"]["path"], detail["hdr"]["choice"]), ("game", "game"))
        self.assertEqual(self.renodx_ini(target).get("renodx", "Set_Path"), "0")
        self.assertTrue((await self.plugin.update(990080))["ok"])
        self.assertEqual(self.renodx_ini(target).get("renodx", "Set_Path"), "0")
        await self.plugin.set_game_prefs(990080, {"hdr_path": "auto"})
        self.assertEqual(self.renodx_ini(target).get("renodx", "Set_Path"), "1")

    async def test_managed_hdr_path_follows_a_changed_automatic(self):
        """Installs made while Automatic followed RHI's "native" advice are switched on the next look."""
        root = self.add_hogwarts()
        target = os.path.join(root, "Phoenix", "Binaries", "Win64")
        self.assertTrue((await self.plugin.install(990080))["ok"])
        from hdrdeck import ini as ini_mod

        ini_mod.update_file(os.path.join(target, "ReShade.ini"), {"renodx": {"Set_Path": "0"}}, overwrite=True)
        hdr = (await self.plugin.get_game(990080))["hdr"]
        self.assertEqual(hdr["path"], "sdr")
        self.assertEqual(self.renodx_ini(target).get("renodx", "Set_Path"), "1")

    async def test_existing_ue_extended_setup_is_not_changed_on_update(self):
        """An install from before this feature, which the user got working, stays as it is."""
        root = self.add_hogwarts()
        target = os.path.join(root, "Phoenix", "Binaries", "Win64")
        self.assertTrue((await self.plugin.install(990080))["ok"])
        # simulate the older version: nothing written, nothing managed
        self.plugin.installer.state["990080"].pop("hdr_path_managed")
        write(os.path.join(target, "ReShade.ini"), "[OVERLAY]\nTutorialProgress=4\n\n[renodx]\nSet_Path=0\n")
        hdr = (await self.plugin.get_game(990080))["hdr"]
        self.assertEqual((hdr["path"], hdr["source"]), ("game", "ReShade.ini"))  # as the user set it up
        self.assertTrue((await self.plugin.update(990080))["ok"])
        self.assertEqual(self.renodx_ini(target).get("renodx", "Set_Path"), "0")
        self.assertEqual((await self.plugin.get_game(990080))["hdr"]["path"], "game")

    async def test_no_hdr_row_for_dedicated_mods(self):
        self.assertIsNone((await self.plugin.get_game(1245620))["hdr"])

    async def test_local_addon_and_wrong_bitness(self):
        downloads = os.path.join(self.home, "Downloads")
        custom = write(os.path.join(downloads, "renodx-custom.addon64"), addon(True, b"custom"))
        old_addon = write(os.path.join(downloads, "renodx-old.addon32"), addon(False, b"old"))
        before = sorted(os.listdir(self.game_dir()))
        bad = await self.plugin.install(1245620, True, old_addon)
        self.assertFalse(bad["ok"])
        self.assertIn("32-bit", bad["error"])
        self.assertEqual(sorted(os.listdir(self.game_dir())), before)  # nothing half-installed
        good = await self.plugin.install(1245620, True, custom)
        self.assertTrue(good["ok"], good)
        self.assertEqual(good["status"]["addon_kind"], "local")
        self.assertTrue(os.path.isfile(custom))  # source kept
        # "Update" refreshes ReShade but keeps a hand-picked addon.
        self.assertTrue((await self.plugin.update(1245620))["ok"])
        self.assertEqual(self.plugin.installer.status(1245620)["addon_file"], "renodx-custom.addon64")

    async def test_offline_install_fails_cleanly(self):
        self.http.routes.clear()
        before = sorted(os.listdir(self.game_dir()))
        result = await self.plugin.install(1245620)
        self.assertFalse(result["ok"])
        self.assertIn("ReShade", result["error"])
        self.assertNotIn("1245620", self.plugin.installer.state)
        self.assertEqual(sorted(os.listdir(self.game_dir())), before)

    async def test_write_errors_do_not_break_the_game(self):
        import errno
        from unittest import mock

        before = sorted(os.listdir(self.game_dir()))
        # Disk full while copying: nothing has been replaced yet.
        with mock.patch("hdrdeck.installer.shutil.copyfile", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            result = await self.plugin.install(1245620)
        self.assertFalse(result["ok"])
        self.assertIn("No space left", result["error"])
        self.assertEqual(sorted(os.listdir(self.game_dir())), before)
        # Failure at the very last step: the other tool's dxgi.dll is put back.
        real_replace = os.replace

        def failing_replace(src, dst):
            if dst.endswith("dxgi.dll"):
                raise OSError(errno.EIO, "Input/output error")
            return real_replace(src, dst)

        with mock.patch("hdrdeck.installer.os.replace", side_effect=failing_replace):
            result = await self.plugin.install(1245620)
        self.assertFalse(result["ok"])
        self.assertEqual(sorted(os.listdir(self.game_dir())), before)
        with open(os.path.join(self.game_dir(), "dxgi.dll"), "rb") as fh:
            self.assertIn(b"some other mod", fh.read())
        self.assertNotIn("1245620", self.plugin.installer.state)
        self.assertTrue((await self.plugin.install(1245620))["ok"])  # and it still works afterwards

    async def test_hand_picked_addon_survives_a_dll_rename(self):
        custom = write(os.path.join(self.home, "Downloads", "renodx-custom.addon64"), addon(True, b"custom"))
        self.assertTrue((await self.plugin.install(1245620, True, custom))["ok"])
        os.unlink(custom)  # the user has cleaned up their Downloads folder
        await self.plugin.set_game_prefs(1245620, {"dll_name": "d3d12.dll"})
        result = await self.plugin.update(1245620)
        self.assertTrue(result["ok"], result)
        files = sorted(os.listdir(self.game_dir()))
        self.assertIn("d3d12.dll", files)
        self.assertIn("renodx-custom.addon64", files)
        self.assertFalse(any(f.endswith("-tmp") for f in files))
        status = self.plugin.installer.status(1245620)
        self.assertEqual((status["addon_file"], status["addon_kind"]), ("renodx-custom.addon64", "local"))
        with open(os.path.join(self.game_dir(), "dxgi.dll"), "rb") as fh:
            self.assertIn(b"some other mod", fh.read())  # original restored when ReShade moved to d3d12.dll

    # -- controller access to the ReShade menu ------------------------------------
    def reshade_ini(self):
        with open(os.path.join(self.game_dir(), "ReShade.ini")) as fh:
            return fh.read()

    async def test_controller_opens_reshade(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        self.assertIn("[INPUT]\nGamepadNavigation=1", self.reshade_ini())
        self.assertTrue((await self.plugin.get_overview())["settings"]["reshade_gamepad"])

        await self.plugin.set_settings({"reshade_gamepad": False})
        self.assertNotIn("GamepadNavigation", self.reshade_ini())
        self.assertTrue((await self.plugin.update(1245620))["ok"])
        self.assertNotIn("GamepadNavigation", self.reshade_ini())  # updates follow the setting

        await self.plugin.set_settings({"reshade_gamepad": True})
        self.assertIn("GamepadNavigation=1", self.reshade_ini())
        self.assertTrue((await self.plugin.uninstall(1245620))["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.game_dir(), "ReShade.ini")))  # HDRDeck made it

    async def test_controller_setting_of_the_user_is_kept(self):
        ini_path = write(os.path.join(self.game_dir(), "ReShade.ini"), "[INPUT]\nGamepadNavigation=0\nKeyOverlay=36,0,0,0\n")
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        self.assertIn("GamepadNavigation=0", self.reshade_ini())
        await self.plugin.set_settings({"reshade_gamepad": False})
        await self.plugin.set_settings({"reshade_gamepad": True})
        self.assertIn("GamepadNavigation=0", self.reshade_ini())
        self.assertTrue((await self.plugin.uninstall(1245620))["ok"])
        self.assertIn("[INPUT]\nGamepadNavigation=0\nKeyOverlay=36,0,0,0\n", self.reshade_ini())  # someone else's file stays
        os.unlink(ini_path)

        # The user turned it on themselves: turning the setting off leaves it alone.
        write(ini_path, "[INPUT]\nGamepadNavigation=1\n")
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        await self.plugin.set_settings({"reshade_gamepad": False})
        self.assertIn("GamepadNavigation=1", self.reshade_ini())

    async def test_controller_entry_is_taken_back_from_another_ini(self):
        write(os.path.join(self.game_dir(), "ReShade.ini"), "[GENERAL]\nEffectSearchPaths=.\\reshade-shaders\\Shaders\n")
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        self.assertIn("GamepadNavigation=1", self.reshade_ini())
        self.assertTrue((await self.plugin.uninstall(1245620))["ok"])
        text = self.reshade_ini()
        self.assertNotIn("GamepadNavigation", text)
        self.assertIn("EffectSearchPaths=.\\reshade-shaders\\Shaders", text)

    async def test_upgrade_from_an_older_version(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        await self.plugin._unload()
        # What 0.4.x left behind: no controller setting, no entry in ReShade.ini, no "gamepad" in installs.json.
        write(self.plugin.settings_path, json.dumps({"manage_launch_options": True, "use_rhi_manifest": True, "games": {}}))
        with open(self.plugin.installer.state_path) as fh:
            state = json.load(fh)
        del state["1245620"]["ini"]["gamepad"]
        write(self.plugin.installer.state_path, json.dumps(state))
        write(os.path.join(self.game_dir(), "ReShade.ini"), self.reshade_ini().replace("GamepadNavigation=1\n", ""))

        self.plugin = sys.modules["main"].Plugin()
        for obj in (self.plugin, self.plugin.reshade, self.plugin.catalog, self.plugin.installer, self.plugin.anticheat):
            obj.http = self.http
        await self.plugin._main()
        self.assertIn("GamepadNavigation=1", self.reshade_ini())
        self.assertTrue((await self.plugin.update(1245620))["ok"])
        await self.plugin.set_settings({"reshade_gamepad": False})
        self.assertNotIn("GamepadNavigation", self.reshade_ini())

    async def test_existing_installs_get_the_controller_entry_at_start(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        ini_path = os.path.join(self.game_dir(), "ReShade.ini")
        with open(ini_path) as fh:
            text = fh.read()
        write(ini_path, text.replace("GamepadNavigation=1", ""))  # made by an earlier version
        await self.plugin._main()
        self.assertIn("GamepadNavigation=1", self.reshade_ini())

    # -- other launchers ------------------------------------------------------------
    async def test_decky_framegen_needs_its_optiscaler_first(self):
        fgmod = "~/fgmod/fgmod %command%"
        os.unlink(os.path.join(self.game_dir(), "dxgi.dll"))
        compat = await self.plugin.get_compat(1245620, fgmod)
        self.assertEqual(compat["launchers"], ["Decky Framegen"])
        self.assertEqual(compat["notes"][0]["title"], "Start the game once first")
        result = await self.plugin.install(1245620, True, None, False, fgmod)
        self.assertFalse(result["ok"])
        self.assertIn("Start the game once", result["error"])
        self.assertEqual(sorted(os.listdir(self.game_dir())), ["eldenring.exe", "start_protected_game.exe"])

        # After a start, Decky Framegen's OptiScaler is dxgi.dll and loads ReShade.
        self.add_optiscaler()
        self.assertEqual((await self.plugin.get_compat(1245620, fgmod))["notes"][0]["level"], "info")
        result = await self.plugin.install(1245620, True, None, False, fgmod)
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["status"]["mode"], result["status"]["dll_name"]), ("optiscaler", "ReShade64.dll"))
        self.assertIn("LoadReshade=true", self.opti_ini())

    async def test_decky_framegen_after_hdrdeck(self):
        fgmod = "~/fgmod/fgmod %command%"
        os.unlink(os.path.join(self.game_dir(), "dxgi.dll"))
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        ours = self.read(os.path.join(self.game_dir(), "dxgi.dll"))
        note = (await self.plugin.get_compat(1245620, fgmod))["notes"][0]
        self.assertEqual((note["level"], note["title"]), ("warning", "Decky Framegen and ReShade clash"))

        # Its first start moves our dxgi.dll to dxgi.dll.b and puts OptiScaler there.
        os.replace(os.path.join(self.game_dir(), "dxgi.dll"), os.path.join(self.game_dir(), "dxgi.dll.b"))
        self.add_optiscaler()
        self.assertIn("Press Update", (await self.plugin.get_game(1245620))["status"]["problems"][0])
        result = await self.plugin.update(1245620, False, fgmod)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"]["mode"], "optiscaler")
        files = os.listdir(self.game_dir())
        self.assertNotIn("dxgi.dll.b", files)  # our copy, not Decky Framegen's
        self.assertIn("ReShade64.dll", files)
        self.assertNotEqual(self.read(os.path.join(self.game_dir(), "dxgi.dll")), ours)

    async def test_backup_named_like_ours_but_different_stays(self):
        os.unlink(os.path.join(self.game_dir(), "dxgi.dll"))
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        theirs = write(os.path.join(self.game_dir(), "dxgi.dll.b"), build_pe(True, dll=True, marker=b"a backup of something else"))
        self.assertTrue((await self.plugin.uninstall(1245620))["ok"])
        self.assertTrue(os.path.isfile(theirs))

    def add_optiscaler(self):
        """What Decky Framegen's fgmod script copies into a game at its start."""
        game = self.game_dir()
        write(os.path.join(game, "dxgi.dll"), build_pe(True, dll=True, marker=b"OptiScaler"))
        write(os.path.join(game, "OptiScaler.ini"), "[Upscalers]\nDx12Upscaler=auto\n\n[Plugins]\nLoadReshade=auto\n")

    # -- HelixSR / OptiScaler ---------------------------------------------------
    def add_helixsr(self, name="dxgi.dll", load_reshade="auto"):
        """What HelixSR Desktop / its Decky managers leave in a game folder."""
        game = self.game_dir()
        write(os.path.join(game, name), build_pe(True, dll=True, marker=b"HelixSR Scaler, an OptiScaler build"))
        write(os.path.join(game, "OptiScaler.ini"), f"[Upscalers]\nDx12Upscaler=dlss\n\n[Plugins]\nLoadReshade={load_reshade}\n\n[HelixSR]\nInt8=auto\n")
        write(os.path.join(game, "HelixSR", "helixsr.dll"), b"network")
        lines = ["# version=2.3.1"] + ([] if name == "dxgi.dll" else [f"name={name}"]) + [name, "OptiScaler.ini", "HelixSR/"]
        write(os.path.join(game, "HelixSR-Scaler.files"), "\n".join(lines) + "\n")

    @staticmethod
    def read(path):
        with open(path, "rb") as fh:
            return fh.read()

    def opti_ini(self):
        with open(os.path.join(self.game_dir(), "OptiScaler.ini")) as fh:
            return fh.read()

    async def test_helixsr_first_then_hdrdeck(self):
        os.unlink(os.path.join(self.game_dir(), "dxgi.dll"))
        self.add_helixsr("dxgi.dll")
        helix_dll = self.read(os.path.join(self.game_dir(), "dxgi.dll"))
        detail = await self.plugin.get_game(1245620)
        self.assertEqual(detail["loader"], {"label": "HelixSR Scaler", "dll": "dxgi.dll", "ini": "OptiScaler.ini"})
        self.assertEqual(detail["dll_name"], "ReShade64.dll")
        self.assertEqual(detail["foreign_proxies"], {})  # HelixSR's dxgi.dll is not touched, so no warning

        result = await self.plugin.install(1245620)
        self.assertTrue(result["ok"], result)
        self.assertIsNone(result["launch_dll"])
        self.assertEqual(result["status"]["mode"], "optiscaler")
        game = self.game_dir()
        self.assertEqual(self.read(os.path.join(game, "dxgi.dll")), helix_dll)  # HelixSR untouched
        with open(os.path.join(game, "ReShade64.dll"), "rb") as fh:
            self.assertIn(b"crosire-64", fh.read())
        self.assertIn("LoadReshade=true", self.opti_ini())
        self.assertIn("[HelixSR]\nInt8=auto", self.opti_ini())  # rest of HelixSR's settings kept
        self.assertTrue(os.path.isfile(os.path.join(game, "ReShade.ini")))  # ReShade only loads with a config file
        self.assertTrue(any(f.endswith(".addon64") for f in os.listdir(game)))
        self.assertEqual(self.plugin.installer.state["1245620"]["backups"], [])

        # dxgi.dll needs no launch option; the user's own are left alone.
        self.assertTrue(await self.plugin.launch_options_ok(1245620, "-skipintro"))
        applied = await self.plugin.launch_options_apply(1245620, "-skipintro")
        self.assertEqual(applied, {"options": "-skipintro", "changed": False})
        self.assertEqual((await self.plugin.get_game(1245620))["status"]["problems"], [])

        result = await self.plugin.uninstall(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["launch_dll"], result["launch_env"]), (None, []))
        self.assertIn("LoadReshade=auto", self.opti_ini())  # put back as it was
        self.assertFalse(os.path.exists(os.path.join(game, "ReShade64.dll")))
        self.assertEqual(self.read(os.path.join(game, "dxgi.dll")), helix_dll)
        self.assertTrue(os.path.isfile(os.path.join(game, "HelixSR", "helixsr.dll")))

    async def test_hdrdeck_first_then_helixsr(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        ini_path = os.path.join(self.game_dir(), "ReShade.ini")
        with open(ini_path, "a") as fh:
            fh.write("\n[renodx]\ntoneMapPeakNits=1000\n")  # the user's RenoDX settings
        # HelixSR's installer sees a dxgi.dll and goes in as winmm.dll, with a launch option.
        self.add_helixsr("winmm.dll")
        their_opts = 'WINEDLLOVERRIDES="dxgi=n,b;winmm=n,b" %command%'
        detail = await self.plugin.get_game(1245620)  # no rescan needed: the folder changed
        self.assertEqual(detail["loader"]["dll"], "winmm.dll")
        self.assertTrue(any("Press Update" in p for p in detail["status"]["problems"]))

        result = await self.plugin.update(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["launch_dll"], result["previous_launch_dll"]), (None, "dxgi"))
        files = os.listdir(self.game_dir())
        self.assertIn("ReShade64.dll", files)
        self.assertIn("winmm.dll", files)
        with open(os.path.join(self.game_dir(), "dxgi.dll"), "rb") as fh:
            self.assertIn(b"some other mod", fh.read())  # ReShade moved away; the file we had backed up is back
        self.assertIn("LoadReshade=true", self.opti_ini())
        with open(ini_path) as fh:
            self.assertIn("toneMapPeakNits=1000", fh.read())  # settings survived the move
        applied = await self.plugin.launch_options_apply(1245620, their_opts, "dxgi")
        self.assertEqual(applied["options"], 'WINEDLLOVERRIDES="winmm=n,b" %command%')
        # If the user removes the launch option HelixSR Scaler needs, it is pointed out and fixable.
        self.assertFalse(await self.plugin.launch_options_ok(1245620, ""))
        self.assertEqual((await self.plugin.launch_options_apply(1245620, ""))["options"], 'WINEDLLOVERRIDES="winmm=n,b" %command%')
        self.assertEqual((await self.plugin.get_game(1245620))["status"]["problems"], [])

        # Uninstalling HDRDeck leaves HelixSR's launch option alone.
        result = await self.plugin.uninstall(1245620)
        self.assertIsNone(result["launch_dll"])
        self.assertTrue(os.path.isfile(os.path.join(self.game_dir(), "winmm.dll")))
        self.assertIn("LoadReshade=auto", self.opti_ini())

    async def test_helixsr_update_resets_ini_and_later_removal(self):
        os.unlink(os.path.join(self.game_dir(), "dxgi.dll"))
        self.add_helixsr("dxgi.dll")
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        # A HelixSR update writes a fresh OptiScaler.ini
        write(os.path.join(self.game_dir(), "OptiScaler.ini"), "[Plugins]\nLoadReshade=auto\n[HelixSR]\n")
        problems = (await self.plugin.get_game(1245620))["status"]["problems"]
        self.assertTrue(problems and "no longer loads ReShade" in problems[0])
        self.assertTrue((await self.plugin.update(1245620))["ok"])
        self.assertIn("LoadReshade=true", self.opti_ini())
        self.assertEqual((await self.plugin.get_game(1245620))["status"]["problems"], [])

        # HelixSR removed: ReShade would not load any more; Update installs it on its own.
        for name in ("dxgi.dll", "OptiScaler.ini", "HelixSR-Scaler.files"):
            os.unlink(os.path.join(self.game_dir(), name))
        problems = (await self.plugin.get_game(1245620))["status"]["problems"]
        self.assertTrue(problems and "was removed" in problems[0])
        result = await self.plugin.update(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"]["mode"], "proxy")
        self.assertEqual(result["launch_dll"], "dxgi")
        files = os.listdir(self.game_dir())
        self.assertIn("dxgi.dll", files)
        self.assertNotIn("ReShade64.dll", files)

    async def test_older_install_that_replaced_helixsr_is_repaired(self):
        """Before HelixSR support, installing moved HelixSR's dxgi.dll into the backups."""
        os.unlink(os.path.join(self.game_dir(), "dxgi.dll"))
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        game = self.game_dir()
        # simulate the old behaviour: HelixSR's dxgi.dll sits in our backups, ReShade in its place
        backup = os.path.join(self.plugin.runtime_dir, "backups", "1245620", "1-dxgi.dll")
        write(backup, build_pe(True, dll=True, marker=b"OptiScaler"))
        self.plugin.installer.state["1245620"]["backups"].append({"original": "dxgi.dll", "backup": backup})
        write(os.path.join(game, "OptiScaler.ini"), "[HelixSR]\n")
        result = await self.plugin.update(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"]["mode"], "optiscaler")
        with open(os.path.join(game, "dxgi.dll"), "rb") as fh:
            self.assertIn(b"OptiScaler", fh.read())  # HelixSR is back in place
        self.assertTrue(os.path.isfile(os.path.join(game, "ReShade64.dll")))

    async def test_update_all_skips_games_that_are_gone(self):
        self.assertTrue((await self.plugin.install(1245620))["ok"])
        self.assertTrue((await self.plugin.install(19680))["ok"])
        os.unlink(os.path.join(os.path.dirname(os.path.dirname(self.alice)), "appmanifest_19680.acf"))
        result = await self.plugin.update_all()
        self.assertTrue(result["ok"], result)
        self.assertEqual([r["name"] for r in result["results"]], ["ELDEN RING"])

    async def test_stale_catalog_refreshes_in_background(self):
        await self.plugin.list_games()
        requests = len(self.http.requests)
        await self.plugin.list_games()
        self.assertEqual(len(self.http.requests), requests)  # fresh: no network
        self.plugin.catalog.catalog.fetched_at = 1.0
        self.plugin.catalog.last_attempt = 0.0
        self.decky.events.clear()
        games = await self.plugin.list_games()
        self.assertEqual(len(games), 4)  # served from cache without waiting
        await self.plugin._refresh_task
        self.assertIn("hdrdeck_catalog", [name for name, _ in self.decky.events])
        self.assertGreater(self.plugin.catalog.catalog.fetched_at, 1.0)
        # A failed refresh is not retried on every call.
        self.http.routes.clear()
        self.plugin.catalog.catalog.fetched_at = 1.0
        self.plugin.catalog.last_attempt = 0.0
        await self.plugin.list_games()
        await self.plugin._refresh_task
        requests = len(self.http.requests)
        await self.plugin.list_games()
        self.assertEqual(len(self.http.requests), requests)
        self.assertTrue(self.plugin.catalog.summary()["error"])

    async def test_reshade_check_is_cached(self):
        first = await self.plugin.check_reshade()
        self.assertEqual(first["latest"], "6.6.2")
        requests = len(self.http.requests)
        await self.plugin.check_reshade()
        self.assertEqual(len(self.http.requests), requests)
        await self.plugin.check_reshade(True)
        self.assertGreater(len(self.http.requests), requests)
        self.assertTrue((await self.plugin.install(1245620, False))["ok"])
        self.assertFalse((await self.plugin.get_game(1245620))["reshade_update"])
        self.plugin.latest_reshade = "6.7.0"
        self.assertTrue((await self.plugin.get_game(1245620))["reshade_update"])


class LaunchOptionHdrTests(unittest.TestCase):
    def test_hdr_env(self):
        self.assertEqual(
            launchopts.add_overrides("", ["dxgi"], {"DXVK_HDR": "1"}), 'DXVK_HDR=1 WINEDLLOVERRIDES="dxgi=n,b" %command%'
        )


if __name__ == "__main__":
    unittest.main()
