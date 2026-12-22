"""Luma: wiki parsing, matching, the Automatic rule and release zips."""

import io
import json
import os
import stat
import tempfile
import unittest
import zipfile

from helpers import build_pe, fixture, luma_zip, with_version, write

from hdrdeck import luma, pe
from hdrdeck.renodx import Match, Overrides


def overrides() -> Overrides:
    return Overrides(json.loads(fixture("rhi-manifest.json")))


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.catalog = luma.parse_wiki(fixture("luma-Home.md"))

    def test_completed_table(self):
        names = [m.name for m in self.catalog.mods]
        self.assertIn("Mafia III", names)
        self.assertNotIn("Alan Wake 2", names)  # "WIP Mods" lists planned mods without downloads
        mafia = self.catalog.find_mod("Mafia III")
        self.assertEqual(mafia.url64, "https://github.com/Filoppi/Luma-Framework/releases/latest/download/Luma-Mafia_III.zip")
        self.assertIsNone(mafia.url32)
        self.assertEqual((mafia.status, mafia.maintainer), ("done", "Pumbo"))
        self.assertEqual(mafia.page, "https://github.com/Filoppi/Luma-Framework/wiki#mafia-iii")

    def test_links_and_status(self):
        bioshock = self.catalog.find_mod("BioShock Remastered")
        self.assertIsNone(bioshock.url64)
        self.assertTrue(bioshock.url32.endswith("Luma-BioShock_Series-x32.zip"))
        self.assertIn("nexusmods.com", bioshock.nexus)
        bayonetta = self.catalog.find_mod("Bayonetta")
        self.assertFalse(bayonetta.downloadable)
        self.assertIn("XeGTAO", bayonetta.notes)
        self.assertEqual(self.catalog.find_mod("Blue Reflection: Second Light").status, "wip")
        self.assertEqual(self.catalog.find_mod("Batman Arkham Knight").status, "wip")
        self.assertEqual(self.catalog.find_mod("Alfred Hitchcock – Vertigo").page, luma.WIKI_PAGE)
        cod = [m for m in self.catalog.mods if m.name.startswith("Call of Duty: Modern Warfare")]
        self.assertEqual(len(cod), 1)
        self.assertFalse(cod[0].downloadable)

    def test_generic_unreal_mod(self):
        unreal = self.catalog.generics[luma.UNREAL_ID]
        self.assertTrue(unreal.url64.endswith("Luma-Unreal_Engine.zip"))
        games = {g["name"]: g for g in unreal.games}
        self.assertEqual(games["Abzu"]["status"], "done")
        self.assertIn("Unreal Engine 4.12.5.0", games["Abzu"]["notes"])
        self.assertIn("-dx11", luma.parse_wiki("# Unreal Engine\n[Download](https://github.com/Filoppi/Luma-Framework/releases/latest/download/Luma-Unreal_Engine.zip)\n\n| Name | Super Resolution (DLSS/FSR) | Legacy HDR | New HDR | Notes | UE version |\n|---|---|---|---|---|---|\n| X Game | ✅ | ✅ | | -dx11 launch argument | 5.4 |\n").generics["unreal"].games[0]["notes"])

    def test_choices(self):
        ids = {c["id"]: c["label"] for c in luma.choices(self.catalog)}
        self.assertEqual(ids["luma-generic:unreal"], "Luma: Generic Unreal Engine")
        self.assertEqual(ids["luma:Bayonetta"], "Luma: Bayonetta (manual download)")
        self.assertEqual(ids["luma:Mafia III"], "Luma: Mafia III")


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.catalog = luma.parse_wiki(fixture("luma-Home.md"))
        self.ov = overrides()

    def match(self, name, choice=None):
        return luma.match_game(name, name, self.catalog, self.ov, choice)

    def test_names(self):
        self.assertEqual(self.match("Mafia III: Definitive Edition").reason, "RHI name mapping")
        self.assertEqual(self.match("Hollow Knight: Silksong").reason, "exact name")
        self.assertIsNone(self.match("Hollow Knight"))  # not the same game
        abzu = self.match("Abzu")
        self.assertEqual((abzu.kind, abzu.generic_id, abzu.reason), ("luma", "unreal", "listed on the wiki"))
        chosen = self.match("Some Game", "luma:Prey")
        self.assertEqual((chosen.mod_name, chosen.manual, chosen.reason), ("Prey", True, "chosen by you"))
        generic = self.match("Some Game", "luma-generic:unreal")
        self.assertEqual((generic.title, generic.manual), ("Generic: Unreal Engine", True))
        self.assertIsNone(self.match("Some Game", "luma:Not On The Wiki"))

    def test_rhi_notes(self):
        notes = self.match("BioShock Remastered").notes
        self.assertIn("Additional information available on Nexus below: https://www.nexusmods.com/bioshock/mods/94", notes)

    def test_automatic(self):
        mafia = self.match("Mafia III: Definitive Edition")
        self.assertIsNone(luma.auto_blocker(mafia, self.ov, "Mafia III: Definitive Edition", "dxgi.dll", True))
        self.assertEqual(luma.auto_blocker(mafia, self.ov, "Mafia III: Definitive Edition", "d3d9.dll", True), "not DX10/11/12")
        self.assertEqual(luma.auto_blocker(mafia, self.ov, "Mafia III: Definitive Edition", "dxgi.dll", False), "no download")
        self.assertEqual(luma.auto_blocker(mafia, self.ov, "Mafia III: Definitive Edition", "dxgi.dll", True, loader=True), "OptiScaler installed")
        self.assertEqual(luma.auto_blocker(self.match("Blue Reflection: Second Light"), self.ov, "x", "dxgi.dll", True), "work in progress")
        self.assertEqual(luma.auto_blocker(self.match("Abzu"), self.ov, "Abzu", "dxgi.dll", True), "generic mod")
        ff7 = self.match("FINAL FANTASY VII REMAKE INTERGRADE")
        self.assertEqual(luma.auto_blocker(ff7, self.ov, "FINAL FANTASY VII REMAKE INTERGRADE", "dxgi.dll", True), "warning")
        prey = self.match("Prey")
        self.assertEqual(luma.auto_blocker(prey, self.ov, "Borderlands 2", "dxgi.dll", True), "needs dgVoodoo")

        named = Match(kind="named", title="X", url64="https://x/renodx-x.addon64")
        manual = Match(kind="named", title="X")
        listed = Match(kind="generic", generic_id="unityengine", url64="u", reason="listed on the wiki")
        engine = Match(kind="generic", generic_id="unityengine", url64="u", reason="engine detected")
        self.assertFalse(luma.prefer(named, mafia, None))  # a RenoDX mod made for the game wins
        self.assertFalse(luma.prefer(listed, mafia, None))  # so does one the RenoDX wiki lists for it
        self.assertTrue(luma.prefer(engine, mafia, None))
        self.assertTrue(luma.prefer(manual, mafia, None))
        self.assertTrue(luma.prefer(Match(), mafia, None))
        # With no RenoDX mod Luma is offered with a caution too, but not where it can't work.
        for caution in luma.CAUTIONS:
            self.assertTrue(luma.prefer(Match(), mafia, caution))
            self.assertFalse(luma.prefer(engine, mafia, caution))
        self.assertTrue(luma.prefer(Match(), mafia, "needs dgVoodoo"))  # shown with the reason, not installed
        self.assertFalse(luma.prefer(Match(), mafia, "not DX10/11/12"))
        self.assertFalse(luma.prefer(Match(), mafia, "no download"))  # it has one, for the other bitness
        nexus = Match(kind="luma", title="X", status="done", nexus="https://nexus")
        self.assertTrue(luma.prefer(Match(), nexus, "no download"))
        self.assertFalse(luma.prefer(manual, nexus, "no download"))
        self.assertFalse(luma.prefer(Match(), None, None))


class ZipTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dest = os.path.join(self.tmp.name, "out")

    def tearDown(self):
        self.tmp.cleanup()

    def zip_file(self, data: bytes) -> str:
        return write(os.path.join(self.tmp.name, "mod.zip"), data)

    def test_unpack(self):
        pkg = luma.unpack(self.zip_file(luma_zip(extras={"nvngx_dlss.dll": b"dlss"})), self.dest, True)
        self.assertEqual(pkg.addon, "Luma-Mafia III.addon")
        self.assertEqual(pkg.reshade_version, "6.8.0")
        self.assertTrue(os.path.isfile(pkg.reshade))
        self.assertEqual(
            pkg.files,
            ["Luma/Global/Common.hlsl", "Luma/Mafia III/Tonemap.hlsl", "Luma/d3dcompiler_47.dll", "nvngx_dlss.dll"],
        )
        self.assertFalse(os.path.exists(os.path.join(self.dest, "Licenses")))

    def test_bitness(self):
        with self.assertRaisesRegex(luma.LumaError, "64-bit, but the game is 32-bit"):
            luma.unpack(self.zip_file(luma_zip(True)), self.dest, False)
        self.assertEqual(luma.unpack(self.zip_file(luma_zip(False, "BioShock Series")), self.dest, False).addon, "Luma-BioShock Series.addon")

    def test_rejects(self):
        cases = {
            "unsafe path": luma_zip(entries={"../evil.dll": b"x"}),
            "unsafe path ": luma_zip(entries={"/abs.dll": b"x"}),
            "exactly one Luma add-on": luma_zip(entries={"Luma-Other.addon": build_pe(True, dll=True)}),
            "Luma's ReShade": luma_zip(reshade=b""),
            "not ReShade": luma_zip(reshade=build_pe(True, dll=True, marker=b"something else")),
        }
        for expected, data in cases.items():
            with self.subTest(expected), self.assertRaisesRegex(luma.LumaError, expected.strip()):
                luma.unpack(self.zip_file(data), self.dest, True)
        with self.assertRaisesRegex(luma.LumaError, "not a valid zip"):
            luma.unpack(self.zip_file(b"<html>not found</html>"), self.dest, True)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            info = zipfile.ZipInfo("Luma/link")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
        with self.assertRaisesRegex(luma.LumaError, "link"):
            luma.unpack(self.zip_file(buf.getvalue()), self.dest, True)


class FileVersionTests(unittest.TestCase):
    def test_file_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            dll = write(os.path.join(tmp, "a.dll"), with_version(build_pe(True, dll=True), 6, 9, 1, 2000))
            self.assertEqual(pe.file_version(dll), "6.9.1")
            # The signature alone, unaligned or with another structure version, is not a version resource.
            stray = build_pe(True, dll=True) + b"\0\xbd\x04\xef\xfe" + b"\x07" * 12 + b"\xbd\x04\xef\xfe\x00\x00\x02\x00" + b"\0" * 8
            self.assertIsNone(pe.file_version(write(os.path.join(tmp, "b.dll"), stray)))
            self.assertIsNone(pe.file_version(os.path.join(tmp, "missing.dll")))


if __name__ == "__main__":
    unittest.main()
