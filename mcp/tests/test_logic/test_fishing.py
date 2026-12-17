"""fishing_conditions 的邏輯測試（不連網、不用開模型）。

在 F:\\moe\\mcp 底下執行：python tests\\test_logic\\test_fishing.py
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from logic.fishing_conditions import knowledge, places, scoring, tools   # noqa: E402

# 釣點和釣魚知識不放上 GitHub（2026-12-18 決定）：沒有這些檔時，要用到真資料的測試就跳過
HAS_SPOTS = places.SPOTS_CSV.is_file()
HAS_KNOWLEDGE = any(knowledge.KNOWLEDGE_DIR.glob("*.txt"))
NO_SPOTS = "沒有釣點資料 data\\spots.csv（不放上 GitHub）"
NO_KNOWLEDGE = "沒有釣魚知識 data\\knowledge\\（不放上 GitHub）"


def hour(t, wave=0.5, period=5.0, wind=3.0, pressure=1013.0):
    return {"time": t, "wave_height": wave, "wave_period": period, "wave_direction": 45, "swell_height": None,
            "sst": 24.0, "pressure": pressure, "wind_ms": wind, "wind_dir": 45, "gust_ms": wind + 2, "temp": 20.0}


@unittest.skipUnless(HAS_SPOTS, NO_SPOTS)
class Places(unittest.TestCase):
    def test_exact_name(self):
        p, _ = places.find("富基漁港")
        self.assertEqual(p["name"], "富基漁港")

    def test_city_name_prefers_coast(self):
        p, _ = places.find("基隆")                    # 不能變成「基隆河」
        self.assertEqual(p["spot_env"], "sea")

    def test_lake_stays_freshwater(self):
        p, _ = places.find("日月潭")
        self.assertEqual(p["spot_env"], "freshwater")

    def test_unknown_place(self):
        with mock.patch.object(places, "get_json", return_value={}):
            self.assertEqual(places.find("不存在的地方XYZ"), (None, []))


class Scoring(unittest.TestCase):
    def test_calm_beats_rough(self):
        calm = scoring.score_hours([hour("2026-12-17T08:00")])[0]
        rough = scoring.score_hours([hour("2026-12-17T08:00", wave=2.5, period=8, wind=12)])[0]
        self.assertGreater(calm["score"], rough["score"])
        self.assertEqual(rough["grade"], "D")

    def test_missing_data(self):
        h = {**hour("2026-12-17T08:00"), "wave_height": None, "wave_period": None, "wind_ms": None}
        self.assertIsNone(scoring.score_hours([h])[0]["score"])


@unittest.skipUnless(HAS_KNOWLEDGE, NO_KNOWLEDGE)
class Knowledge(unittest.TestCase):
    def test_finds_float_signals(self):
        hits = knowledge.search("浮標一直沉下去")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["file"], "signal_reading.txt")

    def test_no_match(self):
        self.assertEqual(knowledge.search("量子力學 黑洞"), [])


class SplitLong(unittest.TestCase):
    """段落太長時的切法：照空行、再照句子，不切在句子中間（2026-12-17）。"""

    def test_short_text_untouched(self):
        self.assertEqual(knowledge.split_long("短短一段。", 10), ["短短一段。"])

    def test_cuts_at_sentence_end(self):
        text = "第一句話。" * 4 + "第二段開頭！" * 3
        for chunk in knowledge.split_long(text, 12):
            self.assertLessEqual(len(chunk), 12)
            self.assertTrue(chunk.endswith(("。", "！")), chunk)

    def test_paragraphs_stay_whole(self):
        text = "- 項目一\n- 項目二\n\n" + "另一段。" * 5
        self.assertEqual(knowledge.split_long(text, 20)[0], "- 項目一\n- 項目二")

    def test_separator_not_its_own_chunk(self):
        self.assertEqual(knowledge.split_long("內容" * 5 + "。\n\n---", 12), ["內容" * 5 + "。"])

    def test_very_long_sentence_still_fits(self):
        self.assertTrue(all(len(c) <= 10 for c in knowledge.split_long("長" * 35, 10)))

    def test_real_files_keep_every_word(self):
        """31 份知識檔切完：每段不超過上限，接起來的字（不算空白）跟原文一樣。"""
        for path in sorted(knowledge.KNOWLEDGE_DIR.glob("*.txt")):
            chunks = [s for s in knowledge.sections() if s["file"] == path.name]
            self.assertTrue(all(len(s["text"]) <= knowledge.MAX_SECTION for s in chunks), path.name)
            body = "".join(l for l in path.read_text(encoding="utf-8").splitlines()
                           if not l.startswith(("# ", "## ", "### ")) and l.strip() != "---")
            text = "".join(l for s in chunks for l in s["text"].splitlines() if l.strip() != "---")
            self.assertEqual("".join(text.split()), "".join(body.split()), path.name)


@unittest.skipUnless(HAS_SPOTS, NO_SPOTS)
class SeaTool(unittest.TestCase):
    def test_report_has_grade_and_source(self):
        fake = [hour(f"2099-01-01T{h:02d}:00") for h in range(24)]
        with mock.patch.object(tools.open_meteo, "hourly", return_value=fake):
            text = tools.get_sea_conditions("富基漁港", days=1)
        self.assertIn("2099-01-01", text)
        self.assertIn("來源：Open-Meteo", text)
        self.assertIn("不代表安全", text)

    def test_freshwater_skips_waves(self):
        fake = [{**hour(f"2099-01-01T{h:02d}:00"), "wave_height": None, "wave_period": None} for h in range(24)]
        with mock.patch.object(tools.open_meteo, "hourly", return_value=fake):
            text = tools.get_sea_conditions("日月潭", days=1)
        self.assertIn("沒有海浪預報", text)


class MissingData(unittest.TestCase):
    """別人從 GitHub 下載後沒有釣點和知識檔：不能當掉，要照實說（2026-12-18）。"""
    def setUp(self):
        missing = Path(__file__).parent / "不存在的資料夾"
        self.patches = [mock.patch.object(places, "SPOTS_CSV", missing / "spots.csv"),
                        mock.patch.object(knowledge, "KNOWLEDGE_DIR", missing)]
        for p in self.patches:
            p.start()
        places.spots.cache_clear()
        knowledge.sections.cache_clear()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        places.spots.cache_clear()
        knowledge.sections.cache_clear()

    def test_no_spots_falls_back_to_geocoding(self):
        self.assertEqual(places.spots(), [])
        with mock.patch.object(places, "get_json", return_value={}):
            self.assertEqual(places.find("富基漁港"), (None, []))

    def test_no_knowledge_says_so(self):
        text = tools.search_fishing_knowledge("浮標一直沉下去")
        self.assertIn("沒有釣魚知識資料", text)
        self.assertIn("web_search", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
