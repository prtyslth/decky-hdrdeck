import os
import tempfile
import unittest

from helpers import build_pe, write

from hdrdeck import gameinfo, steam

MB = 1024 * 1024


def make(root, files):
    for rel, content in files.items():
        if rel.endswith("/"):
            os.makedirs(os.path.join(root, rel), exist_ok=True)
        else:
            write(os.path.join(root, rel), content)
    return root


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "Game")

    def tearDown(self):
        self.tmp.cleanup()

    def test_unreal_engine(self):
        make(self.root, {
            "LiesofP.exe": build_pe(True, imports=["kernel32.dll"]),
            "LiesofP/Binaries/Win64/LOP-Win64-Shipping.exe": build_pe(True, imports=["kernel32.dll"], padding=3 * MB),
            "LiesofP/Content/Paks/pakchunk0.pak": b"pak",
            "Engine/Binaries/Win64/CrashReportClient.exe": build_pe(True),
            "Engine/Binaries/ThirdParty/Foo/foo.exe": build_pe(True),
            "_CommonRedist/vcredist/vc_redist.x64.exe": build_pe(False),
        })
        scan = gameinfo.scan_game(self.root, "Lies of P", "Lies of P")
        self.assertEqual(scan.engine, "unreal")
        self.assertEqual(scan.target_rel, os.path.join("LiesofP", "Binaries", "Win64"))
        self.assertEqual(os.path.basename(scan.exe), "LOP-Win64-Shipping.exe")
        self.assertTrue(scan.is64)
        self.assertEqual(scan.dll_name, "dxgi.dll")  # engine fallback when imports are dynamic
        rels = [c.rel for c in scan.candidates]
        self.assertFalse(any(r.startswith("Engine") or "redist" in r.lower() for r in rels))

    def test_unity_32bit(self):
        make(self.root, {
            "Hollow Knight.exe": build_pe(False, imports=["kernel32.dll"]),
            "UnityCrashHandler32.exe": build_pe(False),
            "UnityPlayer.dll": build_pe(False, dll=True),
            "Hollow Knight_Data/Managed/Assembly-CSharp.dll": b"x",
        })
        scan = gameinfo.scan_game(self.root, "Hollow Knight", "Hollow Knight")
        self.assertEqual(scan.engine, "unity")
        self.assertEqual(scan.target_rel, ".")
        self.assertEqual(scan.exe, "Hollow Knight.exe")
        self.assertFalse(scan.is64)
        self.assertEqual(scan.dll_name, "dxgi.dll")

    def test_ue3_dx9(self):
        make(self.root, {
            "Binaries/Win32/AliceMadnessReturns.exe": build_pe(False, imports=["d3d9.dll", "kernel32.dll"], padding=MB),
            "Engine/Config/BaseEngine.ini": b"",
        })
        scan = gameinfo.scan_game(self.root, "Alice: Madness Returns", "Alice Madness Returns")
        self.assertEqual(scan.engine, "unreal-legacy")
        self.assertEqual(scan.target_rel, os.path.join("Binaries", "Win32"))
        self.assertEqual(scan.dll_name, "d3d9.dll")
        self.assertEqual(scan.api_label, "DX9")
        self.assertTrue(any("Unreal Engine 3" in w for w in scan.warnings))

    def test_generic_game_with_launcher_and_anticheat(self):
        make(self.root, {
            "launcher.exe": build_pe(True, imports=["user32.dll"], padding=2 * MB),
            "Game/eldenring.exe": build_pe(True, imports=["dxgi.dll", "d3d12.dll"], padding=4 * MB),
            "Game/start_protected_game.exe": build_pe(True),
            "Game/EasyAntiCheat/settings.json": b"{}",
            "Game/DXGI.dll": build_pe(True, dll=True, marker=b"OptiScaler"),
        })
        scan = gameinfo.scan_game(self.root, "ELDEN RING", "ELDEN RING")
        self.assertEqual(scan.exe, os.path.join("Game", "eldenring.exe"))
        self.assertEqual(scan.api_label, "DX12")
        self.assertEqual(scan.anticheat, ["Easy Anti-Cheat"])
        self.assertEqual(scan.existing_proxies, {"DXGI.dll": "OptiScaler"})
        self.assertTrue(any("Anti-cheat" in w for w in scan.warnings))

    def test_known_anticheat_without_files(self):
        make(self.root, {"ForzaHorizon6.exe": build_pe(True, imports=["d3d12.dll"], padding=2 * MB)})
        scan = gameinfo.scan_game(self.root, "Forza Horizon 6", "ForzaHorizon6")
        self.assertEqual(scan.anticheat, [])
        gameinfo.add_known_anticheat(scan, 2483190)
        gameinfo.add_known_anticheat(scan, 2483190)  # once only
        self.assertEqual(scan.anticheat, ["Forza Horizon 6 anti-cheat"])
        self.assertEqual(len([w for w in scan.warnings if w.startswith("Anti-cheat detected")]), 1)
        self.assertEqual(gameinfo.add_known_anticheat(gameinfo.GameScan(self.root), 1245620).anticheat, [])

    def test_opengl_vulkan_and_native(self):
        make(self.root, {"gl.exe": build_pe(True, imports=["opengl32.dll"])})
        self.assertEqual(gameinfo.scan_game(self.root, "GL", "GL").dll_name, "opengl32.dll")
        vk = os.path.join(self.tmp.name, "Vk")
        make(vk, {"vk.exe": build_pe(True, imports=["vulkan-1.dll"])})
        scan = gameinfo.scan_game(vk, "Vk", "Vk")
        self.assertIsNone(scan.dll_name)
        self.assertTrue(any("Vulkan" in w for w in scan.warnings))
        native = os.path.join(self.tmp.name, "Native")
        make(native, {"game.x86_64": b"\x7fELF", "data/": b""})
        self.assertFalse(gameinfo.scan_game(native, "Native", "Native").has_windows_exe)

    def test_game_names_containing_tool_words(self):
        make(self.root, {
            "CrashBandicootNSaneTrilogy.exe": build_pe(True, imports=["d3d11.dll"], padding=MB),
            "CrashReportClient.exe": build_pe(True, padding=2 * MB),
            "UnityCrashHandler64.exe": build_pe(True, padding=2 * MB),
        })
        scan = gameinfo.scan_game(self.root, "Crash Bandicoot N. Sane Trilogy", "Crash Bandicoot")
        self.assertEqual(scan.exe, "CrashBandicootNSaneTrilogy.exe")
        self.assertEqual([c.rel for c in scan.candidates], ["CrashBandicootNSaneTrilogy.exe"])

    def test_tools_of_a_luma_mod_are_not_the_game(self):
        make(self.root, {
            "game.exe": build_pe(True, imports=["d3d9.dll"], padding=MB),
            "Luma-Upscaler.exe": build_pe(True, imports=["d3d11.dll", "dxgi.dll"], padding=4 * MB),
        })
        scan = gameinfo.scan_game(self.root, "Some Game", "Some Game")
        self.assertEqual((scan.exe, scan.dll_name), ("game.exe", "d3d9.dll"))

    def test_vulkan_main_exe_with_directx_sibling(self):
        make(self.root, {
            "bin/bg3.exe": build_pe(True, imports=["vulkan-1.dll"], padding=MB),
            "bin/bg3_dx11.exe": build_pe(True, imports=["d3d11.dll", "dxgi.dll"], padding=MB),
        })
        scan = gameinfo.scan_game(self.root, "Baldur's Gate 3", "Baldurs Gate 3")
        self.assertEqual(scan.dll_name, "dxgi.dll")
        self.assertEqual(scan.api_label, "DX11 + Vulkan")
        self.assertTrue(any("DirectX mode" in w for w in scan.warnings))

    def test_directx8_is_unsupported(self):
        make(self.root, {"old.exe": build_pe(False, imports=["d3d8.dll"])})
        scan = gameinfo.scan_game(self.root, "Old Game", "Old Game")
        self.assertIsNone(scan.dll_name)
        self.assertTrue(any("DirectX 8" in w for w in scan.warnings))

    def test_identify_dll(self):
        cases = {
            "a.dll": (b"...Initializing crosire's ReShade version...", "ReShade"),
            "b.dll": ("OptiScaler".encode("utf-16-le") + b"crosire", "OptiScaler"),
            "c.dll": (b"reads dxvk.conf", "DXVK"),
            "d.dll": (b"nothing special", "unknown"),
        }
        for name, (marker, expected) in cases.items():
            path = write(os.path.join(self.tmp.name, name), build_pe(True, dll=True, marker=marker))
            self.assertEqual(gameinfo.identify_dll(path), expected)

    def test_detects_helixsr_scaler_and_optiscaler(self):
        exe = {"Game/game.exe": build_pe(True, imports=["dxgi.dll", "d3d12.dll"], padding=MB)}
        make(self.root, {**exe,
            "Game/dxgi.dll": build_pe(True, dll=True, marker=b"OptiScaler"),
            "Game/OptiScaler.ini": "[Upscalers]\nDx12Upscaler=dlss\n\n[HelixSR]\nInt8=auto\n",
            "Game/HelixSR/helixsr.dll": b"x",
        })
        scan = gameinfo.scan_game(self.root, "Game", "Game")
        self.assertEqual(scan.optiscaler, {"label": "HelixSR Scaler", "dll": "dxgi.dll", "ini": "OptiScaler.ini"})
        self.assertEqual(scan.existing_proxies, {"dxgi.dll": "HelixSR Scaler"})

        # HelixSR's installer picks another name when the game already has a dxgi.dll
        other = os.path.join(self.tmp.name, "Other")
        make(other, {**exe,
            "Game/dxgi.dll": build_pe(True, dll=True, marker=b"crosire"),
            "Game/WINMM.dll": build_pe(True, dll=True, marker=b"no marker"),
            "Game/optiscaler.ini": "[Plugins]\nLoadReshade=auto\n",
            "Game/HelixSR-Scaler.files": "# version=2.3.1\nname=winmm.dll\nOptiScaler.ini\n",
        })
        scan = gameinfo.scan_game(other, "Game", "Game")
        self.assertEqual(scan.optiscaler, {"label": "HelixSR Scaler", "dll": "WINMM.dll", "ini": "optiscaler.ini"})
        self.assertEqual(scan.existing_proxies["dxgi.dll"], "ReShade")

        plain = os.path.join(self.tmp.name, "Plain")
        make(plain, {**exe, "Game/version.dll": build_pe(True, dll=True, marker=b"OptiScaler"), "Game/OptiScaler.ini": ""})
        self.assertEqual(gameinfo.scan_game(plain, "Game", "Game").optiscaler["dll"], "version.dll")
        # A leftover OptiScaler.ini without the DLL is still reported, without a DLL
        leftover = os.path.join(self.tmp.name, "Leftover")
        make(leftover, {**exe, "Game/OptiScaler.ini": ""})
        self.assertEqual(gameinfo.scan_game(leftover, "Game", "Game").optiscaler["dll"], None)

    def test_overrides(self):
        make(self.root, {
            "bin/bg3.exe": build_pe(True, imports=["vulkan-1.dll"], padding=MB),
            "bin/bg3_dx11.exe": build_pe(True, imports=["d3d11.dll", "dxgi.dll"], padding=MB),
            "Launcher/LariLauncher.exe": build_pe(True, padding=3 * MB),
        })
        scan = gameinfo.scan_game(self.root, "Baldur's Gate 3", "Baldurs Gate 3", subpath_override="BIN", api_override="DX11", bits_override=64)
        self.assertEqual(scan.target_rel, "bin")
        self.assertEqual(scan.apis, ["dx11"])
        self.assertEqual(scan.dll_name, "dxgi.dll")
        escaped = gameinfo.scan_game(self.root, "x", "x", subpath_override="..\\..")
        self.assertNotEqual(escaped.target_dir, os.path.dirname(self.root))


class SteamLibraryTests(unittest.TestCase):
    def test_libraries_and_manifests(self):
        from helpers import add_game, make_steam

        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            libs = make_steam(home, sdcard=os.path.join(tmp, "sdcard"))
            add_game(libs["root"], 1245620, "ELDEN RING", "ELDEN RING", {"Game/eldenring.exe": build_pe(True)})
            add_game(libs["sdcard"], 1145360, "Hades", "Hades", {"x64/Hades.exe": build_pe(True)})
            add_game(libs["root"], 2805730, "Proton 9.0", "Proton 9.0", {"files/bin/wine.exe": build_pe(True)})
            add_game(libs["root"], 1628350, "Steam Linux Runtime 3.0 (sniper)", "SteamLinuxRuntime_sniper", {"run": b""})
            add_game(libs["root"], 999, "Half Downloaded", "Half", {"a.exe": build_pe(True)}, flags=1026 & ~4)
            apps = steam.installed_apps(home)
            self.assertEqual([a.name for a in apps], ["ELDEN RING", "Hades"])
            self.assertTrue(apps[1].install_path.startswith(os.path.realpath(libs["sdcard"])))


if __name__ == "__main__":
    unittest.main()
