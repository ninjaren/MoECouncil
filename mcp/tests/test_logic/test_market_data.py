"""market_data 與 time_and_math 的邏輯測試（不連網、不用開模型）。

在 F:\\moe\\mcp 底下執行：python tests\\test_logic\\test_market_data.py
"""

import sys
import unittest
from unittest import mock
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from logic.market_data import tools, twse, yahoo          # noqa: E402
from logic.time_and_math.tools import calculate          # noqa: E402


def rows(closes, start=date(2026, 1, 1)):
    return [(start + timedelta(days=i), None, None, None, c, None) for i, c in enumerate(closes)]


class HistoryStats(unittest.TestCase):
    def test_basic(self):
        s = tools.history_stats(rows([100, 120, 90, 110]))
        self.assertAlmostEqual(s["change"], 0.10)
        self.assertEqual(s["high"][4], 120)
        self.assertEqual(s["low"][4], 90)
        self.assertAlmostEqual(s["max_drawdown"], 90 / 120 - 1)      # 從 120 跌到 90
        self.assertAlmostEqual(s["from_high"], 110 / 120 - 1)

    def test_moving_average_needs_enough_days(self):
        s = tools.history_stats(rows(list(range(1, 31))))
        self.assertAlmostEqual(s["ma20"], sum(range(11, 31)) / 20)
        self.assertIsNone(s["ma60"])


class DerivedNumbers(unittest.TestCase):
    """回本漲幅、年化報酬由工具算好（2026-12-18：Vera 把回本算成 250%，Nora 把 1 年 +45% 算成年化 81%）。"""
    def rows(self, closes, step_days):
        d0 = date(2020, 1, 1)
        return [(d0 + timedelta(days=i * step_days), None, None, None, c, None) for i, c in enumerate(closes)]

    def test_recover_after_drawdown(self):
        s = tools.history_stats(self.rows([100, 44.4, 50], 1))
        self.assertAlmostEqual(s["recover"], 1 / 0.444 - 1, places=6)     # 約 125%，不是 250%

    def test_two_year_cagr(self):
        s = tools.history_stats(self.rows([100, 144], 731))
        self.assertAlmostEqual(s["cagr"], 0.2, places=3)                   # 兩年 +44% = 每年 +20%

    def test_no_cagr_for_one_year_or_less(self):
        self.assertIsNone(tools.history_stats(self.rows([61.90, 89.95], 365))["cagr"])


class Helpers(unittest.TestCase):
    def test_roc_date(self):
        self.assertEqual(twse.roc_to_ad("1151215"), "2026-12-15")

    def test_symbols(self):
        self.assertEqual(tools._symbols("0050, 2330、aapl"), ["0050", "2330", "AAPL"])
        with self.assertRaises(ValueError):
            tools._symbols(",".join(["1"] * 11))

    def test_previous_close_skips_today(self):
        tz = timezone(timedelta(hours=8))
        meta = {"regularMarketTime": int(datetime(2026, 12, 16, 13, 30, tzinfo=tz).timestamp()), "gmtoffset": 28800}
        r = [(date(2026, 12, 14), None, None, None, 87.05, None), (date(2026, 12, 15), None, None, None, 85.0, None),
             (date(2026, 12, 16), None, None, None, 86.5, None)]
        self.assertEqual(yahoo.previous_close(meta, r), (85.0, date(2026, 12, 15)))
        self.assertEqual(yahoo.previous_close(meta, r[:2]), (85.0, date(2026, 12, 15)))   # 今天的 K 棒還沒收


class Calculator(unittest.TestCase):
    def test_math(self):
        self.assertTrue(calculate("(86.5-85)/85*100").endswith("1.764705882"))
        self.assertEqual(calculate("1000*3"), "1000*3 = 3,000")
        self.assertIn("除以零", calculate("1/0"))

    def test_rejects_code(self):
        for bad in ["__import__('os')", "open('x')", "().__class__", "9**99999"]:
            self.assertIn("算不出來", calculate(bad))


