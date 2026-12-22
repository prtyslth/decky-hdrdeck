"""HDRDeck's own update check."""

import json
import os
import unittest

from helpers import ROOT, FakeHttp

from hdrdeck.selfupdate import INSTALL_URL, LATEST_API, UpdateChecker, package, parse_version


class SelfUpdateTests(unittest.IsolatedAsyncioTestCase):
    def test_parse_version(self):
        self.assertEqual(parse_version("v0.4.0-build.5"), (0, 4, 0, 5))
        self.assertEqual(parse_version("0.4.0"), (0, 4, 0, 0))
        self.assertIsNone(parse_version("dev"))
        self.assertGreater(parse_version("0.4.0-build.12"), parse_version("0.4.0-build.9"))  # numeric, not text

    async def test_newer_release(self):
        checker = UpdateChecker(FakeHttp({LATEST_API: '{"tag_name": "v0.4.0-build.7"}'}), "0.4.0-build.5")
        res = await checker.check()
        self.assertEqual((res["latest"], res["update_available"], res["install_url"]), ("0.4.0-build.7", True, INSTALL_URL))
        self.assertIs(checker.cached(), res)

    async def test_same_or_unknown_version(self):
        for current in ("0.4.0-build.7", "dev"):
            res = await UpdateChecker(FakeHttp({LATEST_API: '{"tag_name": "v0.4.0-build.7"}'}), current).check()
            self.assertFalse(res["update_available"], current)

    async def test_offline_keeps_last_answer(self):
        http = FakeHttp({LATEST_API: '{"tag_name": "v0.5.0-build.1"}'})
        checker = UpdateChecker(http, "0.4.0-build.5")
        await checker.check()
        http.routes.clear()
        res = await checker.check(force=True)
        self.assertEqual(res["latest"], "0.5.0-build.1")
        self.assertTrue(res["error"])


class PackageTests(unittest.IsolatedAsyncioTestCase):
    """What Decky's installer gets. It removes the old plugin before it checks the hash."""

    URL = "https://github.com/prtyslth/decky-hdrdeck/releases/download/v0.5.0-build.9/decky-hdrdeck.zip"

    def release(self, **changes):
        asset = {"name": "decky-hdrdeck.zip", "browser_download_url": self.URL, "digest": "sha256:" + "0a" * 32}
        asset.update(changes)
        return {"tag_name": "v0.5.0-build.9", "assets": [{"name": "source.zip", "digest": "sha256:" + "1" * 64}, asset]}

    def test_url_and_bare_hash_of_the_plugin_zip(self):
        self.assertEqual(package(self.release()), {"url": self.URL, "sha256": "0a" * 32})

    def test_nothing_without_a_known_hash_or_from_elsewhere(self):
        for changes in ({"digest": None}, {"digest": "md5:00"}, {"name": "other.zip"}, {"browser_download_url": INSTALL_URL},
                        {"browser_download_url": "https://example.com/decky-hdrdeck.zip"}):
            self.assertIsNone(package(self.release(**changes)), changes)
        self.assertIsNone(package({"tag_name": "v1.0.0"}))

    async def test_version_and_package_stay_together_when_offline(self):
        http = FakeHttp({LATEST_API: json.dumps(self.release())})
        checker = UpdateChecker(http, "0.4.0-build.5")
        first = await checker.check()
        http.routes.clear()
        again = await checker.check(force=True)
        self.assertEqual((again["latest"], again["package"]), (first["latest"], first["package"]))
        self.assertEqual(again["package"]["url"], self.URL)

    def test_the_frontend_uses_the_installed_plugins_name(self):
        # Decky finds the plugin to replace by this name.
        with open(os.path.join(ROOT, "plugin.json"), encoding="utf-8") as fh:
            name = json.load(fh)["name"]
        with open(os.path.join(ROOT, "src", "store.ts"), encoding="utf-8") as fh:
            self.assertIn(f'export const TITLE = "{name}";', fh.read())


if __name__ == "__main__":
    unittest.main()
