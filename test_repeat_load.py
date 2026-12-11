from pathlib import Path

import duckdb
import pytest

from src.loader import load_month_file, load_month_with_rejects

SAMPLE = (
    "TICKET_ID,CREATED,CLOSED,ISSUE,AREA,STATE,VIA,CUST_ID,PLAN\n"
    "T1,2025-11-01 09:00:00,2025-11-01 11:00:00,Slow Speed,Kochi,Closed,Web,C1,Fiber100\n"
    "T2,2025-11-01 10:30:00,,No Internet,Kochi,Open,Phone,C2,Fiber200\n"
    ",2025-11-01 12:00:00,,Slow Speed,Kochi,Open,Web,C3,Fiber100\n"
)


def _write(tmp_path: Path, text: str = SAMPLE, name: str = "TB_tickets_2025_11.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _count(db_path: Path, table: str) -> int:
    with duckdb.connect(str(db_path), read_only=True) as con:
        return con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]


def test_repeat_load_keeps_row_count_unchanged(tmp_path):
    month_file = _write(tmp_path)
    db_path = tmp_path / "test.duckdb"
    assert load_month_file(month_file, db_path) == 2
    assert load_month_file(month_file, db_path) == 2
    assert _count(db_path, "tickets_raw") == 2
    assert _count(db_path, "rejects") == 1


def test_reload_with_now_closed_ticket_updates_it(tmp_path):
    db_path = tmp_path / "test.duckdb"
    load_month_file(_write(tmp_path), db_path)
    updated = SAMPLE.replace(
        "T2,2025-11-01 10:30:00,,No Internet,Kochi,Open",
        "T2,2025-11-01 10:30:00,2025-11-02 10:30:00,No Internet,Kochi,Closed",
    )
    load_month_file(_write(tmp_path, updated), db_path)
    assert _count(db_path, "tickets_raw") == 2
    with duckdb.connect(str(db_path), read_only=True) as con:
        closed = con.execute(
            "SELECT \"CLOSED\", \"STATE\" FROM tickets_raw WHERE \"TICKET_ID\" = 'T2'"
        ).fetchone()
    assert closed == ("2025-11-02 10:30:00", "Closed")


def test_rejects_get_reason_codes(tmp_path):
    db_path = tmp_path / "test.duckdb"
    result = load_month_with_rejects(_write(tmp_path), db_path)
    assert result == {"raw_file_rows": 3, "loaded_rows": 2, "rejected_rows": 1}
    with duckdb.connect(str(db_path), read_only=True) as con:
        codes = [r[0] for r in con.execute("SELECT reason_code FROM rejects").fetchall()]
    assert codes == ["MISSING_TICKET_ID"]


def test_missing_required_column_is_a_clear_error(tmp_path):
    bad = _write(tmp_path, "TICKET_ID,CREATED\nT1,2025-11-01 09:00:00\n", name="bad.csv")
    with pytest.raises(ValueError, match="missing required column"):
        load_month_file(bad, tmp_path / "test.duckdb")


def test_missing_optional_columns_still_load(tmp_path):
    minimal = (
        "TICKET_ID,CREATED,CLOSED,ISSUE,AREA,STATE\n"
        "T1,2025-11-01 09:00:00,2025-11-01 11:00:00,Slow Speed,Kochi,Closed\n"
    )
    db_path = tmp_path / "test.duckdb"
    assert load_month_file(_write(tmp_path, minimal), db_path) == 1
