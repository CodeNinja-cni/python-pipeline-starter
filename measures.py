"""Canonical metric definitions for Tarang Broadband ticket analysis."""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any, Iterable, Mapping

import pandas as pd

_TIMESTAMP_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%SZ",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%Y-%m-%d",
)


def _is_missing(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    if isinstance(value, str) and value.strip().lower() in {"", "na", "n/a", "null", "none", "nan"}:
        return True
    return False


def _parse_dt(value: Any) -> datetime | None:
    if _is_missing(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass
    for fmt in _TIMESTAMP_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _get_field(row: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in row and not _is_missing(row[key]):
            return row[key]
        lower = key.lower()
        if lower in row and not _is_missing(row[lower]):
            return row[lower]
    return None


def _iter_rows(rows: Iterable[Mapping[str, Any]] | pd.DataFrame) -> Iterable[Mapping[str, Any]]:
    if isinstance(rows, pd.DataFrame):
        return rows.to_dict(orient="records")
    return rows


def _is_closed_row(row: Mapping[str, Any]) -> bool:
    closed_dt = _parse_dt(_get_field(row, "CLOSED", "closed_at", "closed_date"))
    if closed_dt is not None:
        return True
    is_closed_flag = _get_field(row, "is_closed")
    if isinstance(is_closed_flag, bool):
        return is_closed_flag
    state = str(_get_field(row, "STATE", "state", "status") or "").strip().lower()
    return state in {"closed", "resolved", "completed"}


def _resolution_hours(row: Mapping[str, Any]) -> float | None:
    direct_hours = _get_field(row, "resolution_hours")
    if direct_hours is not None and not isinstance(direct_hours, bool):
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
    durations = [h for r in _iter_rows(rows) if (h := _resolution_hours(r)) is not None]
    return _percentile(durations, 0.50)


def p90_time_to_close(rows: Iterable[Mapping[str, Any]] | pd.DataFrame) -> float | None:
    """Return the 90th percentile time to close (in hours) for closed tickets."""
    durations = [h for r in _iter_rows(rows) if (h := _resolution_hours(r)) is not None]
    return _percentile(durations, 0.90)


def open_backlog(rows: Iterable[Mapping[str, Any]] | pd.DataFrame) -> int:
    """Return the count of tickets that remain open or unclosed."""
    return sum(1 for r in _iter_rows(rows) if not _is_closed_row(r))


def share_closed_within_sla(
    rows: Iterable[Mapping[str, Any]] | pd.DataFrame, max_hours: float = 24.0
) -> float | None:
    """Return the share (0.0 to 1.0) of closed tickets resolved within max_hours."""
    closed_durations = [
        h for r in _iter_rows(rows) if _is_closed_row(r) and (h := _resolution_hours(r)) is not None
    ]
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
