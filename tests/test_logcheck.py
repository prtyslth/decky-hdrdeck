import os
import tempfile
import unittest

import helpers  # noqa: F401  (puts py_modules on the path)
from hdrdeck import logcheck

GAME = "Z:\\home\\deck\\.local\\share\\Steam\\steamapps\\common\\Game"


def line(msg: str, level: str = "INFO ") -> str:
    # dll_log.cpp: "%02hd:%02hd:%02hd:%03hd [%5lu] | %.5s | "
    return f"13:22:05:123 [ 4242] | {level} | {msg}"


def start(dll: str = "dxgi.dll", bits: int = 64) -> str:
    return line(
        f"Initializing crosire's ReShade version '6.6.2.2093' ({bits}-bit) loaded from '{GAME}\\{dll}' "
        f"into '{GAME}\\Game.exe' (0x1A2B3C4D) ..."
    )


D3D12 = line("Redirecting D3D12CreateDevice(pAdapter = 0000000000000000, MinimumFeatureLevel = b000, riid = {ID3D12Device}, ppDevice = 000000001234ABCD) ...")


def loading(file: str) -> str:
    return line(f"Loading add-on from '{GAME}\\{file}' ...")


ADDON = "renodx-game.addon64"
CTX = {
    "installed": True, "dll": "dxgi.dll", "bits": 64, "addon_file": ADDON, "addon_kind": "RenoDX",
    "changed_at": 1000.0, "last_played": 0.0, "loader": None,
}


class LogCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, lines, name="ReShade.log", mtime=2000.0):
        path = os.path.join(self.dir, name)
        with open(path, "w", newline="\r\n") as fh:
            fh.write("\n".join(lines) + "\n")
        os.utime(path, (mtime, mtime))
        return path

    def check(self, ctx=None, now=2100.0):
        return logcheck.check([self.dir], {**CTX, **(ctx or {})}, now=now)

    def titles(self, result):
        return [(f["level"], f["title"]) for f in result["findings"]]

    def test_a_good_launch(self):
        self.write([start(), D3D12, loading(ADDON), line('Registered add-on "RenoDX" v0.1.0.0 using ReShade API version 18.')])
        result = self.check()
        self.assertEqual(self.titles(result), [("ok", "No problems found"), ("ok", "The RenoDX mod loaded")])
        self.assertIn('registered as "RenoDX"', result["findings"][1]["text"])
        self.assertEqual(result["reshade"], {"version": "6.6.2.2093", "bits": 64, "dll": "dxgi.dll", "exe": "Game.exe"})
        self.assertEqual(result["apis"], ["DirectX 12"])

    def test_no_log_before_the_first_launch(self):
        result = self.check()
        self.assertEqual(self.titles(result), [("info", "No launch since the install")])

    def test_no_log_although_the_game_ran(self):
        result = self.check({"last_played": 1500.0})
        self.assertEqual(self.titles(result), [("error", "ReShade did not start")])
        self.assertIn("Fix launch options", result["findings"][0]["text"])
        self.assertIn("Wine's own dxgi.dll", result["findings"][0]["text"])

    def test_through_optiscaler(self):
        result = self.check({"last_played": 1500.0, "loader": "OptiScaler", "dll": "ReShade64.dll"})
        self.assertIn("OptiScaler did not load ReShade", result["findings"][0]["text"])

    def test_log_from_before_the_update(self):
        self.write([start(), D3D12, loading(ADDON)], mtime=900.0)
        self.assertEqual(self.titles(self.check()), [("info", "No launch since the install")])
        result = self.check({"last_played": 1500.0})
        self.assertEqual(self.titles(result), [("error", "ReShade did not start")])
        self.assertTrue(result["findings"][0]["text"].startswith("Its log is older"))

    def test_logging_turned_off(self):
        with open(os.path.join(self.dir, "ReShade.ini"), "w") as fh:
            fh.write("[INSTALL]\nLogging=0\n")
        self.assertEqual(self.titles(self.check({"last_played": 1500.0})), [("info", "Logging is off")])

    def test_wrong_bitness_addon(self):
        self.write([start(), D3D12, loading(ADDON), line(f"Failed to load add-on from '{GAME}\\{ADDON}' with error code 193!", "ERROR")])
        result = self.check()
        self.assertEqual(self.titles(result)[0], ("error", "The RenoDX mod failed to load"))
        self.assertIn("other bitness", result["findings"][0]["text"])
        # The failure is not listed again among the log's errors.
        self.assertFalse(any("errors in the log" in t or "error in the log" in t for _, t in self.titles(result)))

    def test_addon_that_does_not_start(self):
        self.write([start(), D3D12, loading(ADDON), line("> Add-on failed to initialize or is disabled. Skipped.", "WARN ")])
        result = self.check()
        self.assertEqual(self.titles(result)[0], ("error", "The RenoDX mod failed to load"))
        self.assertIn("may not support this version of the game", result["findings"][0]["text"])

    def test_addon_never_loaded(self):
        self.write([start(), D3D12])
        self.assertEqual(self.titles(self.check())[0], ("error", "The RenoDX mod was not loaded"))

    def test_addon_turned_off_in_reshade(self):
        self.write([start(), D3D12])
        with open(os.path.join(self.dir, "ReShade.ini"), "w") as fh:
            fh.write(f"[ADDON]\nDisabledAddons=Other@other.addon64,RenoDX@{ADDON}\n")
        self.assertEqual(self.titles(self.check())[0], ("error", "The RenoDX mod is turned off"))

    def test_game_stopped_before_its_graphics(self):
        self.write([start()])
        self.assertEqual(self.titles(self.check())[0], ("warning", "The game stopped early"))

    def test_second_reshade(self):
        # The running ReShade writes its log until the game exits, an hour after the other one stopped.
        self.write([start(), D3D12, loading(ADDON)], mtime=5600.0)
        self.write([start("d3d11.dll"), line(f"Another ReShade instance was already loaded from '{GAME}\\dxgi.dll'! Aborting initialization ...", "WARN ")],
                   name="ReShade.log1", mtime=2000.0)
        for ctx in ({"last_played": 1990.0}, {}):  # with Steam's last-played time, and by the logs' start times
            result = self.check(ctx, now=5700.0)
            self.assertEqual(self.titles(result)[0], ("error", "Two ReShades"), ctx)
            self.assertIn("dxgi.dll", result["findings"][0]["text"])

    def test_old_second_log_is_ignored(self):
        self.write([start(), D3D12, loading(ADDON)], mtime=90000.0)
        self.write([line("Another ReShade instance was already loaded from 'x\\dxgi.dll'! Aborting initialization ...", "WARN ")],
                   name="ReShade.log1", mtime=1500.0)
        self.assertNotIn(("error", "Two ReShades"), self.titles(self.check({"last_played": 89000.0}, now=90100.0)))
        self.assertNotIn(("error", "Two ReShades"), self.titles(self.check(now=90100.0)))

    def test_another_tools_reshade(self):
        self.write([start("ReShade64.dll"), D3D12, loading(ADDON)])
        result = self.check()
        self.assertIn(("warning", "A different ReShade ran"), self.titles(result))

    def test_reshade_without_addon_support(self):
        self.write([start(), D3D12, line(f"Skipped loading add-on from '{GAME}\\{ADDON}' because this build of ReShade has only limited add-on functionality.", "WARN ")])
        result = self.check()
        self.assertEqual(self.titles(result)[0], ("error", "ReShade without add-on support"))
        self.assertNotIn(("error", "The RenoDX mod was not loaded"), self.titles(result))

    def test_other_errors_are_summed_up(self):
        errors = [line(f"mods::swapchain::Problem {i}", "ERROR") for i in range(5)]
        self.write([start(), D3D12, loading(ADDON), *errors])
        result = self.check()
        self.assertIn(("warning", "5 errors in the log"), self.titles(result))
        text = next(f["text"] for f in result["findings"] if f["title"] == "5 errors in the log")
        self.assertIn("Problem 0", text)
        self.assertIn("(and 2 more)", text)

    def test_other_addon_failure(self):
        self.write([start(), D3D12, loading(ADDON), loading("other.addon64"), line(f"Failed to load add-on from '{GAME}\\other.addon64' with error code 126!", "ERROR")])
        self.assertIn(("warning", "Add-on other.addon64 failed"), self.titles(self.check()))

    def test_not_installed_by_hdrdeck(self):
        self.write([start(bits=32), line("Redirecting Direct3DCreate9(SDKVersion = 0x20) ...")])
        result = logcheck.check([self.dir], {"installed": False}, now=2100.0)
        self.assertEqual(self.titles(result)[0], ("ok", "No problems found"))
        self.assertEqual(result["apis"], ["DirectX 9"])
        self.assertEqual(logcheck.check([os.path.join(self.dir, "missing")], {"installed": False})["findings"][0]["title"], "No ReShade log")

    def test_large_log_keeps_start_and_end(self):
        filler = [line("x" * 200)] * 60000
        self.write([start(), D3D12, loading(ADDON), *filler, line("late failure", "ERROR")])
        result = self.check()
        self.assertIn(("ok", "The RenoDX mod loaded"), self.titles(result))
        self.assertIn(("warning", "1 error in the log"), self.titles(result))


if __name__ == "__main__":
    unittest.main()
