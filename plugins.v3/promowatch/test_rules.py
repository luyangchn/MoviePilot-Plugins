"""PromoWatch 纯规则单测（stdlib unittest，可在 MP 外运行）。"""

import unittest

import rules


class TestIds(unittest.TestCase):
    def test_page_id(self):
        self.assertEqual(rules.page_id("https://kp.m-team.cc/detail/1307868"), "1307868")
        self.assertEqual(rules.page_id("https://ourbits.club/details.php?id=315745&hit=1"), "315745")
        self.assertEqual(rules.page_id("https://x/1"), "")


class TestQuery(unittest.TestCase):
    def test_english(self):
        self.assertEqual(
            rules.film_query("Kill Bill The Whole Bloody Affair 2004 2160p UHD Blu-ray"),
            "Kill Bill The Whole",
        )
        self.assertEqual(
            rules.film_query("The Shawshank Redemption 1994 EUR BluRay Remux"),
            "Shawshank Redemption",
        )

    def test_chinese(self):
        self.assertEqual(rules.film_query("泰坦尼克号 Titanic 1997 2160p"), "泰坦尼克号")


class TestReleaseKey(unittest.TestCase):
    def test_same_release_dot_space(self):
        a = rules.release_key("Dunkirk.2017.2160p.UHD.BluRay.REMUX.HEVC.DTS-HD.MA.5.1-WiLDCAT")
        b = rules.release_key("Dunkirk 2017 2160p UHD BluRay REMUX HEVC DTS-HD MA5.1-WiLDCAT")
        self.assertEqual(a, b)

    def test_different_resolution(self):
        a = rules.release_key("Flipped 2010 2160p WEB-DL H.265-CSWEB")
        b = rules.release_key("Flipped 2010 1080p WEB-DL H.264-CSWEB")
        self.assertNotEqual(a, b)


class TestDecide(unittest.TestCase):
    def test_done(self):
        self.assertEqual(rules.decide(True, True, 1.0, "pausedUP"), "done")

    def test_resume(self):
        self.assertEqual(rules.decide(True, True, 0.4, "pausedDL"), "resume")
        self.assertEqual(rules.decide(True, True, 0.4, "stoppedDL"), "resume")

    def test_keep(self):
        self.assertEqual(rules.decide(True, True, 0.4, "downloading"), "keep")

    def test_pause(self):
        self.assertEqual(rules.decide(False, True, 0.4, "downloading"), "pause")

    def test_download(self):
        self.assertEqual(rules.decide(True, False, None, ""), "download")

    def test_wait(self):
        self.assertEqual(rules.decide(False, False, None, ""), "wait")


class TestBestCandidate(unittest.TestCase):
    class T:
        def __init__(self, title, seeds):
            self.title = title
            self.seeders = seeds

    def test_prefers_4k_remux(self):
        items = [
            self.T("Dunkirk 2017 1080p BluRay REMUX", 100),
            self.T("Dunkirk 2017 2160p UHD BluRay REMUX DV", 5),
            self.T("Dunkirk 2017 2160p WEB-DL", 50),
            self.T("Dunkirk 2017 720p WEB-DL", 200),
        ]
        self.assertIn("2160p UHD BluRay REMUX", rules.best_candidate(items).title)

    def test_ignores_low_seed_and_low_res(self):
        items = [self.T("Dunkirk 2017 2160p REMUX", 0), self.T("Dunkirk 2017 720p", 10)]
        self.assertIsNone(rules.best_candidate(items))


if __name__ == "__main__":
    unittest.main()
