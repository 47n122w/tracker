"""Tests for scripts/export_pubpoints.py and import/export round-trip fidelity."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from backend import db
from scripts import export_pubpoints, import_pubpoints

ROOT_DIR = Path(__file__).resolve().parent.parent
LEGACY_SCHEMA = ROOT_DIR / "doc" / "pubpoints.schema"
TRACKER_SCHEMA = ROOT_DIR / "schema" / "tracker.sql"


def _epoch(year: int, month: int, day: int, hour: int = 12) -> int:
    return int(datetime(year, month, day, hour, 0, 0).timestamp())


class ExporterTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.src_legacy = Path(self.tmpdir.name) / "pubpoints_in.db"
        self.tracker_db = Path(self.tmpdir.name) / "tracker.db"
        self.dst_legacy = Path(self.tmpdir.name) / "pubpoints_out.db"

        src = sqlite3.connect(self.src_legacy)
        src.executescript(LEGACY_SCHEMA.read_text(encoding="utf-8"))
        src.commit()
        src.close()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_round_trip_and_custom_habits_skipped(self):
        # Seed legacy DB
        src = sqlite3.connect(self.src_legacy)
        src.executemany(
            """
            INSERT INTO config (update_time, target_points_per_week, walk, exercise, read, language)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (_epoch(2025, 1, 1), 14, 5000, 12, 60, 60),
                (_epoch(2025, 6, 1), 21, 6000, 15, 60, 45),
            ],
        )
        src.executemany(
            """
            INSERT INTO transactions (update_time, operation, walk, exercise, read, language, points_taken)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (_epoch(2025, 1, 2, 9), "add", 3000, 15, 30, 0, 0),
                (_epoch(2025, 1, 2, 18), "add", 3500, 0, 30, 45, 0),
                (_epoch(2025, 1, 3, 20), "take", 0, 0, 0, 0, 1.5),
            ],
        )
        src.commit()
        src.close()

        # Import into tracker.db
        import_pubpoints.import_into_tracker(self.src_legacy, self.tracker_db)

        # Add a new Tracker entry and a custom non-legacy habit
        conn = db.connect(self.tracker_db)
        try:
            walk = [h for h in db.list_habits(conn) if h["slug"] == "walk"][0]
            pts = [h for h in db.list_habits(conn) if h["slug"] == "points_taken"][0]
            db.add_entries(conn, "2025-01-04", [{"habit_id": walk["id"], "value": 7000}])
            db.add_entries(conn, "2025-01-04", [{"habit_id": pts["id"], "value": 0.5}])

            custom = db.create_habit(
                conn,
                {
                    "name": "Hydration",
                    "habit_type": "positive",
                    "unit": "cups",
                    "target_value": 8,
                    "increment": 1,
                    "min_recommendation": 4,
                    "max_recommendation": 12,
                },
                "2025-01-04",
            )
            db.add_entries(conn, "2025-01-04", [{"habit_id": custom["id"], "value": 6}])
        finally:
            conn.close()

        # Dry run must not create target DB
        dry = export_pubpoints.export_to_pubpoints(
            self.tracker_db, self.dst_legacy, dry_run=True
        )
        self.assertFalse(self.dst_legacy.exists())
        self.assertEqual(dry["skipped_habits"], ["hydration (Hydration)"])
        self.assertEqual(dry["config_rows"], 2)

        # Actual export
        summary = export_pubpoints.export_to_pubpoints(self.tracker_db, self.dst_legacy)
        self.assertTrue(self.dst_legacy.exists())
        self.assertEqual(summary["earliest_date"], "2025-01-02")
        self.assertEqual(summary["latest_date"], "2025-01-04")
        self.assertEqual(summary["skipped_habits"], ["hydration (Hydration)"])

        # Verify exported legacy views match expected daily sums
        out = sqlite3.connect(self.dst_legacy)
        try:
            daily = out.execute(
                "SELECT add_date, walk, exercise, read, language, points_taken "
                "FROM view_sum_by_day ORDER BY add_date"
            ).fetchall()
            self.assertEqual(
                daily,
                [
                    ("2025-01-02", 6500, 15, 60, 45, 0.0),
                    ("2025-01-03", 0, 0, 0, 0, 1.5),
                    ("2025-01-04", 7000, 0, 0, 0, 0.5),
                ],
            )

            configs = out.execute(
                "SELECT target_points_per_week, walk, exercise, read, language "
                "FROM config ORDER BY update_time"
            ).fetchall()
            self.assertEqual(
                configs,
                [
                    (14, 5000, 12, 60, 60),
                    (21, 6000, 15, 60, 45),
                ],
            )

            status_row = out.execute(
                "SELECT walk, exercise, read, language, points FROM status"
            ).fetchall()
            self.assertEqual(status_row, [(13500, 15, 60, 45, 2.0)])
        finally:
            out.close()

        # Overwrite protection without --replace
        with self.assertRaises(RuntimeError):
            export_pubpoints.export_to_pubpoints(
                self.tracker_db, self.dst_legacy, replace=False
            )

        # Clean overwrite with --replace
        export_pubpoints.export_to_pubpoints(
            self.tracker_db, self.dst_legacy, replace=True
        )
        out = sqlite3.connect(self.dst_legacy)
        try:
            count = out.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
            self.assertEqual(count, 5)  # 3 legacy groups + 2 new entries
        finally:
            out.close()

    def test_empty_tracker_db_exports_cleanly(self):
        db.init_db(self.tracker_db, TRACKER_SCHEMA)
        summary = export_pubpoints.export_to_pubpoints(self.tracker_db, self.dst_legacy)
        self.assertEqual(summary["tx_rows"], 0)
        self.assertEqual(summary["config_rows"], 0)
        self.assertTrue(self.dst_legacy.exists())


if __name__ == "__main__":
    unittest.main()
