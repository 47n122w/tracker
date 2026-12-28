"""SQLite3 database helpers for Tracker."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def make_slug(name: str) -> str:
    """Generate a URL/DB-safe slug from a habit name."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return slug or "habit"


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a configured SQLite3 connection."""
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(db_path: str | Path, schema_path: str | Path) -> None:
    """Ensure the database directory exists and apply schema DDL."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ddl = Path(schema_path).read_text(encoding="utf-8")
    conn = connect(path)
    try:
        conn.executescript(ddl)
        conn.commit()
    finally:
        conn.close()


def row_to_habit(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a sqlite3.Row from habits into a JSON-serializable dict."""
    return {
        "id": row["id"],
        "slug": row["slug"],
        "name": row["name"],
        "habit_type": row["habit_type"],
        "unit": row["unit"],
        "target_value": float(row["target_value"]),
        "increment": float(row["increment"]),
        "min_recommendation": float(row["min_recommendation"]),
        "max_recommendation": float(row["max_recommendation"]),
        "sort_order": int(row["sort_order"]),
        "archived": bool(row["archived"]),
        "created_at": row["created_at"],
        "archived_at": row["archived_at"],
    }


def list_habits(
    conn: sqlite3.Connection, include_archived: bool = False
) -> list[dict[str, Any]]:
    """Return habits ordered by sort_order, then id."""
    if include_archived:
        rows = conn.execute(
            "SELECT * FROM habits ORDER BY archived ASC, sort_order ASC, id ASC"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM habits WHERE archived = 0 ORDER BY sort_order ASC, id ASC"
        ).fetchall()
    return [row_to_habit(r) for r in rows]


def get_habit(conn: sqlite3.Connection, habit_id: int) -> dict[str, Any] | None:
    """Fetch a single habit by ID."""
    row = conn.execute("SELECT * FROM habits WHERE id = ?", (habit_id,)).fetchone()
    return row_to_habit(row) if row else None


def _unique_slug(conn: sqlite3.Connection, base_slug: str) -> str:
    slug = base_slug
    suffix = 2
    while conn.execute("SELECT 1 FROM habits WHERE slug = ?", (slug,)).fetchone():
        slug = f"{base_slug}_{suffix}"
        suffix += 1
    return slug


def create_habit(
    conn: sqlite3.Connection, data: dict[str, Any], effective_date: str
) -> dict[str, Any]:
    """Insert a new habit and its initial target history entry."""
    now = utc_now_iso()
    raw_slug = data.get("slug") or make_slug(data["name"])
    slug = _unique_slug(conn, make_slug(raw_slug))
    habit_type = data["habit_type"]
    min_rec = 0.0 if habit_type == "negative" else float(data["min_recommendation"])
    max_rec = float(data["max_recommendation"])

    max_order_row = conn.execute(
        "SELECT COALESCE(MAX(sort_order), -1) AS max_order FROM habits"
    ).fetchone()
    sort_order = (
        int(data["sort_order"])
        if data.get("sort_order") is not None
        else int(max_order_row["max_order"]) + 1
    )

    cur = conn.execute(
        """
        INSERT INTO habits (
            slug, name, habit_type, unit, target_value, increment,
            min_recommendation, max_recommendation, sort_order, archived, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            slug,
            data["name"].strip(),
            habit_type,
            data["unit"].strip(),
            float(data["target_value"]),
            float(data["increment"]),
            min_rec,
            max_rec,
            sort_order,
            now,
        ),
    )
    habit_id = int(cur.lastrowid)

    conn.execute(
        """
        INSERT INTO habit_target_history (habit_id, effective_date, target_value, recorded_at)
        VALUES (?, ?, ?, ?)
        """,
        (habit_id, effective_date, float(data["target_value"]), now),
    )
    conn.commit()
    habit = get_habit(conn, habit_id)
    assert habit is not None
    return habit


