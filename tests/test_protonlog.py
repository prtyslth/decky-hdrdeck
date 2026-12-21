import os
import tempfile
import unittest
from unittest import mock

from hdrdeck import protonlog

LOAD = '12.5:0120:0124:trace:loaddll:build_module Loaded L"{}" at 00006FFFF: {}\n'
GAME = "Z:\\\\Games\\\\Game\\\\"
SYSTEM = "C:\\\\windows\\\\system32\\\\"


class ProtonLogTests(unittest.TestCase):
    def check(self, text, dll="dxgi.dll", addon="renodx-game.addon64"):
        self.path = os.path.join(tempfile.mkdtemp(), "steam-1.log")
        with open(self.path, "w") as fh:
            fh.write(text)
        return [(f["level"], f["title"]) for f in protonlog.findings(protonlog.parse(self.path), dll, addon)]

    def test_which_dll_was_loaded(self):
        ours, system = LOAD.format(GAME + "DXGI.dll", "native"), LOAD.format(SYSTEM + "dxgi.dll", "native")
        self.assertEqual(self.check(ours + system), [("ok", "Proton loaded ReShade")])
        self.assertEqual(self.check(system), [("error", "Proton used its own file")])
        self.assertEqual(self.check(LOAD.format(SYSTEM + "d3d9.dll", "native")), [("error", "The game never loaded ReShade")])
        self.assertEqual(self.check("Proton: 1 proton-10.0-2\n"), [])
        self.assertEqual(protonlog.parse(self.path)["proton"], "1 proton-10.0-2")

    def test_missing_library_and_crash(self):
        line = '1:2:3:err:module:import_dll Library {} (which is needed by L"{}") not found\n'
        found = self.check(
            LOAD.format(GAME + "dxgi.dll", "native") + line.format("foo.dll", GAME + "renodx-game.addon64") * 2
            + line.format("bar.dll", GAME + "launcher.exe")
            + "wine: Unhandled page fault on read access to 0000 at address 01 (thread 0124), starting debugger...\n"
        )
        self.assertEqual(found, [("ok", "Proton loaded ReShade"), ("error", "foo.dll is missing"), ("warning", "The game crashed")])

    def test_huge_log_reads_start_and_end(self):
        crash = "wine: Unhandled exception 0xc0000005 at address 01 (thread 0124), starting debugger...\n"
        with mock.patch.object(protonlog, "HEAD_BYTES", 200), mock.patch.object(protonlog, "TAIL_BYTES", 200):
            found = self.check(LOAD.format(GAME + "dxgi.dll", "native") + "x" * 50 + "\n" + ("y" * 60 + "\n") * 100 + crash)
        self.assertEqual(len(found), 2)


if __name__ == "__main__":
    unittest.main()
