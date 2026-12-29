# Tracker

Single-user personal habit tracking web app with a Python/SQLite3 backend (designed to run behind nginx at `/tracker`) and a no-build, mobile-first static frontend using Chart.js.

## Features

- **Dynamic habits:** Positive habits (meet or exceed a daily target) and negative habits (stay at or under a daily limit), with decimal increment support (e.g., `0.5`, `10`, `500`).
- **Target history:** Every change to a habit's daily target is recorded in `habit_target_history` so 6-month graphs display accurate historical target lines.
- **Archive & restore:** Removing a habit archives it while preserving its entire history so it can be restarted anytime.
- **Three mobile-first tabs:**
  1. **Data Entry (default):** Date selector (defaults to today), today's total, trailing 7-day total, validated incremental input (negatives allowed to undo), live new total preview, Submit & Clear buttons.
  2. **Data Display:** Last 8 days status grid (green/yellow/red), trailing 7-day daily recommendations (accounting for today's logged values and clamped to min/max), and 6-month Chart.js graphs with colored daily dots, rolling trailing 14-day mean, ±0.5 SD band, and historical target line.
  3. **Configuration:** Add, edit, archive, and restore habits.

## Quick Start

```bash
# Create .venv and install Python backend dependencies (Flask)
./scripts/install_deps.sh

# Start as a background setsid process (default: http://127.0.0.1:8080/tracker/)
./scripts/start.sh

# Stop / Restart
./scripts/stop.sh
./scripts/restart.sh
```

## CLI Flags & Environment Overrides

Run directly for debugging:

```bash
.venv/bin/python3 backend/app.py \
  --db /path/to/tracker.db \
  --host 127.0.0.1 \
  --port 8080 \
  --log-dir /path/to/logs \
  --log-level INFO \
  --url-prefix /tracker
```

`scripts/start.sh` reads optional environment overrides:
`TRACKER_DB`, `TRACKER_HOST`, `TRACKER_PORT`, `TRACKER_LOG_DIR`, `TRACKER_LOG_LEVEL`, `TRACKER_URL_PREFIX`, `TRACKER_PID_FILE`.

## nginx Reverse Proxy Example

```nginx
location /tracker/ {
    proxy_pass http://127.0.0.1:8080/tracker/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

## Importing Legacy Data (`pubpoints.schema`)

Preview what will be imported (no changes written):

```bash
.venv/bin/python3 scripts/import_pubpoints.py \
  --source /path/to/pubpoints.db \
  --target data/tracker.db \
  --dry-run
```

Run the import:

```bash
.venv/bin/python3 scripts/import_pubpoints.py \
  --source /path/to/pubpoints.db \
  --target data/tracker.db
```

Pass `--replace` only if you want to overwrite previously imported entries and target history for the 5 legacy habits (`walk`, `exercise`, `read`, `language`, `points_taken`). You can adjust targets, increments, units, and min/max recommendation values anytime in the **Config** tab afterward.

## Exporting Back to Legacy Format (`pubpoints.schema`)

As a safety net if you ever need to revert to the original `pubpoints` app, export `tracker.db` back into a `pubpoints.schema` SQLite3 database:

```bash
# Preview first (no changes written)
.venv/bin/python3 scripts/export_pubpoints.py \
  --source data/tracker.db \
  --target /path/to/pubpoints_backup.db \
  --dry-run

# Run the export
.venv/bin/python3 scripts/export_pubpoints.py \
  --source data/tracker.db \
  --target /path/to/pubpoints_backup.db
```

Only the 5 legacy habits (`walk`, `exercise`, `read`, `language`, `points_taken`) fit in `pubpoints.schema`; any custom habits are skipped and listed in the summary. Pass `--replace` to overwrite an existing non-empty target database.

## Running Tests

```bash
.venv/bin/python3 -m unittest discover -s tests -v
```
