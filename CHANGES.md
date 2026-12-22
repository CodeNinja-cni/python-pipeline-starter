# What was broken and what changed

This file explains the Phase 1 fix pass in plain language. Each item says
what the problem was, why it mattered, and what the fix is, so the reasoning
is reusable next time a similar bug shows up.

## 1. Fresh install failed immediately

Problem: `requirements.txt` listed only `duckdb` and `pytest`, but
`measures.py` imports `pandas` and `app.py` needs `numpy`, `plotly`,
`streamlit`, and a Parquet engine (`pyarrow`). On a clean machine the
pipeline, the dashboard, and pytest all died with `ModuleNotFoundError`.

Fix: every imported package is now in `requirements.txt`. Rule of thumb:
if code imports it, requirements must list it, and the only way to know is
to test in a fresh virtual environment.

## 2. The pipeline never actually loaded any data

Problem: `pipeline.py` looked for a database at `/tmp/tarang_pipeline.duckdb`
and, if it was missing, quietly printed a summary of zeros. Nothing ever
loaded a CSV, so `run_pipeline.sh` and the Docker image appeared to succeed
while doing nothing. There was also no sample data in the repo.

Fix: `pipeline.py` is now a real CLI. `python pipeline.py` loads the CSV
files in `data/sample/` (or `--input` for your own files), builds the
tables, exports the dashboard file, and prints the measures. Synthetic
sample data is included so a clean checkout works on the first run. A
pipeline that cannot find its input now fails loudly instead of printing
zeros.

## 3. Dashboard and pipeline disagreed on the data contract

Problem: `app.py` read `data/gold/fact_service_requests.parquet` with
columns like `category` and `status`, but the pipeline built DuckDB tables
with columns like `issue_name` and `state` and never wrote that Parquet
file. The dashboard only ever showed its synthetic fallback data, without
saying so.

Fix: the pipeline now exports exactly the file and columns the dashboard
expects (see the data contract in README.md). If the file is missing, the
dashboard shows a visible "Demo mode" warning. When two components exchange
data, write the contract down and test it end to end.

## 4. Two READMEs that collide on Windows and macOS

Problem: the repo had both `README.md` and `ReadMe.md`. On case-insensitive
filesystems those are the same filename, so cloning kept only one of them
and marked the other as modified. The surviving README was also truncated
mid code-block with no setup instructions.

Fix: one `README.md` with full setup, run, test, and data-contract docs.
Team roles moved to `docs/team-roles.md`, unchanged.

## 5. Measure bugs: open tickets skewed close-time stats

Problem: median and P90 time to close included open tickets whenever a
`resolution_hours` value happened to be present, even though they are
defined as closed-ticket measures. Separately, the `is_closed` boolean flag
was ignored because the missing-value check treated all booleans as
missing, and subtracting a timezone-aware timestamp from a naive one could
crash. Date formats used in the notebooks, like `02-11-2025 09:00`, were
not parsed.

Fix: close-time measures now filter to closed tickets first. Booleans are
treated as real values. Timezone-aware timestamps are normalized to UTC
before subtraction. The notebook date formats are supported. Each fix has a
test in `tests/test_measures.py`.

## 6. Loader lost updates and dropped bad rows silently

Problem: repeat-load deduplication used a key that excluded `CLOSED`.
When a ticket moved from Open to Closed, the old loader inserted a second
row for it in `tickets_raw` and relied on the fact table to pick the newer
one; when only the `CLOSED` timestamp changed without a state change, the
update was dropped entirely. The loader assumed columns like `VIA` and `PLAN` always exist,
returned the total table size instead of how many rows the file loaded, and
had no validation: the reject logic existed only inside a notebook,
duplicated across cells, pointing at files that did not exist. CSV column
names were also interpolated into SQL without escaping.

