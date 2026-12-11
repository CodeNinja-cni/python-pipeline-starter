# Design notes

## Data flow

Monthly CSV files are loaded into DuckDB by `src/loader.py`. Each row is
classified by `src/validation.py` as valid or rejected. Valid rows are
upserted into `tickets_raw` by `TICKET_ID`, so reloading a file is
idempotent and a ticket whose state changed since the last load is updated.
Rejected rows are stored in `rejects` with the source file name and one
reason code. Valid timestamps are normalized to ISO text
(`YYYY-MM-DD HH:MM:SS`) and ticket IDs are stripped before storage,
because source files use formats like `21-11-2025 10:10` and
`21/11/25 09:00 AM` that DuckDB cannot cast directly. SQL scripts in `sql/` then build `dim_category`,
`fact_tickets`, and `daily_tickets`, and the pipeline exports
`data/gold/fact_service_requests.parquet` for the dashboard.

## Reject reason codes

Defined in `src/reason_codes.py`. Checks run in this order and a row gets
the first code that applies:

| Code | Meaning |
|---|---|
| `MISSING_TICKET_ID` | `TICKET_ID` is empty |
| `DUPLICATE_TICKET_ID` | Same `TICKET_ID` appears again within the same file |
| `MISSING_CREATED_DATE` | `CREATED` is empty |
| `INVALID_CREATED_DATE` | `CREATED` cannot be parsed as a timestamp |
| `INVALID_CLOSED_DATE` | `CLOSED` is present but cannot be parsed |
| `CLOSED_BEFORE_CREATED` | `CLOSED` is earlier than `CREATED` |

## Measures

The five measures are defined once in `measures.py`; see README.md for the
definitions. Close-time measures consider closed tickets only.

## Privacy

`CUST_NAME` and `PHONE` may exist in source files. They are stored only in
`tickets_raw` and are excluded from `rejects`, `fact_tickets`, the daily
tables, and the dashboard export. Sample data in `data/sample/` is synthetic and
contains no personal data.
