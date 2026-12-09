import importlib.util

import pytest

from measures import (
    compute_measures_summary,
    median_time_to_close,
    open_backlog,
    p90_time_to_close,
    share_closed_within_sla,
    ticket_volume,
)
import pipeline


def test_five_measures_against_known_rows():
    rows = [
        {"TICKET_ID": "1", "CREATED": "2025-11-01 00:00:00", "CLOSED": "2025-11-01 02:00:00", "STATE": "Closed"},
        {"TICKET_ID": "2", "CREATED": "2025-11-01 00:00:00", "CLOSED": "2025-11-01 04:00:00", "STATE": "Closed"},
        {"TICKET_ID": "3", "CREATED": "2025-11-01 00:00:00", "CLOSED": "2025-11-01 06:00:00", "STATE": "Closed"},
        {"TICKET_ID": "4", "CREATED": "2025-11-01 00:00:00", "CLOSED": "2025-11-01 10:00:00", "STATE": "Closed"},
        {"TICKET_ID": "5", "CREATED": "2025-11-01 08:00:00", "CLOSED": "", "STATE": "Open"},
    ]

    assert ticket_volume(rows) == 5
    assert median_time_to_close(rows) == 5.0
    assert p90_time_to_close(rows) == 8.8
    assert open_backlog(rows) == 1
    assert share_closed_within_sla(rows, max_hours=6.0) == 0.75

    summary = compute_measures_summary(rows, max_hours=6.0)
    assert summary == {
        "volume": 5,
        "median_time_to_close_hours": 5.0,
        "p90_time_to_close_hours": 8.8,
        "open_backlog": 1,
        "share_closed_within_sla": 0.75,
    }


def test_dashboard_and_pipeline_use_canonical_measures():
    for pkg in ("numpy", "pandas", "plotly", "streamlit"):
        if importlib.util.find_spec(pkg) is None:
            pytest.skip(f"Optional dashboard dependency '{pkg}' not installed")

    import app

    assert app.ticket_volume is ticket_volume
    assert app.median_time_to_close is median_time_to_close
    assert app.p90_time_to_close is p90_time_to_close
    assert app.open_backlog is open_backlog
    assert app.share_closed_within_sla is share_closed_within_sla
    assert pipeline.compute_measures_summary is compute_measures_summary
