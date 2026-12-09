-- Holds daily ticket creation, closure, and resolution duration summaries; grain: one row per creation date and category (created_date, category_id).
CREATE OR REPLACE TABLE daily_tickets AS
SELECT
    f.created_date AS ticket_date,
    f.category_id,
    COALESCE(c.issue_name, f.issue_name) AS issue_name,
    COUNT(*) AS tickets_created,
    COUNT(*) FILTER (WHERE f.is_closed) AS tickets_closed,
    COUNT(*) FILTER (WHERE NOT f.is_closed) AS tickets_open_or_unclosed,
    ROUND(MEDIAN(f.resolution_hours), 2) AS median_resolution_hours,
    ROUND(QUANTILE_CONT(f.resolution_hours, 0.90), 2) AS p90_resolution_hours
FROM fact_tickets AS f
LEFT JOIN dim_category AS c
    ON f.category_id = c.category_id
WHERE f.created_date IS NOT NULL
GROUP BY
    f.created_date,
    f.category_id,
    COALESCE(c.issue_name, f.issue_name)
ORDER BY
    ticket_date,
    category_id;
