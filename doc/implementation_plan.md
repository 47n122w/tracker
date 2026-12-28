# Tracker — Database Schema & Implementation Plan

## 1. Architecture Overview

- **Backend:** Python 3 + **Flask** + **SQLite3** (stdlib `sqlite3`), listening on a configurable host/port and serving both the JSON API and static frontend under `/tracker` (reverse-proxied behind nginx, which handles authentication).
- **Frontend:** No-build static web app (HTML5, CSS3, vanilla ES modules) with **Chart.js** bundled locally under `frontend/vendor/` so no external CDN or Node.js build step is required on your server.
- **Process management:** `setsid` background process managed by `scripts/start.sh`, `scripts/stop.sh`, and `scripts/restart.sh` using a PID file (`tracker.pid`).
- **Configuration (CLI flags):**
  - `--db` — path to SQLite database file
  - `--port` — port to listen on (default: `8080`)
  - `--host` — bind address (default: `127.0.0.1`)
  - `--log-dir` — directory for log files
  - `--log-level` — `DEBUG`, `INFO`, `WARN`, or `ERROR` (default: `INFO`)
  - `--url-prefix` — URL base path (default: `/tracker`)

```text
tracker/
├── doc/
│   ├── spec.md
│   ├── pubpoints.schema
│   └── implementation_plan.md
├── schema/
│   └── tracker.sql
├── backend/
│   ├── app.py              # Flask app, CLI flags, logging, static & API routes
│   ├── db.py               # SQLite connection, schema init, query helpers
│   ├── stats.py            # Recommendations, 8-day status, 14-day rolling stats
│   └── requirements.txt    # flask (minimal dependency footprint)
├── frontend/
│   ├── index.html
│   ├── css/
│   │   └── styles.css
│   ├── js/
│   │   ├── api.js
│   │   ├── app.js          # Tab routing & shared state
│   │   ├── entry.js        # Tab 1: Data entry form
│   │   ├── display.js      # Tab 2: 8-day grid, recommendations, Chart.js graphs
│   │   └── config.js       # Tab 3: Habit add/edit/archive/restore
│   └── vendor/
│       └── chart.umd.min.js
├── scripts/
│   ├── start.sh
│   ├── stop.sh
│   └── restart.sh
├── tests/
│   └── test_tracker.py
└── README.md               # Setup, CLI flags, nginx proxy example
```

---

## 2. Database Schema (`schema/tracker.sql`)

Designed for dynamic habits, decimal increments (e.g., `0.5` for `points_taken`), exact historical target tracking, archiving/restoring habits, and straightforward importing from `pubpoints.schema`.

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS habits (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    slug               TEXT NOT NULL UNIQUE,      -- stable key (helpful for importer)
    name               TEXT NOT NULL,
    habit_type         TEXT NOT NULL CHECK (habit_type IN ('positive', 'negative')),
    unit               TEXT NOT NULL,
    target_value       REAL NOT NULL CHECK (target_value >= 0),
    increment          REAL NOT NULL CHECK (increment > 0),
    min_recommendation REAL NOT NULL DEFAULT 0 CHECK (min_recommendation >= 0),
    max_recommendation REAL NOT NULL CHECK (max_recommendation >= min_recommendation),
    sort_order         INTEGER NOT NULL DEFAULT 0,
    archived           INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    created_at         TEXT NOT NULL,             -- ISO-8601 UTC timestamp
    archived_at        TEXT                       -- nullable ISO-8601 UTC timestamp
);

-- Tracks changes to each habit's daily target value over time so 6-month
-- historical graphs render the target line that was active on each date.
CREATE TABLE IF NOT EXISTS habit_target_history (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    habit_id       INTEGER NOT NULL REFERENCES habits(id),
    effective_date TEXT NOT NULL,                 -- YYYY-MM-DD (local date)
    target_value   REAL NOT NULL CHECK (target_value >= 0),
    recorded_at    TEXT NOT NULL                  -- ISO-8601 UTC timestamp
);

CREATE INDEX IF NOT EXISTS idx_target_history_lookup
    ON habit_target_history (habit_id, effective_date, id);

-- Individual incremental log entries (negative values allowed to undo mistakes).
CREATE TABLE IF NOT EXISTS entries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    habit_id    INTEGER NOT NULL REFERENCES habits(id),
    entry_date  TEXT NOT NULL,                    -- YYYY-MM-DD (local date)
    value       REAL NOT NULL,
    created_at  TEXT NOT NULL,                    -- ISO-8601 UTC timestamp
    note        TEXT
);

CREATE INDEX IF NOT EXISTS idx_entries_habit_date
    ON entries (habit_id, entry_date);

-- Convenience views
CREATE VIEW IF NOT EXISTS v_daily_totals AS
SELECT
    habit_id,
    entry_date,
    SUM(value) AS total_value
FROM entries
GROUP BY habit_id, entry_date;

