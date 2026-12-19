"""HDRDeck's own update check."""

import unittest

from helpers import FakeHttp

from hdrdeck.selfupdate import INSTALL_URL, LATEST_API, UpdateChecker, parse_version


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


if __name__ == "__main__":
    unittest.main()
