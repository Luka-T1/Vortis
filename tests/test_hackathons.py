import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import hackathons as hk

PAGE = {"hackathons": [
    {"id": 1, "title": "Agents Unleashed", "displayed_location": {"location": "Online"},
     "url": "https://agents.devpost.com/", "submission_period_dates": "Nov 01 - Dec 20, 2030",
     "themes": [{"name": "Machine Learning/AI"}, {"name": "Developer Tools"}],
     "prize_amount": "$<span data-currency-value>25,000</span>", "registrations_count": 900,
     "organization_name": "Anthropic", "invite_only": False},
    {"id": 2, "title": "City Hack", "displayed_location": {"location": "Austin, TX"},
     "url": "https://city.devpost.com/", "submission_period_dates": "Dec 01 - 02, 2030",
     "themes": [{"name": "Social Good"}], "prize_amount": "$<span data-currency-value>500</span>",
     "organization_name": "City", "invite_only": False},
    {"id": 3, "title": "Private", "displayed_location": {"location": "Online"}, "url": "x",
     "submission_period_dates": "", "themes": [], "invite_only": True},
]}


class RadarTest(unittest.TestCase):
    def test_deadline_formats(self):
        d = hk.devpost_deadline("Oct 30 - Dec 04, 2026")
        self.assertEqual(datetime.fromtimestamp(d, timezone.utc).date().isoformat(), "2026-12-04")
        d = hk.devpost_deadline("Nov 01 - 30, 2026")
        self.assertEqual(datetime.fromtimestamp(d, timezone.utc).date().isoformat(), "2026-11-30")
        self.assertIsNone(hk.devpost_deadline("soon"))

    def test_money(self):
        self.assertEqual(hk._money("$<span data-currency-value>25,000</span>"), 25000)
        self.assertEqual(hk._money(""), 0)

    def test_rank_prefers_fit(self):
        items = hk.from_devpost(1, fetch=lambda url: PAGE)
        self.assertEqual([h.title for h in items], ["Agents Unleashed", "City Hack"])
        prof = hk.Profile.parse(hk.DEFAULT_PROFILE)
        now = datetime(2030, 11, 20, tzinfo=timezone.utc).timestamp()
        a, b = (hk.score(h, prof, now) for h in items)
        self.assertGreater(a.score, 70)
        self.assertLess(b.score, a.score)
        self.assertIn("online", a.reasons)

    def test_scan_store_and_new_flag(self):
        with tempfile.TemporaryDirectory() as d:
            store = Path(d) / "h.json"
            src = lambda: hk.from_devpost(1, fetch=lambda url: PAGE)
            prof = hk.Profile.parse(hk.DEFAULT_PROFILE)
            ranked = hk.scan([src], prof, store)
            self.assertTrue(all(h.new for h in ranked))
            self.assertTrue(store.exists())

    def test_failing_source_is_reported(self):
        def broken():
            raise OSError("offline")
        with self.assertRaises(RuntimeError):
            hk.scan([broken], hk.Profile.parse(hk.DEFAULT_PROFILE), Path(tempfile.mkdtemp()) / "x.json")

    def test_describe(self):
        text = hk.describe([{"title": "A", "source": "Devpost", "score": 90, "deadline": time.time() + 86400,
                             "prize_usd": 1000, "reasons": ["agents"], "url": "u"}])
        self.assertIn("ocena 90", text)


if __name__ == "__main__":
    unittest.main()
