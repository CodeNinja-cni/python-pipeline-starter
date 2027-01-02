from pathlib import Path                      # handle folders
import pandas as pd                           # handle tables

HORIZON = 14                                  # number of days to forecast
SKIP_GROUPS = {"billing query", "billing", "installation"}  # excluded groups


def seasonal_naive(tickets: pd.DataFrame) -> pd.DataFrame:   # forecast function
    df = tickets.copy()                                      # protect the original
    df["date"] = pd.to_datetime(df["created_date"]).dt.normalize()  # keep date only
    last = df["date"].max()                                  # latest date
    df = df[~df["category"].str.strip().str.lower().isin(SKIP_GROUPS)]  # drop excluded
    past_week = pd.date_range(end=last, periods=7)           # latest 7 days
    future = pd.date_range(last + pd.Timedelta(days=1), periods=HORIZON)  # next 14 days
    rows = []                                                # empty result list
    for (group, area), part in df.groupby(["category", "area"]):  # each pair
        counts = part.groupby("date").size().reindex(past_week, fill_value=0)  # count, fill 0
        for i, day in enumerate(future):                     # each forecast day
            rows.append((day.date(), group, area, int(counts.iloc[i % 7])))  # same weekday
    return pd.DataFrame(rows, columns=["date", "complaint_group", "area", "forecast"])  # table


def main() -> None:
    folder = Path(__file__).resolve().parent          # folder containing this script
    if folder.name == "scripts":                      # in the project layout,
        folder = folder.parent                        # go up to the main folder
    data_file = folder / "data/gold/fact_service_requests.parquet"
    if not data_file.exists():                        # explain instead of crashing
        print(f"Data file not found. Put it here:\n{data_file}")
        return
    result = seasonal_naive(pd.read_parquet(data_file))
    out_file = folder / "data/forecast/baseline_14d.csv"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(out_file, index=False)
    print(f"Saved {len(result)} rows to {out_file}")
if __name__ == "__main__":
    
    main()