CREATE VIEW IF NOT EXISTS v_active_habits AS
SELECT *
FROM habits
WHERE archived = 0
ORDER BY sort_order, id;
```

### Design Notes for Future `pubpoints.schema` Importer
- `habits.slug` maps cleanly to legacy columns (`walk`, `exercise`, `read`, `language`, `points_taken`).
- `config` rows map to `habit_target_history` (using `date(update_time, 'unixepoch', 'localtime')` as `effective_date`).
- `transactions` rows where `operation IN ('add', 'take')` map to `entries` (using `date(update_time, 'unixepoch', 'localtime')` as `entry_date`).
- Using `REAL` across `target_value`, `increment`, and `value` natively supports `points_taken` multiples of `0.5` as well as integer steps.
- Server-side increment validation will use `decimal.Decimal` (not raw binary float modulo) so values like `1.5` with increment `0.5` or `0.3` with increment `0.1` never hit floating-point rounding bugs.

---

## 3. Core Calculation Rules

### Color Thresholds (8-day grid & 6-month chart dots)
- **Positive habit** (higher is better):
  - `green`: `value >= target`
  - `yellow`: `value >= 0.8 * target`
  - `red`: `value < 0.8 * target`
- **Negative habit** (lower is better):
  - `green`: `value <= target`
  - `yellow`: `value <= 1.2 * target`
  - `red`: `value > 1.2 * target`

### Daily Recommendations (trailing 7 days)
For a reference date `today`:
- `weekly_target = target_value * 7`
- `past_6_days_total = sum(entries from today-6 .. today-1)`
- `today_total = sum(entries for today)`
- `rolling_7_day_total = past_6_days_total + today_total`
- `effective_min = 0` for negative habits, `min_recommendation` for positive habits
- `recommended_today = clamp(weekly_target - past_6_days_total, effective_min, max_recommendation)`
- `remaining_today = max(0, recommended_today - today_total)`

### Historical Charts (6 months)
- One chart per active habit, covering the trailing ~180 days through `today` (filling missing days with `0`).
- **Daily target series:** for each date `d`, use the latest `habit_target_history` row with `effective_date <= d` (falling back to the habit's earliest history row if older).
- **Rolling trailing 2-week mean:** mean of the 14-day window `[d - 13, d]`.
- **Rolling trailing 2-week ±0.5 SD band:** `mean ± 0.5 * stdev` over `[d - 13, d]`, rendered as a semi-transparent shaded area.

---

## 4. API Design (under `/tracker/api`)

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/tracker/api/health` | Simple health check |
| `GET` | `/tracker/api/dashboard?date=YYYY-MM-DD` | Active habits, today's total, trailing 7-day total, recommendation metrics, 8-day grid |
| `POST` | `/tracker/api/entries` | Batch-submit deltas for `entry_date` (validates increment on server) |
| `GET` | `/tracker/api/history?months=6` | 6-month daily series, status colors, target history, rolling 14-day mean & ±0.5 SD band |
| `GET` | `/tracker/api/habits?include_archived=true` | List active (and optionally archived) habits |
| `POST` | `/tracker/api/habits` | Create a new habit + initial `habit_target_history` record |
| `PUT` | `/tracker/api/habits/<id>` | Update habit config; appends to `habit_target_history` if `target_value` changed |
| `POST` | `/tracker/api/habits/<id>/archive` | Archive (soft-delete) a habit, preserving all history |
| `POST` | `/tracker/api/habits/<id>/restore` | Restore/restart an archived habit |

---

## 5. User Interface (Mobile-First, 3 Tabs)

Optimized for mobile Chrome / Blaze with comfortable touch targets, crisp typography, and responsive desktop scaling.

1. **Data Entry (default tab on open):**
   - Date picker defaulting to today (changing it reloads that date's totals and trailing 7-day context).
   - Card/row per active habit showing: name & unit, today's total, trailing 7-day total, incremental numeric input (supports negative values to undo mistakes), and a live **New Total** preview.
   - Client-side validation against `increment` with clear inline errors.
   - **Submit** and **Clear** buttons with confirmation feedback.
2. **Data Display:**
   - **Last 8 Days:** horizontal row of colored squares (`green` / `yellow` / `red`) per habit with day labels.
   - **Today's Recommendations:** weekly target, trailing 7-day total, today's recommended total, and remaining amount still to do/allowed today.
   - **6-Month History:** one Chart.js chart per habit with colored daily dots, thin rolling 14-day mean line, translucent ±0.5 SD band, and thin historical target line.
3. **Configuration:**
   - Active habits list with **Edit** and **Archive** actions.
   - Add/Edit form for name, type (positive/negative), unit, daily target, allowed increment, min recommendation (locked to `0` for negative habits), and max recommendation.
   - Collapsible **Archived Habits** section with **Restore** button.

---

## 6. Implementation Milestones

1. **Repo & schema setup:** Add `doc/`, `schema/tracker.sql`, `README.md`, and project skeleton to `47n122w/tracker`.
2. **Python backend & stats engine:** Implement `db.py`, `stats.py`, and `app.py` with CLI flags, logging, static serving under `/tracker`, and all API endpoints.
3. **Process scripts:** Add `scripts/start.sh`, `scripts/stop.sh`, and `scripts/restart.sh` using `setsid` and `tracker.pid`.
4. **Frontend UI:** Bundle Chart.js locally and implement the 3 mobile-first tabs (`entry.js`, `display.js`, `config.js`).
5. **Verification:** Automated tests (`tests/test_tracker.py`) for decimal validation, target history lookup, recommendation clamping, rolling 14-day stats, and archive/restore, plus live preview testing in the browser.
