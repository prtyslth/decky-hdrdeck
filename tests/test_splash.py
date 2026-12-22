"""Welcome and "What's new" only open from the Settings page."""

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

    async def test_nothing_is_due_and_the_old_setting_goes(self):
        write(os.path.join(self.settings, "settings.json"), json.dumps({"seen_version": "0.14.0"}))
        sys.path.insert(0, ROOT)
        plugin = importlib.reload(importlib.import_module("main")).Plugin()
        self.assertNotIn("seen_version", plugin.settings)
        self.assertNotIn("splash", await plugin.get_overview())

    def test_this_version_has_notes(self):
        with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as fh:
            version = json.load(fh)["version"]
        with open(os.path.join(ROOT, "src", "releaseNotes.ts"), encoding="utf-8") as fh:
            versions = re.findall(r'version: "([^"]+)"', fh.read())
        self.assertEqual(versions[0], version, "add this version to src/releaseNotes.ts")


if __name__ == "__main__":
    unittest.main()
