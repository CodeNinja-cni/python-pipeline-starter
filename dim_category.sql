-- Holds distinct ticket issue categories for Tarang Broadband; grain: one row per unique ticket category (ISSUE).
CREATE OR REPLACE TABLE dim_category AS
WITH distinct_issues AS (
    SELECT DISTINCT
        COALESCE(NULLIF(TRIM("ISSUE"), ''), 'UNKNOWN') AS issue_name
    FROM tickets_raw
)
SELECT
    ROW_NUMBER() OVER (ORDER BY issue_name) AS category_id,
    issue_name,
    UPPER(REGEXP_REPLACE(TRIM(issue_name), '[^A-Za-z0-9]+', '_', 'g')) AS category_code
FROM distinct_issues
ORDER BY category_id;