class PreviousClose(unittest.TestCase):
    """Yahoo 漏了前一天（2026-12-17 的 0050）時，要改用證交所的收盤價。"""
    meta = {"regularMarketTime": int(datetime(2026, 12, 17, 1, 30, tzinfo=timezone.utc).timestamp()), "gmtoffset": 28800}
    rows = [(date(2026, 12, 15), None, None, None, 85.0, None), (date(2026, 12, 17), None, None, None, 89.25, None)]

    def test_fill_gap_from_twse(self):
        with mock.patch.object(twse, "day_all", return_value={"0050": {"Date": "1151216", "ClosingPrice": "86.50"}}):
            self.assertEqual(tools._previous_close("0050", self.meta, self.rows), (86.5, date(2026, 12, 16)))

    def test_keep_yahoo_when_twse_older(self):
        with mock.patch.object(twse, "day_all", return_value={"0050": {"Date": "1151214", "ClosingPrice": "87.05"}}):
            self.assertEqual(tools._previous_close("0050", self.meta, self.rows), (85.0, date(2026, 12, 15)))

    def test_us_stock_untouched(self):
        with mock.patch.object(twse, "day_all", side_effect=AssertionError("美股不該查證交所")):
            self.assertEqual(tools._previous_close("AAPL", self.meta, self.rows)[0], 85.0)


class CrossCheck(unittest.TestCase):
    """第二個來源核對（2026-12-18）：一致、對不上、Yahoo 缺一天、只有一個來源。"""
    meta = {"regularMarketTime": int(datetime(2026, 12, 17, 5, 30, tzinfo=timezone.utc).timestamp()),
            "gmtoffset": 28800, "regularMarketPrice": 89.95}
    rows = [(date(2026, 12, 15), None, None, None, 85.0, None), (date(2026, 12, 16), None, None, None, 86.5, None)]

    def check(self, twse_row, code="0050", rows=None):
        with mock.patch.object(twse, "day_all", return_value={"0050": twse_row}):
            return tools._stock_check(code, self.meta, rows or self.rows)

    def test_same_previous_close(self):
        self.assertIn("一致", self.check({"Date": "1151216", "ClosingPrice": "86.50"}))

    def test_mismatch_is_flagged(self):
        text = self.check({"Date": "1151216", "ClosingPrice": "88.00"})
        self.assertIn("⚠", text)
        self.assertIn("以證交所為準", text)

    def test_same_day_after_close(self):
        self.assertIn("一致", self.check({"Date": "1151217", "ClosingPrice": "89.95"}))

    def test_yahoo_missing_a_day(self):
        text = self.check({"Date": "1151216", "ClosingPrice": "86.50"}, rows=self.rows[:1])
        self.assertIn("Yahoo 缺 12/16", text)

    def test_only_one_source(self):
        self.assertIn("只有 Yahoo 一個來源", self.check({}, code="AAPL"))
        self.assertIn("上櫃股票", self.check({}, code="6488"))

    def test_crypto_tolerates_small_gap(self):
        with mock.patch.object(yahoo, "chart", return_value=({"regularMarketPrice": 100.5}, [])):
            self.assertIn("一致", tools._yahoo_check("BTC-USD", "Yahoo", 100.0, 0.01))
        with mock.patch.object(yahoo, "chart", return_value=({"regularMarketPrice": 105.0}, [])):
            self.assertIn("⚠", tools._yahoo_check("BTC-USD", "Yahoo", 100.0, 0.01))


class TaiwanCode(unittest.TestCase):
    def test_codes_with_letter_are_taiwan(self):
        for code in ["2330", "0050", "00878", "00631L", "00632R"]:
            self.assertTrue(tools._is_tw(code), code)
        for code in ["AAPL", "A", "BRK.B", "123", "^TWII", "2330.TW"]:
            self.assertFalse(tools._is_tw(code), code)


if __name__ == "__main__":
    unittest.main()
