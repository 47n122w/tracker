#!/usr/bin/env python3
"""Export Tracker SQLite3 data back into a legacy pubpoints.schema database.

Useful as a fallback/backup in case you ever need to revert to the original
pubpoints app. Only the 5 legacy habit slugs (walk, exercise, read, language,
points_taken) can be represented in pubpoints.schema; any custom habits are
reported as skipped.

Usage:
    python3 scripts/export_pubpoints.py --source data/tracker.db --target /path/to/pubpoints.db
    python3 scripts/export_pubpoints.py --source data/tracker.db --target /path/to/pubpoints.db --dry-run
    python3 scripts/export_pubpoints.py --source data/tracker.db --target /path/to/pubpoints.db --replace
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import OrderedDict
from datetime import date, datetime
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_LEGACY_SCHEMA = ROOT_DIR / "doc" / "pubpoints.schema"

LEGACY_SLUGS: tuple[str, ...] = ("walk", "exercise", "read", "language", "points_taken")
DEFAULT_CONFIG: dict[str, float] = {
    "walk": 6000.0,
    "exercise": 12.0,
    "read": 60.0,
    "language": 60.0,
    "points_taken": 0.0,  # daily target; stored weekly as target_points_per_week
}


def _to_epoch_on_local_date(iso_date: str, iso_timestamp: str | None) -> int:
    """Return a unixepoch integer whose local date matches iso_date.

    Preserves the exact timestamp from iso_timestamp when its local date
    already matches iso_date; otherwise falls back to 12:00:00 local time
    on iso_date so SQLite views grouped by local date stay exact.
    """
    if iso_timestamp:
        try:
            dt = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
            local_dt = dt.astimezone()
            if local_dt.date().isoformat() == iso_date:
                return int(dt.timestamp())
        except ValueError:
            pass
    d = date.fromisoformat(iso_date)
    return int(datetime(d.year, d.month, d.day, 12, 0, 0).timestamp())


def _to_int_if_whole(value: float) -> int:
    return int(round(value))


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
    ).fetchone()
    return row is not None


def load_tracker_data(source_path: Path) -> dict[str, Any]:
    """Read legacy-compatible habits, target history, and entries from tracker.db."""
    if not source_path.exists():
        raise FileNotFoundError(f"Source database not found: {source_path}")

    src = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    try:
        for req in ("habits", "habit_target_history", "entries"):
            if not _table_exists(src, req):
                raise ValueError(f"Source database is missing required '{req}' table.")

        habit_rows = src.execute("SELECT id, slug, name, target_value FROM habits").fetchall()
        id_to_slug: dict[int, str] = {}
        skipped_habits: list[str] = []
        current_targets = dict(DEFAULT_CONFIG)

        for row in habit_rows:
            slug = str(row["slug"])
            if slug in LEGACY_SLUGS:
                id_to_slug[int(row["id"])] = slug
                current_targets[slug] = float(row["target_value"])
            else:
                skipped_habits.append(f"{slug} ({row['name']})")

        if not id_to_slug:
            return {
                "config_rows": [],
                "tx_rows": [],
                "skipped_habits": skipped_habits,
                "entries_count_by_slug": {s: 0 for s in LEGACY_SLUGS},
                "earliest_date": None,
                "latest_date": None,
                "status_totals": {
                    "walk": 0,
                    "exercise": 0,
                    "read": 0,
                    "language": 0,
                    "points": 0.0,
                },
            }

        habit_ids = list(id_to_slug.keys())
        ph = ",".join("?" for _ in habit_ids)

        hist_rows = src.execute(
            f"""
            SELECT habit_id, effective_date, target_value, recorded_at
            FROM habit_target_history
            WHERE habit_id IN ({ph})
            ORDER BY effective_date ASC, id ASC
            """,
            habit_ids,
        ).fetchall()

        entry_rows = src.execute(
            f"""
            SELECT id, habit_id, entry_date, value, created_at, note
            FROM entries
            WHERE habit_id IN ({ph})
            ORDER BY entry_date ASC, created_at ASC, id ASC
            """,
            habit_ids,
        ).fetchall()
    finally:
        src.close()

    # Reconstruct config snapshots grouped by effective_date.
    changes_by_date: OrderedDict[str, list[sqlite3.Row]] = OrderedDict()
    for row in hist_rows:
        eff_date = str(row["effective_date"])
        changes_by_date.setdefault(eff_date, []).append(row)

    snapshot = dict(DEFAULT_CONFIG)
    config_rows: list[tuple[int, int, int, int, int, int]] = []
    for eff_date, rows in changes_by_date.items():
        latest_ts = rows[-1]["recorded_at"]
        for r in rows:
            slug = id_to_slug[int(r["habit_id"])]
            snapshot[slug] = float(r["target_value"])
        update_time = _to_epoch_on_local_date(eff_date, latest_ts)
        config_rows.append(
            (
                update_time,
                int(round(snapshot["points_taken"] * 7.0)),
                _to_int_if_whole(snapshot["walk"]),
                _to_int_if_whole(snapshot["exercise"]),
                _to_int_if_whole(snapshot["read"]),
                _to_int_if_whole(snapshot["language"]),
            )
        )

    # Reconstruct transactions rows. Entries originating from the same legacy
    # transaction note are re-combined so round-trips stay compact and faithful.
    tx_groups: OrderedDict[str, dict[str, Any]] = OrderedDict()
    entries_count_by_slug: dict[str, int] = {s: 0 for s in LEGACY_SLUGS}
    all_dates: list[str] = []
    totals: dict[str, float] = {s: 0.0 for s in LEGACY_SLUGS}

    for row in entry_rows:
        slug = id_to_slug[int(row["habit_id"])]
        val = float(row["value"])
        if val == 0.0:
            continue

        edate = str(row["entry_date"])
        created_at = row["created_at"]
        note = str(row["note"] or "")
        op = "take" if slug == "points_taken" else "add"

        if note.startswith("legacy:transactions:"):
            group_key = f"{note}:{edate}"
        else:
            group_key = f"entry:{row['id']}"

        if group_key not in tx_groups:
            tx_groups[group_key] = {
                "update_time": _to_epoch_on_local_date(edate, created_at),
                "operation": op,
                "walk": 0.0,
                "exercise": 0.0,
                "read": 0.0,
                "language": 0.0,
                "points_taken": 0.0,
            }
        tx_groups[group_key][slug] += val
        entries_count_by_slug[slug] += 1
        totals[slug] += val
        all_dates.append(edate)

    tx_rows: list[tuple[int, str, int, int, int, int, float]] = []
    for g in tx_groups.values():
        tx_rows.append(
            (
                int(g["update_time"]),
                str(g["operation"]),
                _to_int_if_whole(g["walk"]),
                _to_int_if_whole(g["exercise"]),
                _to_int_if_whole(g["read"]),
                _to_int_if_whole(g["language"]),
                round(float(g["points_taken"]), 4),
            )
        )

    status_totals = {
        "walk": _to_int_if_whole(totals["walk"]),
        "exercise": _to_int_if_whole(totals["exercise"]),
        "read": _to_int_if_whole(totals["read"]),
        "language": _to_int_if_whole(totals["language"]),
        "points": round(float(totals["points_taken"]), 4),
    }

    return {
        "config_rows": config_rows,
        "tx_rows": tx_rows,
        "skipped_habits": skipped_habits,
        "entries_count_by_slug": entries_count_by_slug,
        "earliest_date": min(all_dates) if all_dates else None,
        "latest_date": max(all_dates) if all_dates else None,
        "status_totals": status_totals,
    }


def export_to_pubpoints(
    source_path: Path,
    target_path: Path,
    schema_path: Path = DEFAULT_LEGACY_SCHEMA,
    dry_run: bool = False,
    replace: bool = False,
) -> dict[str, Any]:
    """Export Tracker SQLite3 data into a pubpoints.schema SQLite3 database."""
    if not schema_path.exists():
        raise FileNotFoundError(f"Legacy schema file not found: {schema_path}")

    data = load_tracker_data(source_path)

    summary = {
        "source": str(source_path),
        "target": str(target_path),
        "dry_run": dry_run,
        "config_rows": len(data["config_rows"]),
        "tx_rows": len(data["tx_rows"]),
        "entries_count_by_slug": data["entries_count_by_slug"],
        "skipped_habits": data["skipped_habits"],
        "earliest_date": data["earliest_date"],
        "latest_date": data["latest_date"],
    }

    if dry_run:
        return summary

    target_path.parent.mkdir(parents=True, exist_ok=True)
    ddl = schema_path.read_text(encoding="utf-8")

    dst = sqlite3.connect(str(target_path), timeout=5.0)
    try:
        dst.executescript(ddl)

        existing_tx = dst.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        if existing_tx > 0 and not replace:
            raise RuntimeError(
                f"Target database already contains {existing_tx} transaction rows. "
                "Re-run with --replace to overwrite it."
            )

        dst.execute("BEGIN")
        if replace:
            dst.execute("DELETE FROM transactions")
            dst.execute("DELETE FROM config")
            dst.execute("DELETE FROM status")

        if data["config_rows"]:
            dst.executemany(
                """
                INSERT INTO config (
                    update_time, target_points_per_week, walk, exercise, read, language
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                data["config_rows"],
            )

        if data["tx_rows"]:
            dst.executemany(
                """
                INSERT INTO transactions (
                    update_time, operation, walk, exercise, read, language, points_taken
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                data["tx_rows"],
            )

        # Populate single-row status table with cumulative totals and latest timestamp.
        latest_ts = max(
            [r[0] for r in data["tx_rows"]]
            + [r[0] for r in data["config_rows"]]
            + [int(datetime.now().timestamp())]
        )
        st = data["status_totals"]
        dst.execute(
            """
            INSERT INTO status (walk, exercise, read, language, points, updated)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (st["walk"], st["exercise"], st["read"], st["language"], st["points"], latest_ts),
        )
        dst.commit()
    except Exception:
        if dst.in_transaction:
            dst.rollback()
        raise
    finally:
        dst.close()

    return summary


