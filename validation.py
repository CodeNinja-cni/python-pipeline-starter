"""Row validation for monthly ticket CSV files.

This logic originally lived only in Correction_of_tests.ipynb. It now lives
in src/ so the loader, the tests, and the pipeline all use the same rules.
"""

from __future__ import annotations

import pandas as pd

from src import reason_codes

REQUIRED_COLUMNS = ["TICKET_ID", "CREATED", "CLOSED", "ISSUE", "AREA", "STATE"]
OPTIONAL_COLUMNS = ["VIA", "CUST_ID", "PLAN", "CUST_NAME", "PHONE"]
# Personal data: kept only in tickets_raw, never copied into rejects.
PII_COLUMNS = ["CUST_NAME", "PHONE"]
# Column names the pipeline owns. If an input file happens to contain them,
# they are dropped so the pipeline values always win.
RESERVED_COLUMNS = ["source_month", "source_file", "reason_code"]

_MISSING_TEXT = ["", "nan", "none", "null", "na", "n/a"]


def drop_columns_case_insensitive(df: pd.DataFrame, names: list[str]) -> pd.DataFrame:
    """Drop columns matching ``names`` regardless of header case.

    DuckDB identifiers are case-insensitive, so a CSV header like
    SOURCE_MONTH or cust_name is the same column as source_month or
    CUST_NAME as far as the database is concerned. Matching must be
    case-insensitive too, or those headers collide and crash the load.
    """
    lowered = {name.lower() for name in names}
    return df.drop(columns=[c for c in df.columns if str(c).lower() in lowered])


def _canonicalize_columns(df: pd.DataFrame, drop_reserved: bool = True) -> pd.DataFrame:
    """Drop pipeline-owned columns and rename known columns to canonical case.

    Reserved columns (source_month and friends) are dropped in any case so
    pipeline values always win. Known required/optional columns are renamed
    to their canonical spelling (ticket_id becomes TICKET_ID, cust_name
    becomes CUST_NAME) so downstream code and SQL see one spelling only.
    If two headers differ only by case, the first one wins.

    ``drop_reserved=False`` is for frames that already carry legitimate
    pipeline-owned columns, such as the rejects frame with its
    source_file and reason_code.
    """
    if drop_reserved:
        df = drop_columns_case_insensitive(df, RESERVED_COLUMNS)
    canonical_by_upper = {c.upper(): c for c in REQUIRED_COLUMNS + OPTIONAL_COLUMNS}
    rename: dict[object, str] = {}
    keep: list[object] = []
    seen: set[str] = set()
    for col in df.columns:
        canonical = canonical_by_upper.get(str(col).upper(), str(col))
        key = canonical.lower()
        if key in seen:
            continue
        seen.add(key)
        keep.append(col)
        rename[col] = canonical
    return df.loc[:, keep].rename(columns=rename)


def check_required_columns(df: pd.DataFrame, source_name: str = "input") -> None:
    present = {str(c).upper() for c in df.columns}
    missing = [c for c in REQUIRED_COLUMNS if c not in present]
    if missing:
        raise ValueError(
            f"{source_name} is missing required column(s): {', '.join(missing)}. "
            f"Required columns are: {', '.join(REQUIRED_COLUMNS)}"
        )


def ensure_optional_columns(
    df: pd.DataFrame, columns: list[str] | None = None
) -> pd.DataFrame:
    """Add any missing optional columns as empty strings so downstream SQL
    never fails just because a monthly file omitted an optional field."""
    df = _canonicalize_columns(df.copy(), drop_reserved=False)
    present = {str(c).upper() for c in df.columns}
    for col in OPTIONAL_COLUMNS if columns is None else columns:
        if col.upper() not in present:
            df[col] = ""
    return df


