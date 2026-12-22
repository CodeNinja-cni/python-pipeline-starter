"""CivicPulse Phase 1 pipeline.

One command loads monthly ticket CSV files, validates them (bad rows go to a
rejects table with reason codes), builds the warehouse tables, exports the
dashboard Parquet file, and prints the five canonical measures.

Examples:
    python pipeline.py
    python pipeline.py --input data/sample/TB_tickets_2025_11.csv
    python pipeline.py --input /path/to/monthly/files --sla-hours 48
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb

from measures import compute_measures_summary
from src.build_tables import export_gold_parquet, run_sql_tables
from src.loader import load_month_with_rejects

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_INPUT = REPO_ROOT / "data" / "sample"
DEFAULT_DB = REPO_ROOT / "data" / "civic_pulse.duckdb"
DEFAULT_GOLD = REPO_ROOT / "data" / "gold" / "fact_service_requests.parquet"


def _resolve(path_value: str | Path) -> Path:
    """Resolve a user-supplied path the standard way: relative means cwd.

    The defaults are absolute paths under the repo root, so running with no
    flags works from any directory and always writes to the repo's data/
    folder. An explicit relative --db/--gold/--input is relative to where
    you run the command, never silently redirected to the repo.
    """
    return Path(path_value).expanduser()


def generate_report(db_path: str | Path, max_hours: float = 24.0) -> dict[str, int | float | None]:
    """Read normalized tickets from DuckDB and report canonical measures from measures.py."""
    db_file = Path(db_path)
    if not db_file.exists():
        return compute_measures_summary([], max_hours=max_hours)
    with duckdb.connect(str(db_file), read_only=True) as con:
        tables = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
        table = "fact_tickets" if "fact_tickets" in tables else "tickets_raw"
        if table not in tables:
            return compute_measures_summary([], max_hours=max_hours)
        cursor = con.execute(f'SELECT * FROM "{table}"')
        columns = [desc[0] for desc in cursor.description]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
    return compute_measures_summary(rows, max_hours=max_hours)


def find_input_files(input_path: str | Path) -> list[Path]:
    path = _resolve(input_path)
    if path.is_dir():
        files = sorted(path.glob("*.csv"))
        if not files:
            raise FileNotFoundError(f"No CSV files found in input directory: {path}")
        return files
    if path.is_file():
        return [path]
    raise FileNotFoundError(f"Input path not found: {path}")


def run_pipeline(
    input_path: str | Path = DEFAULT_INPUT,
    db_path: str | Path = DEFAULT_DB,
    gold_path: str | Path = DEFAULT_GOLD,
    max_hours: float = 24.0,
) -> dict[str, object]:
    """Run the full pipeline and return a summary of what happened."""
    db_file = _resolve(db_path)
    gold_file = _resolve(gold_path)
    files = find_input_files(input_path)

    totals = {"raw_file_rows": 0, "loaded_rows": 0, "rejected_rows": 0}
    for csv_file in files:
        result = load_month_with_rejects(csv_file, db_file)
        for key in totals:
            totals[key] += result[key]
        print(
            f"Loaded {csv_file.name}: {result['loaded_rows']} valid, "
            f"{result['rejected_rows']} rejected (see rejects table)"
        )

    counts = run_sql_tables(db_file)
    for table, count in counts.items():
        print(f"{table}: {count} rows")

    gold_rows = export_gold_parquet(db_file, gold_file)
    print(f"Gold export: {gold_rows} rows written to {gold_file}")

    summary = generate_report(db_file, max_hours=max_hours)
    print(f"Summary report (SLA <= {max_hours}h): {summary}")
    return {
        "files": [str(f) for f in files],
        **totals,
        "tables": counts,
        "gold_rows": gold_rows,
        "summary": summary,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the CivicPulse Phase 1 pipeline.")
    parser.add_argument(
        "--input",
        default=str(DEFAULT_INPUT),
        help="Monthly CSV file, or a directory of CSV files (default: data/sample)",
    )
    parser.add_argument(
        "--db",
        default=str(DEFAULT_DB),
        help="DuckDB database path (default: data/civic_pulse.duckdb)",
    )
    parser.add_argument(
        "--gold",
        default=str(DEFAULT_GOLD),
        help="Dashboard Parquet output path (default: data/gold/fact_service_requests.parquet)",
    )
    parser.add_argument(
        "--sla-hours",
        type=float,
        default=24.0,
        help="SLA threshold in hours for the summary (default: 24)",
    )
    args = parser.parse_args(argv)
    run_pipeline(args.input, args.db, args.gold, max_hours=args.sla_hours)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
