"""Flask backend for the Tracker personal habit tracker web app."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import date, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from flask import Blueprint, Flask, g, jsonify, redirect, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend import db, stats  # noqa: E402

SCHEMA_PATH = BASE_DIR / "schema" / "tracker.sql"
FRONTEND_DIR = BASE_DIR / "frontend"

LOG_LEVEL_MAP = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARN": logging.WARNING,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
}


def configure_logging(log_dir: str | Path, level_name: str) -> logging.Logger:
    """Configure rotating file logging and console logging."""
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    log_file = log_path / "tracker.log"

    level = LOG_LEVEL_MAP.get(level_name.upper(), logging.INFO)
    logger = logging.getLogger("tracker")
    logger.setLevel(level)
    logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # Also log to stderr so foreground runs remain visible.
    if sys.stderr.isatty() or os.environ.get("TRACKER_CONSOLE_LOG") == "1":
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setLevel(level)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    # Silence overly chatty werkzeug default logger unless DEBUG.
    wz_logger = logging.getLogger("werkzeug")
    wz_logger.setLevel(logging.DEBUG if level == logging.DEBUG else logging.WARNING)

    return logger


def _validate_habit_payload(data: dict[str, Any], partial: bool = False) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}

    if not partial or "name" in data:
        name = str(data.get("name", "")).strip()
        if not name:
            raise ValueError("Habit name is required.")
        cleaned["name"] = name

    if not partial or "habit_type" in data:
        habit_type = str(data.get("habit_type", "")).strip().lower()
        if habit_type not in ("positive", "negative"):
            raise ValueError("Habit type must be 'positive' or 'negative'.")
        cleaned["habit_type"] = habit_type

    if not partial or "unit" in data:
        unit = str(data.get("unit", "")).strip()
        if not unit:
            raise ValueError("Unit of measure is required.")
        cleaned["unit"] = unit

    if not partial or "target_value" in data:
        cleaned["target_value"] = stats.validate_finite_number(
            data.get("target_value"), "Target value", allow_zero=True
        )

    if not partial or "increment" in data:
        cleaned["increment"] = stats.validate_finite_number(
            data.get("increment"), "Allowed increment", allow_zero=False
        )

    habit_type_eff = cleaned.get("habit_type")
    if habit_type_eff == "negative":
        cleaned["min_recommendation"] = 0.0
    elif not partial or "min_recommendation" in data:
        cleaned["min_recommendation"] = stats.validate_finite_number(
            data.get("min_recommendation", 0), "Minimum recommendation", allow_zero=True
        )

    if not partial or "max_recommendation" in data:
        cleaned["max_recommendation"] = stats.validate_finite_number(
            data.get("max_recommendation"), "Maximum recommendation", allow_zero=True
        )

    if "slug" in data and data["slug"]:
        cleaned["slug"] = str(data["slug"]).strip()

    if "sort_order" in data and data["sort_order"] is not None:
        cleaned["sort_order"] = int(data["sort_order"])

    if (
        "min_recommendation" in cleaned
        and "max_recommendation" in cleaned
        and cleaned["max_recommendation"] < cleaned["min_recommendation"]
    ):
        raise ValueError("Maximum recommendation must be >= minimum recommendation.")

    return cleaned


def create_app(
    db_path: str | Path,
    url_prefix: str = "/tracker",
    logger: logging.Logger | None = None,
) -> Flask:
    """Create and configure the Flask application."""
    prefix = "/" + url_prefix.strip("/") if url_prefix.strip("/") else ""
    app = Flask(__name__, static_folder=None)
    app.config["DB_PATH"] = str(db_path)
    app.config["URL_PREFIX"] = prefix

    db.init_db(db_path, SCHEMA_PATH)
    log = logger or logging.getLogger("tracker")

    @app.before_request
    def _before_request() -> None:
        g.req_start = time.monotonic()

    @app.after_request
    def _after_request(response):
        elapsed_ms = (time.monotonic() - getattr(g, "req_start", time.monotonic())) * 1000
        qs = f"?{request.query_string.decode()}" if request.query_string else ""
        log.info("%s %s%s -> %s (%.1fms)", request.method, request.path, qs, response.status_code, elapsed_ms)
        if log.isEnabledFor(logging.DEBUG) and request.method in ("POST", "PUT", "PATCH"):
            log.debug("Request body: %s", request.get_data(as_text=True)[:1000])
        return response

    @app.errorhandler(Exception)
    def _handle_exception(exc: Exception):
        log.exception("Unhandled error on %s %s: %s", request.method, request.path, exc)
        return jsonify({"error": "Internal server error"}), 500

    bp = Blueprint("tracker", __name__, url_prefix=prefix)

    @bp.route("/", methods=["GET"])
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @bp.route("/<path:filename>", methods=["GET"])
    def static_files(filename: str):
        return send_from_directory(FRONTEND_DIR, filename)

    @bp.route("/api/health", methods=["GET"])
    def api_health():
        return jsonify({"status": "ok", "today": date.today().isoformat()})

    @bp.route("/api/dashboard", methods=["GET"])
    def api_dashboard():
        try:
            ref_date = stats.parse_iso_date(request.args.get("date"))
        except ValueError:
            return jsonify({"error": "Invalid date format; expected YYYY-MM-DD."}), 400

        start_8d = ref_date - timedelta(days=7)
        past_6_dates = [ref_date - timedelta(days=i) for i in range(6, 0, -1)]
        grid_dates = stats.date_range(start_8d, ref_date)

        conn = db.connect(app.config["DB_PATH"])
        try:
            habits = db.list_habits(conn, include_archived=False)
            habit_ids = [h["id"] for h in habits]
            totals_map = db.get_daily_totals(
                conn, habit_ids, start_8d.isoformat(), ref_date.isoformat()
            )

            items = []
            for h in habits:
                hid = h["id"]
                day_totals = totals_map.get(hid, {})
                history_rows = db.get_target_history(conn, hid)
                grid_targets = stats.resolve_targets_for_dates(
                    grid_dates, history_rows, h["target_value"]
                )

                today_total = float(day_totals.get(ref_date.isoformat(), 0.0))
                past_6_total = sum(
                    float(day_totals.get(d.isoformat(), 0.0)) for d in past_6_dates
                )
                rec = stats.compute_recommendation(h, past_6_total, today_total)

                grid = []
                for idx, d in enumerate(grid_dates):
                    val = stats.clean_num(day_totals.get(d.isoformat(), 0.0))
                    tgt = grid_targets[idx]
                    grid.append(
                        {
                            "date": d.isoformat(),
                            "value": val,
                            "target": tgt,
                            "status": stats.status_color(val, tgt, h["habit_type"]),
                        }
                    )

                items.append(
                    {
                        **h,
                        **rec,
                        "last_8_days": grid,
                    }
                )

            return jsonify(
                {
                    "date": ref_date.isoformat(),
                    "today": date.today().isoformat(),
                    "grid_dates": [d.isoformat() for d in grid_dates],
                    "habits": items,
                }
            )
        finally:
            conn.close()

    @bp.route("/api/entries", methods=["POST"])
    def api_entries():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "JSON object body is required."}), 400

        try:
            entry_date = stats.parse_iso_date(payload.get("date")).isoformat()
        except ValueError:
            return jsonify({"error": "Invalid date format; expected YYYY-MM-DD."}), 400

        raw_entries = payload.get("entries")
        if not isinstance(raw_entries, list) or not raw_entries:
            return jsonify({"error": "entries must be a non-empty list."}), 400

        conn = db.connect(app.config["DB_PATH"])
        try:
            habits_by_id = {
                h["id"]: h for h in db.list_habits(conn, include_archived=False)
            }
            validated: list[dict[str, Any]] = []
            errors: list[str] = []

            for idx, item in enumerate(raw_entries):
                if not isinstance(item, dict):
                    errors.append(f"Entry #{idx + 1} must be an object.")
                    continue
                try:
                    hid = int(item.get("habit_id"))
                except (TypeError, ValueError):
                    errors.append(f"Entry #{idx + 1}: invalid habit_id.")
                    continue

                habit = habits_by_id.get(hid)
                if habit is None:
                    errors.append(f"Habit ID {hid} not found or is archived.")
                    continue

                raw_val = item.get("value")
                if raw_val is None or raw_val == "":
                    continue
                try:
                    val = float(raw_val)
                except (TypeError, ValueError):
                    errors.append(f"{habit['name']}: value must be a valid number.")
                    continue

                if val == 0:
                    continue

                if not stats.is_valid_increment(raw_val, habit["increment"]):
                    errors.append(
                        f"{habit['name']}: value {raw_val} must be a multiple of "
                        f"{stats.clean_num(habit['increment'])}."
                    )
                    continue

                validated.append(
                    {
                        "habit_id": hid,
                        "value": val,
                        "note": item.get("note"),
                    }
                )

            if errors:
                return jsonify({"error": "Validation failed.", "details": errors}), 400

            if not validated:
                return jsonify({"error": "No non-zero entries to submit."}), 400

            created_ids = db.add_entries(conn, entry_date, validated)
            log.info(
                "Saved %d entries for %s (ids=%s)",
                len(created_ids),
                entry_date,
                created_ids,
            )
            return jsonify(
                {
                    "saved": len(created_ids),
                    "entry_date": entry_date,
                    "ids": created_ids,
                }
            ), 201
        finally:
            conn.close()

    @bp.route("/api/history", methods=["GET"])
    def api_history():
        try:
            ref_date = stats.parse_iso_date(request.args.get("date"))
        except ValueError:
            return jsonify({"error": "Invalid date format; expected YYYY-MM-DD."}), 400

        try:
            months = max(1, min(24, int(request.args.get("months", 6))))
        except ValueError:
            return jsonify({"error": "months must be an integer."}), 400

        visible_days = max(14, int(round(months * 30.4375)))
        fetch_start = ref_date - timedelta(days=visible_days + 12)

        conn = db.connect(app.config["DB_PATH"])
        try:
            habits = db.list_habits(conn, include_archived=False)
            habit_ids = [h["id"] for h in habits]
            totals_map = db.get_daily_totals(
                conn, habit_ids, fetch_start.isoformat(), ref_date.isoformat()
            )

            series_list = []
            for h in habits:
                hid = h["id"]
                history_rows = db.get_target_history(conn, hid)
                points = stats.compute_history_series(
                    h,
                    ref_date,
                    months,
                    totals_map.get(hid, {}),
                    history_rows,
                )
                series_list.append(
                    {
                        "habit": h,
                        "points": points,
                    }
                )

            return jsonify(
                {
                    "end_date": ref_date.isoformat(),
                    "months": months,
                    "habits": series_list,
                }
            )
        finally:
            conn.close()

    @bp.route("/api/habits", methods=["GET"])
    def api_list_habits():
        include_archived = request.args.get("include_archived", "false").lower() in (
            "1",
            "true",
            "yes",
        )
        conn = db.connect(app.config["DB_PATH"])
        try:
            habits = db.list_habits(conn, include_archived=include_archived)
            return jsonify({"habits": habits})
        finally:
            conn.close()

    @bp.route("/api/habits", methods=["POST"])
    def api_create_habit():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "JSON object body is required."}), 400
        try:
            cleaned = _validate_habit_payload(payload, partial=False)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        conn = db.connect(app.config["DB_PATH"])
        try:
            habit = db.create_habit(conn, cleaned, date.today().isoformat())
            log.info("Created habit id=%s slug=%s", habit["id"], habit["slug"])
            return jsonify({"habit": habit}), 201
        finally:
            conn.close()

    @bp.route("/api/habits/<int:habit_id>", methods=["PUT"])
    def api_update_habit(habit_id: int):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "JSON object body is required."}), 400
        try:
            cleaned = _validate_habit_payload(payload, partial=True)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        conn = db.connect(app.config["DB_PATH"])
        try:
            existing = db.get_habit(conn, habit_id)
            if existing is None:
                return jsonify({"error": "Habit not found."}), 404

            eff_type = cleaned.get("habit_type", existing["habit_type"])
            eff_min = 0.0 if eff_type == "negative" else cleaned.get(
                "min_recommendation", existing["min_recommendation"]
            )
            eff_max = cleaned.get("max_recommendation", existing["max_recommendation"])
            if eff_max < eff_min:
                return jsonify(
                    {"error": "Maximum recommendation must be >= minimum recommendation."}
                ), 400

            habit = db.update_habit(conn, habit_id, cleaned, date.today().isoformat())
            log.info("Updated habit id=%s", habit_id)
            return jsonify({"habit": habit})
        finally:
            conn.close()

    @bp.route("/api/habits/<int:habit_id>/archive", methods=["POST"])
    def api_archive_habit(habit_id: int):
        conn = db.connect(app.config["DB_PATH"])
        try:
            habit = db.set_habit_archived(conn, habit_id, archived=True)
            if habit is None:
                return jsonify({"error": "Habit not found."}), 404
            log.info("Archived habit id=%s", habit_id)
            return jsonify({"habit": habit})
        finally:
            conn.close()

    @bp.route("/api/habits/<int:habit_id>/restore", methods=["POST"])
    def api_restore_habit(habit_id: int):
        conn = db.connect(app.config["DB_PATH"])
        try:
            habit = db.set_habit_archived(conn, habit_id, archived=False)
            if habit is None:
                return jsonify({"error": "Habit not found."}), 404
            log.info("Restored habit id=%s", habit_id)
            return jsonify({"habit": habit})
        finally:
            conn.close()

    app.register_blueprint(bp)

    if prefix:
        @app.route("/", methods=["GET"])
        def root_redirect():
            return redirect(f"{prefix}/")

        @app.route(prefix, methods=["GET"])
        def prefix_redirect():
            return redirect(f"{prefix}/")

    return app


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Tracker personal habit tracker backend")
    parser.add_argument(
        "--db",
        default=str(BASE_DIR / "data" / "tracker.db"),
        help="Path to SQLite3 database file (default: ./data/tracker.db)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host/interface to bind (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="Port to listen on (default: 8080)",
    )
    parser.add_argument(
        "--log-dir",
        default=str(BASE_DIR / "logs"),
        help="Directory for log files (default: ./logs)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARN", "WARNING", "ERROR"],
        help="Logging verbosity (default: INFO)",
    )
    parser.add_argument(
        "--url-prefix",
        default="/tracker",
        help="URL prefix where the app is served (default: /tracker)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    logger = configure_logging(args.log_dir, args.log_level)
    app = create_app(args.db, url_prefix=args.url_prefix, logger=logger)
    logger.info(
        "Starting Tracker backend on http://%s:%d%s (db=%s, log_level=%s)",
        args.host,
        args.port,
        app.config["URL_PREFIX"],
        args.db,
        args.log_level,
    )
    app.run(host=args.host, port=args.port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
