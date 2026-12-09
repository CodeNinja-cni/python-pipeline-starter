from pathlib import Path
import duckdb

from measures import compute_measures_summary
from src.build_tables import run_sql_tables


def generate_report(db_path: str | Path, max_hours: float = 24.0) -> dict[str, int | float | None]:
    """Read normalized tickets from DuckDB and report canonical measures from measures.py."""
    db_file = Path(db_path)
    if not db_file.exists():
        return compute_measures_summary([], max_hours=max_hours)

    with duckdb.connect(str(db_file), read_only=True) as con:
        tables = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
        if "fact_tickets" in tables:
            columns = [
                desc[0] for desc in con.execute("SELECT * FROM fact_tickets LIMIT 0").description
            ]
            rows = [
                dict(zip(columns, r))
                for r in con.execute("SELECT * FROM fact_tickets").fetchall()
            ]
        elif "tickets_raw" in tables:
            columns = [
                desc[0] for desc in con.execute("SELECT * FROM tickets_raw LIMIT 0").description
            ]
            rows = [
                dict(zip(columns, r))
                for r in con.execute("SELECT * FROM tickets_raw").fetchall()
            ]
        else:
            rows = []

    return compute_measures_summary(rows, max_hours=max_hours)


def main(db_path: str | Path = "/tmp/tarang_pipeline.duckdb", max_hours: float = 24.0) -> None:
    db_file = Path(db_path)
    if db_file.exists():
        run_sql_tables(db_file, "sql")
    summary = generate_report(db_file, max_hours=max_hours)
    print(f"Summary report (SLA <= {max_hours}h): {summary}")


if __name__ == "__main__":
    main()
