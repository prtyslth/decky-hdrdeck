import json
import os
import tempfile
import unittest

from helpers import FakeHttp, reshade_installer, write

from rdxdeck import pe
from rdxdeck.reshade import DOWNLOAD_URL, GITHUB_TAGS, RESHADE_HOME, ReShadeError, ReShadeManager, extract_installer

PAGE = '<a href="/downloads/ReShade_Setup_6.5.1_Addon.exe">x</a> <a href="/downloads/ReShade_Setup_6.6.2_Addon.exe">y</a>'


class ReShadeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = os.path.join(self.tmp.name, "cache")
        self.downloads = os.path.join(self.tmp.name, "Downloads")
        os.makedirs(self.downloads)

    def tearDown(self):
        self.tmp.cleanup()

    def manager(self, routes):
        self.http = FakeHttp(routes)
        return ReShadeManager(self.cache, self.http, [self.downloads])

    def test_extract(self):
        installer = write(os.path.join(self.tmp.name, "setup.exe"), reshade_installer())
        extract_installer(installer, os.path.join(self.tmp.name, "out"))
        self.assertTrue(pe.parse(os.path.join(self.tmp.name, "out", "ReShade64.dll")).is64)
        self.assertFalse(pe.parse(os.path.join(self.tmp.name, "out", "ReShade32.dll")).is64)
        broken = write(os.path.join(self.tmp.name, "broken.exe"), b"MZ" + b"\0" * 100)
        with self.assertRaises(ReShadeError):
            extract_installer(broken, os.path.join(self.tmp.name, "out2"))

    async def test_latest_from_website_even_with_500(self):
        mgr = self.manager({RESHADE_HOME: (500, PAGE.encode())})
        self.assertEqual(await mgr.latest(), ("6.6.2", DOWNLOAD_URL.format(version="6.6.2")))

    async def test_latest_falls_back_to_github(self):
        mgr = self.manager({GITHUB_TAGS: json.dumps([{"name": "v6.6.1"}, {"name": "v6.10.0"}, {"name": "nightly"}])})
        self.assertEqual((await mgr.latest())[0], "6.10.0")

    async def test_ensure_downloads_with_referer_and_caches(self):
        url = DOWNLOAD_URL.format(version="6.6.2")
        mgr = self.manager({RESHADE_HOME: PAGE, url: reshade_installer()})
        self.assertEqual(await mgr.ensure(), "6.6.2")
        self.assertTrue(mgr.has("6.6.2"))
        download = [h for u, h in self.http.requests if u == url][0]
        self.assertEqual(download.get("Referer"), RESHADE_HOME + "/")
        self.assertFalse(os.listdir(os.path.join(self.cache, "downloads")))  # installer cleaned up
        self.http.routes.clear()  # offline from now on
        self.assertEqual(await mgr.ensure(), "6.6.2")
        self.assertEqual(await mgr.ensure("6.6.2"), "6.6.2")

    async def test_html_instead_of_installer(self):
        url = DOWNLOAD_URL.format(version="6.6.2")
        mgr = self.manager({RESHADE_HOME: PAGE, url: b"<html>Just a moment...</html>"})
        with self.assertRaises(ReShadeError):
            await mgr.ensure()
        self.assertEqual(mgr.cached_versions(), [])

    async def test_installer_from_downloads_folder(self):
        write(os.path.join(self.downloads, "ReShade_Setup_6.4.1_Addon.exe"), reshade_installer())
        write(os.path.join(self.downloads, "ReShade_Setup_6.4.1.exe"), b"not addon")
        mgr = self.manager({})
        self.assertEqual(await mgr.ensure("6.4.1"), "6.4.1")
        self.assertEqual(await mgr.ensure(), "6.4.1")  # offline: newest cached


if __name__ == "__main__":
    unittest.main()
