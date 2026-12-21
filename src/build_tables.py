from pathlib import Path
import duckdb

SQL_EXECUTION_ORDER = [
    "dim_category.sql",
    "fact_tickets.sql",
    "daily_tickets.sql",
]


def run_sql_tables(db_path: str | Path, sql_dir: str | Path = "sql") -> dict[str, int]:
    """Execute dimension, fact, and daily SQL scripts in DuckDB and return row counts."""
    sql_path = Path(sql_dir)
    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    counts: dict[str, int] = {}
    with duckdb.connect(str(db_file)) as con:
        for filename in SQL_EXECUTION_ORDER:
            script_file = sql_path / filename
            if not script_file.exists():
                raise FileNotFoundError(f"Missing SQL script: {script_file}")
            sql_text = script_file.read_text(encoding="utf-8")
            con.execute(sql_text)
            table_name = script_file.stem
            counts[table_name] = con.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]

    return counts


if __name__ == "__main__":
    import os

    default_db = os.environ.get("PIPELINE_DB_PATH", "/tmp/tarang_pipeline.duckdb")
    row_counts = run_sql_tables(default_db)
    for table, count in row_counts.items():
        print(f"{table}: {count} rows")




def export_gold_parquet(db_path: str | Path, out_path: str | Path) -> int:
    """Export fact_tickets from DuckDB to a Parquet file and return row count."""
    db_file = Path(db_path)
    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    with duckdb.connect(str(db_file), read_only=True) as con:
        row_count = con.execute("SELECT COUNT(*) FROM fact_tickets").fetchone()[0]
        con.execute(
            "COPY (SELECT * FROM fact_tickets) TO ? (FORMAT PARQUET)",
            [str(out_file)],
        )

    return int(row_count)
