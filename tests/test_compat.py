"""Other launchers in the launch options (MAKO, lsfg-vk, Decky Framegen) and what they mean for HDR."""

import json
import os
import tempfile
import unittest

from helpers import write  # noqa: F401  (sets sys.path)

from hdrdeck import compat, launchopts

APPID = 1245620


class LauncherDetectionTests(unittest.TestCase):
    def test_launchers_in_front_of_command(self):
        cases = {
            "/home/deck/.local/bin/mako-run %command%": ["mako"],
            "~/.local/bin/mako-launch %command% -dx11": ["mako"],
            "~/fgmod/fgmod %command%": ["fgmod"],
            "~/fgmod/fgmod-uninstaller.sh %command%": ["fgmod-uninstaller"],
            "~/.lsfg %command%": ["lsfg"],
            "~/lsfg %command%": ["lsfg"],
            "~/.local/bin/lsfg-vk-experimental %command%": ["lsfg"],
            'WINEDLLOVERRIDES="dxgi=n,b" DXVK_HDR=1 ~/.lsfg mangohud %command%': ["lsfg"],
            "~/.lsfg /home/deck/.local/bin/mako-run %command%": ["lsfg", "mako"],
            '"/home/deck/My Tools/mako-run" %command%': ["mako"],
            "~/fgmod/fgmod ~/fgmod/fgmod %command%": ["fgmod"],
            "gamemoderun mangohud %command%": [],
            "": [],
        }
        for opts, expected in cases.items():
            self.assertEqual(launchopts.launchers(opts), expected, msg=opts)

    def test_no_launchers_after_or_without_command(self):
        self.assertEqual(launchopts.launchers("%command% ~/fgmod/fgmod"), [])
        self.assertEqual(launchopts.launchers("~/fgmod/fgmod"), [])  # no %command%: Steam passes these to the game
        self.assertEqual(launchopts.launchers("FGMOD=~/fgmod/fgmod %command%"), [])  # a variable, not a launcher
        self.assertEqual(launchopts.launchers('broken "quote ~/.lsfg %command%'), ["lsfg"])

    def test_env_value(self):
        opts = 'DXVK_HDR=0 WINEDLLOVERRIDES="dxgi=n,b" ENABLE_GAMESCOPE_WSI=0 ~/.lsfg %command% DISABLE_GAMESCOPE_WSI=1'
        self.assertEqual(launchopts.env_value(opts, "DXVK_HDR"), "0")
        self.assertEqual(launchopts.env_value(opts, "WINEDLLOVERRIDES"), "dxgi=n,b")
        self.assertEqual(launchopts.env_value(opts, "ENABLE_GAMESCOPE_WSI"), "0")
        self.assertIsNone(launchopts.env_value(opts, "DISABLE_GAMESCOPE_WSI"))  # a game argument
        self.assertIsNone(launchopts.env_value("DXVK_HDR=0", "DXVK_HDR"))


class CompatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def mako(self, settings=None, metadata=None):
        base = os.path.join(self.home, compat.MAKO_DIR)
        if settings is not None:
            write(os.path.join(base, "profile-wrapper-settings.json"), json.dumps(settings))
        if metadata is not None:
            write(os.path.join(base, "profile-metadata.json"), json.dumps(metadata))

    def lsfg(self, doc):
        write(os.path.join(self.home, compat.LSFG_DIR, "workarounds.json"), doc if isinstance(doc, str) else json.dumps(doc))

    def notes(self, options, status=None, optiscaler=False):
        return compat.notes(self.home, APPID, options, status or {"installed": False}, optiscaler)

    def by_id(self, result):
        return {n["id"]: n for n in result["notes"]}

    # -- MAKO -----------------------------------------------------------------
    def test_mako_hdr_per_profile(self):
        self.assertIsNone(compat.mako_hdr(self.home, APPID))  # MAKO's settings not found
        self.mako(
            {"version": 1, "profiles": {"mako": {"disable_hdr_exposure": True}, "elden": {"disable_hdr_exposure": False}}},
            {"version": 1, "profiles": {"elden": {"steam_app_id": str(APPID)}, "mako": {}}},
        )
        self.assertTrue(compat.mako_hdr(self.home, APPID))
        self.assertFalse(compat.mako_hdr(self.home, 19680))  # other games use the default profile

    def test_mako_defaults(self):
        # A profile without saved launcher settings hides HDR, as in MAKO.
        self.mako({"version": 1, "profiles": {}}, {"version": 1, "profiles": {}})
        self.assertFalse(compat.mako_hdr(self.home, APPID))
        self.mako({"version": 1, "profiles": {"mako": {}}})
        self.assertFalse(compat.mako_hdr(self.home, APPID))
        self.mako({"version": 1, "profiles": {"mako": {"disable_hdr_exposure": False}}})
        self.assertTrue(compat.mako_hdr(self.home, APPID))
        self.mako({"version": 2, "profiles": {}})  # a format this version does not know
        self.assertIsNone(compat.mako_hdr(self.home, APPID))

    def test_mako_profile_matched_by_process_is_unknown(self):
        self.mako(
            {"version": 1, "profiles": {"mako": {"disable_hdr_exposure": False}}},
            {"version": 1, "profiles": {"elden": {"captured_processes": ["eldenring.exe"]}}},
        )
        self.assertIsNone(compat.mako_hdr(self.home, APPID))

    def test_mako_notes(self):
        self.mako({"version": 1, "profiles": {"mako": {"disable_hdr_exposure": True}}})
        result = self.notes("~/.local/bin/mako-run %command%")
        self.assertEqual(result["launchers"], ["MAKO"])
        note = self.by_id(result)["mako"]
        self.assertEqual((note["level"], note["title"]), ("warning", "MAKO hides HDR"))
        self.assertIn("Enable HDR (Restart)", note["text"])

        self.mako({"version": 1, "profiles": {"mako": {"disable_hdr_exposure": False}}})
        self.assertEqual(self.by_id(self.notes("~/.local/bin/mako-run %command%"))["mako"]["level"], "info")

        self.mako({"version": 1, "profiles": {"mako": "broken"}})
        note = self.by_id(self.notes("~/.local/bin/mako-run %command%"))["mako"]
        self.assertEqual((note["level"], note["title"]), ("warning", "Starts through MAKO"))

    # -- lsfg-vk --------------------------------------------------------------
    def test_lsfg_workarounds(self):
        self.assertEqual(compat.lsfg_hdr_off(self.home, APPID), [])  # no workarounds file
        self.lsfg({"version": 2, "apps": {"19680": {"state": {"disableHdr": True}}}})
        self.assertEqual(compat.lsfg_hdr_off(self.home, APPID), [])  # only listed games are changed
        self.lsfg({"version": 2, "apps": {str(APPID): {"state": {"disableHdr": True, "disableGamescopeWsi": True}}}})
        self.assertEqual(compat.lsfg_hdr_off(self.home, APPID), ["Disable HDR", "Disable Gamescope WSI"])
        self.lsfg({"version": 1, "apps": {str(APPID): {"state": {"disableHdr": False, "disableGamescopeWsi": False}}}})
        self.assertEqual(compat.lsfg_hdr_off(self.home, APPID), [])
        self.lsfg({"apps": {str(APPID): {"state": "?"}}})
        self.assertIsNone(compat.lsfg_hdr_off(self.home, APPID))
        self.lsfg("[]")
        self.assertIsNone(compat.lsfg_hdr_off(self.home, APPID))

    def test_lsfg_notes(self):
        self.assertEqual(self.notes("~/.lsfg %command%"), {"launchers": ["lsfg-vk"], "notes": []})
        self.lsfg({"version": 2, "apps": {str(APPID): {"state": {"disableHdr": True}}}})
        note = self.by_id(self.notes("~/.lsfg %command%"))["lsfg"]
        self.assertEqual((note["level"], note["title"]), ("warning", "lsfg-vk turns HDR off"))
        self.assertIn("with Disable HDR on. Turn it off", note["text"])
        self.lsfg("{broken")
        self.assertEqual(self.by_id(self.notes("~/.lsfg %command%"))["lsfg"]["title"], "Starts through lsfg-vk")

    # -- Decky Framegen -------------------------------------------------------
    def test_fgmod_notes(self):
        opts = "~/fgmod/fgmod %command%"
        note = self.by_id(self.notes(opts))["fgmod"]
        self.assertEqual((note["level"], note["title"]), ("warning", "Start the game once first"))
        note = self.by_id(self.notes(opts, optiscaler=True))["fgmod"]
        self.assertEqual(note["level"], "info")
        proxy = {"installed": True, "mode": "proxy", "dll_name": "dxgi.dll"}
        note = self.by_id(self.notes(opts, proxy, optiscaler=True))["fgmod"]
        self.assertEqual((note["level"], note["title"]), ("warning", "Decky Framegen and ReShade clash"))
        self.assertIn("moves dxgi.dll aside", note["text"])
        note = self.by_id(self.notes(opts, {**proxy, "dll_name": "d3d11.dll"}, optiscaler=True))["fgmod"]
        self.assertNotIn("aside", note["text"])
        via = {"installed": True, "mode": "optiscaler", "dll_name": "ReShade64.dll"}
        self.assertEqual(self.by_id(self.notes(opts, via, optiscaler=True))["fgmod"]["level"], "info")
        self.assertEqual(self.notes("~/fgmod/fgmod-uninstaller.sh %command%")["notes"][0]["level"], "info")

    def test_fgmod_blocks_until_its_optiscaler_is_there(self):
        self.assertIn("Start the game once", compat.fgmod_blocks(False))
        self.assertIsNone(compat.fgmod_blocks(True))
        self.assertIn("32-bit", compat.fgmod_blocks(False, is64=False))  # its OptiScaler is 64-bit only

    def test_fgmod_in_32bit_games(self):
        result = compat.notes(self.home, APPID, "~/fgmod/fgmod %command%", {"installed": False}, False, is64=False)
        self.assertEqual(result["notes"][0]["title"], "Decky Framegen and ReShade clash")
        self.assertIn("Remove Decky Framegen", result["notes"][0]["text"])

    # -- launch options -------------------------------------------------------
    def test_hdr_off_in_launch_options(self):
        for opts in ("DXVK_HDR=0 %command%", "ENABLE_GAMESCOPE_WSI=0 %command%", "DISABLE_GAMESCOPE_WSI=1 ~/.lsfg %command%"):
            note = self.by_id(self.notes(opts))["env-hdr-off"]
            self.assertEqual(note["level"], "warning", msg=opts)
        self.assertEqual(self.notes("DXVK_HDR=1 %command%")["notes"], [])
        self.assertEqual(self.notes(None), {"launchers": [], "notes": []})
