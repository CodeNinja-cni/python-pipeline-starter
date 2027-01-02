import pandas as pd
from baseline_forecast import seasonal_naive


def test_seasonal_naive():
    dates = pd.date_range("2025-11-01", periods=10)
    rows = [(d, "Slow Speed", "Kochi") for i, d in enumerate(dates) for _ in range(i)]
    tickets = pd.DataFrame(rows, columns=["created_date", "category", "area"])
    out = seasonal_naive(tickets)
    values = out["forecast"].tolist()
    assert values[:7] == [3, 4, 5, 6, 7, 8, 9]
    assert values[7:] == values[:7]
    assert list(pd.to_datetime(out["date"])) == list(pd.date_range("2025-11-11", periods=14))
