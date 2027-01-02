from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent

GROUPS = {
    "no internet": "No Internet", "internet down": "No Internet",
    "no connectivity": "No Internet", "link down": "Link Down",
    "los / link down": "Link Down", "ont fault": "ONT Fault",
    "frequent disconnection": "Frequent Disconnection",
    "slow speed": "Slow Speed", "low speed": "Slow Speed",
    "speed issue": "Slow Speed", "wifi issue": "Wifi Issue",
}
AREAS = {"ALWAYE": "ALUVA", "EDAPALLY": "EDAPPALLY", "KKD": "KAKKANAD",
         "KAKKANAD EAST": "KAKKANAD", "": "UNKNOWN"}


def read_dates(text: pd.Series) -> pd.Series:
    result = pd.to_datetime(text, format="%d-%m-%Y %H:%M", errors="coerce")
    for fmt in ("%d/%m/%y %I:%M %p", "%Y-%m-%dT%H:%M:%S"):
        result = result.fillna(pd.to_datetime(text, format=fmt, errors="coerce"))
    return result


def main() -> None:
    files = sorted(HERE.glob("TB_tickets_20*.csv"))
    columns = ["TICKET_ID", "CREATED", "ISSUE", "AREA"]  # no names or phones
    data = pd.concat(
        [pd.read_csv(f, usecols=columns, dtype=str, keep_default_na=False) for f in files]
    )
    print(f"Files: {len(files)}, rows read: {len(data)}")

    data = data.drop_duplicates("TICKET_ID", keep="last")
    print(f"After removing repeated ticket IDs: {len(data)}")

    issue = data["ISSUE"].str.strip().str.lower()
    unknown = set(issue) - set(GROUPS) - {"installation", "billing", "test"}
    if unknown:
        print(f"Warning, unmapped issues left out: {unknown}")
    data = data.assign(category=issue.map(GROUPS)).dropna(subset=["category"])
    print(f"Fault tickets: {len(data)}")

    area = data["AREA"].str.strip().str.upper()
    data["area"] = area.replace(AREAS)
    data["created_date"] = read_dates(data["CREATED"]).dt.normalize()
    print(f"Unreadable created dates: {data['created_date'].isna().sum()}")
    data = data.dropna(subset=["created_date"])
    print(f"Dates: {data['created_date'].min().date()} to {data['created_date'].max().date()}")

    out = HERE / "data/gold/fact_service_requests.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    data[["created_date", "category", "area"]].to_parquet(out, index=False)
    print(f"Saved {len(data)} rows to {out}")


if __name__ == "__main__":
    main()