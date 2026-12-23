import unittest
from test_mm import fixture, bar
from journey_mm.breadth import calculate, common_liquidity


class TestCommonUniverse(unittest.TestCase):
    def test_price_inclusive_and_dollar_volume_strict(self):
        self.assertEqual(common_liquidity([bar(2, 400_000)], "CS"), ("eligible", 1))
        self.assertEqual(common_liquidity([bar(2, 375_000)], "CS"), ("ineligible", 1))
        self.assertEqual(common_liquidity([bar(1.99, 1_000_000)], "CS"), ("ineligible", 0))
        self.assertEqual(common_liquidity([bar(100, 10_000)], "ETF"), ("ineligible", 0))

    def test_average_dollar_volume_not_average_shares(self):
        bars = [bar(10, 100_000)] * 19 + [bar(10, 0)]
        self.assertEqual(common_liquidity(bars, "CS"), ("eligible", 20))
        bars = [bar(10, 1_000)] * 19 + [bar(10, 1_000_000)]
        self.assertEqual(common_liquidity(bars, "CS"), ("ineligible", 20))

    def test_short_new_listing_vs_gap(self):
        self.assertEqual(common_liquidity([None]*58 + [bar(10, 100_000)]*5, "CS"), ("eligible", 5))
        self.assertEqual(common_liquidity([bar(10)]*43 + [None]*15 + [bar(10)]*5, "CS"),
                         ("missing_history", 20))

    def test_new_ipo_in_universe_but_indicator_coverage_separate(self):
        days, snapshots, reference = fixture()
        reference.append(dict(ticker="IPO", type="CS"))
        for snap in snapshots[-5:]:
            snap["IPO"] = bar(2, 500_000)
        result = calculate(days, snapshots, reference, [], include_common=True)
        common = result["common_universe"]
        self.assertEqual(common["short_volume_history"], 1)
        self.assertEqual(common["universe_count"], 4)
        self.assertEqual(common["eligible"]["sma20"], 3)
        self.assertEqual(common["eligible"]["NH50"], 3)
        self.assertEqual(common["eligible"]["Up20pct5days"], 3)
        self.assertIsNone(common["scan_counts"]["NH"])
        self.assertNotIn("IPO", common["scan_tickers"]["NH20"])
        # The pre-existing Finviz baseline is identical.
        base = calculate(days, snapshots, reference, [])
        self.assertEqual({k:v for k,v in result.items() if k!="common_universe"}, base)

    def test_ambiguous_split_excludes_only_affected_symbol(self):
        days, snapshots, reference = fixture()
        events = [
            dict(ticker="UP", execution_date=days[-1], split_from=1, split_to=2),
            dict(ticker="UP", execution_date=days[-1], split_from=1, split_to=3),
        ]
        result = calculate(days, snapshots, reference, events, include_common=True)
        self.assertEqual(result["ambiguous_split_excluded"], 1)
        self.assertNotIn("UP", result["scan_tickers"]["NH20"])
        common = result["common_universe"]
        self.assertNotIn("UP", common["scan_tickers"]["NH20"])
        self.assertIn("FLAT", common["scan_tickers"]["NH20"])
        self.assertEqual(common["universe_count"], 2)

    def test_ipo_can_score_once_20_bars_available(self):
        days, snapshots, reference = fixture()
        reference.append(dict(ticker="IPO", type="CS"))
        for snap in snapshots[-20:]:
            snap["IPO"] = bar(2, 500_000)
        result = calculate(days, snapshots, reference, [], include_common=True)
        common = result["common_universe"]
        self.assertEqual(common["eligible"]["sma20"], 4)
        self.assertEqual(common["eligible"]["NH50"], 3)
        self.assertIn("IPO", common["scan_tickers"]["NH20"])
        self.assertNotIn("IPO", common["scan_tickers"]["NH50"])

if __name__ == "__main__":
    unittest.main()
