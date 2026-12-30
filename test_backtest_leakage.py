import pandas as pd
from src.rolling_backtest import SplitSpec, assert_no_temporal_leakage


def test_no_overlap_between_train_and_test():
    split = SplitSpec(
        split_id=1,
        cutoff_date=pd.Timestamp("2026-07-31"),
        train_start=pd.Timestamp("2025-11-01"),
        train_end=pd.Timestamp("2026-07-31"),
        test_start=pd.Timestamp("2026-08-01"),
        test_end=pd.Timestamp("2026-08-14"),
    )
    train_df = pd.DataFrame({"ticket_date": pd.date_range("2026-07-01", "2026-07-31")})
    test_df = pd.DataFrame({"ticket_date": pd.date_range("2026-08-01", "2026-08-14")})

    result = assert_no_temporal_leakage(train_df, test_df, "ticket_date", split)
    assert result["passed"] is True
    assert result["overlap_count"] == 0