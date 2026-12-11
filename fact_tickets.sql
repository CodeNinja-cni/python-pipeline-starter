-- Holds normalized ticket records with category linkage and timing metrics (no raw PII); grain: one row per ticket (TICKET_ID).
CREATE OR REPLACE TABLE fact_tickets AS
WITH parsed_tickets AS (
    SELECT
        TRIM("TICKET_ID") AS ticket_id,
        "source_month",
        COALESCE(NULLIF(TRIM("ISSUE"), ''), 'UNKNOWN') AS issue_name,
        NULLIF(TRIM("AREA"), '') AS area,
        NULLIF(TRIM("STATE"), '') AS state,
        NULLIF(TRIM("VIA"), '') AS via,
        NULLIF(TRIM("CUST_ID"), '') AS cust_id,
        NULLIF(TRIM("PLAN"), '') AS plan,
        TRY_CAST(NULLIF(TRIM("CREATED"), '') AS TIMESTAMP) AS created_at,
        TRY_CAST(NULLIF(TRIM("CLOSED"), '') AS TIMESTAMP) AS closed_at
    FROM tickets_raw
    WHERE NULLIF(TRIM("TICKET_ID"), '') IS NOT NULL
),
deduped_tickets AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY ticket_id
            ORDER BY closed_at DESC NULLS LAST, created_at DESC NULLS LAST, "source_month" DESC
        ) AS rn
    FROM parsed_tickets
)
SELECT
    t.ticket_id,
    t."source_month",
    c.category_id,
    t.issue_name,
    t.area,
    t.state,
    t.via,
    t.cust_id,
    t.plan,
    t.created_at,
    t.closed_at,
    CAST(t.created_at AS DATE) AS created_date,
    CAST(t.closed_at AS DATE) AS closed_date,
    CASE WHEN t.closed_at IS NOT NULL THEN TRUE ELSE FALSE END AS is_closed,
    CASE
        WHEN t.created_at IS NOT NULL
         AND t.closed_at IS NOT NULL
         AND t.closed_at >= t.created_at
        THEN ROUND(EPOCH(t.closed_at - t.created_at) / 3600.0, 2)
    END AS resolution_hours
FROM deduped_tickets AS t
LEFT JOIN dim_category AS c
    ON t.issue_name = c.issue_name
WHERE t.rn = 1;
