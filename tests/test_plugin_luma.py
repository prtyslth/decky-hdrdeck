"""End-to-end: Luma mods through main.Plugin, against a fake Steam library and fake internet."""

import importlib
import os
import sys
import tempfile
import unittest

from helpers import ROOT, FakeHttp, add_game, addon, build_pe, fixture, install_decky_stub, luma_zip, make_steam, reshade_installer, write

from hdrdeck import luma, pe
from hdrdeck.renodx import Overrides, RHI_DB_URL, RHI_MANIFEST_URL, RHI_UNREAL_URL, WIKI_URL, Catalog, parse_wiki
from hdrdeck.reshade import DOWNLOAD_URL, RESHADE_HOME

MB = 1024 * 1024
RELEASE = "https://github.com/Filoppi/Luma-Framework/releases/latest/download/"
MAFIA, PREY, BL2, COCOON, BIOSHOCK = 360430, 480490, 49520, 1497440, 409710


def read(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


class LumaPluginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = self.tmp.name
        self.home = os.path.join(base, "home")
        self.data = os.path.join(base, "data")
        install_decky_stub(self.home, os.path.join(base, "settings"), self.data)
        libs = make_steam(self.home)
        self.mafia = add_game(libs["root"], MAFIA, "Mafia III: Definitive Edition", "Mafia III", {
            "mafia3definitiveedition.exe": build_pe(True, imports=["dxgi.dll", "d3d11.dll"], padding=2 * MB),
            "nvngx_dlss.dll": b"game dlss",
        })
        self.prey = add_game(libs["root"], PREY, "Prey", "Prey", {
            "Prey.exe": build_pe(True, imports=["dxgi.dll", "d3d11.dll"], padding=2 * MB),
        })
        self.bl2 = add_game(libs["root"], BL2, "Borderlands 2", "Borderlands 2", {
            "Binaries/Win32/Borderlands2.exe": build_pe(False, imports=["d3d9.dll"], padding=MB),
        })
        self.cocoon = add_game(libs["root"], COCOON, "Cocoon", "COCOON", {
            "universe.exe": build_pe(True, padding=MB),
            "UnityPlayer.dll": build_pe(True, dll=True, imports=["dxgi.dll", "d3d11.dll"]),
            "universe_Data/Managed/Assembly-CSharp.dll": b"x",
        })
        self.bioshock = add_game(libs["root"], BIOSHOCK, "BioShock Remastered", "BioShock Remastered", {
            "Build/Final/BioshockHD.exe": build_pe(False, imports=["dxgi.dll", "d3d11.dll"], padding=MB),
        })
        renodx = parse_wiki(fixture("wiki-Mods.md"))
        self.http = FakeHttp({
            WIKI_URL: fixture("wiki-Mods.md"),
            RHI_MANIFEST_URL: fixture("rhi-manifest.json"),
            RHI_UNREAL_URL: fixture("RenoDXdb-unreal.json"),
            RHI_DB_URL: fixture("RenoDXdb.json"),
            luma.WIKI_URL: fixture("luma-Home.md"),
            RESHADE_HOME: '<a href="/downloads/ReShade_Setup_6.6.2_Addon.exe">',
            DOWNLOAD_URL.format(version="6.6.2"): reshade_installer(),
            renodx.generics["unityengine"].url64: addon(True, b"unity"),
            RELEASE + "Luma-Mafia_III.zip": luma_zip(True, "Mafia III", {"nvngx_dlss.dll": b"luma dlss"}),
            RELEASE + "Luma-Unity_Engine.zip": luma_zip(True, "Unity Engine"),
            RELEASE + "Luma-BioShock_Series-x32.zip": luma_zip(False, "BioShock Series"),
            # Luma-Prey.zip: linked from the wiki, missing from the release (as it really is)
        })
        sys.path.insert(0, ROOT)
        main = importlib.reload(importlib.import_module("main"))
        self.plugin = main.Plugin()
        for obj in (self.plugin, self.plugin.reshade, self.plugin.catalog, self.plugin.installer, self.plugin.anticheat):
            obj.http = self.http
        self.plugin.settings["experimental"] = True
        await self.plugin._main()

    async def asyncTearDown(self):
        await self.plugin._unload()
        self.tmp.cleanup()

    def path(self, *parts: str) -> str:
        return os.path.join(self.mafia, *parts)

    async def test_luma_mod_is_picked_installed_updated_and_removed(self):
        games = {g["name"]: g for g in await self.plugin.list_games()}
        self.assertGreaterEqual((await self.plugin.get_overview())["catalog"]["luma_mods"], 10)
        self.assertEqual(games["Mafia III: Definitive Edition"]["mod_kind"], "luma")
        detail = await self.plugin.get_game(MAFIA)
        match = detail["match"]
        self.assertEqual((match["kind"], match["title"], match["reason"]), ("luma", "Mafia III", "RHI name mapping"))
        self.assertIsNone(detail["alternative"])  # no RenoDX mod for this game
        self.assertEqual(detail["dll_name"], "dxgi.dll")
        self.assertIn({"id": "luma:Mafia III", "label": "Luma: Mafia III"}, await self.plugin.get_mod_choices())

        result = await self.plugin.install(MAFIA)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["message"], (
            "Mafia III: Definitive Edition: Luma's ReShade 6.8.0 as dxgi.dll + Luma-Mafia III.addon. "
            "Replaced the game's nvngx_dlss.dll (kept as a backup; uninstall puts it back)"
        ))
        self.assertEqual(sorted(os.listdir(self.mafia)), [
            "Luma", "Luma-Mafia III.addon", "ReShade.ini", "dxgi.dll", "mafia3definitiveedition.exe", "nvngx_dlss.dll",
        ])
        self.assertIn(b"crosire-luma", read(self.path("dxgi.dll")))  # the ReShade build from the zip
        self.assertEqual(read(self.path("nvngx_dlss.dll")), b"luma dlss")
        self.assertTrue(os.path.isfile(self.path("Luma", "Mafia III", "Tonemap.hlsl")))
        self.assertTrue(os.path.isfile(self.path("Luma", "d3dcompiler_47.dll")))

        self.plugin.latest_reshade = "6.9.1"
        detail = await self.plugin.get_game(MAFIA)
        status = detail["status"]
        self.assertEqual(
            (status["reshade_source"], status["reshade_version"], status["addon_kind"], status["replaced"], status["luma_dirs"]),
            ("luma", "6.8.0", "luma", ["nvngx_dlss.dll"], ["Luma"]),
        )
        self.assertEqual(status["missing_files"], [])
        self.assertFalse(detail["reshade_update"])  # the mod needs the ReShade it came with
        self.assertEqual(detail["other_mods"], [])  # all of it is HDRDeck's install
        self.assertEqual(detail["will_move"], {"reshade": [], "addons": []})

        # Update replaces the files in place; the game's own DLL stays backed up once.
        self.assertTrue((await self.plugin.update(MAFIA))["ok"])
        rec = self.plugin.installer.state[str(MAFIA)]
        self.assertEqual([b["original"] for b in rec["backups"]], ["nvngx_dlss.dll"])
        self.assertEqual(read(self.path("nvngx_dlss.dll")), b"luma dlss")

        result = await self.plugin.uninstall(MAFIA)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["restored"], ["nvngx_dlss.dll"])
        self.assertIn("Luma/", result["removed"])
        self.assertEqual(sorted(os.listdir(self.mafia)), ["mafia3definitiveedition.exe", "nvngx_dlss.dll"])
        self.assertEqual(read(self.path("nvngx_dlss.dll")), b"game dlss")
        self.assertEqual((await self.plugin.get_overview())["backups"], {"files": 0, "bytes": 0})

    async def test_update_without_the_mod_on_the_wiki(self):
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        self.plugin.catalog.luma = Catalog.from_dict({})  # the mod left the wiki, or the list could not be read
        detail = await self.plugin.get_game(MAFIA)
        self.assertEqual((detail["match"]["kind"], detail["match"]["title"], detail["match"]["reason"]), ("luma", "Mafia III", "installed"))
        result = await self.plugin.update(MAFIA)
        self.assertTrue(result["ok"], result)
        self.assertIn(b"crosire-luma", read(self.path("dxgi.dll")))

    async def test_file_from_a_game_update_wins_over_the_backup(self):
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        write(self.path("nvngx_dlss.dll"), b"dlss from a game update")
        self.assertEqual((await self.plugin.get_game(MAFIA))["status"]["missing_files"], [])
        result = await self.plugin.uninstall(MAFIA)
        self.assertNotIn("nvngx_dlss.dll", result["restored"])
        self.assertNotIn("nvngx_dlss.dll", result["removed"])
        self.assertEqual(read(self.path("nvngx_dlss.dll")), b"dlss from a game update")
        self.assertEqual((await self.plugin.get_overview())["backups"]["files"], 1)  # the older copy stays in the backups

    async def test_repair_after_a_game_update_keeps_the_new_game_file(self):
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        ours = read(self.path("nvngx_dlss.dll"))
        write(self.path("nvngx_dlss.dll"), b"dlss from a game update")
        self.assertEqual((await self.plugin.check_news())["broken"][0]["issues"], ["Replaced: nvngx_dlss.dll."])
        result = await self.plugin.update_all([MAFIA])
        self.assertEqual([(r["ok"], r["up_to_date"]) for r in result["results"]], [(True, False)])
        self.assertEqual(read(self.path("nvngx_dlss.dll")), ours)
        self.assertEqual((await self.plugin.check_news())["broken"], [])
        self.assertTrue((await self.plugin.uninstall(MAFIA))["ok"])
        self.assertEqual(read(self.path("nvngx_dlss.dll")), b"dlss from a game update")

    async def test_deleting_conflicts_keeps_replaced_game_files(self):
        write(self.path("dxgi.dll"), build_pe(True, dll=True, marker=b"crosire manual"))
        result = await self.plugin.install(MAFIA, True, None, True)
        self.assertTrue(result["ok"], result)
        rec = self.plugin.installer.state[str(MAFIA)]
        self.assertEqual([b["original"] for b in rec["backups"]], ["nvngx_dlss.dll"])
        result = await self.plugin.uninstall(MAFIA)
        self.assertEqual(result["restored"], ["nvngx_dlss.dll"])
        self.assertEqual(sorted(os.listdir(self.mafia)), ["mafia3definitiveedition.exe", "nvngx_dlss.dll"])

    async def test_deleting_backups_keeps_replaced_game_files(self):
        write(self.path("dxgi.dll"), build_pe(True, dll=True, marker=b"crosire manual"))  # a backup that may go
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        self.assertEqual((await self.plugin.get_game(MAFIA))["backups"]["files"], 1)  # the game's own DLL doesn't count
        self.assertEqual((await self.plugin.delete_backups(MAFIA))["files"], 1)
        self.assertEqual((await self.plugin.delete_backups(None))["files"], 0)
        rec = self.plugin.installer.state[str(MAFIA)]
        self.assertEqual(([b["original"] for b in rec["backups"]], rec["moved_aside"]), (["nvngx_dlss.dll"], []))
        result = await self.plugin.uninstall(MAFIA)
        self.assertEqual(result["restored"], ["nvngx_dlss.dll"])
        self.assertEqual(read(self.path("nvngx_dlss.dll")), b"game dlss")
        self.assertNotIn("dxgi.dll", os.listdir(self.mafia))  # the deleted backup can't come back

    async def test_next_to_optiscaler_the_only_mod_comes_with_a_caution(self):
        write(self.path("dxgi.dll"), build_pe(True, dll=True, marker=b"HelixSR Scaler (OptiScaler)"))
        write(self.path("OptiScaler.ini"), "[Plugins]\nLoadReshade=auto\n")
        detail = await self.plugin.get_game(MAFIA, True)
        self.assertEqual((detail["match"]["kind"], detail["blocked"]), ("luma", None))
        self.assertTrue(any("untested" in w for w in detail["warnings"]), detail["warnings"])
        summary = next(g for g in await self.plugin.list_games() if g["appid"] == MAFIA)
        self.assertIn("untested", summary["caution"])  # so "Install on several games" doesn't tick it

    async def test_experimental_off_hides_luma(self):
        self.assertEqual((await self.plugin.set_game_prefs(MAFIA, {"mod_choice": "luma:Mafia III"}))["match"]["kind"], "luma")
        await self.plugin.set_settings({"experimental": False})
        detail = await self.plugin.get_game(MAFIA)
        self.assertEqual((detail["match"]["kind"], detail["alternative"], detail["hidden_luma"]), ("none", None, "Mafia III"))
        self.assertIsNone(detail["prefs"]["mod_choice"])  # as Automatic
        self.assertFalse([c for c in await self.plugin.get_mod_choices() if c["id"].startswith("luma")])
        self.assertIsNone((await self.plugin.get_game(COCOON))["hidden_luma"])  # RenoDX has one

    async def test_experimental_off_keeps_an_installed_luma_mod(self):
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        await self.plugin.set_settings({"experimental": False})
        detail = await self.plugin.get_game(MAFIA)
        self.assertEqual((detail["match"]["kind"], detail["status"]["addon_kind"]), ("luma", "luma"))
        result = await self.plugin.update(MAFIA)
        self.assertTrue(result["ok"], result)
        self.assertEqual((await self.plugin.get_game(MAFIA))["status"]["addon_kind"], "luma")
        self.assertTrue((await self.plugin.uninstall(MAFIA))["ok"])
        self.assertEqual(sorted(os.listdir(self.mafia)), ["mafia3definitiveedition.exe", "nvngx_dlss.dll"])
        self.assertEqual((await self.plugin.get_game(MAFIA))["match"]["kind"], "none")

    async def test_turning_experimental_on_is_no_mod_news(self):
        await self.plugin.set_settings({"experimental": False})
        await self.plugin.check_news(announce=True)
        self.assertIn(MAFIA, self.plugin.news.data["no_mod"])
        await self.plugin.set_settings({"experimental": True})
        news = await self.plugin.check_news(announce=True)
        self.assertEqual((news["new_mods"], news["announce"]["new_mods"]), ([], []))

    async def test_manual_luma_install_is_moved_aside_and_restored(self):
        write(self.path("dxgi.dll"), build_pe(True, dll=True, marker=b"crosire manual luma"))
        write(self.path("Luma-Mafia III.addon"), build_pe(True, dll=True, marker=b"manual addon"))
        write(self.path("Luma", "Mafia III", "Old.hlsl"), b"old")
        detail = await self.plugin.get_game(MAFIA)
        self.assertEqual(detail["will_move"], {"reshade": ["dxgi.dll"], "addons": ["Luma-Mafia III.addon", "Luma/"]})
        self.assertEqual({m["tool"] for m in detail["other_mods"]}, {"ReShade", "Luma"})

        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        self.assertFalse(os.path.exists(self.path("Luma", "Mafia III", "Old.hlsl")))
        self.assertIn(b"luma-Mafia III", read(self.path("Luma-Mafia III.addon")))
        detail = await self.plugin.get_game(MAFIA)
        self.assertEqual((detail["other_mods"], detail["will_move"]), ([], {"reshade": [], "addons": []}))

        result = await self.plugin.uninstall(MAFIA)
        self.assertEqual(sorted(result["restored"]), ["Luma", "Luma-Mafia III.addon", "dxgi.dll", "nvngx_dlss.dll"])
        self.assertEqual(read(self.path("Luma", "Mafia III", "Old.hlsl")), b"old")
        self.assertIn(b"manual addon", read(self.path("Luma-Mafia III.addon")))
        self.assertIn(b"crosire manual luma", read(self.path("dxgi.dll")))

    async def test_reshade_only_replaces_the_luma_mod_and_back(self):
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        await self.plugin.set_game_prefs(MAFIA, {"mod_choice": "none"})
        result = await self.plugin.install(MAFIA, False)
        self.assertTrue(result["ok"], result)
        self.assertEqual(sorted(os.listdir(self.mafia)), ["ReShade.ini", "dxgi.dll", "mafia3definitiveedition.exe", "nvngx_dlss.dll"])
        self.assertEqual(read(self.path("nvngx_dlss.dll")), b"game dlss")
        self.assertIn(b"crosire-64", read(self.path("dxgi.dll")))  # ReShade from reshade.me
        status = self.plugin.installer.status(MAFIA)
        self.assertEqual(
            (status["reshade_source"], status["reshade_version"], status["addon_file"], status["replaced"]),
            ("reshade.me", "6.6.2", None, []),
        )
        await self.plugin.set_game_prefs(MAFIA, {"mod_choice": "auto"})
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        self.assertIn(b"crosire-luma", read(self.path("dxgi.dll")))
        self.assertEqual(read(self.path("nvngx_dlss.dll")), b"luma dlss")

    async def test_remove_luma_mod_keeps_its_reshade(self):
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        result = await self.plugin.remove_addon(MAFIA)
        self.assertEqual(result["message"], "Luma mod removed")
        self.assertEqual(sorted(os.listdir(self.mafia)), ["ReShade.ini", "dxgi.dll", "mafia3definitiveedition.exe", "nvngx_dlss.dll"])
        self.assertEqual(read(self.path("nvngx_dlss.dll")), b"game dlss")
        self.assertEqual(self.plugin.installer.status(MAFIA)["reshade_source"], "luma")
        # Adding the mod back brings the ReShade it was built for along.
        os.unlink(self.path("dxgi.dll"))
        write(self.path("dxgi.dll"), build_pe(True, dll=True, marker=b"crosire-other"))  # e.g. replaced by hand
        result = await self.plugin.install_addon_only(MAFIA)
        self.assertTrue(result["ok"], result)
        self.assertIn(b"crosire-luma", read(self.path("dxgi.dll")))
        self.assertTrue(os.path.isdir(self.path("Luma")))

    async def test_release_without_the_linked_zip(self):
        detail = await self.plugin.get_game(PREY)
        self.assertEqual((detail["match"]["kind"], detail["match"]["title"]), ("luma", "Prey"))
        result = await self.plugin.install(PREY)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], (
            "Luma's latest release has no Luma-Prey.zip, although the wiki links to it. The mod page may have another download."
        ))
        self.assertEqual(os.listdir(self.prey), ["Prey.exe"])
        self.assertIsNone(self.plugin.installer.record(PREY))

    async def test_broken_zip_leaves_the_game_untouched(self):
        self.http.routes[RELEASE + "Luma-Mafia_III.zip"] = b"<html>Not Found</html>"
        before = sorted(os.listdir(self.mafia))
        result = await self.plugin.install(MAFIA)
        self.assertFalse(result["ok"])
        self.assertIn("not a valid zip", result["error"])
        self.assertEqual(sorted(os.listdir(self.mafia)), before)
        self.assertIsNone(self.plugin.installer.record(MAFIA))
        downloads = [os.path.join(root, f) for root, _, files in os.walk(self.data) for f in files if "downloads" in root]
        self.assertEqual(downloads, [])

    async def test_32bit_luma_mod(self):
        detail = await self.plugin.get_game(BIOSHOCK)
        self.assertEqual((detail["match"]["kind"], detail["match"]["title"]), ("luma", "BioShock Remastered"))
        self.assertIn("https://www.nexusmods.com/bioshock/mods/94", detail["match"]["notes"])  # RHI's note
        self.assertTrue((await self.plugin.install(BIOSHOCK))["ok"])
        target = os.path.join(self.bioshock, "Build", "Final")
        self.assertFalse(pe.parse(os.path.join(target, "dxgi.dll")).is64)
        self.assertTrue(os.path.isfile(os.path.join(target, "Luma-BioShock Series.addon")))
        self.assertTrue(os.path.isfile(os.path.join(target, "Luma", "d3dcompiler_47_x32.dll")))
        # The same mod picked for a 64-bit game is refused before anything changes.
        await self.plugin.set_game_prefs(MAFIA, {"mod_choice": "luma:BioShock Remastered"})
        result = await self.plugin.install(MAFIA)
        self.assertEqual(result["error"], "BioShock Remastered is only available as a 32-bit Luma mod, but the game is 64-bit.")
        self.assertEqual(sorted(os.listdir(self.mafia)), ["mafia3definitiveedition.exe", "nvngx_dlss.dll"])

    async def test_check_log_after_a_launch(self):
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        result = await self.plugin.check_log(MAFIA, 0)
        self.assertEqual([f["title"] for f in result["findings"]], ["No launch since the install"])
        addon_file = self.plugin.installer.status(MAFIA)["addon_file"]
        game = "Z:\\Games\\Mafia III"
        lines = [
            f"Initializing crosire's ReShade version '6.8.0.0' (64-bit) loaded from '{game}\\dxgi.dll' into '{game}\\mafia3definitiveedition.exe' (0x1) ...",
            "Redirecting D3D11CreateDeviceAndSwapChain(pAdapter = 0) ...",
            f"Loading add-on from '{game}\\{addon_file}' ...",
            'Registered add-on "Luma" v1.0.0.0 using ReShade API version 18.',
        ]
        write(os.path.join(self.mafia, "ReShade.log"), "\n".join(f"10:00:00:000 [  100] | INFO  | {x}" for x in lines).encode())
        result = await self.plugin.check_log(MAFIA, 0)
        self.assertEqual(result["log"], "ReShade.log")
        self.assertEqual([f["title"] for f in result["findings"]], ["No problems found", "The Luma mod loaded"])
        self.assertEqual(result["apis"], ["DirectX 11"])

    async def test_proton_log(self):
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        log = os.path.join(self.plugin.home, f"steam-{MAFIA}.log")
        native = 'Loaded L"Z:\\\\Games\\\\Mafia III\\\\dxgi.dll" at 6FFF: native\n'
        write(log, "1.0:0120:0124:trace:loaddll:build_module " + native)
        os.utime(log, (1000, 1000))
        self.assertIsNone((await self.plugin.check_log(MAFIA, 0))["proton"])  # from before the install
        change = await self.plugin.record_proton_log(MAFIA, "-novid")
        self.assertEqual(change, {"options": "PROTON_LOG=1 %command% -novid", "changed": True})
        result = await self.plugin.check_log(MAFIA, 0)
        self.assertIn("The detailed log is on", [f["title"] for f in result["findings"]])
        self.assertNotIn("proton_logs", (await self.plugin.get_overview())["settings"])
        write(log, "1.0:0120:0124:trace:loaddll:build_module " + native)
        result = await self.plugin.check_log(MAFIA, 0)
        self.assertEqual((result["proton"]["log"], result["proton"]["stop"]), (log, True))
        self.assertIn("Proton loaded ReShade", [f["title"] for f in result["findings"]])
        self.assertFalse((await self.plugin.check_log(MAFIA, 0))["proton"]["stop"])
        # The user's own PROTON_LOG stays theirs.
        self.assertFalse((await self.plugin.record_proton_log(MAFIA, "PROTON_LOG=1 %command%"))["changed"])
        self.assertFalse((await self.plugin.uninstall(MAFIA))["proton_log"])
        self.assertTrue((await self.plugin.install(MAFIA))["ok"])
        await self.plugin.record_proton_log(MAFIA, "")
        self.assertTrue((await self.plugin.uninstall(MAFIA))["proton_log"])

    async def test_mods_that_need_dgvoodoo_are_not_installed(self):
        detail = await self.plugin.get_game(BL2)
        self.assertEqual(detail["match"]["kind"], "named")  # RenoDX's Borderlands 2 & The Pre-Sequel comes first
        self.assertEqual((detail["alternative"]["kind"], detail["alternative_id"]), ("luma", "luma:Borderlands 2"))
        detail = await self.plugin.set_game_prefs(BL2, {"mod_choice": "luma:Borderlands 2"})
        self.assertEqual((detail["match"]["kind"], detail["match"]["reason"]), ("luma", "chosen by you"))
        self.assertEqual((detail["wrapper"]["title"], detail["wrapper"]["text"]), ("Needs dgVoodoo", detail["blocked"]))
        self.assertNotIn(detail["blocked"], detail["warnings"])  # said once
        summary = next(g for g in await self.plugin.list_games() if g["appid"] == BL2)
        self.assertTrue(summary["needs_dgvoodoo"] and not summary["can_install"])
        result = await self.plugin.install(BL2)
        self.assertFalse(result["ok"])
        self.assertIn("HDRDeck does not install dgVoodoo", result["error"])
        self.assertEqual(os.listdir(os.path.join(self.bl2, "Binaries", "Win32")), ["Borderlands2.exe"])

    async def test_wrapper_hints(self):
        from hdrdeck.renodx import Match
        app = await self.plugin._app(BL2)
        scan = await self.plugin._scan(app)
        dxvk = self.plugin._wrapper(app, scan, Match(kind="named", title="X", notes="DXVK Reshade proxy is recommended!"))
        self.assertEqual(dxvk["tool"], "DXVK")
        self.assertIn("Proton already uses it", dxvk["text"])
        self.assertIsNone(self.plugin._wrapper(app, scan, Match(kind="named", title="X")))
        other = await self.plugin._app(BIOSHOCK)
        self.assertEqual(self.plugin._wrapper(other, scan, Match(kind="luma", title="X"))["title"], "May need dgVoodoo")
        self.assertIsNone(self.plugin._wrapper(other, await self.plugin._scan(other), Match(kind="luma", title="X")))

    async def test_reshade_alone_in_a_dgvoodoo_game(self):
        await self.plugin.list_games()  # loads the lists, which the next line replaces
        self.plugin.catalog._manifest_overrides = Overrides({
            "lumaRequiresDgVoodoo": ["Borderlands 2"], "dllNameOverrides": {"Borderlands 2": {"reshade": "dxgi.dll"}},
        })
        self.assertEqual((await self.plugin.get_game(BL2))["dll_name"], "d3d9.dll")
        folder = os.path.join(self.bl2, "Binaries", "Win32")
        write(os.path.join(folder, "dgVoodoo.conf"), "")
        self.assertEqual((await self.plugin.get_game(BL2, True))["dll_name"], "dxgi.dll")

    async def test_reshade_alone_where_the_luma_mod_cannot_be_installed(self):
        await self.plugin.set_game_prefs(BL2, {"mod_choice": "luma:Borderlands 2"})  # needs dgVoodoo
        self.http.routes[luma.WIKI_URL] = fixture("luma-Home.md").replace(RELEASE + "Luma-BioShock_Series-x32.zip", "https://www.nexusmods.com/bioshock/mods/94")
        await self.plugin._refresh_catalog(True)
        detail = await self.plugin.get_game(BIOSHOCK)
        self.assertEqual((detail["match"]["kind"], detail["match"]["downloadable"]), ("luma", False))
        for appid, dll in ((BL2, "d3d9.dll"), (BIOSHOCK, "dxgi.dll")):
            result = await self.plugin.install(appid, renodx=False)
            self.assertTrue(result["ok"], result)
            result = await self.plugin.update(appid)
            self.assertTrue(result["ok"], result)
            status = (await self.plugin.get_game(appid))["status"]
            self.assertEqual((status["dll_name"], status["addon_file"]), (dll, None))
        result = await self.plugin.update_all()
        self.assertTrue(all(r["ok"] for r in result["results"]), result)

    async def test_a_luma_mod_without_the_games_bitness_is_blocked(self):
        detail = await self.plugin.set_game_prefs(BIOSHOCK, {"mod_choice": "luma:Mafia III"})  # 64-bit only
        self.assertIn("only available as a 64-bit Luma mod", detail["blocked"])
        self.assertIn(detail["blocked"], detail["warnings"])

    async def test_installed_renodx_mod_stays_under_automatic(self):
        detail = await self.plugin.get_game(COCOON)
        # A Luma mod for the game beats a RenoDX mod that only matched the engine.
        self.assertEqual((detail["match"]["kind"], detail["match"]["title"]), ("luma", "Cocoon"))
        self.assertEqual((detail["alternative"]["kind"], detail["alternative_id"]), ("generic", "generic:unityengine"))

        await self.plugin.set_game_prefs(COCOON, {"mod_choice": "generic:unityengine"})
        self.assertTrue((await self.plugin.install(COCOON))["ok"])
        detail = await self.plugin.set_game_prefs(COCOON, {"mod_choice": "auto"})
        self.assertEqual(detail["match"]["kind"], "generic")  # an update never swaps the kind of mod
        self.assertEqual(detail["alternative_id"], "luma:Cocoon")
        self.assertTrue((await self.plugin.update(COCOON))["ok"])
        self.assertIn("renodx-unityengine.addon64", os.listdir(self.cocoon))

        # Picking the Luma mod swaps the add-on and the ReShade build.
        await self.plugin.set_game_prefs(COCOON, {"mod_choice": "luma:Cocoon"})
        self.assertTrue((await self.plugin.install(COCOON))["ok"])
        files = os.listdir(self.cocoon)
        self.assertNotIn("renodx-unityengine.addon64", files)
        self.assertIn("Luma-Unity Engine.addon", files)
        self.assertIn(b"crosire-luma", read(os.path.join(self.cocoon, "dxgi.dll")))
        detail = await self.plugin.set_game_prefs(COCOON, {"mod_choice": "auto"})
        self.assertEqual((detail["match"]["title"], detail["match"]["reason"]), ("Cocoon", "exact name"))  # what Automatic picks anyway

        # A Luma mod picked by hand stays under Automatic, too.
        await self.plugin.set_game_prefs(COCOON, {"mod_choice": "luma:Hollow Knight: Silksong"})  # same Unity zip
        self.assertTrue((await self.plugin.install(COCOON))["ok"])
        detail = await self.plugin.set_game_prefs(COCOON, {"mod_choice": "auto"})
        self.assertEqual((detail["match"]["title"], detail["match"]["reason"]), ("Hollow Knight: Silksong", "installed"))
        self.assertFalse(detail["match"]["manual"])

        # Back to RenoDX: the Luma mod goes with all its files, and ReShade comes from reshade.me again.
        await self.plugin.set_game_prefs(COCOON, {"mod_choice": "generic:unityengine"})
        self.assertTrue((await self.plugin.install(COCOON))["ok"])
        files = os.listdir(self.cocoon)
        self.assertIn("renodx-unityengine.addon64", files)
        self.assertFalse({"Luma", "Luma-Unity Engine.addon"} & set(files))
        self.assertIn(b"crosire-64", read(os.path.join(self.cocoon, "dxgi.dll")))
        self.assertEqual(self.plugin.installer.status(COCOON)["reshade_source"], "reshade.me")


if __name__ == "__main__":
    unittest.main()
