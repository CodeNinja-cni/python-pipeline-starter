from __future__ import annotations

import csv
import hashlib
import re
from pathlib import Path
from typing import Any

import duckdb

PII_FIELDS = {"cust_name", "phone", "email", "address", "mobile"}
REQUIRED_COLUMNS = ("ticket_id", "created", "area")


def _ensure_tables(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS tickets_raw (
            row_hash VARCHAR PRIMARY KEY,
            source_file VARCHAR,
            source_month VARCHAR,
            TICKET_ID VARCHAR,
            CREATED VARCHAR,
            CLOSED VARCHAR,
            ISSUE VARCHAR,
            AREA VARCHAR,
            STATE VARCHAR,
            VIA VARCHAR,
            CUST_ID VARCHAR,
            PLAN VARCHAR
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS tickets_rejects (
            source_file VARCHAR,
            reason_code VARCHAR,
            raw_row VARCHAR
        )
        """
    )


def _row_hash(source_name: str, row: dict[str, str]) -> str:
    payload = f"{source_name}|{sorted(row.items())}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _infer_source_month(created: str, filename: str) -> str:
    for text in (created, filename):
        match = re.search(r"\b(20\d{2})[-_](\d{2})\b", text)
        if match:
            return f"{match.group(1)}-{match.group(2)}"
    return ""


def load_month_file(csv_path: str | Path, db_path: str | Path) -> dict[str, int]:
    """Load a monthly ticket CSV into DuckDB, routing invalid rows to tickets_rejects."""
    csv_file = Path(csv_path)
    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    raw_file_rows = 0
    loaded_rows = 0
    rejected_rows = 0

    with duckdb.connect(str(db_file)) as con:
        _ensure_tables(con)

        with csv_file.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                raw_file_rows += 1
                normalized = {
                    (k or "").strip().lower(): (v or "").strip()
                    for k, v in row.items()
                }
                sanitized_row = {k: v for k, v in normalized.items() if k not in PII_FIELDS}

                missing = [col for col in REQUIRED_COLUMNS if not normalized.get(col)]
                if missing:
                    rejected_rows += 1
                    con.execute(
                        "INSERT INTO tickets_rejects VALUES (?, ?, ?)",
                        [
                            csv_file.name,
                            f"MISSING_{'_'.join(missing).upper()}",
                            str(sanitized_row),
                        ],
                    )
                    continue

                row_id = _row_hash(csv_file.name, sanitized_row)
                created_val = normalized.get("created", "")
                source_month = _infer_source_month(created_val, csv_file.name)

                inserted = con.execute(
                    """
                    INSERT INTO tickets_raw (
                        row_hash, source_file, source_month, TICKET_ID, CREATED, CLOSED,
                        ISSUE, AREA, STATE, VIA, CUST_ID, PLAN
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (row_hash) DO NOTHING
                    RETURNING row_hash
                    """,
                    [
                        row_id,
                        csv_file.name,
                        source_month,
                        normalized.get("ticket_id", ""),
                        created_val,
                        normalized.get("closed", ""),
                        normalized.get("issue", ""),
                        normalized.get("area", ""),
                        normalized.get("state", ""),
                        normalized.get("via", ""),
                        normalized.get("cust_id", ""),
                        normalized.get("plan", ""),
                    ],
                ).fetchone()

                if inserted is not None:
                    loaded_rows += 1

    return {
        "raw_file_rows": raw_file_rows,
        "loaded_rows": loaded_rows,
        "rejected_rows": rejected_rows,
    }


def load_month_with_rejects(csv_path: str | Path, db_path: str | Path) -> dict[str, int]:
    """Normalize the return shape of load_month_file for pipeline.py."""
    result: Any = load_month_file(csv_path, db_path)

    if isinstance(result, dict):
        raw_rows = result.get("raw_file_rows", result.get("total_rows"))
        loaded_rows = int(result.get("loaded_rows", result.get("inserted_rows", 0)))
        rejected_rows = int(result.get("rejected_rows", 0))
        if raw_rows is None:
            raw_rows = loaded_rows + rejected_rows
        return {
            "raw_file_rows": int(raw_rows),
            "loaded_rows": loaded_rows,
            "rejected_rows": rejected_rows,
        }

    if isinstance(result, (tuple, list)):
        if len(result) == 3:
            raw_rows, loaded_rows, rejected_rows = result
            return {
                "raw_file_rows": int(raw_rows),
                "loaded_rows": int(loaded_rows),
                "rejected_rows": int(rejected_rows),
            }
        if len(result) == 2:
            loaded_rows, rejected_rows = result
            return {
                "raw_file_rows": int(loaded_rows) + int(rejected_rows),
                "loaded_rows": int(loaded_rows),
                "rejected_rows": int(rejected_rows),
            }

    raise TypeError(f"Unsupported return value from load_month_file: {type(result).__name__}")