def format_summary(summary: dict[str, Any]) -> str:
    mode = "DRY RUN (no changes written)" if summary["dry_run"] else "EXPORT COMPLETE"
    lines = [
        f"=== {mode} ===",
        f"Source: {summary['source']}",
        f"Target: {summary['target']}",
        f"Config rows written: {summary['config_rows']}",
        f"Transaction rows written: {summary['tx_rows']}",
    ]
    if summary["earliest_date"]:
        lines.append(f"Date range: {summary['earliest_date']} -> {summary['latest_date']}")
    else:
        lines.append("Date range: (no entries)")

    lines.append("Per-habit entries exported:")
    for slug in LEGACY_SLUGS:
        lines.append(f"  - {slug:13s} entries={summary['entries_count_by_slug'][slug]}")

    if summary["skipped_habits"]:
        lines.append("Skipped non-legacy habits:")
        for label in summary["skipped_habits"]:
            lines.append(f"  - {label}")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export Tracker SQLite3 database back to legacy pubpoints.schema format."
    )
    parser.add_argument("--source", required=True, help="Path to source Tracker SQLite3 DB")
    parser.add_argument("--target", required=True, help="Path to target pubpoints SQLite3 DB")
    parser.add_argument(
        "--schema",
        default=str(DEFAULT_LEGACY_SCHEMA),
        help="Path to pubpoints.schema DDL file (default: doc/pubpoints.schema)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Analyze source DB and print summary without modifying target DB",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Overwrite existing rows in target pubpoints DB",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        summary = export_to_pubpoints(
            source_path=Path(args.source),
            target_path=Path(args.target),
            schema_path=Path(args.schema),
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
