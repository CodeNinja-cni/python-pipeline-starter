import app
import pipeline
from measures import (
    compute_measures_summary,
    median_time_to_close,
    open_backlog,
    p90_time_to_close,
    share_closed_within_sla,
    ticket_volume,
)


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
    assert compute_measures_summary(rows, max_hours=6.0) == {
        "volume": 5,
        "median_time_to_close_hours": 5.0,
        "p90_time_to_close_hours": 8.8,
        "open_backlog": 1,
        "share_closed_within_sla": 0.75,
    }


def test_open_tickets_with_resolution_hours_do_not_skew_close_times():
    rows = [
        {"status": "Resolved", "resolution_hours": 2.0},
        {"status": "Resolved", "resolution_hours": 4.0},
        {"status": "Open", "resolution_hours": 100.0},
        {"status": "In Progress", "resolution_hours": 200.0},
    ]
    assert median_time_to_close(rows) == 3.0
    assert p90_time_to_close(rows) == 3.8
    assert open_backlog(rows) == 2


def test_is_closed_boolean_flag_is_respected():
    rows = [
        {"is_closed": True, "resolution_hours": 10.0, "status": "Open"},
        {"is_closed": False, "resolution_hours": 10.0, "status": "Resolved"},
    ]
    assert open_backlog(rows) == 1
    assert median_time_to_close(rows) == 10.0


def test_timezone_aware_and_notebook_date_formats():
    rows = [
        {"CREATED": "2025-11-01T09:00:00+05:30", "CLOSED": "2025-11-01 05:30:00", "STATE": "Closed"},
        {"CREATED": "02-11-2025 09:00", "CLOSED": "02/11/25 01:00 PM", "STATE": "Closed"},
    ]
    # First ticket: 09:00 IST is 03:30 UTC, closed 05:30 UTC, so 2 hours.
    # Second ticket: 09:00 to 13:00, so 4 hours. Median of [2, 4] is 3.
    assert median_time_to_close(rows) == 3.0


def test_dashboard_and_pipeline_use_canonical_measures():
    # Importing app must not run the Streamlit UI (main() guard).
    assert app.ticket_volume is ticket_volume
    assert app.median_time_to_close is median_time_to_close
    assert app.p90_time_to_close is p90_time_to_close
    assert app.open_backlog is open_backlog
    assert app.share_closed_within_sla is share_closed_within_sla
    assert pipeline.compute_measures_summary is compute_measures_summary


def test_dashboard_demo_fallback_is_labelled_and_consistent(tmp_path):
    df, is_demo = app.load_data(tmp_path / "missing.parquet")
    assert is_demo is True
    open_rows = df[df["status"] != "Resolved"]
    assert open_rows["resolution_hours"].isna().all()
