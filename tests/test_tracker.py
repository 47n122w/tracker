"""Automated tests for Tracker stats logic and Flask API."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from backend import db, stats
from backend.app import create_app


class StatsUnitTests(unittest.TestCase):
    def test_valid_increment_decimal_and_negative(self):
        self.assertTrue(stats.is_valid_increment(1500, 500))
        self.assertTrue(stats.is_valid_increment(-500, 500))
        self.assertTrue(stats.is_valid_increment(1.5, 0.5))
        self.assertTrue(stats.is_valid_increment(-0.5, 0.5))
        self.assertTrue(stats.is_valid_increment("0.3", 0.1))
        self.assertFalse(stats.is_valid_increment(1200, 500))
        self.assertFalse(stats.is_valid_increment(0.7, 0.5))
        self.assertFalse(stats.is_valid_increment("abc", 1))
        self.assertFalse(stats.is_valid_increment(True, 1))

    def test_status_color_positive(self):
        self.assertEqual(stats.status_color(6000, 6000, "positive"), "green")
        self.assertEqual(stats.status_color(7500, 6000, "positive"), "green")
        self.assertEqual(stats.status_color(4800, 6000, "positive"), "yellow")
        self.assertEqual(stats.status_color(4799, 6000, "positive"), "red")

    def test_status_color_negative(self):
        self.assertEqual(stats.status_color(1800, 2000, "negative"), "green")
        self.assertEqual(stats.status_color(2000, 2000, "negative"), "green")
        self.assertEqual(stats.status_color(2400, 2000, "negative"), "yellow")
        self.assertEqual(stats.status_color(2401, 2000, "negative"), "red")

    def test_recommendation_clamping_and_today_progress(self):
        pos_habit = {
            "habit_type": "positive",
            "target_value": 100,
            "min_recommendation": 40,
            "max_recommendation": 150,
        }
        # Weekly target = 700. Past 6 days = 600 => raw needed = 100 (within [40, 150]).
        rec = stats.compute_recommendation(pos_habit, past_6_total=600, today_total=30)
        self.assertEqual(rec["weekly_target"], 700)
        self.assertEqual(rec["recommended_today"], 100)
        self.assertEqual(rec["remaining_today"], 70)
        self.assertEqual(rec["rolling_7_day_total"], 630)

        # Far behind: past 6 days = 100 => raw needed = 600 => clamped to max 150.
        rec_behind = stats.compute_recommendation(pos_habit, past_6_total=100, today_total=50)
        self.assertEqual(rec_behind["recommended_today"], 150)
        self.assertEqual(rec_behind["remaining_today"], 100)

        # Far ahead: past 6 days = 700 => raw needed = 0 => clamped to min 40.
        # Logged 40 today => remaining today = 0.
        rec_ahead = stats.compute_recommendation(pos_habit, past_6_total=700, today_total=40)
        self.assertEqual(rec_ahead["recommended_today"], 40)
        self.assertEqual(rec_ahead["remaining_today"], 0)

        # Negative habit locks min to 0.
        neg_habit = {
            "habit_type": "negative",
            "target_value": 2000,
            "min_recommendation": 500,  # ignored for negative
            "max_recommendation": 2500,
        }
        rec_neg = stats.compute_recommendation(neg_habit, past_6_total=14500, today_total=0)
        self.assertEqual(rec_neg["recommended_today"], 0)
        self.assertEqual(rec_neg["remaining_today"], 0)

    def test_resolve_targets_history(self):
        dates = [date(2026, 1, 1), date(2026, 1, 5), date(2026, 1, 10), date(2026, 1, 15)]
        history = [
            ("2026-01-05", 5000.0, 1),
            ("2026-01-10", 6000.0, 2),
            ("2026-01-10", 6500.0, 3),  # same-day update wins
        ]
        resolved = stats.resolve_targets_for_dates(dates, history, 4000.0)
        self.assertEqual(resolved, [5000.0, 5000.0, 6500.0, 6500.0])


class ApiIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test.db"
        self.app = create_app(self.db_path, url_prefix="/tracker")
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_full_habit_lifecycle_and_history(self):
        # Health & static index served under /tracker/
        res = self.client.get("/tracker/api/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.get("/tracker/").status_code, 200)

        # Create a decimal-step habit (like points_taken)
        create_res = self.client.post(
            "/tracker/api/habits",
            json={
                "name": "Points Taken",
                "habit_type": "negative",
                "unit": "points",
                "target_value": 2,
                "increment": 0.5,
                "min_recommendation": 99,  # should be forced to 0
                "max_recommendation": 4,
            },
        )
        self.assertEqual(create_res.status_code, 201)
        habit = create_res.get_json()["habit"]
        self.assertEqual(habit["min_recommendation"], 0.0)
        hid = habit["id"]

        # Reject invalid increment
        today = date.today().isoformat()
        bad_res = self.client.post(
            "/tracker/api/entries",
            json={"date": today, "entries": [{"habit_id": hid, "value": 0.3}]},
        )
        self.assertEqual(bad_res.status_code, 400)

        # Accept valid decimal entry and negative undo
        ok_res = self.client.post(
            "/tracker/api/entries",
            json={"date": today, "entries": [{"habit_id": hid, "value": 1.5}]},
        )
        self.assertEqual(ok_res.status_code, 201)
        undo_res = self.client.post(
            "/tracker/api/entries",
            json={"date": today, "entries": [{"habit_id": hid, "value": -0.5}]},
        )
        self.assertEqual(undo_res.status_code, 201)

        # Check dashboard math & 8-day grid length
        dash = self.client.get(f"/tracker/api/dashboard?date={today}").get_json()
        self.assertEqual(len(dash["grid_dates"]), 8)
        h_dash = dash["habits"][0]
        self.assertEqual(h_dash["today_total"], 1.0)
        self.assertEqual(len(h_dash["last_8_days"]), 8)
        self.assertEqual(h_dash["last_8_days"][-1]["status"], "green")

        # Update target value and confirm history row was recorded
        upd_res = self.client.put(f"/tracker/api/habits/{hid}", json={"target_value": 3})
        self.assertEqual(upd_res.status_code, 200)
        conn = db.connect(self.db_path)
        try:
            hist_rows = db.get_target_history(conn, hid)
        finally:
            conn.close()
        self.assertEqual(len(hist_rows), 2)
        self.assertEqual(hist_rows[-1][1], 3.0)

        # 6-month history endpoint
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        hist_api = self.client.get(f"/tracker/api/history?months=6&date={today}").get_json()
        points = hist_api["habits"][0]["points"]
        self.assertGreater(len(points), 170)
        self.assertEqual(points[-1]["value"], 1.0)
        self.assertEqual(points[-2]["date"], yesterday)

        # Archive hides from dashboard; restore brings it back with data intact
        self.assertEqual(self.client.post(f"/tracker/api/habits/{hid}/archive").status_code, 200)
        dash_after_archive = self.client.get(f"/tracker/api/dashboard?date={today}").get_json()
        self.assertEqual(len(dash_after_archive["habits"]), 0)

        self.assertEqual(self.client.post(f"/tracker/api/habits/{hid}/restore").status_code, 200)
        dash_after_restore = self.client.get(f"/tracker/api/dashboard?date={today}").get_json()
        self.assertEqual(len(dash_after_restore["habits"]), 1)
        self.assertEqual(dash_after_restore["habits"][0]["today_total"], 1.0)


if __name__ == "__main__":
    unittest.main()
