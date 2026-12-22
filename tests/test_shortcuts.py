"""Non-Steam games: finding them, and never touching a folder that is not only theirs."""

import binascii
import os
import tempfile
import unittest

from helpers import acf, add_game, binary_vdf, build_pe, make_steam, signed, write, write_shortcuts

from hdrdeck import gameinfo, protonlog, shortcuts, steam, vdf

ID = 3_000_000_001


class ShortcutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home", "deck")
        self.root = make_steam(self.home)["root"]
        self.games = os.path.join(self.home, "Games")

    def exe(self, rel, base=None):
        return write(os.path.join(base or self.games, rel), build_pe(True))

    def found(self, *entries):
        write_shortcuts(self.root, entries)
        return shortcuts.shortcut_games(self.home, steam.installed_apps(self.home))

    def entry(self, exe, name="A game", appid=ID, **more):
        return {"appid": signed(appid), "AppName": name, "Exe": f'"{exe}"', "StartDir": "", **more}

    def test_a_game_with_its_id_name_and_folder(self):
        exe = self.exe("Outer Wilds/OuterWilds.exe")
        (app,) = self.found(self.entry(exe, "Outer Wilds.exe", LaunchOptions="-x", IsHidden=0, tags={"0": "favorite"}))
        self.assertEqual((app.appid, app.name, app.shortcut), (ID, "Outer Wilds", True))
        self.assertEqual((app.install_path, app.installdir), (os.path.dirname(exe), "Outer Wilds"))
        self.assertEqual(app.last_updated, int(os.path.getmtime(exe)))

    def test_exe_field_forms(self):
        exe = self.exe("My Game/game.exe")
        self.assertEqual(len(self.found({"appid": signed(ID), "appname": "G", "exe": exe})), 1)  # no quotes, other case
        self.assertEqual(len(self.found({**self.entry(exe), "Exe": f'"{exe}" -dx11'})), 1)

    def test_old_entry_without_an_id(self):
        exe = self.exe("Old/old.exe")
        (app,) = self.found({"AppName": "Old", "Exe": f'"{exe}"'})
        self.assertEqual(app.appid, binascii.crc32(f'"{exe}"Old'.encode()) | 0x80000000)

    def test_only_games_that_start_an_exe(self):
        for exe in ("/usr/bin/flatpak", self.exe("Epic/EpicGamesLauncher.exe"), self.exe("Setup/setup_game_1.0.exe"),
                    self.exe("X/Game-Setup.exe"), os.path.join(self.games, "gone", "gone.exe"), "game.exe"):
            self.assertEqual(self.found(self.entry(exe)), [], exe)

    def test_shared_folders_are_left_alone(self):
        prefix = os.path.join(self.root, "steamapps", "compatdata", "123", "pfx", "drive_c")
        for folder in (self.games, self.home, os.path.join(self.home, "Downloads"), os.path.join(self.home, "Desktop"),
                       prefix, os.path.join(prefix, "Program Files (x86)"), os.path.join(prefix, "Program Files", "Epic Games"),
                       os.path.join(self.root, "steamapps", "common"), os.path.join(self.games, "bin")):
            self.assertEqual(self.found(self.entry(self.exe("game.exe", folder))), [], folder)
        inside = self.exe("Hades/x64/Hades.exe", os.path.join(prefix, "Program Files", "Epic Games"))
        (app,) = self.found(self.entry(inside, "Hades"))  # installed through a launcher: its own folder is fine
        self.assertEqual((app.install_path, app.installdir), (os.path.dirname(inside), "Hades"))
        self.assertEqual(len(self.found(self.entry(self.exe("Title/bin/title.exe")))), 1)

    def test_sd_cards(self):
        for path, shared in (("/run/media/deck/CARD", True), ("/run/media/deck/CARD/Title", False), ("/run/media/mmcblk0p1", True),
                             ("/run/media/mmcblk0p1/Title", False), ("/run/media/mmcblk0p1/Games", True), ("/", True)):
            self.assertEqual(shortcuts.is_shared_dir(path, self.home), shared, path)

    def test_unreal_projects(self):
        exe = self.exe("Title/Proj/Binaries/Win64/Proj-Win64-Shipping.exe")
        (app,) = self.found(self.entry(exe))
        self.assertEqual(app.install_path, os.path.join(self.games, "Title", "Proj"))
        os.makedirs(os.path.join(self.games, "Title", "Engine"))
        (app,) = self.found(self.entry(exe))
        self.assertEqual(app.install_path, os.path.join(self.games, "Title"))
        scan = gameinfo.scan_game(app.install_path, app.name, app.installdir)
        self.assertEqual((scan.engine, scan.target_rel), ("unreal", "Proj/Binaries/Win64"))

    def test_one_folder_is_one_game(self):
        a, b = self.exe("Title/a.exe"), self.exe("Title/b.exe")
        self.assertEqual([g.appid for g in self.found(self.entry(a), self.entry(b, appid=ID + 1))], [ID])

    def test_a_folder_with_another_game_in_it_is_shared(self):
        tool = self.entry(self.exe("Stuff/tool.exe"), "Tool")
        game = self.entry(self.exe("Stuff/Game B/gameb.exe"), "Game B", ID + 1)
        for entries in ((tool, game), (game, tool)):
            self.assertEqual([g.name for g in self.found(*entries)], ["Game B"])
        add_game(self.root, 10, "Title", "Title/inner", {"a.exe": build_pe(True)})
        outer = self.exe("b.exe", os.path.join(self.root, "steamapps", "common", "Title"))
        self.assertEqual(self.found(self.entry(outer)), [])

    def test_a_steam_games_own_exe_is_skipped(self):
        folder = add_game(self.root, 10, "Title", "Title", {"tools/config.exe": build_pe(True)})
        self.assertEqual(self.found(self.entry(os.path.join(folder, "tools", "config.exe"))), [])

    def test_the_account_signed_in_last(self):
        write_shortcuts(self.root, [self.entry(self.exe("Theirs/theirs.exe"), "Theirs", ID + 5)], account="2002")
        self.assertEqual({g.name for g in self.found(self.entry(self.exe("Mine/mine.exe"), "Mine"))}, {"Mine", "Theirs"})
        users = "".join(f'"{76561197960265728 + a}"\n{{ "MostRecent" "{r}" }}\n' for a, r in ((1001, 0), (2002, 1)))
        write(os.path.join(self.root, "config", "loginusers.vdf"), f'"users"\n{{\n{users}}}\n')
        self.assertEqual([g.name for g in shortcuts.shortcut_games(self.home, [])], ["Theirs"])

    def test_broken_files(self):
        path = write_shortcuts(self.root, [self.entry(self.exe("T/t.exe"))])
        with open(path, "rb") as fh:
            good = fh.read()
        for bad in (b"", b"\0short", good[:40], b"\x09" + good, acf(1, "a", "b").encode()):
            write(path, bad)
            self.assertEqual(shortcuts.shortcut_games(self.home, []), [])
        self.assertRaises(ValueError, vdf.loads_binary, good[:-3])
        self.assertEqual(vdf.loads_binary(binary_vdf({"a": {"b": -5, "c": "é"}})), {"a": {"b": -5, "c": "é"}})

    def test_anticheat_above_an_inner_folder(self):
        app, = self.found(self.entry(self.exe("Title/bin/x64/title.exe")))
        write(os.path.join(self.games, "Title", "EasyAntiCheat", "x.dll"))
        write(os.path.join(self.games, "BEClient_x64.dll"))  # next to the game, not in it
        self.assertEqual(gameinfo.anticheat_in(shortcuts.parent_dirs(app, self.home)), ["Easy Anti-Cheat"])

    def test_proton_log_name(self):
        plain = os.path.join(self.home, f"steam-{ID}.log")
        long = os.path.join(self.home, f"steam-{ID << 32 | 0x02000000}.log")
        self.assertEqual(protonlog.log_path(self.home, ID), long)
        write(plain)
        self.assertEqual(protonlog.log_path(self.home, ID), plain)
        write(long)
        os.utime(plain, (1, 1))
        self.assertEqual(protonlog.log_path(self.home, ID), long)
        self.assertEqual(protonlog.log_path(self.home, 10), os.path.join(self.home, "steam-10.log"))


if __name__ == "__main__":
    unittest.main()
