"""The welcome on first use and "What's new" after an update."""

import importlib
import json
import os
import re
import sys
import tempfile
import unittest

from helpers import ROOT, install_decky_stub, make_steam, write


class SplashTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = os.path.join(self.tmp.name, "settings")
        home = os.path.join(self.tmp.name, "home")
        make_steam(home)
        self.decky = install_decky_stub(home, self.settings, os.path.join(self.tmp.name, "data"))

    def start(self, version):
        self.decky.DECKY_PLUGIN_VERSION = version
        sys.path.insert(0, ROOT)
        return importlib.reload(importlib.import_module("main")).Plugin()

    async def splash(self, version):
        return (await self.start(version).get_overview())["splash"]

    async def test_first_use_then_updates(self):
        self.assertEqual(await self.splash("0.14.0-build.5"), {"kind": "welcome", "since": ""})
        # Not opened yet, and Steam restarted meanwhile (which leaves files): still the first use.
        write(os.path.join(self.settings, "news.json"), "{}")
        plugin = self.start("0.14.0-build.5")
        self.assertEqual((await plugin.get_overview())["splash"]["kind"], "welcome")
        await plugin.splash_seen()
        overview = await plugin.get_overview()
        self.assertIsNone(overview["splash"])
        self.assertNotIn("seen_version", overview["settings"])
        self.assertIsNone(await self.splash("0.14.0-build.9"))  # only another build
        self.assertEqual(await self.splash("0.15.0-build.10"), {"kind": "update", "since": "0.14.0"})
        await self.start("0.15.0-build.10").splash_seen()
        self.assertIsNone(await self.splash("0.15.0-build.10"))
        self.assertIsNone(await self.splash("0.14.0-build.9"))  # an older version again

    async def test_a_user_from_before_gets_the_news_not_the_welcome(self):
        write(os.path.join(self.settings, "installs.json"), "{}")
        self.assertEqual(await self.splash("0.14.0-build.5"), {"kind": "update", "since": "0.0.0"})

    async def test_development_version(self):
        plugin = self.start("dev")
        await plugin.splash_seen()
        self.assertIsNone((await plugin.get_overview())["splash"])

    def test_this_version_has_notes(self):
        with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as fh:
            version = json.load(fh)["version"]
        with open(os.path.join(ROOT, "src", "releaseNotes.ts"), encoding="utf-8") as fh:
            versions = re.findall(r'version: "([^"]+)"', fh.read())
        self.assertEqual(versions[0], version, "add this version to src/releaseNotes.ts")


if __name__ == "__main__":
    unittest.main()
