"""Load monthly ticket CSV files into DuckDB, idempotently.

Loading the same file twice leaves row counts unchanged. Loading a newer
version of a ticket (for example one that has since been closed) updates the
stored row, because valid rows are upserted by TICKET_ID. Invalid rows go to
the ``rejects`` table with a reason code instead of being dropped silently.
"""

from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pandas as pd

from src.validation import (
    OPTIONAL_COLUMNS,
    PII_COLUMNS,
    classify_rows,
    drop_columns_case_insensitive,
    ensure_optional_columns,
)

_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_ ]*$")


def _quote_identifier(name: str) -> str:
    """Quote a SQL identifier, refusing anything that is not a plain column name.

    Column names come from CSV headers, which are untrusted input. Validating
    them here stops a crafted header from injecting SQL.
    """
    if not _SAFE_IDENTIFIER.match(name):
        raise ValueError(f"Unsafe column name in input file: {name!r}")
    return '"' + name.replace('"', '""') + '"'


def _ensure_table_columns(
    con: duckdb.DuckDBPyConnection, table: str, columns: list[str], seed_column: str
) -> None:
    con.execute(
        f"CREATE TABLE IF NOT EXISTS {_quote_identifier(table)} "
        f"({_quote_identifier(seed_column)} VARCHAR)"
    )
    # DuckDB identifiers are case-insensitive: an existing SOURCE_MONTH
    # column already satisfies a request for source_month, and trying to
    # add it again raises CatalogException.
    existing = {
        row[1].lower() for row in con.execute(f"PRAGMA table_info('{table}')").fetchall()
    }
    for col in columns:
        if col.lower() not in existing:
            con.execute(
                f"ALTER TABLE {_quote_identifier(table)} "
                f"ADD COLUMN {_quote_identifier(col)} VARCHAR"
            )


def _upsert_valid(con: duckdb.DuckDBPyConnection, valid_df: pd.DataFrame, source_month: str) -> None:
    staged = drop_columns_case_insensitive(valid_df.copy(), ["source_month"])
    staged.insert(0, "source_month", source_month)
    _ensure_table_columns(con, "tickets_raw", list(staged.columns), "source_month")
    if staged.empty:
        return
    col_list = ", ".join(_quote_identifier(c) for c in staged.columns)
    con.register("valid_stage", staged)
    try:
        # Replace any older version of these tickets so updates (such as a
        # ticket closing after the first load) are picked up on reload.
        con.execute(
            "DELETE FROM tickets_raw WHERE \"TICKET_ID\" IN "
            "(SELECT \"TICKET_ID\" FROM valid_stage)"
        )
        con.execute(f"INSERT INTO tickets_raw ({col_list}) SELECT {col_list} FROM valid_stage")
    finally:
        con.unregister("valid_stage")


def _replace_rejects(con: duckdb.DuckDBPyConnection, rejects_df: pd.DataFrame, source_file: str) -> None:
    # Personal data and the raw-table-only source_month never belong in
    # rejects. Drop them from the incoming frame, and from a rejects table
    # created by an older version of this loader.
    rejects_df = drop_columns_case_insensitive(rejects_df, [*PII_COLUMNS, "source_month"])
    _ensure_table_columns(
        con, "rejects", list(rejects_df.columns) or ["source_file", "reason_code"], "source_file"
    )
    for col in [*PII_COLUMNS, "source_month"]:
        con.execute(f"ALTER TABLE rejects DROP COLUMN IF EXISTS {_quote_identifier(col)}")
    con.execute("DELETE FROM rejects WHERE source_file = ?", [source_file])
    if rejects_df.empty:
        return
    col_list = ", ".join(_quote_identifier(c) for c in rejects_df.columns)
    con.register("rejects_stage", rejects_df)
    try:
        con.execute(f"INSERT INTO rejects ({col_list}) SELECT {col_list} FROM rejects_stage")
    finally:
        con.unregister("rejects_stage")


def load_month_with_rejects(csv_path: str | Path, db_path: str | Path) -> dict[str, int]:
    """Load one monthly CSV and return counts for this file.

    Returns {"raw_file_rows": ..., "loaded_rows": ..., "rejected_rows": ...}
    where loaded_rows is the number of valid rows from this file, not the
    total size of the tickets_raw table.
    """
    csv_file = Path(csv_path)
    if not csv_file.exists():
        raise FileNotFoundError(f"Monthly data file not found: {csv_file}")
    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    raw_df = pd.read_csv(csv_file, dtype=str, keep_default_na=False)
    raw_df.columns = [str(c).strip() for c in raw_df.columns]
    valid_df, rejects_df = classify_rows(raw_df, csv_file.name)
    valid_df = ensure_optional_columns(valid_df)
    # Rejects gets the non-personal optional columns only, so CUST_NAME and
    # PHONE are never stored there (see docs/design.md, Privacy).
    rejects_df = ensure_optional_columns(
        rejects_df, [c for c in OPTIONAL_COLUMNS if c not in PII_COLUMNS]
    )

    with duckdb.connect(str(db_file)) as con:
        con.execute("BEGIN TRANSACTION")
        try:
            _upsert_valid(con, valid_df, csv_file.stem)
            _replace_rejects(con, rejects_df, csv_file.name)
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise

    return {
        "raw_file_rows": len(raw_df),
        "loaded_rows": len(valid_df),
        "rejected_rows": len(rejects_df),
    }


def load_month_file(csv_path: str | Path, db_path: str | Path) -> int:
    """Load one monthly CSV idempotently and return how many valid rows it contained."""
    return load_month_with_rejects(csv_path, db_path)["loaded_rows"]
