import os
from pathlib import Path
import pytest

from src.loader import load_month_file

DEFAULT_SAMPLE_FILE = Path.home() / "Desktop" / "data" / "TB_tickets_2025_11.csv"


def _resolve_month_file() -> Path:
    env_path = os.getenv("REPEAT_LOAD_TEST_FILE")
    if env_path:
        return Path(env_path)
    return DEFAULT_SAMPLE_FILE


def test_repeat_load_keeps_row_count_unchanged(tmp_path: Path) -> None:
    month_file = _resolve_month_file()
    if not month_file.exists():
        pytest.skip(
            f"Sample monthly file not found at {month_file}. "
            "Extract a monthly CSV from TB_tickets_Nov25_Oct26 (1).zip there "
            "or set REPEAT_LOAD_TEST_FILE=/path/to/TB_tickets_2025_11.csv"
        )

    db_path = tmp_path / "repeat_load_test.duckdb"

    first_count = load_month_file(month_file, db_path)
    print(f"\nRow count after first load ({month_file.name}): {first_count}")

    second_count = load_month_file(month_file, db_path)
    print(f"Row count after second load ({month_file.name}): {second_count}")

    assert first_count["loaded_rows"] > 0, "Expected at least one loaded row on first load"
    assert second_count["loaded_rows"] == 0, "Expected repeat load to insert 0 new rows"
    assert first_count["raw_file_rows"] == first_count["loaded_rows"] + first_count["rejected_rows"]
