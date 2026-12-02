from pathlib import Path
import duckdb


def load_month_file(csv_path: str | Path, db_path: str | Path) -> int:
    """Load one monthly CSV file into DuckDB idempotently and return loaded row count."""
    csv_file = Path(csv_path)
    if not csv_file.exists():
        raise FileNotFoundError(f"Monthly data file not found: {csv_file}")

    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    source_month = csv_file.stem  # e.g., TB_tickets_2025_11

    with duckdb.connect(str(db_file)) as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets_raw (
                source_month VARCHAR
            );
            """
        )

        # Read incoming CSV rows and tag with source_month
        con.execute(
            """
            CREATE OR REPLACE TEMP TABLE incoming_batch AS
            SELECT
                ? AS source_month,
                *
            FROM read_csv_auto(?, header = true, all_varchar = true);
            """,
            [source_month, str(csv_file)],
        )

        # Ensure target table has all columns from incoming_batch
        existing_cols = {
            row[1] for row in con.execute("PRAGMA table_info('tickets_raw')").fetchall()
        }
        incoming_cols = [
            row[0] for row in con.execute("DESCRIBE incoming_batch").fetchall()
        ]
        for col in incoming_cols:
            if col not in existing_cols:
                con.execute(f'ALTER TABLE tickets_raw ADD COLUMN "{col}" VARCHAR;')

        col_list = ", ".join(f'"{c}"' for c in incoming_cols)

        # Insert only rows that are not already present in tickets_raw
        con.execute(
            f"""
            INSERT INTO tickets_raw ({col_list})
            SELECT DISTINCT {col_list}
            FROM incoming_batch AS inc
            WHERE NOT EXISTS (
                SELECT 1
                FROM tickets_raw AS existing
                WHERE existing."source_month" IS NOT DISTINCT FROM inc."source_month"
                  AND existing."TICKET_ID" IS NOT DISTINCT FROM inc."TICKET_ID"
                  AND existing."CREATED" IS NOT DISTINCT FROM inc."CREATED"
                  AND existing."ISSUE" IS NOT DISTINCT FROM inc."ISSUE"
                  AND existing."AREA" IS NOT DISTINCT FROM inc."AREA"
                  AND existing."STATE" IS NOT DISTINCT FROM inc."STATE"
            );
            """
        )

        row_count = con.execute("SELECT COUNT(*) FROM tickets_raw").fetchone()[0]

    return int(row_count)