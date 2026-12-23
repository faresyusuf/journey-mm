from datetime import date, timedelta
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from journey_mm.data import DataError, Massive, read_json, save_json, validate_daily
from journey_mm.breadth import calculate, adjust_history


def bar(price, volume=1_000_000):
    return (price, price, price, price, volume)


def fixture(n=63):
    days = [str(date(2025, 1, 1) + timedelta(days=i)) for i in range(n)]
    snapshots = [dict(UP=bar(10), DOWN=bar(10), FLAT=bar(10), ETF=bar(10),
                      CHEAP=bar(1), ILLIQ=bar(10, 30_000)) for _ in days]
    snapshots[-1].update(UP=bar(12), DOWN=bar(9), ETF=bar(12))
    reference = [dict(ticker=s, type="ETF" if s == "ETF" else "CS") for s in snapshots[-1]]
    return days, snapshots, reference


class TestBreadth(unittest.TestCase):
    def test_filters_and_ties(self):
        days, snapshots, reference = fixture()
        result = calculate(days, snapshots, reference, [])
        self.assertEqual(result["breadth"]["Sector2_market"], dict(above=2, below=1, equal=1, above_pct=200/3))
        self.assertEqual(result["scan_tickers"]["Up20pct5days"], ["UP"])
        self.assertEqual(result["scan_tickers"]["NH20"], ["FLAT", "UP"])
        self.assertEqual(result["scan_tickers"]["NL20"], ["DOWN", "FLAT"])
        self.assertIsNone(result["scan_counts"]["NH"])

    def test_full_year_scan(self):
        days, snapshots, reference = fixture(252)
        result = calculate(days, snapshots, reference, [])
        self.assertEqual(result["scan_tickers"]["NH"], ["FLAT", "UP"])

    def test_missing_market_day_is_rejected(self):
        days, snapshots, reference = fixture()
        snapshots[18] = {"FLAT": bar(10)}
        with self.assertRaisesRegex(DataError, "coverage below"):
            calculate(days, snapshots, reference, [])

    def test_missing_ticker_history_not_forward_filled(self):
        days, snapshots, reference = fixture()
        del snapshots[-10]["UP"]
        result = calculate(days, snapshots, reference, [])
        self.assertNotIn("UP", result["scan_tickers"]["NH20"])
        self.assertEqual(result["missing_63_session_history"], 1)

    def test_missing_reference_is_rejected(self):
        days, snapshots, reference = fixture()
        with self.assertRaisesRegex(DataError, "Reference coverage"):
            calculate(days, snapshots, reference[:2], [])

    def test_split_normalization_no_false_move(self):
        days, snapshots, reference = fixture()
        snapshots[-1]["UP"] = bar(5, 2_000_000)
        split = dict(ticker="UP", execution_date=days[-1], split_from=1, split_to=2)
        result = calculate(days, snapshots, reference, [split])
        self.assertNotIn("UP", result["scan_tickers"]["Up20pct5days"])
        self.assertEqual(result["breadth"]["Sector2_market"]["equal"], 2)
        history = adjust_history(days[-2:], [bar(10), bar(5, 2_000_000)], [(days[-1], 2)])
        self.assertEqual(history, [bar(5, 2_000_000), bar(5, 2_000_000)])

    def test_reverse_and_multiple_splits(self):
        days = ["2026-01-01", "2026-01-02", "2026-01-03"]
        bars = [bar(10, 1_000_000), bar(5, 2_000_000), bar(50, 200_000)]
        self.assertEqual(adjust_history(days, bars, [(days[1], 2), (days[2], .1)]),
                         [bar(50, 200_000)] * 3)

    def test_no_current_day_volume_filter_for_20pct(self):
        days, snapshots, reference = fixture()
        snapshots[-1]["UP"] = bar(12, 100_000)
        result = calculate(days, snapshots, reference, [])
        self.assertIn("UP", result["scan_tickers"]["Up20pct5days"])
        self.assertNotIn("UP", result["scan_tickers"]["NH20"])


class TestData(unittest.TestCase):
    def payload(self):
        return dict(status="OK", adjusted=False, resultsCount=1,
                    results=[dict(T="FAKE", o=10, h=11, l=9, c=10, v=100)])

    def test_valid_and_bad_response(self):
        self.assertEqual(validate_daily(self.payload(), min_rows=1)["FAKE"], (10, 11, 9, 10, 100))
        for key, value in [("status", "ERROR"), ("adjusted", True), ("resultsCount", 2), ("results", [])]:
            payload = self.payload()
            payload[key] = value
            with self.assertRaises(DataError):
                validate_daily(payload, min_rows=1)

    def test_duplicate_ticker(self):
        payload = self.payload()
        payload["results"] *= 2
        payload["resultsCount"] = 2
        with self.assertRaisesRegex(DataError, "duplicate"):
            validate_daily(payload, min_rows=1)

    def test_private_atomic_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private" / "a.json.gz"
            save_json(path, self.payload())
            self.assertEqual(read_json(path), self.payload())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_pagination(self):
        api = Massive("fake")
        with patch.object(api, "get", side_effect=[
            dict(results=[1], count=1, next_url="https://api.massive.com/next"),
            dict(results=[2], count=1),
        ]) as getter:
            self.assertEqual(api.pages("/example", date="2026-01-01"), [1, 2])
            self.assertEqual(getter.call_count, 2)

    def test_reject_pagination_external_host_before_network(self):
        api = Massive("fake")
        with self.assertRaisesRegex(DataError, "host"):
            api.get("https://example.com")


class TestSessionIdentity(unittest.TestCase):
    def test_validate_requested_date(self):
        payload = TestData().payload()
        from datetime import datetime, timezone
        payload["results"][0]["t"] = int(datetime(2026, 12, 21, 21, tzinfo=timezone.utc).timestamp() * 1000)
        validate_daily(payload, min_rows=1, day="2026-12-21")
        with self.assertRaisesRegex(DataError, "session mismatch"):
            validate_daily(payload, min_rows=1, day="2026-12-22")

    def test_evening_before_timestamp_maps_to_trade_date(self):
        payload = TestData().payload()
        from datetime import datetime, timezone
        payload["results"][0]["t"] = int(datetime(2026, 12, 22, 2, tzinfo=timezone.utc).timestamp() * 1000)
        validate_daily(payload, min_rows=1, day="2026-12-22")

if __name__ == "__main__":
    unittest.main()
