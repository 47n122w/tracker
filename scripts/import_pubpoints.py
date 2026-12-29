#!/usr/bin/env python3
"""Import legacy pubpoints SQLite3 history into a Tracker database.

Usage:
    python3 scripts/import_pubpoints.py --source /path/to/pubpoints.db --target /path/to/tracker.db
    python3 scripts/import_pubpoints.py --source /path/to/pubpoints.db --target /path/to/tracker.db --dry-run
    python3 scripts/import_pubpoints.py --source /path/to/pubpoints.db --target /path/to/tracker.db --replace
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend import db  # noqa: E402

SCHEMA_PATH = ROOT_DIR / "schema" / "tracker.sql"


@dataclass(frozen=True)
class LegacyHabitSpec:
    slug: str
    name: str
    habit_type: str  # 'positive' or 'negative'
    unit: str
    default_target: float
    increment: float
    min_recommendation: float
    max_recommendation: float
    sort_order: int
    config_column: str
    is_weekly_target: bool = False


LEGACY_HABITS: tuple[LegacyHabitSpec, ...] = (
    LegacyHabitSpec(
        slug="walk",
        name="Walk",
        habit_type="positive",
        unit="steps",
        default_target=6000.0,
        increment=500.0,
        min_recommendation=0.0,
        max_recommendation=12000.0,
        sort_order=0,
        config_column="walk",
    ),
    LegacyHabitSpec(
        slug="exercise",
        name="Exercise",
        habit_type="positive",
        unit="minutes",
        default_target=12.0,
        increment=1.0,
        min_recommendation=0.0,
        max_recommendation=45.0,
        sort_order=1,
        config_column="exercise",
    ),
    LegacyHabitSpec(
        slug="read",
        name="Read",
        habit_type="positive",
        unit="minutes",
        default_target=60.0,
        increment=5.0,
        min_recommendation=0.0,
        max_recommendation=120.0,
        sort_order=2,
        config_column="read",
    ),
    LegacyHabitSpec(
        slug="language",
        name="Language",
        habit_type="positive",
        unit="minutes",
        default_target=60.0,
        increment=5.0,
        min_recommendation=0.0,
        max_recommendation=120.0,
        sort_order=3,
        config_column="language",
    ),
    LegacyHabitSpec(
        slug="points_taken",
        name="Points Taken",
        habit_type="negative",
        unit="points",
        default_target=0.0,
        increment=0.5,
        min_recommendation=0.0,
        max_recommendation=5.0,
        sort_order=4,
        config_column="target_points_per_week",
        is_weekly_target=True,
    ),
)


def _unix_to_local_date(ts: int | float) -> str:
    return datetime.fromtimestamp(float(ts)).date().isoformat()


def _unix_to_utc_iso(ts: int | float) -> str:
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).replace(microsecond=0).isoformat()


def _clean_float(value: Any) -> float:
    if value is None:
        return 0.0
    rounded = round(float(value), 4)
    return 0.0 if rounded == 0 else rounded


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
    ).fetchone()
    return row is not None


def _extract_target(row: sqlite3.Row, spec: LegacyHabitSpec) -> float:
    raw = row[spec.config_column]
    if raw is None:
        return spec.default_target
    val = float(raw)
    if spec.is_weekly_target:
        val = val / 7.0
    return max(0.0, _clean_float(val))


def load_legacy_data(source_path: Path) -> dict[str, Any]:
    """Read config and transaction rows from the legacy pubpoints SQLite DB."""
    if not source_path.exists():
        raise FileNotFoundError(f"Source database not found: {source_path}")

    src = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    try:
        if not _table_exists(src, "transactions"):
            raise ValueError("Source database is missing required 'transactions' table.")

        config_rows: list[sqlite3.Row] = []
        if _table_exists(src, "config"):
            config_rows = src.execute(
                "SELECT update_time, target_points_per_week, walk, exercise, read, language "
                "FROM config ORDER BY update_time ASC"
            ).fetchall()

        tx_rows = src.execute(
            "SELECT id, update_time, operation, walk, exercise, read, language, points_taken "
            "FROM transactions ORDER BY update_time ASC, id ASC"
        ).fetchall()
    finally:
        src.close()

    history_by_slug: dict[str, list[tuple[str, float, str]]] = {s.slug: [] for s in LEGACY_HABITS}
    for row in config_rows:
        if row["update_time"] is None:
            continue
        eff_date = _unix_to_local_date(row["update_time"])
        recorded_at = _unix_to_utc_iso(row["update_time"])
        for spec in LEGACY_HABITS:
            tgt = _extract_target(row, spec)
            hist = history_by_slug[spec.slug]
            # Skip redundant consecutive identical targets to keep history compact.
            if hist and hist[-1][1] == tgt:
                continue
            hist.append((eff_date, tgt, recorded_at))

    entries_by_slug: dict[str, list[tuple[str, float, str, str]]] = {
        s.slug: [] for s in LEGACY_HABITS
    }
    skipped_ops: Counter[str] = Counter()
    all_dates: list[str] = []

    for row in tx_rows:
        op = (row["operation"] or "").strip().lower()
        if op not in ("add", "take"):
            skipped_ops[op or "<empty>"] += 1
            continue
        if row["update_time"] is None:
            skipped_ops["<null_update_time>"] += 1
            continue

        entry_date = _unix_to_local_date(row["update_time"])
        created_at = _unix_to_utc_iso(row["update_time"])
        note = f"legacy:transactions:{row['id']}:{op}"
        row_had_value = False

        for spec in LEGACY_HABITS:
            val = _clean_float(row[spec.slug])
            if val == 0.0:
                continue
            entries_by_slug[spec.slug].append((entry_date, val, created_at, note))
            row_had_value = True

        if row_had_value:
            all_dates.append(entry_date)

    earliest_date = min(all_dates) if all_dates else date.today().isoformat()
    latest_date = max(all_dates) if all_dates else None

    # Ensure every habit has at least one target history entry (legacy config may be empty).
    for spec in LEGACY_HABITS:
        if not history_by_slug[spec.slug]:
            history_by_slug[spec.slug].append(
                (earliest_date, spec.default_target, db.utc_now_iso())
            )

    return {
        "config_rows_count": len(config_rows),
        "tx_rows_count": len(tx_rows),
        "history_by_slug": history_by_slug,
        "entries_by_slug": entries_by_slug,
        "skipped_ops": dict(skipped_ops),
        "earliest_date": earliest_date if all_dates else None,
        "latest_date": latest_date,
    }


def import_into_tracker(
    source_path: Path,
    target_path: Path,
    dry_run: bool = False,
    replace: bool = False,
) -> dict[str, Any]:
    """Import legacy pubpoints data into target Tracker SQLite database."""
    legacy = load_legacy_data(source_path)

    summary = {
        "source": str(source_path),
        "target": str(target_path),
        "dry_run": dry_run,
        "config_rows": legacy["config_rows_count"],
        "tx_rows": legacy["tx_rows_count"],
        "earliest_date": legacy["earliest_date"],
        "latest_date": legacy["latest_date"],
        "skipped_ops": legacy["skipped_ops"],
        "history_inserted": {
            slug: len(rows) for slug, rows in legacy["history_by_slug"].items()
        },
        "entries_inserted": {
            slug: len(rows) for slug, rows in legacy["entries_by_slug"].items()
        },
    }

    if dry_run:
        return summary

    db.init_db(target_path, SCHEMA_PATH)
    conn = db.connect(target_path)
    try:
        # Guard against accidental duplicate imports.
        legacy_slugs = [s.slug for s in LEGACY_HABITS]
        placeholders = ",".join("?" for _ in legacy_slugs)
        existing_habits = {
            r["slug"]: int(r["id"])
            for r in conn.execute(
                f"SELECT id, slug FROM habits WHERE slug IN ({placeholders})",
                legacy_slugs,
            ).fetchall()
        }

        if existing_habits and not replace:
            existing_ids = list(existing_habits.values())
            id_ph = ",".join("?" for _ in existing_ids)
            entry_count = conn.execute(
                f"SELECT COUNT(*) FROM entries WHERE habit_id IN ({id_ph})",
                existing_ids,
            ).fetchone()[0]
            if entry_count > 0:
                raise RuntimeError(
                    f"Target database already contains {entry_count} entries for legacy habits "
                    f"({', '.join(sorted(existing_habits))}). Re-run with --replace to overwrite them."
                )

        now = db.utc_now_iso()
        conn.execute("BEGIN")
        for spec in LEGACY_HABITS:
            hist_rows = legacy["history_by_slug"][spec.slug]
            latest_target = hist_rows[-1][1]
            # Ensure max_recommendation accommodates the imported target.
            max_rec = max(spec.max_recommendation, latest_target)

            if spec.slug in existing_habits:
                habit_id = existing_habits[spec.slug]
                if replace:
                    conn.execute("DELETE FROM entries WHERE habit_id = ?", (habit_id,))
                    conn.execute(
                        "DELETE FROM habit_target_history WHERE habit_id = ?", (habit_id,)
                    )
                conn.execute(
                    """
                    UPDATE habits
                    SET name = ?, habit_type = ?, unit = ?, target_value = ?,
                        increment = ?, min_recommendation = ?, max_recommendation = ?,
                        sort_order = ?, archived = 0, archived_at = NULL
                    WHERE id = ?
                    """,
                    (
                        spec.name,
                        spec.habit_type,
                        spec.unit,
                        latest_target,
                        spec.increment,
                        spec.min_recommendation,
                        max_rec,
                        spec.sort_order,
                        habit_id,
                    ),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO habits (
                        slug, name, habit_type, unit, target_value, increment,
                        min_recommendation, max_recommendation, sort_order, archived, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        spec.slug,
                        spec.name,
                        spec.habit_type,
                        spec.unit,
                        latest_target,
                        spec.increment,
                        spec.min_recommendation,
                        max_rec,
                        spec.sort_order,
                        now,
                    ),
                )
                habit_id = int(cur.lastrowid)

            conn.executemany(
                """
                INSERT INTO habit_target_history (habit_id, effective_date, target_value, recorded_at)
                VALUES (?, ?, ?, ?)
                """,
                [(habit_id, eff_date, tgt, rec_at) for eff_date, tgt, rec_at in hist_rows],
            )

            entry_rows = legacy["entries_by_slug"][spec.slug]
            if entry_rows:
                conn.executemany(
                    """
                    INSERT INTO entries (habit_id, entry_date, value, created_at, note)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        (habit_id, edate, val, cat, note)
                        for edate, val, cat, note in entry_rows
                    ],
                )

        conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()

    return summary


