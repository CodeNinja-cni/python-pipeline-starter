from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml


@dataclass(frozen=True)
class SplitSpec:
    split_id: int
    cutoff_date: pd.Timestamp
    train_start: pd.Timestamp
    train_end: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp


def load_config(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    cutoffs = [pd.Timestamp(d).normalize() for d in cfg["cutoffs"]]
    if len(cutoffs) < 3:
        raise ValueError("Provide at least 3 cut-off dates in config.")
    if cutoffs != sorted(cutoffs) or len(set(cutoffs)) != len(cutoffs):
        raise ValueError("cutoffs must be strictly ascending and unique.")
    cfg["_parsed_cutoffs"] = cutoffs
    return cfg


def load_daily_counts(cfg: dict[str, Any]) -> pd.DataFrame:
    path = Path(cfg["input_path"])
    cols = cfg["columns"]

    if path.suffix.lower() == ".parquet":
        df = pd.read_parquet(path)
    elif path.suffix.lower() == ".csv":
        df = pd.read_csv(path)
    else:
        raise ValueError(f"Unsupported input format: {path.suffix}")

    date_col = cols["date"]
    group_col = cols["group"]
    area_col = cols["area"]
    target_col = cols["target"]

    df = df.copy()
    df[date_col] = pd.to_datetime(df[date_col]).dt.normalize()
    df[area_col] = df[area_col].fillna("Unallocated").astype(str).str.strip()
    df[group_col] = df[group_col].astype(str).str.strip()

    # Business rule 4: exclude installation, billing, and TEST if raw issue_type is present
    issue_col = cols.get("issue_type")
    if issue_col and issue_col in df.columns:
        issue_norm = df[issue_col].astype(str).str.strip().str.upper()
        excluded = {"INSTALLATION", "INSTALL", "BILLING", "TEST"}
        df = df[~issue_norm.isin(excluded)]

    # Requirement N13: keep outage flag if available so non-outage/outage can be separated
    outage_col = cols.get("is_outage")
    group_keys = [date_col, group_col, area_col]
    if outage_col and outage_col in df.columns:
        df[outage_col] = df[outage_col].fillna(False).astype(bool)
        group_keys.append(outage_col)

    daily = (
        df.groupby(group_keys, as_index=False)[target_col]
        .sum()
        .sort_values(group_keys)
        .reset_index(drop=True)
    )
    return daily


def build_splits(
    min_date: pd.Timestamp,
    cutoffs: list[pd.Timestamp],
    horizon_days: int,
    min_train_days: int,
) -> list[SplitSpec]:
    splits: list[SplitSpec] = []
    for idx, cutoff in enumerate(cutoffs, start=1):
        train_start = min_date
        train_end = cutoff
        if (train_end - train_start).days + 1 < min_train_days:
            raise ValueError(
                f"Split {idx} (cutoff={cutoff.date()}) has fewer than {min_train_days} training days."
            )
        test_start = cutoff + pd.Timedelta(days=1)
        test_end = test_start + pd.Timedelta(days=horizon_days - 1)
        splits.append(
            SplitSpec(
                split_id=idx,
                cutoff_date=cutoff,
                train_start=train_start,
                train_end=train_end,
                test_start=test_start,
                test_end=test_end,
            )
        )
    return splits


def assert_no_temporal_leakage(
    train_df: pd.DataFrame,
    test_df: pd.DataFrame,
    date_col: str,
    split: SplitSpec,
) -> dict[str, Any]:
    train_dates = set(pd.to_datetime(train_df[date_col]).dt.normalize().unique())
    test_dates = set(pd.to_datetime(test_df[date_col]).dt.normalize().unique())

    overlap = sorted(train_dates.intersection(test_dates))
    if overlap:
        raise AssertionError(
            f"Leakage detected in split {split.split_id}: overlapping dates {overlap[:5]}"
        )
    if train_dates and max(train_dates) > split.cutoff_date:
        raise AssertionError(
            f"Leakage detected in split {split.split_id}: train max date > cutoff"
        )
    if test_dates and min(test_dates) <= split.cutoff_date:
        raise AssertionError(
            f"Leakage detected in split {split.split_id}: test min date <= cutoff"
        )

    return {
        "split_id": split.split_id,
        "cutoff_date": str(split.cutoff_date.date()),
        "train_min_date": str(min(train_dates).date()) if train_dates else None,
        "train_max_date": str(max(train_dates).date()) if train_dates else None,
        "test_min_date": str(min(test_dates).date()) if test_dates else None,
        "test_max_date": str(max(test_dates).date()) if test_dates else None,
        "overlap_count": len(overlap),
        "passed": True,
    }


def predict_seasonal_naive(
    history_df: pd.DataFrame,
    test_df: pd.DataFrame,
    date_col: str,
    group_col: str,
    area_col: str,
    target_col: str,
    lag_weeks: int = 1,
) -> pd.Series:
    """Same-weekday value from `lag_weeks` earlier using only history <= cutoff."""
    lookup = history_df.set_index([date_col, group_col, area_col])[target_col]
    lag_delta = pd.Timedelta(weeks=lag_weeks)

    preds = []
    for row in test_df.itertuples(index=False):
        dt = getattr(row, date_col)
        grp = getattr(row, group_col)
        area = getattr(row, area_col)
        ref_date = dt - lag_delta
        val = lookup.get((ref_date, grp, area), np.nan)
        if pd.isna(val):
            # Fallback to group+area mean over available history if exact lag missing
            fallback = history_df[
                (history_df[group_col] == grp) & (history_df[area_col] == area)
            ][target_col].mean()
            val = 0.0 if pd.isna(fallback) else float(fallback)
        preds.append(float(val))
    return pd.Series(preds, index=test_df.index, dtype=float)


def run_backtest(cfg_path: Path) -> None:
    cfg = load_config(cfg_path)
    cols = cfg["columns"]
    date_col = cols["date"]
    group_col = cols["group"]
    area_col = cols["area"]
    target_col = cols["target"]
    outage_col = cols.get("is_outage")

    daily = load_daily_counts(cfg)
    if daily.empty:
        raise ValueError("Daily counts DataFrame is empty after filtering.")

    splits = build_splits(
        min_date=daily[date_col].min(),
        cutoffs=cfg["_parsed_cutoffs"],
        horizon_days=int(cfg["horizon_days"]),
        min_train_days=int(cfg["min_train_days"]),
    )

    all_errors: list[pd.DataFrame] = []
    leakage_checks: list[dict[str, Any]] = []

    for split in splits:
        train_df = daily[
            (daily[date_col] >= split.train_start) & (daily[date_col] <= split.train_end)
        ].copy()
        test_df = daily[
            (daily[date_col] >= split.test_start) & (daily[date_col] <= split.test_end)
        ].copy()

        leakage_checks.append(
            assert_no_temporal_leakage(train_df, test_df, date_col, split)
        )
        if test_df.empty:
            continue

        # Optional: evaluate non-outage tickets by default if outage column exists
        eval_test = test_df
        if outage_col and outage_col in test_df.columns:
            eval_test = test_df[~test_df[outage_col]].copy()

        eval_test["pred_seasonal_naive"] = predict_seasonal_naive(
            history_df=train_df,
            test_df=eval_test,
            date_col=date_col,
            group_col=group_col,
            area_col=area_col,
            target_col=target_col,
            lag_weeks=int(cfg.get("seasonal_lag_weeks", 1)),
        )
        eval_test["abs_error"] = (
            eval_test[target_col] - eval_test["pred_seasonal_naive"]
        ).abs()
        eval_test["sq_error"] = (
            eval_test[target_col] - eval_test["pred_seasonal_naive"]
        ) ** 2

        grouped = (
            eval_test.groupby([group_col, area_col], as_index=False)
            .agg(
                n_obs=(target_col, "count"),
                actual_mean=(target_col, "mean"),
                pred_mean=("pred_seasonal_naive", "mean"),
                mae=("abs_error", "mean"),
                rmse=("sq_error", lambda s: float(np.sqrt(np.mean(s)))),
            )
        )
        grouped.insert(0, "split_id", split.split_id)
        grouped.insert(1, "cutoff_date", str(split.cutoff_date.date()))
        grouped.insert(2, "test_start", str(split.test_start.date()))
        grouped.insert(3, "test_end", str(split.test_end.date()))
        all_errors.append(grouped)

    out_dir = Path(cfg["output_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    per_split_errors = pd.concat(all_errors, ignore_index=True)
    per_split_path = out_dir / "mae_by_group_area_split.csv"
    per_split_errors.to_csv(per_split_path, index=False)

    summary = (
        per_split_errors.groupby([group_col, area_col], as_index=False)
        .agg(
            splits_evaluated=("split_id", "nunique"),
            total_obs=("n_obs", "sum"),
            mean_mae=("mae", "mean"),
            weighted_mae=("mae", lambda s: float(
                np.average(s, weights=per_split_errors.loc[s.index, "n_obs"])
            )),
            mean_rmse=("rmse", "mean"),
        )
        .sort_values("weighted_mae", ascending=False)
    )
    summary_path = out_dir / "mae_by_group_area_summary.csv"
    summary.to_csv(summary_path, index=False)

    audit_path = out_dir / "leakage_audit.json"
    audit_path.write_text(json.dumps(leakage_checks, indent=2), encoding="utf-8")

    print(f"Saved per-split errors: {per_split_path}")
    print(f"Saved summary errors:   {summary_path}")
    print(f"Saved leakage audit:    {audit_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Rolling-origin backtest")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/backtest_splits.yaml"),
        help="Path to backtest YAML config",
    )
    args = parser.parse_args()
    run_backtest(args.config)


if __name__ == "__main__":
    main()