def update_habit(
    conn: sqlite3.Connection,
    habit_id: int,
    data: dict[str, Any],
    effective_date: str,
) -> dict[str, Any] | None:
    """Update habit fields; append to habit_target_history if target changed."""
    existing = get_habit(conn, habit_id)
    if existing is None:
        return None

    habit_type = data.get("habit_type", existing["habit_type"])
    min_rec = (
        0.0
        if habit_type == "negative"
        else float(data.get("min_recommendation", existing["min_recommendation"]))
    )
    max_rec = float(data.get("max_recommendation", existing["max_recommendation"]))
    new_target = float(data.get("target_value", existing["target_value"]))
    sort_order = int(data.get("sort_order", existing["sort_order"]))

    conn.execute(
        """
        UPDATE habits
        SET name = ?,
            habit_type = ?,
            unit = ?,
            target_value = ?,
            increment = ?,
            min_recommendation = ?,
            max_recommendation = ?,
            sort_order = ?
        WHERE id = ?
        """,
        (
            data.get("name", existing["name"]).strip(),
            habit_type,
            data.get("unit", existing["unit"]).strip(),
            new_target,
            float(data.get("increment", existing["increment"])),
            min_rec,
            max_rec,
            sort_order,
            habit_id,
        ),
    )

    if new_target != existing["target_value"]:
        conn.execute(
            """
            INSERT INTO habit_target_history (habit_id, effective_date, target_value, recorded_at)
            VALUES (?, ?, ?, ?)
            """,
            (habit_id, effective_date, new_target, utc_now_iso()),
        )

    conn.commit()
    return get_habit(conn, habit_id)


def set_habit_archived(
    conn: sqlite3.Connection, habit_id: int, archived: bool
) -> dict[str, Any] | None:
    """Archive or restore a habit without removing its history."""
    existing = get_habit(conn, habit_id)
    if existing is None:
        return None
    archived_at = utc_now_iso() if archived else None
    conn.execute(
        "UPDATE habits SET archived = ?, archived_at = ? WHERE id = ?",
        (1 if archived else 0, archived_at, habit_id),
    )
    conn.commit()
    return get_habit(conn, habit_id)


def add_entries(
    conn: sqlite3.Connection,
    entry_date: str,
    items: list[dict[str, Any]],
) -> list[int]:
    """Insert one or more delta entries in a single transaction."""
    now = utc_now_iso()
    created_ids: list[int] = []
    for item in items:
        cur = conn.execute(
            """
            INSERT INTO entries (habit_id, entry_date, value, created_at, note)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                int(item["habit_id"]),
                entry_date,
                float(item["value"]),
                now,
                item.get("note"),
            ),
        )
        created_ids.append(int(cur.lastrowid))
    conn.commit()
    return created_ids


def get_daily_totals(
    conn: sqlite3.Connection,
    habit_ids: list[int],
    start_date: str,
    end_date: str,
) -> dict[int, dict[str, float]]:
    """Return {habit_id: {YYYY-MM-DD: total_value}} for the inclusive date range."""
    result: dict[int, dict[str, float]] = {hid: {} for hid in habit_ids}
    if not habit_ids:
        return result

    placeholders = ",".join("?" for _ in habit_ids)
    params: list[Any] = [*habit_ids, start_date, end_date]
    rows = conn.execute(
        f"""
        SELECT habit_id, entry_date, SUM(value) AS total_value
        FROM entries
        WHERE habit_id IN ({placeholders})
          AND entry_date >= ?
          AND entry_date <= ?
        GROUP BY habit_id, entry_date
        """,
        params,
    ).fetchall()
    for row in rows:
        result[int(row["habit_id"])][row["entry_date"]] = float(row["total_value"])
    return result


def get_target_history(
    conn: sqlite3.Connection, habit_id: int
) -> list[tuple[str, float, int]]:
    """Return [(effective_date, target_value, id)] sorted chronologically."""
    rows = conn.execute(
        """
        SELECT effective_date, target_value, id
        FROM habit_target_history
        WHERE habit_id = ?
        ORDER BY effective_date ASC, id ASC
        """,
        (habit_id,),
    ).fetchall()
    return [(r["effective_date"], float(r["target_value"]), int(r["id"])) for r in rows]
