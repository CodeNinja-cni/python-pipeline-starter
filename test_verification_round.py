"""Regression tests from the independent verification round.

The headline case: real monthly files use timestamp formats like
21-11-2025 10:10 and 21/11/25 09:00 AM. The validator always accepted
them, but storing the raw text meant DuckDB turned them into NULL or
year 0021. These tests run those formats through the whole pipeline.
"""

from datetime import date, datetime

import duckdb
import numpy as np
import pandas as pd

import app
import pipeline
from measures import _is_missing, _resolution_hours, open_backlog
from src.loader import load_month_with_rejects

HEADER = "TICKET_ID,CREATED,CLOSED,ISSUE,AREA,STATE,VIA,CUST_NAME,PHONE,CUST_ID,PLAN\n"


def test_real_date_formats_end_to_end(tmp_path):
    csv_file = tmp_path / "TB_tickets_2025_11.csv"
    csv_file.write_text(
        HEADER
        + "TB103885,21-11-2025 10:10,21-11-2025 14:37,Slow Speed,Kochi,Closed,Web,Alice,9999999999,C1,Fiber100\n"
        + "TB103886,21/11/25 09:00 AM,21/11/25 01:00 PM,No Internet,Kochi,Closed,Phone,Bob,8888888888,C2,Fiber200\n"
        + "TB103887,22-11-2025 08:00,,Slow Speed,Kochi,Open,Web,Carol,7777777777,C3,Fiber100\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "civic.duckdb"
    gold_path = tmp_path / "gold" / "fact_service_requests.parquet"
    result = pipeline.run_pipeline(csv_file, db_path, gold_path, max_hours=24.0)

    assert result["loaded_rows"] == 3
    assert result["rejected_rows"] == 0
    # Durations: 4.45h and 4.0h, median 4.225, one open ticket.
    assert result["summary"]["volume"] == 3
    assert result["summary"]["median_time_to_close_hours"] == 4.225
    assert result["summary"]["open_backlog"] == 1
    assert result["summary"]["share_closed_within_sla"] == 1.0

    with duckdb.connect(str(db_path), read_only=True) as con:
        rows = con.execute(
            "SELECT ticket_id, created_at, closed_at, resolution_hours, is_closed "
            "FROM fact_tickets ORDER BY ticket_id"
        ).fetchall()
        raw = con.execute(
            'SELECT "TICKET_ID", "CREATED", "CLOSED" FROM tickets_raw ORDER BY "TICKET_ID"'
        ).fetchall()
    assert rows[0] == ("TB103885", datetime(2025, 11, 21, 10, 10), datetime(2025, 11, 21, 14, 37), 4.45, True)
    assert rows[1] == ("TB103886", datetime(2025, 11, 21, 9, 0), datetime(2025, 11, 21, 13, 0), 4.0, True)
    assert rows[2][0] == "TB103887" and rows[2][2] is None and rows[2][4] is False
    # Stored raw timestamps are normalized ISO text.
    assert raw[0][1:] == ("2025-11-21 10:10:00", "2025-11-21 14:37:00")
    assert raw[1][1:] == ("2025-11-21 09:00:00", "2025-11-21 13:00:00")
    assert raw[2][2] == ""

    gold = pd.read_parquet(gold_path)
    assert len(gold) == 3
    by_id = gold.set_index("request_id")
    assert by_id.loc["TB103885", "resolution_hours"] == 4.45
    assert by_id.loc["TB103886", "resolution_hours"] == 4.0
    assert bool(by_id.loc["TB103887", "is_closed"]) is False


def test_whitespace_ticket_id_upserts_as_one_row(tmp_path):
    db_path = tmp_path / "civic.duckdb"
    first = tmp_path / "TB_tickets_2025_11.csv"
    first.write_text(
        HEADER + " T1 ,2025-11-01 09:00:00,,Slow Speed,Kochi,Open,Web,Alice,9999999999,C1,Fiber100\n",
        encoding="utf-8",
    )
    second = tmp_path / "TB_tickets_2025_12.csv"
    second.write_text(
        HEADER + "T1,2025-11-01 09:00:00,2025-11-01 11:00:00,Slow Speed,Kochi,Closed,Web,Alice,9999999999,C1,Fiber100\n",
        encoding="utf-8",
    )
    load_month_with_rejects(first, db_path)
    load_month_with_rejects(second, db_path)
    with duckdb.connect(str(db_path), read_only=True) as con:
        rows = con.execute('SELECT "TICKET_ID", "STATE", "CLOSED" FROM tickets_raw').fetchall()
    assert rows == [("T1", "Closed", "2025-11-01 11:00:00")]


def test_rejects_table_has_no_pii_or_source_month(tmp_path):
    csv_file = tmp_path / "TB_tickets_2025_11.csv"
    csv_file.write_text(
        HEADER
        + ",2025-11-01 09:00:00,,Slow Speed,Kochi,Open,Web,Secret Name,1234567890,C1,Fiber100\n"
        + "T2,2025-11-01 09:00:00,2025-11-01 11:00:00,Slow Speed,Kochi,Closed,Web,Alice,9999999999,C2,Fiber100\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "civic.duckdb"
    result = load_month_with_rejects(csv_file, db_path)
    assert result == {"raw_file_rows": 2, "loaded_rows": 1, "rejected_rows": 1}
    with duckdb.connect(str(db_path), read_only=True) as con:
        reject_cols = {row[1] for row in con.execute("PRAGMA table_info('rejects')").fetchall()}
        reject_values = con.execute("SELECT * FROM rejects").fetchall()
        raw_cols = {row[1] for row in con.execute("PRAGMA table_info('tickets_raw')").fetchall()}
    assert "CUST_NAME" not in reject_cols
    assert "PHONE" not in reject_cols
    assert "source_month" not in reject_cols
    assert "source_file" in reject_cols and "reason_code" in reject_cols
    flat = {str(v) for row in reject_values for v in row}
    assert "Secret Name" not in flat and "1234567890" not in flat
    # PII is still available in the raw table for the valid row.
    assert "CUST_NAME" in raw_cols and "PHONE" in raw_cols


def test_reserved_columns_in_input_do_not_crash_loader(tmp_path):
    csv_file = tmp_path / "TB_tickets_2025_11.csv"
    csv_file.write_text(
        "source_month,source_file,reason_code," + HEADER
        + "bogus,bogus.csv,BOGUS,T1,2025-11-01 09:00:00,2025-11-01 11:00:00,Slow Speed,Kochi,Closed,Web,Alice,9999999999,C1,Fiber100\n"
        + "bogus,bogus.csv,BOGUS,,2025-11-01 09:00:00,,Slow Speed,Kochi,Open,Web,Bob,8888888888,C2,Fiber100\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "civic.duckdb"
    result = load_month_with_rejects(csv_file, db_path)
    assert result == {"raw_file_rows": 2, "loaded_rows": 1, "rejected_rows": 1}
    with duckdb.connect(str(db_path), read_only=True) as con:
        raw = con.execute('SELECT source_month, "TICKET_ID" FROM tickets_raw').fetchall()
        rejects = con.execute("SELECT source_file, reason_code FROM rejects").fetchall()
    # Pipeline-owned values win over whatever the input file claimed.
    assert raw == [("TB_tickets_2025_11", "T1")]
    assert rejects == [("TB_tickets_2025_11.csv", "MISSING_TICKET_ID")]


def test_numpy_bool_is_closed_flag_is_respected():
    # Assert each row on its own. A combined assertion over both rows can
    # pass while both are wrong, because the errors cancel out. That is
    # exactly how this bug survived the first verification round: on
    # NumPy 2.x the type name is "bool", not "bool_".
    r_false = {"is_closed": np.bool_(False), "status": "Resolved", "resolution_hours": 5.0}
    r_true = {"is_closed": np.bool_(True), "status": "Open", "resolution_hours": 5.0}
    assert open_backlog([r_false]) == 1
    assert open_backlog([r_true]) == 0
    # A boolean is a flag, not a duration: True must not become 1.0 hours.
    assert _resolution_hours({"resolution_hours": np.bool_(True)}) is None
    assert _resolution_hours({"resolution_hours": np.bool_(False)}) is None
    # And a False flag is a real value, not missing data.
    assert _is_missing(np.bool_(False)) is False
    assert _is_missing(np.bool_(True)) is False


def test_uppercase_reserved_and_lowercase_pii_headers_load_cleanly(tmp_path):
    # DuckDB column names are case-insensitive, so SOURCE_MONTH in the
    # input is the same column as the pipeline-owned source_month.
    # Matching reserved and personal-data columns case-sensitively used to
    # crash the load with a DuckDB CatalogException.
    csv_file = tmp_path / "TB_tickets_2025_11.csv"
    csv_file.write_text(
        "SOURCE_MONTH,Source_File,REASON_CODE,"
        "TICKET_ID,CREATED,CLOSED,ISSUE,AREA,STATE,VIA,cust_name,phone,CUST_ID,PLAN\n"
        "bogus,bogus.csv,BOGUS,T1,2025-11-01 09:00:00,2025-11-01 11:00:00,"
        "Slow Speed,Kochi,Closed,Web,Alice,9999999999,C1,Fiber100\n"
        "bogus,bogus.csv,BOGUS,,2025-11-01 09:00:00,,Slow Speed,Kochi,Open,"
        "Web,Secret Name,1234567890,C2,Fiber100\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "civic.duckdb"
    result = load_month_with_rejects(csv_file, db_path)
    assert result == {"raw_file_rows": 2, "loaded_rows": 1, "rejected_rows": 1}
    with duckdb.connect(str(db_path), read_only=True) as con:
        raw = con.execute(
            'SELECT source_month, "TICKET_ID", "CUST_NAME", "PHONE" FROM tickets_raw'
        ).fetchall()
        reject_cols = {
            row[1].lower() for row in con.execute("PRAGMA table_info('rejects')").fetchall()
        }
        rejects = con.execute("SELECT source_file, reason_code FROM rejects").fetchall()
        reject_values = con.execute("SELECT * FROM rejects").fetchall()
    # Pipeline-owned values win, and lowercase PII headers are stored under
    # their canonical names in the raw table.
    assert raw == [("TB_tickets_2025_11", "T1", "Alice", "9999999999")]
    assert rejects == [("TB_tickets_2025_11.csv", "MISSING_TICKET_ID")]
    # Personal data never reaches rejects, whatever case the header used.
    assert "cust_name" not in reject_cols and "phone" not in reject_cols
    assert "source_month" not in reject_cols
    flat = {str(v) for row in reject_values for v in row}
    assert "Secret Name" not in flat and "1234567890" not in flat


def test_lowercase_known_headers_are_canonicalized(tmp_path):
    csv_file = tmp_path / "TB_tickets_2025_11.csv"
    csv_file.write_text(
        "ticket_id,created,closed,issue,area,state,via,cust_id,plan\n"
        "T1,2025-11-01 09:00:00,2025-11-01 11:00:00,Slow Speed,Kochi,Closed,Web,C1,Fiber100\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "civic.duckdb"
    result = load_month_with_rejects(csv_file, db_path)
    assert result == {"raw_file_rows": 1, "loaded_rows": 1, "rejected_rows": 0}
    with duckdb.connect(str(db_path), read_only=True) as con:
        raw = con.execute('SELECT "TICKET_ID", "STATE" FROM tickets_raw').fetchall()
    assert raw == [("T1", "Closed")]


def test_resolve_date_range_handles_cleared_widget():
    low, high = date(2025, 11, 1), date(2025, 11, 30)
    assert app.resolve_date_range((), low, high) == (low, high)
    assert app.resolve_date_range((low,), low, high) == (low, low)
    assert app.resolve_date_range((low, high), low, high) == (low, high)
    assert app.resolve_date_range(low, low, high) == (low, low)
