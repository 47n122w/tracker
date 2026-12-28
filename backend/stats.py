"""Calculations for validation, recommendations, status colors, and rolling stats."""

from __future__ import annotations

import math
import statistics
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any


def clean_num(value: float, places: int = 4) -> float:
    """Round floats to eliminate binary floating-point noise like 0.30000000000000004."""
    rounded = round(float(value), places)
    return 0.0 if rounded == 0 else rounded


def is_valid_increment(value: Any, increment: float) -> bool:
    """Check whether value is a finite exact multiple of increment using Decimal."""
    if isinstance(value, bool):
        return False
    try:
        dec_val = Decimal(str(value))
        dec_inc = Decimal(str(increment))
    except (InvalidOperation, ValueError, TypeError):
        return False
    if not dec_val.is_finite() or not dec_inc.is_finite() or dec_inc <= 0:
        return False
    # Zero is technically a multiple, though callers may skip zero-value deltas.
    remainder = dec_val % dec_inc
    return remainder == 0


def status_color(value: float, target: float, habit_type: str) -> str:
    """Return 'green', 'yellow', or 'red' based on spec rules."""
    if habit_type == "negative":
        if target <= 0:
            return "green" if value <= 0 else "red"
        if value <= target + 1e-9:
            return "green"
        if value <= target * 1.2 + 1e-9:
            return "yellow"
        return "red"

    # positive habit
    if target <= 0:
        return "green" if value >= 0 else "red"
    if value + 1e-9 >= target:
        return "green"
    if value + 1e-9 >= target * 0.8:
        return "yellow"
    return "red"


def date_range(start: date, end: date) -> list[date]:
    """Return inclusive list of dates from start to end."""
    days = (end - start).days
    return [start + timedelta(days=offset) for offset in range(days + 1)]


def resolve_targets_for_dates(
    dates: list[date],
    history_rows: list[tuple[str, float, int]],
    fallback_target: float,
) -> list[float]:
    """
    Map each date to the active target value on that date.
    When multiple history rows share the same effective_date, the latest id wins.
    Dates before the earliest recorded row use that earliest row's target.
    """
    if not history_rows:
        return [clean_num(fallback_target) for _ in dates]

    # Collapse multiple changes on the same date so the last one wins.
    effective_by_day: dict[str, float] = {}
    for eff_date, tgt, _row_id in history_rows:
        effective_by_day[eff_date] = float(tgt)
    sorted_changes = sorted(effective_by_day.items(), key=lambda pair: pair[0])

    first_target = sorted_changes[0][1]
    resolved: list[float] = []
    idx = -1
    for d in dates:
        d_str = d.isoformat()
        while idx + 1 < len(sorted_changes) and sorted_changes[idx + 1][0] <= d_str:
            idx += 1
        current = sorted_changes[idx][1] if idx >= 0 else first_target
        resolved.append(clean_num(current))
    return resolved


def compute_recommendation(
    habit: dict[str, Any], past_6_total: float, today_total: float
) -> dict[str, float]:
    """
    Compute trailing 7-day accumulation and today's recommended/remaining values.

    - today's recommended total = clamp(weekly_target - past_6_days_total, min, max)
      (with min = 0 for negative habits)
    - remaining today = max(0, recommended_today - today_total)
    """
    target = float(habit["target_value"])
    weekly_target = target * 7.0
    rolling_7_total = past_6_total + today_total
    effective_min = 0.0 if habit["habit_type"] == "negative" else float(habit["min_recommendation"])
    max_rec = float(habit["max_recommendation"])

    raw_needed_for_today = weekly_target - past_6_total
    recommended_today = min(max(raw_needed_for_today, effective_min), max_rec)
    remaining_today = max(0.0, recommended_today - today_total)

    return {
        "weekly_target": clean_num(weekly_target),
        "past_6_days_total": clean_num(past_6_total),
        "today_total": clean_num(today_total),
        "rolling_7_day_total": clean_num(rolling_7_total),
        "recommended_today": clean_num(recommended_today),
        "remaining_today": clean_num(remaining_today),
    }


def compute_history_series(
    habit: dict[str, Any],
    end_date: date,
    months: int,
    totals_by_date: dict[str, float],
    history_rows: list[tuple[str, float, int]],
) -> list[dict[str, Any]]:
    """
    Build historical daily series over `months` (approx 30 days/month) ending on end_date,
    including trailing 14-day rolling mean and +/- 0.5 standard deviation band.
    """
    visible_days = max(14, int(round(months * 30.4375)))
    visible_start = end_date - timedelta(days=visible_days - 1)
    # Include 13 extra leading days so the first visible point has a full 14-day window.
    calc_start = visible_start - timedelta(days=13)

    all_dates = date_range(calc_start, end_date)
    all_values = [clean_num(totals_by_date.get(d.isoformat(), 0.0)) for d in all_dates]
    all_targets = resolve_targets_for_dates(all_dates, history_rows, habit["target_value"])

    series: list[dict[str, Any]] = []
    for i in range(13, len(all_dates)):
        window = all_values[i - 13 : i + 1]
        mean = statistics.fmean(window)
        sd = statistics.pstdev(window)
        half_sd = 0.5 * sd
        val = all_values[i]
        tgt = all_targets[i]
        color = status_color(val, tgt, habit["habit_type"])
        low = mean - half_sd
        if habit["habit_type"] == "positive" and low < 0:
            low = 0.0
        if habit["habit_type"] == "negative" and low < 0:
            low = 0.0

        series.append(
            {
                "date": all_dates[i].isoformat(),
                "value": val,
                "target": tgt,
                "status": color,
                "rolling_mean": clean_num(mean, 2),
                "rolling_sd_low": clean_num(low, 2),
                "rolling_sd_high": clean_num(mean + half_sd, 2),
            }
        )
    return series


def parse_iso_date(value: str | None, fallback: date | None = None) -> date:
    """Parse YYYY-MM-DD strictly, defaulting to fallback or today."""
    if not value:
        return fallback or date.today()
    return date.fromisoformat(value)


def validate_finite_number(value: Any, field_name: str, allow_zero: bool = True) -> float:
    """Validate and convert JSON number input."""
    if isinstance(value, bool) or value is None or value == "":
        raise ValueError(f"{field_name} is required.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a valid number.") from exc
    if not math.isfinite(num):
        raise ValueError(f"{field_name} must be a finite number.")
    if not allow_zero and num <= 0:
        raise ValueError(f"{field_name} must be greater than 0.")
    if allow_zero and num < 0:
        raise ValueError(f"{field_name} cannot be negative.")
    return num