Fix: valid rows are upserted by `TICKET_ID`, so reloads are idempotent and
updates land. Validation moved into `src/validation.py` with reason codes
in `src/reason_codes.py`; rejected rows go to a `rejects` table with the
reason instead of vanishing. Missing optional columns are filled in,
missing required columns produce a clear error, column names are validated
before use in SQL, and the loader returns per-file counts.

## 7. SQL and path fragility

Problem: `fact_tickets.sql` assumed optional columns exist and produced
negative `resolution_hours` when closed was before created.
`build_tables.py` looked for a relative `sql` folder, so it broke when run
from any other directory, and the three scripts ran without a transaction,
so a failure halfway left half-built tables.

Fix: the loader and table builder guarantee the columns the SQL needs,
negative durations become NULL, the SQL directory is resolved relative to
the repo, and all three scripts run in one transaction.

## 8. Tests that skipped instead of testing

Problem: the repeat-load test needed a CSV on someone's Desktop and skipped
everywhere else, so the most important behavior was untested in a clean
checkout. The dashboard test imported `app.py`, which ran the whole
Streamlit UI at import time, and skipped when dependencies were missing,
which hid the broken requirements file.

Fix: tests use self-contained fixtures created in temp directories, and
`app.py` only runs its UI under `main()`, so importing it in tests is safe.
`pytest -q` now runs everything with no skips. An end-to-end test runs the
pipeline on the sample data and asserts the hand-checked summary numbers,
then reruns it to prove idempotency.

## 9. Docker and ignore files

Problem: the Dockerfile installed the incomplete requirements, ran the
no-op pipeline as root, and copied the whole repo including notebooks and
caches because there was no `.dockerignore`. `.gitignore` missed DuckDB
files, generated data, and test caches.

Fix: full dependencies, a non-root user, a `.dockerignore`, and a completed
`.gitignore`. The default container command runs the pipeline on the sample
data; README.md shows the dashboard command.

## 10. Notebooks and naming

Problem: one notebook mixed a short hotel-bookings exploration (cells
0 to 3, with a `pip install` cell) with real ticket deduplication and
DuckDB loading work (cells 4 to 24), and the other duplicated the reject
logic. The project
was called CivicPulse, Tarang Broadband, and python-pipeline-starter in
different places.

Fix: both notebooks are preserved under `notebooks/archive/` with a note
explaining what they were; nothing of the team's work was deleted. The
reject logic they prototyped now lives in `src/`. User-facing naming is
CivicPulse everywhere; the `TB_` sample filename convention is documented
as source-data naming.

## 11. Independent verification round

After the first fix pass, an independent reviewer ran the project and
probed it with the team's real timestamp formats. That caught an important
bug the sample data could not show: the validator accepted formats like
`21-11-2025 10:10` and `21/11/25 09:00 AM` but stored the raw text, and
DuckDB then turned those values into NULL or misread the year as 0021.
Real monthly files would have silently lost rows. The lesson: test with
data shaped like the real input, not only with tidy sample data.

Fixes from that round: valid timestamps are normalized to ISO text and
ticket IDs are stripped before storage, with an end-to-end test using both
real formats; customer name and phone are no longer copied into the
rejects table; the Docker image generates dashboard data at build time so
the dashboard does not open in demo mode; clearing the dashboard date
filter no longer crashes; numpy boolean flags are respected in measures;
input files containing pipeline-owned column names (`source_month`,
`source_file`, `reason_code`) no longer crash the loader; ruff now runs in
CI; and a few descriptions in these docs were corrected for accuracy.

## 12. Second verification round

A second independent review checked the fixes from section 11 and found
that one of them was not actually fixed. The numpy boolean check looked
for a type named `bool_`, but NumPy 2.x calls that type `bool`, so
`is_closed` flags coming from numpy or pandas rows were still read the
wrong way round, and a true flag could even be read as 1.0 resolution
hours. Worse, the regression test for it passed anyway: it combined one
open and one closed row, and the two wrong answers cancelled out to the
expected total. The lesson is worth remembering: when a test covers two
cases, assert each case on its own. A combined assertion can pass while
every individual case is wrong.

