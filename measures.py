"""Canonical metric definitions for CivicPulse ticket analysis.

All five measures are defined here and only here. The pipeline and the
dashboard both import from this module so the numbers can never drift apart.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd

_TIMESTAMP_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%SZ",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%d/%m/%y %I:%M %p",
    "%d/%m/%Y %I:%M %p",
    "%Y-%m-%d",
)

_CLOSED_STATES = {"closed", "resolved", "completed", "done"}


def _is_bool_like(value: Any) -> bool:
    """True for Python bool and numpy bool scalars.

    Checked by type module and name so this module does not need to import
    numpy. NumPy 1.x calls the type "bool_"; NumPy 2.x calls it "bool"
    (with module "numpy", which keeps it distinct from the builtin).
    """
    if isinstance(value, bool):
        return True
    value_type = type(value)
    return value_type.__module__ == "numpy" and value_type.__name__ in {"bool", "bool_"}


def _is_missing(value: Any) -> bool:
    # Booleans are real values (for example is_closed=True), not missing data.
    if value is None:
        return True
    if _is_bool_like(value):
        return False
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return isinstance(value, str) and value.strip().lower() in {
        "", "na", "n/a", "null", "none", "nan"
    }


def _to_naive_utc(value: datetime) -> datetime:
    """Normalize timezone-aware datetimes to naive UTC so subtraction never crashes."""
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def _parse_dt(value: Any) -> datetime | None:
    if _is_missing(value) or _is_bool_like(value):
        return None
    if isinstance(value, pd.Timestamp):
        return _to_naive_utc(value.to_pydatetime())
    if isinstance(value, datetime):
        return _to_naive_utc(value)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    text = str(value).strip()
    try:
        return _to_naive_utc(datetime.fromisoformat(text))
    except ValueError:
        pass
    for fmt in _TIMESTAMP_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _get_field(row: Mapping[str, Any], *keys: str) -> Any:
    lowered = {str(k).lower(): v for k, v in row.items()}
    for key in keys:
        value = lowered.get(key.lower())
        if not _is_missing(value):
            return value
    return None


def _iter_rows(rows: Iterable[Mapping[str, Any]] | pd.DataFrame) -> Iterable[Mapping[str, Any]]:
    if isinstance(rows, pd.DataFrame):
        return rows.to_dict(orient="records")
    return rows


def _is_closed_row(row: Mapping[str, Any]) -> bool:
    flag = _get_field(row, "is_closed")
    if _is_bool_like(flag):
        return bool(flag)
    if isinstance(flag, str) and flag.strip().lower() in {"true", "false", "1", "0", "yes", "no"}:
        return flag.strip().lower() in {"true", "1", "yes"}
    if _parse_dt(_get_field(row, "CLOSED", "closed_at", "closed_date")) is not None:
        return True
    state = str(_get_field(row, "STATE", "state", "status") or "").strip().lower()
    return state in _CLOSED_STATES


def _resolution_hours(row: Mapping[str, Any]) -> float | None:
    direct_hours = _get_field(row, "resolution_hours")
    if direct_hours is not None and not _is_bool_like(direct_hours):
        try:
            hours = float(direct_hours)
            if math.isfinite(hours) and hours >= 0:
                return hours
        except (TypeError, ValueError):
            pass
    created_dt = _parse_dt(_get_field(row, "CREATED", "created_at", "created_date"))
    closed_dt = _parse_dt(_get_field(row, "CLOSED", "closed_at", "closed_date"))
    if created_dt is None or closed_dt is None:
        return None
    hours = (closed_dt - created_dt).total_seconds() / 3600.0
    return hours if hours >= 0 else None


def _closed_durations(rows: Iterable[Mapping[str, Any]] | pd.DataFrame) -> list[float]:
    """Resolution hours for closed tickets only. Open tickets never count here,
    even if a stray resolution_hours value is present on the row."""
    return [
        h
        for r in _iter_rows(rows)
        if _is_closed_row(r) and (h := _resolution_hours(r)) is not None
    ]


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 4)
    pos = (len(ordered) - 1) * pct
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return round(ordered[lo], 4)
    interpolated = ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)
    return round(interpolated, 4)


def ticket_volume(rows: Iterable[Mapping[str, Any]] | pd.DataFrame) -> int:
    """Return total ticket volume across the provided rows."""
    return sum(1 for _ in _iter_rows(rows))


def median_time_to_close(rows: Iterable[Mapping[str, Any]] | pd.DataFrame) -> float | None:
    """Return the median time to close (in hours) for closed tickets."""
    return _percentile(_closed_durations(rows), 0.50)


def p90_time_to_close(rows: Iterable[Mapping[str, Any]] | pd.DataFrame) -> float | None:
    """Return the 90th percentile time to close (in hours) for closed tickets."""
    return _percentile(_closed_durations(rows), 0.90)


def open_backlog(rows: Iterable[Mapping[str, Any]] | pd.DataFrame) -> int:
    """Return the count of tickets that remain open or unclosed."""
    return sum(1 for r in _iter_rows(rows) if not _is_closed_row(r))


def share_closed_within_sla(
    rows: Iterable[Mapping[str, Any]] | pd.DataFrame, max_hours: float = 24.0
) -> float | None:
    """Return the share (0.0 to 1.0) of closed tickets resolved within max_hours."""
    closed_durations = _closed_durations(rows)
    if not closed_durations:
        return None
    within_sla = sum(1 for h in closed_durations if h <= max_hours)
    return round(within_sla / len(closed_durations), 4)


def compute_measures_summary(
    rows: Iterable[Mapping[str, Any]] | pd.DataFrame, max_hours: float = 24.0
) -> dict[str, int | float | None]:
    """Compute all five canonical ticket measures from a single source."""
    materialized = list(_iter_rows(rows))
    return {
        "volume": ticket_volume(materialized),
        "median_time_to_close_hours": median_time_to_close(materialized),
        "p90_time_to_close_hours": p90_time_to_close(materialized),
        "open_backlog": open_backlog(materialized),
        "share_closed_within_sla": share_closed_within_sla(materialized, max_hours=max_hours),
    }
