# Archived notebooks

These notebooks are kept for reference. They are not part of the pipeline
and nothing imports them.

- `Correction_of_tests.ipynb` prototyped the row-validation and reject
  reason-code logic. That logic now lives in `src/validation.py` and
  `src/reason_codes.py`, with tests, so the notebook is historical.
- `datawithoutduplicatedrows.ipynb.ipynb` starts with a short
  hotel-bookings exploration (cells 0 to 3, including a package install
  cell and an external dataset), then does real CivicPulse work in cells
  4 to 24: deduplicating `TB_tickets_2025_11.csv`, loading it into DuckDB,
  parsing timestamps, and checking for nulls. It is archived here rather
  than deleted so the work is not lost, but it should not be run as part
  of the pipeline.
