"""Reason codes for rows rejected during loading.

Keep this list in sync with docs/design.md. Every rejected row lands in the
``rejects`` table with exactly one of these codes, so bad data is visible and
countable instead of being silently dropped.
"""

MISSING_TICKET_ID = "MISSING_TICKET_ID"
DUPLICATE_TICKET_ID = "DUPLICATE_TICKET_ID"
MISSING_CREATED_DATE = "MISSING_CREATED_DATE"
INVALID_CREATED_DATE = "INVALID_CREATED_DATE"
INVALID_CLOSED_DATE = "INVALID_CLOSED_DATE"
CLOSED_BEFORE_CREATED = "CLOSED_BEFORE_CREATED"

ALL_REASON_CODES = (
    MISSING_TICKET_ID,
    DUPLICATE_TICKET_ID,
    MISSING_CREATED_DATE,
    INVALID_CREATED_DATE,
    INVALID_CLOSED_DATE,
    CLOSED_BEFORE_CREATED,
)
