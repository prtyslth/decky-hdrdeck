import os
import tempfile
import unittest

from hdrdeck.news import News, mod_update


def game(appid, kind="none", installed=False):
    return {"appid": appid, "name": f"Game {appid}", "mod_kind": kind, "installed": installed, "mod_title": "Mod"}


class NewsTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "news.json")
        self.news = News(self.path)

    def ids(self, games, ok=True):
        return [g["appid"] for g in self.news.new_mods(games, ok)]

    def test_first_look_is_no_news(self):
        self.assertEqual(self.ids([game(1, "named"), game(2)]), [])
        self.assertEqual(self.ids([game(1, "named"), game(2, "named")]), [2])
        self.assertEqual(self.ids([game(1, "named"), game(2, "named")]), [2])  # stays listed
        self.assertEqual(self.ids([game(2, "named", installed=True)]), [])
        self.assertEqual(self.ids([game(2, "named")]), [])  # not again after an uninstall

    def test_failed_mod_list_records_nothing(self):
        self.ids([game(1, "named")])
        self.assertEqual(self.ids([game(1)], ok=False), [])
        self.assertEqual(self.ids([game(1, "named")]), [])

    def test_sd_card_out_and_clear(self):
        self.ids([game(1), game(2)])
        self.assertEqual(self.ids([game(1)]), [])
        self.assertEqual(self.ids([game(1), game(2, "luma")]), [2])
        self.news.clear_new([game(1), game(2, "luma")])
        self.assertEqual(self.ids([game(1), game(2, "luma")]), [])
        self.assertEqual(self.ids([game(1, "named"), game(2, "luma")]), [1])

    def test_mod_update_goes_by_size(self):
        self.assertFalse(mod_update({"etag": '"a"', "size": "5"}, {"etag": '"b"', "length": "5"}))  # only re-deployed
        self.assertTrue(mod_update({"etag": '"a"', "size": "5"}, {"etag": '"b"', "length": "6"}))
        self.assertFalse(mod_update({"etag": 'W/"a"', "size": "5"}, {"etag": '"a"', "length": "6"}))
        self.assertFalse(mod_update({"size": "5"}, {"etag": '"b"'}))
        self.assertFalse(mod_update({}, {"length": "6"}))
        self.assertFalse(mod_update({"size": "5"}, None))

    def test_announced_once(self):
        new, updates = [{"appid": 1}], [{"appid": 2, "length": "6"}]
        broken = [{"appid": 3, "issues": ["Missing: dxgi.dll."]}]
        first = self.news.unannounced(new, updates, broken)
        self.assertEqual([len(v) for v in first.values()], [1, 1, 1])
        self.news.save()
        again = News(self.path).unannounced(new, updates, broken)
        self.assertEqual([len(v) for v in again.values()], [0, 0, 0])
        self.assertEqual(len(self.news.unannounced(new, [{"appid": 2, "length": "7"}], [])["mod_updates"]), 1)
        self.assertEqual(len(self.news.unannounced(new, [], broken)["broken"]), 1)  # fixed, then broken again


if __name__ == "__main__":
    unittest.main()
