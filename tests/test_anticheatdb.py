import asyncio
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from helpers import FakeHttp  # noqa: E402

from hdrdeck import anticheatdb  # noqa: E402

LIST = json.dumps([
    {"name": "A", "anticheats": ["EasyAntiCheat", "Easy Anti-Cheat"], "storeIds": {"steam": "1"}},
    {"name": "B", "anticheats": ["VAC", "FairFight"], "storeIds": {"steam": "2"}},
    {"name": "C", "anticheats": ["EA anticheat"], "storeIds": {"steam": "3"}},
    {"name": "D", "anticheats": ["nProtect GameGuard"], "storeIds": {}},
    {"name": "E", "anticheats": ["XIGNCODE3"], "storeIds": {"steam": "5"}},
])


class AntiCheatListTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_parse(self):
        games = anticheatdb.parse(LIST)
        by_id = {k: v for k, v in games.items() if k.isdigit()}
        self.assertEqual(by_id, {"1": ["Easy Anti-Cheat"], "3": ["EA Javelin Anti-Cheat"], "5": ["XIGNCODE3"]})
        self.assertEqual(games["name:d"], ["nProtect GameGuard"])  # not on Steam: only by name

    def test_refresh_caches_and_keeps_the_old_list_on_failure(self):
        http = FakeHttp({anticheatdb.LIST_URL: LIST})
        ac = anticheatdb.AntiCheatList(self.dir, http)
        self.assertTrue(asyncio.run(ac.refresh()))
        self.assertEqual(ac.names(5), ["XIGNCODE3"])
        self.assertEqual(ac.by_name("d™"), ["nProtect GameGuard"])
        self.assertFalse(asyncio.run(ac.refresh()))  # fresh: no download
        again = anticheatdb.AntiCheatList(self.dir, FakeHttp({}))
        self.assertEqual(again.names(1), ["Easy Anti-Cheat"])  # from the cache
        self.assertFalse(asyncio.run(again.refresh(force=True)))  # 404
        self.assertEqual(again.names(1), ["Easy Anti-Cheat"])
        broken = anticheatdb.AntiCheatList(self.dir, FakeHttp({anticheatdb.LIST_URL: "[]"}))
        self.assertFalse(asyncio.run(broken.refresh(force=True)))  # an empty list is not taken
        self.assertEqual(broken.names(3), ["EA Javelin Anti-Cheat"])


if __name__ == "__main__":
    unittest.main()
