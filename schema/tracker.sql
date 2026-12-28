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
