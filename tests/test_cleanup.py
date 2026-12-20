"""Finding and removing other mod tools ("Reset game to original state")."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import addon, build_pe, write

from hdrdeck import cleanup


def dll(marker: bytes) -> bytes:
    return build_pe(True, dll=True, marker=marker)


class FindModsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.bin = os.path.join(self.root, "Game", "Binaries", "Win64")
        write(os.path.join(self.bin, "Game-Win64-Shipping.exe"), build_pe(True))
        write(os.path.join(self.bin, "d3dcompiler_47.dll"), dll(b"Microsoft"))  # the game's own
        write(os.path.join(self.bin, "dinput8.dll"), dll(b"plain game dll"))  # unknown: never touched

    def tearDown(self):
        self.tmp.cleanup()

    def found(self):
        return {f.rel: f.tool for f in cleanup.find_mods(self.root, [self.bin])}

    def test_clean_game(self):
        self.assertEqual(self.found(), {})

    def test_reasons(self):
        write(os.path.join(self.bin, "d3d11.dll"), dll(b"crosire reshade"))
        write(os.path.join(self.bin, "ReShade.ini"), "[GENERAL]\n")
        write(os.path.join(self.bin, "renodx-game.addon64"), addon(True))
        reasons = {os.path.basename(f.rel): f.reason for f in cleanup.find_mods(self.root, [self.bin])}
        self.assertEqual(reasons, {
            "d3d11.dll": 'contains "crosire"',
            "ReShade.ini": "file name",
            "renodx-game.addon64": "ReShade add-on",
        })

    def test_symlinked_files_of_another_tool_are_reset(self):
        # Another tool links its ReShade into the game instead of copying it.
        elsewhere = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, elsewhere, True)
        write(os.path.join(elsewhere, "ReShade64.dll"), dll(b"crosire reshade"))
        write(os.path.join(elsewhere, "ReShade.ini"), "[GENERAL]\n")
        os.symlink(os.path.join(elsewhere, "ReShade64.dll"), os.path.join(self.bin, "dxgi.dll"))
        os.symlink(os.path.join(elsewhere, "ReShade.ini"), os.path.join(self.bin, "ReShade.ini"))
        files = cleanup.find_mods(self.root, [self.bin])
        self.assertEqual({os.path.basename(f.rel): f.tool for f in files}, {"dxgi.dll": "ReShade", "ReShade.ini": "ReShade"})
        result = cleanup.reset(self.root, files, os.path.join(self.tmp.name, "quarantine"))
        self.assertEqual((sorted(os.path.basename(r) for r in result["removed"]), result["failed"]), (["ReShade.ini", "dxgi.dll"], []))
        self.assertFalse(os.path.lexists(os.path.join(self.bin, "dxgi.dll")))
        # Only the links moved: the tool's own files are untouched.
        self.assertTrue(os.path.isfile(os.path.join(elsewhere, "ReShade64.dll")))
        self.assertTrue(os.path.islink(os.path.join(result["quarantine"], "Game", "Binaries", "Win64", "dxgi.dll")))

    def test_reset_says_why_a_file_stayed(self):
        write(os.path.join(self.bin, "ReShade.ini"), "[GENERAL]\n")
        files = cleanup.find_mods(self.root, [self.bin])
        denied = PermissionError(13, "Permission denied")
        with mock.patch.object(cleanup.shutil, "move", side_effect=denied):
            result = cleanup.reset(self.root, files, os.path.join(self.tmp.name, "quarantine"))
        self.assertEqual(result["failed"], ["Game/Binaries/Win64/ReShade.ini (permission denied)"])

    def test_everything(self):
        b = self.bin
        write(os.path.join(b, "d3d11.dll"), dll(b"crosire reshade"))
        write(os.path.join(b, "ReShade.ini"), "[GENERAL]\n")
        write(os.path.join(b, "ReShadePreset.ini"), "")
        write(os.path.join(b, "reshade-shaders", "Shaders", "a.fx"), "")
        write(os.path.join(b, "renodx-game.addon64"), addon(True))
        write(os.path.join(b, "Luma-Game.addon64"), addon(True))
        write(os.path.join(b, "Luma", "shader.hlsl"), "")
        write(os.path.join(b, "other.addon"), addon(True))
        write(os.path.join(b, "winmm.dll"), dll(b"OptiScaler 0.7"))
        write(os.path.join(b, "OptiScaler.ini"), "[Plugins]\nLoadReshade=auto\n")
        write(os.path.join(b, "D3D12_Optiscaler", "D3D12Core.dll"), "")
        write(os.path.join(b, "fakenvapi.ini"), "")
        write(os.path.join(b, "nvapi64.dll"), dll(b"fake"))
        write(os.path.join(b, "dxvk.conf"), "dxgi.enableHDR = True\n")
        write(os.path.join(self.root, "d3d9.dll"), dll(b"dxvk.conf reader"))
        write(os.path.join(self.root, "Game-Win64-Shipping.dxvk-cache"), "")
        write(os.path.join(self.root, "dgVoodoo.conf"), "")
        write(os.path.join(self.root, "DDraw.dll"), dll(b"dgVoodoo2"))
        found = self.found()
        rel = "Game/Binaries/Win64/"
        self.assertEqual(found, {
            rel + "d3d11.dll": "ReShade",
            rel + "ReShade.ini": "ReShade",
            rel + "ReShadePreset.ini": "ReShade",
            rel + "reshade-shaders": "ReShade",
            rel + "renodx-game.addon64": "RenoDX",
            rel + "Luma-Game.addon64": "Luma",
            rel + "Luma": "Luma",
            rel + "other.addon": "ReShade add-on",
            rel + "winmm.dll": "OptiScaler",
            rel + "OptiScaler.ini": "OptiScaler",
            rel + "D3D12_Optiscaler": "OptiScaler",
            rel + "fakenvapi.ini": "OptiScaler",
            rel + "nvapi64.dll": "OptiScaler",
            rel + "dxvk.conf": "DXVK",
            "d3d9.dll": "DXVK",
            "Game-Win64-Shipping.dxvk-cache": "DXVK",
            "dgVoodoo.conf": "dgVoodoo",
            "DDraw.dll": "dgVoodoo",
        })
        self.assertEqual(
            cleanup.tools(cleanup.find_mods(self.root, [self.bin])),
            ["DXVK", "Luma", "OptiScaler", "ReShade", "ReShade add-on", "RenoDX", "dgVoodoo"],
        )

    def test_tools_moved_aside_by_decky_framegen(self):
        write(os.path.join(self.bin, "dxgi.dll"), dll(b"OptiScaler"))
        write(os.path.join(self.bin, "dxgi.dll.b"), dll(b"crosire reshade"))
        write(os.path.join(self.bin, "winmm.dll.b"), dll(b"plain game dll"))  # unknown: never touched
        write(os.path.join(self.bin, "d3dcompiler_47.dll.b"), dll(b"Microsoft"))  # the game's own
        found = {f.rel: (f.tool, f.reason) for f in cleanup.find_mods(self.root, [self.bin])}
        rel = "Game/Binaries/Win64/"
        self.assertEqual(found[rel + "dxgi.dll.b"], ("ReShade", 'contains "crosire", moved aside by Decky Framegen'))
        self.assertEqual(found[rel + "dxgi.dll"][0], "OptiScaler")
        self.assertNotIn(rel + "winmm.dll.b", found)
        self.assertNotIn(rel + "d3dcompiler_47.dll.b", found)

    def test_special_k_enb_and_asi_loader(self):
        b = self.bin
        write(os.path.join(b, "dxgi.dll"), dll(b"SpecialK64"))
        write(os.path.join(b, "dxgi.ini"), "")
        write(os.path.join(b, "SK_Res", "x"), "")
        write(os.path.join(b, "d3d9.dll"), dll(b"ENBSeries"))
        write(os.path.join(b, "enbseries.ini"), "")
        write(os.path.join(b, "version.dll"), dll(b"Ultimate-ASI-Loader"))
        write(os.path.join(b, "scripts", "widescreen.asi"), "")
        write(os.path.join(b, "scripts", "widescreen.ini"), "")  # unknown: kept
        self.assertEqual(self.found(), {
            "Game/Binaries/Win64/dxgi.dll": "Special K",
            "Game/Binaries/Win64/dxgi.ini": "Special K",
            "Game/Binaries/Win64/SK_Res": "Special K",
            "Game/Binaries/Win64/d3d9.dll": "ENBSeries",
            "Game/Binaries/Win64/enbseries.ini": "ENBSeries",
            "Game/Binaries/Win64/version.dll": "Ultimate ASI Loader",
            "Game/Binaries/Win64/scripts/widescreen.asi": "Ultimate ASI Loader",
        })

    def test_asi_files_without_a_loader_are_left_alone(self):
        write(os.path.join(self.bin, "game.asi"), "")
        self.assertEqual(self.found(), {})

    def test_helixsr_reset_restores_replaced_files(self):
        b = self.bin
        write(os.path.join(b, "dxgi.dll"), dll(b"HelixSR Scaler (OptiScaler)"))
        write(os.path.join(b, "OptiScaler.ini"), "[HelixSR]\nInt8=auto\n")
        write(os.path.join(b, "HelixSR", "helixsr.dll"), "")
        write(os.path.join(b, "nvngx_dlss.dll"), "HelixSR's DLSS")
        write(os.path.join(b, "HelixSR-Scaler-backup", "nvngx_dlss.dll"), "game's DLSS")
        write(os.path.join(b, "HelixSR-Scaler.files"), "# version=2.3.1\ndxgi.dll\nOptiScaler.ini\nHelixSR/\nnvngx_dlss.dll\n")
        found = self.found()
        rel = "Game/Binaries/Win64/"
        self.assertEqual(found, {
            rel + "dxgi.dll": "HelixSR",
            rel + "OptiScaler.ini": "HelixSR",
            rel + "HelixSR": "HelixSR",
            rel + "HelixSR-Scaler.files": "HelixSR",
            rel + "HelixSR-Scaler-backup": "HelixSR",
            rel + "nvngx_dlss.dll": "HelixSR",
        })
        quarantine = os.path.join(self.root, "..", "q-" + os.path.basename(self.root))
        result = cleanup.reset(self.root, cleanup.find_mods(self.root, [b]), quarantine)
        self.assertEqual(result["failed"], [])
        self.assertEqual(result["restored"], [rel + "nvngx_dlss.dll"])
        with open(os.path.join(b, "nvngx_dlss.dll")) as fh:
            self.assertEqual(fh.read(), "game's DLSS")
        self.assertEqual(
            sorted(os.listdir(b)), ["Game-Win64-Shipping.exe", "d3dcompiler_47.dll", "dinput8.dll", "nvngx_dlss.dll"]
        )
        # Nothing is deleted: the replaced file and the rest sit in the quarantine.
        with open(os.path.join(result["quarantine"], rel + "nvngx_dlss.dll")) as fh:
            self.assertEqual(fh.read(), "HelixSR's DLSS")
        self.assertTrue(os.path.isfile(os.path.join(result["quarantine"], rel + "HelixSR", "helixsr.dll")))
        self.assertEqual(cleanup.dll_stems(result["removed"]), ["dxgi"])

    def test_listed_paths_cannot_escape_the_game(self):
        outside = os.path.join(os.path.dirname(self.root), "outside-" + os.path.basename(self.root) + ".txt")
        write(outside, "keep me")
        try:
            write(os.path.join(self.bin, "dxgi.dll"), dll(b"HelixSR Scaler (OptiScaler)"))
            write(os.path.join(self.bin, "OptiScaler.ini"), "[HelixSR]\n")
            write(os.path.join(self.bin, "HelixSR-Scaler.files"), f"../../../../{os.path.basename(outside)}\n/etc/passwd\n")
            self.assertTrue(all(".." not in f.rel and not f.rel.startswith("/") for f in cleanup.find_mods(self.root, [self.bin])))
        finally:
            os.unlink(outside)


if __name__ == "__main__":
    unittest.main()
