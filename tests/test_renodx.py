import json
import os
import unittest

from helpers import fixture

from hdrdeck.renodx import Catalog, Overrides, match_game, parse_rhi_db, parse_wiki


class WikiParseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = parse_wiki(fixture("wiki-Mods.md"))

    def mod(self, name):
        mod = self.catalog.find_mod(name)
        self.assertIsNotNone(mod, name)
        return mod

    def test_named_mods(self):
        names = [m.name for m in self.catalog.mods]
        self.assertGreater(len(names), 20)
        elden = self.mod("ELDEN RING")
        self.assertTrue(elden.url64.endswith(".addon64"))
        self.assertTrue(elden.maintainer)
        self.assertEqual(elden.status, "done")

    def test_32bit_only_and_notes(self):
        alice = self.mod("Alice: Madness Returns")
        self.assertIsNone(alice.url64)
        self.assertTrue(alice.url32.endswith(".addon32"))
        self.assertIn("Notes", alice.notes)
        control = self.mod("CONTROL Resonant")
        self.assertTrue(control.nexus.startswith("https://www.nexusmods.com/"))
        self.assertTrue(control.url64.endswith("renodx-controlresonant.addon64"))

    def test_linked_name_becomes_page(self):
        hk = self.mod("Hollow Knight")
        self.assertEqual(hk.name, "Hollow Knight")
        self.assertIn("discussions", hk.page)

    def test_wip_status(self):
        self.assertEqual(self.mod("Assassin's Creed IV Black Flag").status, "wip")

    def test_generics(self):
        g = self.catalog.generics
        self.assertEqual(g["ue-extended"].url64, "https://marat569.github.io/renodx/renodx-ue-extended.addon64")
        self.assertTrue(g["unityengine"].url64.endswith("renodx-unityengine.addon64"))
        self.assertTrue(g["unityengine"].url32.endswith("renodx-unityengine.addon32"))
        self.assertTrue(g["sourceengine"].url32.endswith("renodx-sourceengine.addon32"))
        self.assertTrue(g["unrealengine"].url64.endswith("renodx-unrealengine.addon64"))
        ue_games = {e["name"]: e for e in g["ue-extended"].games}
        self.assertIn("Lies of P", ue_games)
        self.assertEqual(ue_games["Lies of P"]["status"], "wip")
        self.assertTrue(ue_games["Black Myth: Wukong"]["notes"].startswith("Engine.ini"))
        self.assertIn("Half Life 2", {e["name"] for e in g["sourceengine"].games})

    def test_related_and_deprecated_are_skipped(self):
        names = {m.name for m in self.catalog.mods}
        self.assertNotIn("CONTROL - HDR Ultrawide DLSS RT Patch", names)
        self.assertNotIn("Black Myth: Wukong", names)  # only in "Deprecated mods"

    def test_roundtrip(self):
        again = Catalog.from_dict(json.loads(json.dumps(self.catalog.to_dict())))
        self.assertEqual(len(again.mods), len(self.catalog.mods))
        self.assertEqual(again.generics["unityengine"].url32, self.catalog.generics["unityengine"].url32)

    @unittest.skipUnless(os.environ.get("RDX_FULL_WIKI"), "set RDX_FULL_WIKI=/path/to/Mods.md")
    def test_full_wiki(self):
        with open(os.environ["RDX_FULL_WIKI"], encoding="utf-8") as fh:
            catalog = parse_wiki(fh.read())
        self.assertGreater(len(catalog.mods), 250)
        downloadable = sum(1 for m in catalog.mods if m.downloadable)
        self.assertGreater(downloadable, 200)
        for key in ("ue-extended", "unityengine", "sourceengine", "unrealengine"):
            self.assertTrue(catalog.generics[key].games, key)


class MatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = parse_wiki(fixture("wiki-Mods.md"))
        cls.overrides = Overrides(json.loads(fixture("rhi-manifest.json")))
        cls.empty = Overrides()

    def match(self, name, engine="unknown", installdir="", overrides=None, choice=None):
        return match_game(name, installdir, engine, self.catalog, overrides or self.empty, choice)

    def test_exact_and_trademarks(self):
        self.assertEqual(self.match("ELDEN RING™").mod_name, "ELDEN RING")
        self.assertEqual(self.match("Batman™: Arkham Knight").mod_name, "Batman™: Arkham Knight")

    def test_does_not_confuse_sequels_and_spin_offs(self):
        self.assertEqual(self.match("ELDEN RING NIGHTREIGN").mod_name, "ELDEN RING NIGHTREIGN")
        self.assertEqual(self.match("Hades II").mod_name, "Hades II")
        self.assertEqual(self.match("Hades").mod_name, "Hades")
        self.assertEqual(self.match("Hollow Knight: Silksong").mod_name, "Hollow Knight: Silksong")
        self.assertEqual(self.match("God of War Ragnarök").mod_name, "God of War Ragnarök")
        self.assertEqual(self.match("Hades III").kind, "none")

    def test_name_variants(self):
        self.assertEqual(self.match("Resident Evil 2").mod_name, "Resident Evil 2 (Remake)")
        self.assertEqual(self.match("God of War").mod_name, "God of War (2018)")
        self.assertEqual(self.match("Tomb Raider").mod_name, "Tomb Raider (2013)")
        self.assertEqual(self.match("Borderlands 2").mod_name, "Borderlands 2 & The Pre-Sequel")

    def test_edition_suffixes(self):
        self.assertEqual(self.match("Cyberpunk 2077: Ultimate Edition").mod_name, "Cyberpunk 2077")
        self.assertEqual(
            self.match("Batman: Arkham Asylum Game of the Year Edition").mod_name, "Batman: Arkham Asylum GOTY Edition"
        )

    def test_installdir_exact(self):
        self.assertEqual(self.match("Some Localised Title", installdir="Cyberpunk 2077").mod_name, "Cyberpunk 2077")

    def test_generic_by_wiki_listing_and_engine(self):
        lies = self.match("Lies of P", engine="unreal")
        self.assertEqual((lies.kind, lies.generic_id), ("generic", "ue-extended"))
        self.assertEqual(lies.reason, "listed on the wiki")
        other = self.match("My Indie UE Game", engine="unreal")
        self.assertEqual((other.kind, other.generic_id, other.reason), ("generic", "ue-extended", "engine detected"))
        unity = self.match("Some Unity Game", engine="unity")
        self.assertEqual(unity.generic_id, "unityengine")
        self.assertTrue(unity.url32)
        self.assertEqual(self.match("Half-Life 2").generic_id, "sourceengine")
        hogwarts = self.match("Hogwarts Legacy", engine="unreal")  # only on the legacy UE list
        self.assertEqual(hogwarts.generic_id, "ue-extended")
        self.assertTrue(hogwarts.notes.startswith("Wiki notes for the legacy Unreal mod"))
        legacy = self.match("Hogwarts Legacy", engine="unreal", overrides=Overrides({"noUeExtendedGames": ["Hogwarts Legacy"]}))
        self.assertEqual(legacy.generic_id, "unrealengine")
        self.assertEqual(self.match("Unknown DX11 Game", engine="unknown").kind, "none")
        self.assertEqual(self.match("Old UE3 game", engine="unreal-legacy").kind, "none")

    def test_manual_choice(self):
        self.assertEqual(self.match("ELDEN RING", choice="none").kind, "none")
        forced = self.match("Some Game", choice="named:Cyberpunk 2077")
        self.assertTrue(forced.manual)
        self.assertEqual(forced.mod_name, "Cyberpunk 2077")
        self.assertEqual(self.match("ELDEN RING", choice="generic:unityengine").generic_id, "unityengine")
        self.assertEqual(self.match("ELDEN RING", choice="named:does not exist").mod_name, "ELDEN RING")

    def test_rhi_overrides(self):
        ov = self.overrides
        self.assertEqual(self.match("Borderlands: The Pre-Sequel", overrides=ov).mod_name, "Borderlands 2 & The Pre-Sequel")
        self.assertTrue(ov.blacklisted("3DMark"))
        self.assertTrue(ov.blacklisted("Battle.net.12345"))
        self.assertFalse(ov.blacklisted("ELDEN RING"))
        self.assertEqual(ov.get("installPathOverrides", "Baldur's Gate 3"), "bin")
        self.assertEqual(ov.get("legacyReShadeVersions", "max payne 3"), "6.4.1")
        payne = self.match("Max Payne 3", overrides=ov)
        self.assertEqual(payne.mod_name, "Max Payne 3")
        self.assertFalse(payne.downloadable)
        self.assertIn("nexusmods.com", payne.page)
        self.assertEqual(ov.bits("Assassin's Creed"), 32)


class UeExtendedSetupTests(unittest.TestCase):
    def test_parse_upgrades(self):
        from hdrdeck.renodx import parse_ue_upgrades

        self.assertEqual(parse_ue_upgrades("`B8G8R8A8_TYPELESS` `Output Ratio`"), {"Upgrade_B8G8R8A8_TYPELESS": "2"})
        self.assertEqual(
            parse_ue_upgrades("`B8G8R8A8_TYPELESS` `Output Size` `Proxy_Revert_State` `1`"),
            {"Upgrade_B8G8R8A8_TYPELESS": "1", "Proxy_Revert_State": "1"},
        )
        self.assertEqual(parse_ue_upgrades(None), {})

    def test_setup_per_method(self):
        ov = Overrides({}, json.loads(fixture("RenoDXdb-unreal.json")))
        hogwarts = ov.ue_extended_setup("Hogwarts Legacy")
        self.assertEqual((hogwarts["path"], hogwarts["settings"]), ("game", {"Set_Path": "0"}))
        self.assertEqual(hogwarts["comment"], "Native HDR must be on.")
        self.assertEqual(ov.ue_extended_setup("ABZÛ")["settings"], {"Set_Path": "1", "Upgrade_B8G8R8A8_TYPELESS": "2"})
        self.assertEqual(ov.ue_extended_setup("Lies of P")["path"], "sdr")  # "ini": Engine.ini is not edited
        self.assertIsNone(ov.ue_extended_setup("Unknown Game"))


class RhiDbTests(unittest.TestCase):
    def test_parse(self):
        catalog = parse_rhi_db(fixture("RenoDXdb.json"))
        self.assertEqual(catalog.source, "rhi-db")
        self.assertEqual(len(catalog.mods), 25)
        alice = catalog.find_mod("Alice: Madness Returns")
        self.assertIsNone(alice.url64)
        self.assertTrue(alice.url32)
        self.assertIn("ue-extended", catalog.generics)


if __name__ == "__main__":
    unittest.main()
