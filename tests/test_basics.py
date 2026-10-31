import os
import tempfile
import unittest

from helpers import build_pe, write  # noqa: F401  (sets sys.path)

from rdxdeck import ini, launchopts, pe, vdf
from rdxdeck.util import find_case_insensitive, name_tokens, normalize_name


class VdfTests(unittest.TestCase):
    def test_nested_and_escapes(self):
        data = vdf.loads(
            '"libraryfolders"\n{\n "0"\n {\n  "path" "/home/deck/.local/share/Steam" // comment\n'
            '  "apps" { "620" "123" }\n }\n "1" { "path" "/run/media/deck/SD \\"card\\"" }\n}\n'
        )
        self.assertEqual(vdf.get(data, "LibraryFolders", "0", "path"), "/home/deck/.local/share/Steam")
        self.assertEqual(vdf.get(data, "libraryfolders", "0", "apps", "620"), "123")
        self.assertEqual(vdf.get(data, "libraryfolders", "1", "path"), '/run/media/deck/SD "card"')
        self.assertIsNone(vdf.get(data, "missing", "key"))


class PeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_64bit_exe_with_delay_imports(self):
        path = write(os.path.join(self.tmp.name, "game.exe"), build_pe(True, imports=["KERNEL32.dll", "dxgi.dll"], delay_imports=["d3d12.dll"]))
        info = pe.parse(path)
        self.assertTrue(info.is64)
        self.assertFalse(info.is_dll)
        self.assertEqual(info.imports, ["kernel32.dll", "dxgi.dll", "d3d12.dll"])
        self.assertEqual(pe.graphics_apis(info), ["dxgi", "dx12"])

    def test_32bit_dll(self):
        path = write(os.path.join(self.tmp.name, "x.dll"), build_pe(False, dll=True, imports=["d3d9.dll"]))
        info = pe.parse(path)
        self.assertFalse(info.is64)
        self.assertTrue(info.is_dll)
        self.assertEqual(pe.graphics_apis(info), ["dx9"])

    def test_not_a_pe(self):
        path = write(os.path.join(self.tmp.name, "readme.exe"), b"<html>nope</html>")
        self.assertIsNone(pe.parse(path))
        self.assertIsNone(pe.parse(os.path.join(self.tmp.name, "missing.exe")))


class UtilTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_name("ELDEN RING™"), "eldenring")
        self.assertEqual(normalize_name("Ragnarök"), "ragnarok")
        self.assertEqual(normalize_name("Assassin’s Creed®"), "assassinscreed")
        self.assertEqual(name_tokens("Borderlands 2 & The Pre-Sequel"), ["borderlands", "2", "and", "the", "pre", "sequel"])

    def test_find_case_insensitive(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(os.path.join(tmp, "DXGI.dll"), b"x")
            self.assertEqual(find_case_insensitive(tmp, "dxgi.dll"), os.path.join(tmp, "DXGI.dll"))
            self.assertIsNone(find_case_insensitive(tmp, "d3d9.dll"))


class LaunchOptionTests(unittest.TestCase):
    def test_add_to_empty(self):
        self.assertEqual(launchopts.add_overrides("", ["dxgi"]), 'WINEDLLOVERRIDES="dxgi=n,b" %command%')

    def test_keeps_plain_game_arguments(self):
        self.assertEqual(launchopts.add_overrides("-dx11 -skipintro", ["dxgi.dll"]), 'WINEDLLOVERRIDES="dxgi=n,b" %command% -dx11 -skipintro')

    def test_merges_existing_overrides_and_env(self):
        current = 'PROTON_LOG=1 WINEDLLOVERRIDES="xinput1_3=n,b;dxgi=b" gamemoderun %command% -windowed'
        result = launchopts.add_overrides(current, ["dxgi"], {"DXVK_HDR": "1"})
        self.assertEqual(result, 'DXVK_HDR=1 PROTON_LOG=1 WINEDLLOVERRIDES="xinput1_3=n,b;dxgi=n,b" gamemoderun %command% -windowed')
        self.assertTrue(launchopts.has_override(result, "dxgi.dll"))
        self.assertFalse(launchopts.has_override(result, "d3d9"))

    def test_idempotent(self):
        once = launchopts.add_overrides("mangohud %command%", ["dxgi"])
        self.assertEqual(launchopts.add_overrides(once, ["dxgi"]), once)

    def test_remove_restores_original(self):
        for original in ("", "-dx11", "mangohud %command% -foo", 'WINEDLLOVERRIDES="xinput1_3=n,b" %command%'):
            added = launchopts.add_overrides(original, ["d3d9"], {"DXVK_HDR": "1"})
            removed = launchopts.remove_overrides(added, ["d3d9"], ["DXVK_HDR"])
            self.assertEqual(removed, original, msg=added)

    def test_remove_from_multi_dll_entry(self):
        self.assertEqual(
            launchopts.remove_overrides('WINEDLLOVERRIDES="dxgi,d3d11=n,b" %command%', ["dxgi"]),
            'WINEDLLOVERRIDES="d3d11=n,b" %command%',
        )

    def test_unquoted_value(self):
        self.assertEqual(
            launchopts.add_overrides("WINEDLLOVERRIDES=winmm=n,b %command%", ["dxgi"]),
            'WINEDLLOVERRIDES="winmm=n,b;dxgi=n,b" %command%',
        )


class IniTests(unittest.TestCase):
    def test_preserves_existing_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(os.path.join(tmp, "ReShade.ini"), "[GENERAL]\r\nPerformanceMode=1\r\n\r\n[OVERLAY]\r\nTutorialProgress=1\r\n")
            ini.update_file(path, {"GENERAL": {"EffectSearchPaths": "x"}, "OVERLAY": {"TutorialProgress": "4"}, "ADDON": {"DisabledAddons": "a"}})
            with open(path, newline="") as fh:
                text = fh.read()
            self.assertIn("PerformanceMode=1\r\nEffectSearchPaths=x\r\n", text)
            self.assertIn("TutorialProgress=1", text)  # user value kept
            self.assertTrue(text.endswith("[ADDON]\r\nDisabledAddons=a\r\n"))

    def test_creates_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ReShade.ini")
            ini.update_file(path, {"OVERLAY": {"TutorialProgress": "4"}})
            with open(path) as fh:
                self.assertEqual(ini.IniFile(fh.read()).get("overlay", "tutorialprogress"), "4")


if __name__ == "__main__":
    unittest.main()
