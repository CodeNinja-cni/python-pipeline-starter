from pathlib import Path

import pandas as pd

import pipeline

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = REPO_ROOT / "data" / "sample"


def test_pipeline_end_to_end_on_sample_data(tmp_path):
    db_path = tmp_path / "civic_pulse.duckdb"
    gold_path = tmp_path / "gold" / "fact_service_requests.parquet"

    result = pipeline.run_pipeline(SAMPLE_DIR, db_path, gold_path, max_hours=24.0)
    # Sample file: 12 rows, 10 valid, 2 rejected (missing id, closed before created).
    assert result["raw_file_rows"] == 12
    assert result["loaded_rows"] == 10
    assert result["rejected_rows"] == 2
    assert result["tables"]["fact_tickets"] == 10
    assert result["gold_rows"] == 10
    # Hand-checked from the sample data. Closed durations in hours:
    # 2, 24, 6, 36, 8, 4, 12. Median 8, P90 28.8, backlog 3, SLA 6/7.
    assert result["summary"] == {
        "volume": 10,
        "median_time_to_close_hours": 8.0,
        "p90_time_to_close_hours": 28.8,
        "open_backlog": 3,
        "share_closed_within_sla": 0.8571,
    }

    gold = pd.read_parquet(gold_path)
    assert list(gold.columns)[:6] == [
        "request_id", "created_date", "category", "area", "status", "resolution_hours",
    ]
    assert len(gold) == 10

    # Rerunning the whole pipeline must be idempotent.
    again = pipeline.run_pipeline(SAMPLE_DIR, db_path, gold_path, max_hours=24.0)
    assert again["tables"] == result["tables"]
    assert again["summary"] == result["summary"]
    assert again["gold_rows"] == 10