def _parse_timestamp(series: pd.Series) -> pd.Series:
    raw = series.astype("string").str.strip()
    raw = raw.mask(raw.isna() | raw.str.lower().isin(_MISSING_TEXT))
    parsed = pd.to_datetime(raw, format="ISO8601", errors="coerce", utc=True)
    for fmt in ("%d-%m-%Y %H:%M", "%d-%m-%Y %H:%M:%S", "%d/%m/%y %I:%M %p", "%d/%m/%Y %H:%M"):
        mask = parsed.isna() & raw.notna()
        if mask.any():
            parsed.loc[mask] = pd.to_datetime(raw[mask], format=fmt, errors="coerce", utc=True)
    mask = parsed.isna() & raw.notna()
    if mask.any():
        parsed.loc[mask] = pd.to_datetime(
            raw[mask], format="mixed", dayfirst=True, errors="coerce", utc=True
        )
    return parsed


def _format_iso(parsed: pd.Series) -> list[str]:
    """Format parsed timestamps as ISO text; missing values become ""."""
    formatted = parsed.dt.strftime("%Y-%m-%d %H:%M:%S")
    return [value if isinstance(value, str) else "" for value in formatted]


def classify_rows(df: pd.DataFrame, source_file: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (valid_rows, rejected_rows) without mutating or dropping failing rows.

    Checks run in a fixed order and each rejected row gets the first reason
    code that applies. See docs/design.md for the definitions.
    """
    df = _canonicalize_columns(df)
    check_required_columns(df, source_file)
    reasons = pd.Series(pd.NA, index=df.index, dtype="string")

    def apply(mask: pd.Series, code: str) -> None:
        nonlocal reasons
        reasons = reasons.fillna(mask.map({True: code, False: pd.NA}))

    ticket_id = df["TICKET_ID"].astype("string").str.strip()
    apply(ticket_id.isna() | (ticket_id == ""), reason_codes.MISSING_TICKET_ID)
    apply(
        ticket_id.notna() & (ticket_id != "") & ticket_id.duplicated(keep="first"),
        reason_codes.DUPLICATE_TICKET_ID,
    )

    created_raw = df["CREATED"].astype("string").str.strip()
    missing_created = created_raw.isna() | created_raw.str.lower().isin(_MISSING_TEXT)
    apply(missing_created, reason_codes.MISSING_CREATED_DATE)
    created_dt = _parse_timestamp(df["CREATED"])
    apply((~missing_created) & created_dt.isna(), reason_codes.INVALID_CREATED_DATE)

    closed_raw = df["CLOSED"].astype("string").str.strip()
    has_closed = closed_raw.notna() & (~closed_raw.str.lower().isin(_MISSING_TEXT))
    closed_dt = _parse_timestamp(df["CLOSED"])
    apply(has_closed & closed_dt.isna(), reason_codes.INVALID_CLOSED_DATE)
    apply(
        created_dt.notna() & closed_dt.notna() & (closed_dt < created_dt),
        reason_codes.CLOSED_BEFORE_CREATED,
    )

    failing = reasons.notna()
    valid_df = df.loc[~failing].copy()
    # Normalize valid rows before they are stored. The source files use
    # formats like 21-11-2025 10:10 and 21/11/25 09:00 AM, which DuckDB
    # cannot cast (it returns NULL, or misreads the year as 0021). Storing
    # ISO text (YYYY-MM-DD HH:MM:SS) means the SQL layer always parses the
    # same values the validator approved. Ticket IDs are stripped so that
    # " T1 " and "T1" upsert as the same ticket.
    valid_df["TICKET_ID"] = ticket_id.loc[~failing].astype(str).values
    valid_df["CREATED"] = _format_iso(created_dt.loc[~failing])
    valid_df["CLOSED"] = _format_iso(closed_dt.loc[~failing])
    rejects_df = df.loc[failing].copy()
    rejects_df = drop_columns_case_insensitive(rejects_df, PII_COLUMNS)
    rejects_df.insert(0, "source_file", source_file)
    rejects_df.insert(1, "reason_code", reasons.loc[failing].astype(str).values)
    return valid_df, rejects_df
