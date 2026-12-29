"""Tests for scripts/import_pubpoints.py using the real doc/pubpoints.schema."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from backend import db
from scripts import import_pubpoints

ROOT_DIR = Path(__file__).resolve().parent.parent
LEGACY_SCHEMA = ROOT_DIR / "doc" / "pubpoints.schema"


def _epoch(year: int, month: int, day: int, hour: int = 12) -> int:
    return int(datetime(year, month, day, hour, 0, 0).timestamp())


class ImporterTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.src_db = Path(self.tmpdir.name) / "pubpoints.db"
        self.dst_db = Path(self.tmpdir.name) / "tracker.db"

        src = sqlite3.connect(self.src_db)
        src.executescript(LEGACY_SCHEMA.read_text(encoding="utf-8"))
        src.commit()
        src.close()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_import_config_and_transactions(self):
        src = sqlite3.connect(self.src_db)
        src.executemany(
            """
            INSERT INTO config (update_time, target_points_per_week, walk, exercise, read, language)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (_epoch(2025, 1, 1), 14, 5000, 12, 60, 60),
                (_epoch(2025, 6, 1), 21, 6000, 12, 60, 45),  # exercise/read unchanged -> deduped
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
                (_epoch(2025, 1, 3, 21), "balance", 6500, 15, 60, 45, 1.5),  # skipped
                (_epoch(2025, 1, 4, 10), "update", 100, 0, 0, 0, 0),  # skipped
            ],
        )
        src.commit()
        src.close()

        # Dry run must not create target DB.
        dry_summary = import_pubpoints.import_into_tracker(
            self.src_db, self.dst_db, dry_run=True
        )
        self.assertFalse(self.dst_db.exists())
        self.assertEqual(dry_summary["entries_inserted"]["walk"], 2)
        self.assertEqual(dry_summary["entries_inserted"]["points_taken"], 1)
        self.assertEqual(dry_summary["skipped_ops"], {"balance": 1, "update": 1})

        # Actual import
        summary = import_pubpoints.import_into_tracker(self.src_db, self.dst_db)
        self.assertTrue(self.dst_db.exists())
        self.assertEqual(summary["earliest_date"], "2025-01-02")
        self.assertEqual(summary["latest_date"], "2025-01-03")

        conn = db.connect(self.dst_db)
        try:
            habits = {h["slug"]: h for h in db.list_habits(conn, include_archived=True)}
            self.assertEqual(set(habits.keys()), {"walk", "exercise", "read", "language", "points_taken"})
            self.assertEqual(habits["walk"]["target_value"], 6000.0)
            self.assertEqual(habits["language"]["target_value"], 45.0)
            # 21 points/week => 3.0 points/day
            self.assertEqual(habits["points_taken"]["target_value"], 3.0)
            self.assertEqual(habits["points_taken"]["habit_type"], "negative")

            walk_hist = db.get_target_history(conn, habits["walk"]["id"])
            self.assertEqual([(r[0], r[1]) for r in walk_hist], [("2025-01-01", 5000.0), ("2025-06-01", 6000.0)])

            ex_hist = db.get_target_history(conn, habits["exercise"]["id"])
            self.assertEqual(len(ex_hist), 1)  # unchanged duplicate skipped

            totals = db.get_daily_totals(
                conn,
                [habits["walk"]["id"], habits["points_taken"]["id"]],
                "2025-01-01",
                "2025-01-10",
            )
            self.assertEqual(totals[habits["walk"]["id"]]["2025-01-02"], 6500.0)
            self.assertEqual(totals[habits["points_taken"]["id"]]["2025-01-03"], 1.5)
        finally:
            conn.close()

        # Re-importing without --replace must fail safely.
        with self.assertRaises(RuntimeError):
            import_pubpoints.import_into_tracker(self.src_db, self.dst_db, replace=False)

        # Re-importing with --replace succeeds cleanly with no duplicates.
        import_pubpoints.import_into_tracker(self.src_db, self.dst_db, replace=True)
        conn = db.connect(self.dst_db)
        try:
            total_entries = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
            self.assertEqual(total_entries, 7)  # 2 walk + 1 exercise + 2 read + 1 language + 1 points_taken
        finally:
            conn.close()

    def test_empty_config_falls_back_to_defaults(self):
        src = sqlite3.connect(self.src_db)
        src.execute(
            """
            INSERT INTO transactions (update_time, operation, walk, exercise, read, language, points_taken)
            VALUES (?, 'add', 4000, 0, 0, 0, 0)
            """,
            (_epoch(2024, 5, 10),),
        )
        src.commit()
        src.close()

        import_pubpoints.import_into_tracker(self.src_db, self.dst_db)
        conn = db.connect(self.dst_db)
        try:
            habits = {h["slug"]: h for h in db.list_habits(conn, include_archived=True)}
            walk_hist = db.get_target_history(conn, habits["walk"]["id"])
            self.assertEqual([(r[0], r[1]) for r in walk_hist], [("2024-05-10", 6000.0)])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