Fixes from that round: the boolean check now recognises numpy bool
scalars on both NumPy 1.x and 2.x, and the test asserts each row
separately plus the resolution-hours case; the Streamlit minimum version
was raised to 1.50, the first version supporting the `width="stretch"`
dashboard option; reserved and personal-data column names are matched
without caring about header case, so files with headers like
`SOURCE_MONTH` or `cust_name` load cleanly instead of crashing in
DuckDB, and known columns are renamed to one canonical spelling; and the
README Docker example now notes that the dashboard container needs the
same data mount as the pipeline container.

## 13. Privacy and rebuild check (2026-12-21 internship task)

Task: prove no personal data appears outside the raw files, and that
deleting the database and running one command rebuilds everything.

What was found first: the current main branch did not run as checked
out. The sample data folder was missing, so `python pipeline.py` failed
with file not found. Several fixed files had been uploaded flattened at
the repo root instead of in `src/`, `tests/`, and `docs/`, the README
had been overwritten by the archived-notebooks readme, and `ReadMe.md`
was back, colliding with `README.md` on Mac and Windows. The newer
loader in `src/` did scrub personal fields, which was the right idea,
but it skipped the date normalization and validation, and the gold
export did not match the dashboard columns.

Fix: restored the folder structure (loader, validation, and reason
codes in `src/`; tests in `tests/`; sample data in `data/sample/`;
design and team roles in `docs/`), removed the flattened duplicates
and the colliding `ReadMe.md`, and kept the scrubbing idea, extended:
personal columns (`CUST_NAME`, `PHONE`, plus name, mobile, email, and
address variants) are now dropped at load time, so they stay only in
the raw CSV files and never reach any table, export, or dashboard.
`new_app.py` and `newest_app.py` were left as they are; the team should
pick one dashboard file eventually so there is a single source of truth.

Proof: `tests/test_privacy_rebuild.py` runs fake personal values
through the pipeline and checks every table, the gold export, and the
dashboard data, plus a delete-the-database rebuild test.
`scripts/check_personal_data.py` searches the repo and classifies each
hit. The short dated note is `docs/privacy-rebuild-check.md`. Lesson:
a check you cannot rerun is just an opinion, so the proof lives in
tests and a script, not only in this file.

## 14. Independent verification of the privacy/rebuild work

An independent reviewer probed the section 13 work with its own data
instead of trusting the tests. The core claims held: no genuine personal
data in the repo or outputs, and delete-and-rebuild reproduced every
number. It also found real gaps, now fixed:

- `scripts/check_personal_data.py` matched field names case-sensitively
  (the `re.IGNORECASE` flag was inside a comment), missed formatted phone
  numbers and emails, did not treat `measures.py` as output code, and
  never searched the sample data. A planted lowercase leak passed with
  "OK". All fixed, with a test that plants leaks and expects failure.
- The loader dropped only the seven listed personal columns, so a column
  named `FULL_NAME` or `PHONE_NUMBER` would have been stored. The loader
  now allowlists: only the required and optional ticket columns are ever
  stored, and older databases have non-allowlisted columns dropped from
  both `tickets_raw` and `rejects`. One caveat stays: dropped values can
  linger as bytes inside an old `.duckdb` file, so delete and rebuild to
  purge them completely.
- One measures test could pass even if boolean `is_closed` handling
  broke, because its two rows cancelled out. It now asserts each case
  separately with different hours.
- `Correction_of_tests.ipynb` moved to `notebooks/archive/` where the
  docs always said it was, with a warning not to run it on real files.
  `newest_app.py` had a dead "outage log not yet present" banner (the
  check ran after the column was defaulted in) and deprecated Streamlit
  width arguments; both fixed. Relative `--db`/`--gold`/`--input` paths
  now always mean "relative to where you run the command"; the defaults
  are absolute repo paths, so no-flag runs work from anywhere.

Lesson: a checker that only ever runs on a clean repo proves nothing.
Plant the leak and watch it fail.
