from pathlib import Path

import duckdb

from src.build_tables import run_sql_tables
from src.loader import load_month_file

REPO_ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = REPO_ROOT / "sql"
EXPECTED_TABLES = ["dim_category", "fact_tickets", "daily_tickets"]


def test_sql_files_have_grain_comments():
    for name in EXPECTED_TABLES:
        sql_file = SQL_DIR / f"{name}.sql"
        assert sql_file.exists(), f"Missing {sql_file}"
        lines = [
            line.strip()
            for line in sql_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert lines, f"{sql_file} is empty"
        assert lines[0].startswith("--"), f"{sql_file} must start with a SQL comment"
        assert "grain:" in lines[0].lower(), f"{sql_file} header comment must state its grain"


def test_build_fact_dim_and_daily_tables(tmp_path):
    sample_csv = tmp_path / "TB_tickets_2025_11.csv"
    sample_csv.write_text(
        "TICKET_ID,CREATED,CLOSED,ISSUE,AREA,STATE,VIA,CUST_NAME,PHONE,CUST_ID,PLAN\n"
        "T1,2025-11-01 09:00:00,2025-11-01 11:00:00,Slow Speed,Kochi,Closed,Web,Alice,9999999999,C1,Fiber100\n"
        "T2,2025-11-01 10:30:00,,No Internet,Kochi,Open,Phone,Bob,8888888888,C2,Fiber200\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "test.duckdb"
    load_month_file(sample_csv, db_path)
    # No sql_dir argument: the default must resolve relative to the repo,
    # not the current working directory.
    counts = run_sql_tables(db_path)

    assert set(counts.keys()) == set(EXPECTED_TABLES)
    assert counts["dim_category"] == 2
    assert counts["fact_tickets"] == 2
    assert counts["daily_tickets"] == 2

    with duckdb.connect(str(db_path), read_only=True) as con:
        fact_cols = {
            row[1] for row in con.execute("PRAGMA table_info('fact_tickets')").fetchall()
        }
        assert "CUST_NAME" not in fact_cols
        assert "PHONE" not in fact_cols
        hours = con.execute(
            "SELECT resolution_hours FROM fact_tickets WHERE ticket_id = 'T1'"
        ).fetchone()[0]
        assert hours == 2.0
