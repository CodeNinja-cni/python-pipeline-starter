# CivicPulse Phase 1: Python Pipeline

CivicPulse turns monthly service-ticket CSV files into a small warehouse and
a dashboard. One pipeline command loads and validates the data, builds
dimension, fact, and daily tables in DuckDB, exports the dashboard data file,
and prints five canonical measures. The dashboard and the pipeline share the
exact same measure definitions, so their numbers always agree.

Team roles are listed in [docs/team-roles.md](docs/team-roles.md). Design
notes and reject reason codes are in [docs/design.md](docs/design.md). What
changed in the Phase 1 fix pass, and why, is in [CHANGES.md](CHANGES.md).

## Quick start

Requires Python 3.11 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python pipeline.py               # runs end to end on the included sample data
streamlit run app.py             # opens the dashboard
pytest -q                        # runs the test suite
```

With [uv](https://docs.astral.sh/uv/) instead of venv and pip:

```bash
uv venv --python 3.12
uv pip install -r requirements.txt
.venv/bin/python pipeline.py
```

## How it works

```text
data/sample/*.csv  (or your monthly files)
        |
        v
src/loader.py       validates rows; valid rows are upserted into
                    tickets_raw by TICKET_ID, invalid rows go to the
                    rejects table with a reason code
        |
        v
sql/*.sql           builds dim_category, fact_tickets, daily_tickets
        |
        v
data/gold/fact_service_requests.parquet
                    the exact file the dashboard reads
        |
        v
app.py              Streamlit dashboard; KPIs come from measures.py
```

Running the pipeline twice is safe: counts stay the same. If a ticket that
was open in an earlier file has since closed, reloading updates its stored
row instead of keeping the stale open version.

## Pipeline options

```bash
python pipeline.py --help
python pipeline.py --input data/sample/TB_tickets_2025_11.csv
python pipeline.py --input /path/to/monthly/files --sla-hours 48
python pipeline.py --db data/civic_pulse.duckdb --gold data/gold/fact_service_requests.parquet
```

Defaults are resolved relative to the repo root, so the pipeline also works
when launched from another directory. `./run_pipeline.sh` is a thin wrapper
around `python pipeline.py`.

Note on file naming: source files keep the `TB_tickets_YYYY_MM.csv` naming
from the original data provider (TB = Tarang Broadband). The product name
used everywhere else is CivicPulse.

## Data contract

Input CSV, one row per ticket. Required columns:

| Column | Meaning |
|---|---|
| `TICKET_ID` | Unique ticket identifier |
| `CREATED` | Creation timestamp, for example `2025-11-01 09:00:00`, `21-11-2025 10:10`, or `21/11/25 09:00 AM` |
| `CLOSED` | Closure timestamp (same accepted formats), empty while the ticket is open |
| `ISSUE` | Category, for example `Slow Speed` |
| `AREA` | Area or zone |
| `STATE` | For example `Open`, `In Progress`, `Closed` |

Optional columns: `VIA`, `CUST_ID`, `PLAN`. Personal columns such as
`CUST_NAME` and `PHONE` may be present in the raw file; they are dropped
at load time and never stored. Missing
optional columns are filled in as empty, so a monthly file without them still
loads. A file missing a required column fails with a clear error naming the
missing column. Accepted timestamp formats (ISO, `DD-MM-YYYY HH:MM`, and
`DD/MM/YY hh:MM AM/PM`) are normalized to ISO text before storage, so the
SQL layer always sees one format. Personal columns are dropped at load
time, so no table, export, or dashboard ever contains them.

Rows that fail validation are written to the `rejects` table with one reason
code each: `MISSING_TICKET_ID`, `DUPLICATE_TICKET_ID`,
`MISSING_CREATED_DATE`, `INVALID_CREATED_DATE`, `INVALID_CLOSED_DATE`, or
`CLOSED_BEFORE_CREATED`. See [docs/design.md](docs/design.md).

Warehouse tables:

| Table | Grain |
|---|---|
| `tickets_raw` | One row per ticket, latest loaded version |
| `rejects` | One row per rejected input row, with `source_file` and `reason_code` |
| `dim_category` | One row per issue category |
| `fact_tickets` | One row per ticket, with `is_closed` and `resolution_hours` |
| `daily_tickets` | One row per creation date and category |

Dashboard file `data/gold/fact_service_requests.parquet`, one row per ticket:
`request_id`, `created_date`, `category`, `area`, `status`,
`resolution_hours`, `is_closed`, `closed_date`. If this file does not exist
yet, the dashboard shows clearly labelled synthetic demo data instead.

The included sample data in `data/sample/` is fully synthetic: 12 rows, of
which 10 are valid and 2 are intentionally invalid so the rejects flow is
visible on the first run. It contains no real customer data.

## Measures

Defined once in `measures.py` and used by both the pipeline and dashboard:

| Measure | Definition |
|---|---|
| Volume | Total number of tickets |
| Median time to close | Median resolution hours, closed tickets only |
| P90 time to close | 90th percentile resolution hours, closed tickets only |
| Open backlog | Tickets that are not closed |
| Share closed within SLA | Closed tickets resolved within the SLA hours, divided by closed tickets with a resolution time |

For the sample data at the default 24 hour SLA the expected summary is
volume 10, median 8.0 hours, P90 28.8 hours, open backlog 3, SLA share
0.8571. The end-to-end test asserts exactly these numbers.

## Project structure

```text
.
├── app.py                  Streamlit dashboard (UI runs only under main())
├── new_app.py              newer dashboard draft (team to pick one)
├── newest_app.py           newest dashboard draft (team to pick one)
├── pipeline.py             CLI: load, build tables, export gold, print summary
├── run_pipeline.sh         run the pipeline from the repo root
├── measures.py             the five canonical measure definitions
├── CHANGES.md              what was fixed and why, in plain words
├── src/
│   ├── loader.py           idempotent CSV loading with upserts and rejects
│   ├── validation.py       row classification and reason-code checks
│   ├── reason_codes.py     reject reason code constants
│   └── build_tables.py     runs sql/*.sql, exports the gold Parquet file
├── sql/                    dim_category, fact_tickets, daily_tickets
├── data/sample/            synthetic sample input
├── tests/                  pytest suite, self-contained fixtures
├── scripts/                check_personal_data.py repo privacy search
├── docs/                   team roles, design notes, privacy/rebuild note
├── notebooks/archive/      older notebooks, kept for reference
├── Dockerfile
└── requirements.txt
```

Generated files (`data/civic_pulse.duckdb`, `data/gold/`) are gitignored and
recreated by running the pipeline.

## Docker

```bash
docker build -t civic-pulse .
docker run --rm civic-pulse            # runs the pipeline on the sample data
docker run --rm -p 8501:8501 civic-pulse streamlit run app.py --server.address 0.0.0.0
```

The image runs the pipeline on the sample data at build time, so the
dashboard command shows real sample data, not demo mode. To use your own
data in a container, mount it and run the pipeline first, for example
`docker run --rm -v "$PWD/data:/app/data" civic-pulse python pipeline.py --input data/your_file.csv`.
Then pass the same `-v "$PWD/data:/app/data"` mount to the dashboard
container too (`docker run --rm -p 8501:8501 -v "$PWD/data:/app/data" civic-pulse streamlit run app.py --server.address 0.0.0.0`),
otherwise it shows the sample data baked into the image instead of yours.

## Tests and CI

`pytest -q` runs the full suite with no external files needed: measures,
loader idempotency and updates, rejects, SQL tables, real-world date
formats end to end, and an end-to-end pipeline run on the sample data.
`ruff check .` lints the code (install ruff separately; it is a dev tool,
not a runtime dependency). GitHub Actions runs ruff, the same suite, and a
pipeline smoke test on every push and pull request
(`.github/workflows/tests.yml`).

## Privacy and rebuild check

Personal fields are dropped at load time and appear only in the raw CSV
files, never in the database, dashboard export, or dashboard. Deleting
`data/civic_pulse.duckdb` and running `python pipeline.py` rebuilds all
tables from the sample data. The dated check note is in
`docs/privacy-rebuild-check.md`, the automated proof is in
`tests/test_privacy_rebuild.py`, and `python scripts/check_personal_data.py`
searches the repo for personal fields and classifies every hit.