def format_summary(summary: dict[str, Any]) -> str:
    mode = "DRY RUN (no changes written)" if summary["dry_run"] else "IMPORT COMPLETE"
    lines = [
        f"=== {mode} ===",
        f"Source: {summary['source']}",
        f"Target: {summary['target']}",
        f"Legacy config rows read: {summary['config_rows']}",
        f"Legacy transaction rows read: {summary['tx_rows']}",
    ]
    if summary["earliest_date"]:
        lines.append(f"Date range: {summary['earliest_date']} -> {summary['latest_date']}")
    else:
        lines.append("Date range: (no entries)")

    if summary["skipped_ops"]:
        skipped = ", ".join(f"{k}={v}" for k, v in sorted(summary["skipped_ops"].items()))
        lines.append(f"Skipped operations: {skipped}")

    lines.append("Per-habit counts:")
    for spec in LEGACY_HABITS:
        e_count = summary["entries_inserted"][spec.slug]
        h_count = summary["history_inserted"][spec.slug]
        lines.append(f"  - {spec.slug:13s} entries={e_count:<6d} target_history={h_count}")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Import legacy pubpoints SQLite3 database into Tracker."
    )
    parser.add_argument("--source", required=True, help="Path to legacy pubpoints SQLite3 DB")
    parser.add_argument("--target", required=True, help="Path to target Tracker SQLite3 DB")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Analyze source DB and print summary without modifying target DB",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Replace existing entries and target history for the 5 legacy habits",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        summary = import_into_tracker(
            source_path=Path(args.source),
            target_path=Path(args.target),
            dry_run=args.dry_run,
            replace=args.replace,
        )
    except (FileNotFoundError, RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(format_summary(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
