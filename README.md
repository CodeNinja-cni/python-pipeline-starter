# CivicPulse: Seasonal-Naive Ticket Forecast

Forecasts daily fault tickets for each complaint group and area, 14 days ahead.
Each forecast day repeats the same weekday from the latest week of data.
This is a baseline for later models to beat.

## Files

| File | Purpose |
|---|---|
| `prepare_data.py` | Reads the monthly CSV files, cleans them and saves a Parquet file |
| `baseline_forecast.py` | Creates the 14-day forecast |
| `test_baseline.py` | Checks the weekday rule and the 14 dates |

## How to run

Needs Python 3 and the 12 files `TB_tickets_YYYY_MM.csv` in this folder.

```
python -m pip install pandas pyarrow pytest
python prepare_data.py
python baseline_forecast.py
python -m pytest test_baseline.py
```

Output: `data/forecast/baseline_14d.csv`, with columns `date`,
`complaint_group`, `area` and `forecast`.

## Result with data from November 2025 to October 2026

- 34,760 rows read, 33,931 after removing repeated ticket IDs
- 30,342 fault tickets
- 90 group and area pairs, 1,260 forecast rows (1–14 November 2026)

## Accuracy check

First 14 days of each month, forecast from the data before it.
MAE is the average error per pair per day, in tickets.

| Month | MAE |
|---|---|
| August 2026 | 1.23 |
| September 2026 | 1.22 |
| October 2026 | 0.83 |

The error is high: in October the average actual count was 0.75.
These figures came from a separate check that is not yet part of these scripts.

## Assumptions (to confirm with the client)

- Different spellings are merged into six complaint groups: No Internet,
  Link Down, ONT Fault, Frequent Disconnection, Slow Speed and Wifi Issue.
- Installation, billing and test tickets are left out.
- ALWAYE is treated as Aluva, EDAPALLY as Edappally, KKD and Kakkanad East as
  Kakkanad, and a blank area as UNKNOWN.
- For a repeated ticket ID, the row from the latest file is kept.

## Not yet done

- The October 2026 time correction
- Separate forecast for outage tickets
- Replay of past months with error by complaint group and area

## Data privacy

The monthly files contain customer names and phone numbers. Do not commit or
share them. The scripts do not copy those columns into their output.

Add these lines to `.gitignore`:

```
TB_tickets_*.csv
data/
```
