"""End-to-end: main.Plugin against a fake Steam library and fake internet."""

import importlib
import os
import sys
import tempfile
import unittest

from helpers import ROOT, FakeHttp, add_game, addon, build_pe, fixture, install_decky_stub, make_steam, reshade_installer, write

from rdxdeck import launchopts, pe
from rdxdeck.renodx import RHI_DB_URL, RHI_MANIFEST_URL, WIKI_URL
from rdxdeck.reshade import DOWNLOAD_URL, RESHADE_HOME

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
        add_game(libs["root"], 1145360, "Hades", "Hades", {"Hades.x86_64": b"\x7fELF"})  # native Linux
        add_game(libs["root"], 231330, "3DMark", "3DMark", {"3DMark.exe": build_pe(True)})  # RHI blacklist

        from rdxdeck.renodx import parse_wiki

        catalog = parse_wiki(fixture("wiki-Mods.md"))
        self.elden_url = catalog.find_mod("ELDEN RING").url64
        self.alice_url32 = catalog.find_mod("Alice: Madness Returns").url32
        self.http = FakeHttp({
            WIKI_URL: fixture("wiki-Mods.md"),
            RHI_MANIFEST_URL: fixture("rhi-manifest.json"),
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
        for obj in (self.plugin, self.plugin.reshade, self.plugin.catalog, self.plugin.installer):
            obj.http = self.http
        await self.plugin._main()

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def test_list_games(self):
        games = {g["name"]: g for g in await self.plugin.list_games()}
        self.assertEqual(sorted(games), ["Alice: Madness Returns", "ELDEN RING", "Lies of P"])
        self.assertEqual(games["ELDEN RING"]["mod_kind"], "named")
        self.assertEqual(games["Lies of P"]["mod_title"], "Generic: Unreal Engine Extended")
        self.assertEqual(games["Alice: Madness Returns"]["api"], "DX9")
        await self.plugin.set_settings({"show_all_games": True})
        names = [g["name"] for g in await self.plugin.list_games()]
        self.assertIn("Hades", names)
        self.assertNotIn("3DMark", names)

    async def test_install_update_uninstall_named_mod(self):
        detail = await self.plugin.get_game(1245620)
        self.assertEqual(detail["dll_name"], "dxgi.dll")
        self.assertEqual(detail["foreign_proxies"], {"dxgi.dll": "unknown"})
        self.assertTrue(any("Anti-cheat" in w for w in detail["warnings"]))

        result = await self.plugin.install(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["launch_dll"], "dxgi")
        game_dir = os.path.join(self.elden, "Game")
        files = sorted(os.listdir(game_dir))
        addon_name = os.path.basename(self.elden_url)
        self.assertIn(addon_name, files)
        self.assertIn("ReShade.ini", files)
        self.assertTrue(pe.parse(os.path.join(game_dir, "dxgi.dll")).is64)
        with open(os.path.join(game_dir, "dxgi.dll"), "rb") as fh:
            self.assertIn(b"crosire-64", fh.read())
        with open(os.path.join(game_dir, "ReShade.ini")) as fh:
            self.assertIn("TutorialProgress=4", fh.read())

        status = (await self.plugin.get_game(1245620))["status"]
        self.assertEqual((status["reshade_version"], status["dll_name"], status["addon_file"]), ("6.6.2", "dxgi.dll", addon_name))
        self.assertEqual((await self.plugin.get_game(1245620))["foreign_proxies"], {})

        opts = await self.plugin.launch_options_add("-skipintro", "dxgi")
        self.assertEqual(opts, 'WINEDLLOVERRIDES="dxgi=n,b" %command% -skipintro')
        self.assertTrue(await self.plugin.launch_options_check(opts, "dxgi"))

        # Update keeps things in place and is idempotent.
        self.assertTrue((await self.plugin.update(1245620))["ok"])
        self.assertEqual(len(self.plugin.installer.state["1245620"]["backups"]), 1)

        result = await self.plugin.uninstall(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["restored"], ["dxgi.dll"])
        self.assertEqual(sorted(os.listdir(game_dir)), ["dxgi.dll", "eldenring.exe", "start_protected_game.exe"])
        with open(os.path.join(game_dir, "dxgi.dll"), "rb") as fh:
            self.assertIn(b"some other mod", fh.read())
        self.assertEqual(await self.plugin.launch_options_remove(opts, "dxgi"), "-skipintro")
        self.assertFalse((await self.plugin.uninstall(1245620))["ok"])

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
        game_dir = os.path.join(self.elden, "Game")
        self.assertTrue(os.path.isfile(os.path.join(game_dir, "d3d12.dll")))
        self.assertFalse(any(f.endswith(".addon64") for f in os.listdir(game_dir)))
        # Switching the DLL name cleanly replaces the previous install.
        await self.plugin.set_game_prefs(1245620, {"dll_name": "auto", "mod_choice": "auto"})
        result = await self.plugin.install(1245620)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["previous_launch_dll"], "d3d12")
        self.assertFalse(os.path.exists(os.path.join(game_dir, "d3d12.dll")))

    async def test_local_addon_and_wrong_bitness(self):
        downloads = os.path.join(self.home, "Downloads")
        write(os.path.join(downloads, "renodx-custom.addon64"), addon(True, b"custom"))
        write(os.path.join(downloads, "renodx-old.addon32"), addon(False, b"old"))
        custom = os.path.join(downloads, "renodx-custom.addon64")
        old_addon = os.path.join(downloads, "renodx-old.addon32")
        bad = await self.plugin.install(1245620, True, old_addon)
        self.assertFalse(bad["ok"])
        self.assertIn("32-bit", bad["error"])
        good = await self.plugin.install(1245620, True, custom)
        self.assertTrue(good["ok"], good)
        self.assertEqual(good["status"]["addon_kind"], "local")
        self.assertTrue(os.path.isfile(os.path.join(downloads, "renodx-custom.addon64")))  # source kept

    async def test_offline_install_fails_cleanly(self):
        self.http.routes.clear()
        result = await self.plugin.install(1245620)
        self.assertFalse(result["ok"])
        self.assertIn("ReShade", result["error"])
        self.assertNotIn("1245620", self.plugin.installer.state)


class LaunchOptionHdrTests(unittest.TestCase):
    def test_hdr_env(self):
        self.assertEqual(
            launchopts.add_overrides("", ["dxgi"], {"DXVK_HDR": "1"}), 'DXVK_HDR=1 WINEDLLOVERRIDES="dxgi=n,b" %command%'
        )


if __name__ == "__main__":
    unittest.main()
