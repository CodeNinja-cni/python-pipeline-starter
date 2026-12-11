"""Build the warehouse tables (dim, fact, daily) from tickets_raw."""

from __future__ import annotations

from pathlib import Path

import duckdb

from src.validation import OPTIONAL_COLUMNS, REQUIRED_COLUMNS

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SQL_DIR = REPO_ROOT / "sql"

SQL_EXECUTION_ORDER = [
    "dim_category.sql",
    "fact_tickets.sql",
    "daily_tickets.sql",
]


def _ensure_raw_schema(con: duckdb.DuckDBPyConnection) -> None:
    tables = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
    if "tickets_raw" not in tables:
        raise RuntimeError(
            "tickets_raw table does not exist yet. Load at least one monthly "
            "CSV with the loader (or run pipeline.py) before building tables."
        )
    existing = {row[1] for row in con.execute("PRAGMA table_info('tickets_raw')").fetchall()}
    for col in REQUIRED_COLUMNS + OPTIONAL_COLUMNS + ["source_month"]:
        if col not in existing:
            con.execute(f'ALTER TABLE tickets_raw ADD COLUMN "{col}" VARCHAR')


def run_sql_tables(
    db_path: str | Path, sql_dir: str | Path | None = None
) -> dict[str, int]:
    """Execute dimension, fact, and daily SQL scripts and return row counts.

    The SQL directory defaults to the repo's sql/ folder, resolved from this
    file's location, so this works from any current working directory. All
    three scripts run in one transaction: either every table is rebuilt or
    none of them changes.
    """
    sql_path = Path(sql_dir) if sql_dir is not None else DEFAULT_SQL_DIR
    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    scripts: list[tuple[str, str]] = []
    for filename in SQL_EXECUTION_ORDER:
        script_file = sql_path / filename
        if not script_file.exists():
            raise FileNotFoundError(f"Missing SQL script: {script_file}")
        scripts.append((script_file.stem, script_file.read_text(encoding="utf-8")))

    counts: dict[str, int] = {}
    with duckdb.connect(str(db_file)) as con:
        _ensure_raw_schema(con)
        con.execute("BEGIN TRANSACTION")
        try:
            for table_name, sql_text in scripts:
                con.execute(sql_text)
                counts[table_name] = int(
                    con.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
                )
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    return counts


def export_gold_parquet(db_path: str | Path, gold_path: str | Path) -> int:
    """Export fact_tickets to the Parquet file the dashboard reads.

    This is the contract between the pipeline and app.py: one row per ticket
    with request_id, created_date, category, area, status, resolution_hours.
    Returns the number of rows written.
    """
    db_file = Path(db_path)
    gold_file = Path(gold_path)
    gold_file.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(db_file), read_only=True) as con:
        row_count = int(con.execute("SELECT COUNT(*) FROM fact_tickets").fetchone()[0])
        con.execute(
            """
            COPY (
                SELECT
                    ticket_id AS request_id,
                    created_date,
                    issue_name AS category,
                    area,
                    CASE
                        WHEN is_closed THEN 'Resolved'
                        WHEN state IS NOT NULL AND TRIM(state) <> '' THEN state
                        ELSE 'Open'
                    END AS status,
                    resolution_hours,
                    is_closed,
                    closed_date
                FROM fact_tickets
                ORDER BY created_date, ticket_id
            ) TO ? (FORMAT PARQUET)
            """,
            [str(gold_file)],
        )
    return row_count


if __name__ == "__main__":
    import os

    default_db = os.environ.get("PIPELINE_DB_PATH", str(REPO_ROOT / "data" / "civic_pulse.duckdb"))
    for table, count in run_sql_tables(default_db).items():
        print(f"{table}: {count} rows")
