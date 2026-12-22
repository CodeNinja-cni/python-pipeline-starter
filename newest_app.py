"""CivicPulse dashboard (Streamlit).

Run with:  streamlit run newest_app.py

Importing this module does not execute the UI, so tests can import it safely.
The dashboard reads data/gold/fact_service_requests.parquet, which the
pipeline writes. If that file is missing, clearly labelled synthetic demo
data is shown instead so the layout can still be previewed.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from measures import (
    compute_measures_summary,
    median_time_to_close,
    open_backlog,
    p90_time_to_close,
    share_closed_within_sla,
    ticket_volume,
)

REPO_ROOT = Path(__file__).resolve().parent
GOLD_DATA_PATH = REPO_ROOT / "data" / "gold" / "fact_service_requests.parquet"
SLA_MAX_HOURS = 24.0
REQUIRED_COLUMNS = ["request_id", "created_date", "category", "area", "status", "resolution_hours"]
OUTAGE_CANDIDATE_COLUMNS = ("is_area_outage", "is_outage", "outage_flag")

OUTAGE_MODE_INCLUDE_ALL = "Include All"
OUTAGE_MODE_EXCLUDE_OUTAGES = "Exclude Outages"
OUTAGE_MODE_SIDE_BY_SIDE = "Side-by-Side (With vs Without)"
OUTAGE_MODES = (
    OUTAGE_MODE_INCLUDE_ALL,
    OUTAGE_MODE_EXCLUDE_OUTAGES,
    OUTAGE_MODE_SIDE_BY_SIDE,
)


def _coerce_bool_series(series: pd.Series) -> pd.Series:
    """Convert heterogeneous outage flags into a clean boolean Series."""
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False)
    if pd.api.types.is_numeric_dtype(series):
        return series.fillna(0).astype(float) != 0.0
    normalized = series.fillna("").astype(str).str.strip().str.lower()
    return normalized.isin({"true", "1", "yes", "y", "outage"})


def normalize_outage_column(dataframe: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
    """Ensure `is_area_outage` exists as a boolean column.

    Returns (dataframe, has_explicit_outage_column). If the input has no
    outage column yet (e.g., before January NOC outage logs are wired),
    defaults all rows to False so December releases keep working safely.
    """
    df = dataframe.copy()
    for col in OUTAGE_CANDIDATE_COLUMNS:
        if col in df.columns:
            df["is_area_outage"] = _coerce_bool_series(df[col])
            return df, True
    df["is_area_outage"] = False
    return df, False


def apply_outage_mode(dataframe: pd.DataFrame, mode: str = OUTAGE_MODE_INCLUDE_ALL) -> pd.DataFrame:
    """Filter rows according to the selected outage mode."""
    df, _ = normalize_outage_column(dataframe)
    if mode == OUTAGE_MODE_EXCLUDE_OUTAGES:
        return df[~df["is_area_outage"]].copy()
    return df


def synthetic_demo_data() -> pd.DataFrame:
    """Deterministic demo data. Open tickets have no resolution time."""
    rng = np.random.default_rng(42)
    n_rows = 1200
    base_date = datetime(2026, 11, 1).date()
    dates = [base_date + timedelta(days=int(d)) for d in rng.integers(0, 38, size=n_rows)]
    categories = [
        "Road & Pothole Repair",
        "Water Supply & Leakage",
        "Streetlight Outage",
        "Waste Management",
        "Drainage & Sanitation",
        "Parks & Public Spaces",
    ]
    areas = ["North Zone", "South Zone", "East Zone", "West Zone", "Central District"]
    statuses = rng.choice(["Resolved", "In Progress", "Open"], size=n_rows, p=[0.68, 0.20, 0.12])
    resolution = np.round(rng.uniform(4.0, 96.0, size=n_rows), 1).astype(float)
    resolution[statuses != "Resolved"] = np.nan
    is_area_outage = rng.random(size=n_rows) < 0.08
    return pd.DataFrame(
        {
            "request_id": [f"CP-{10000 + i}" for i in range(n_rows)],
            "created_date": dates,
            "category": rng.choice(categories, size=n_rows, p=[0.26, 0.22, 0.18, 0.16, 0.11, 0.07]),
            "area": rng.choice(areas, size=n_rows),
            "status": statuses,
            "resolution_hours": resolution,
            "is_closed": statuses == "Resolved",
            "is_area_outage": is_area_outage,
        }
    )


def load_data(gold_path: str | Path = GOLD_DATA_PATH) -> tuple[pd.DataFrame, bool]:
    """Return (dataframe, is_demo). Raises ValueError with a clear message if
    the gold file exists but does not match the dashboard contract."""
    path = Path(gold_path)
    if not path.exists():
        df, has_outage_col = normalize_outage_column(synthetic_demo_data())
        df.attrs["has_outage_col"] = has_outage_col
        return df, True
    df = pd.read_parquet(path)
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(
            f"{path} is missing dashboard column(s): {', '.join(missing)}. "
            "Re-run pipeline.py to regenerate it."
        )
    df = df.copy()
    df["created_date"] = pd.to_datetime(df["created_date"], errors="coerce").dt.date
    df = df[df["created_date"].notna()]
    df["category"] = df["category"].fillna("UNKNOWN")
    df["area"] = df["area"].fillna("Unknown")
    df["status"] = df["status"].fillna("Open")
    df, has_outage_col = normalize_outage_column(df)
    # Remember whether source data really had an outage column; after
    # normalization it always exists, so checking later always says yes
    # and the "not yet present" banner would never show.
    df.attrs["has_outage_col"] = has_outage_col
    return df, False


def resolve_date_range(date_range, min_date, max_date):
    """Turn the date_input widget value into a (start, end) pair.

    Clearing the widget gives an empty tuple, which means "no date filter",
    so fall back to the full data range instead of crashing.
    """
    if isinstance(date_range, (tuple, list)):
        if len(date_range) == 2:
            return date_range[0], date_range[1]
        if len(date_range) == 1:
            return date_range[0], date_range[0]
        return min_date, max_date
    return date_range, date_range


def compute_dual_measures(dataframe: pd.DataFrame) -> dict[str, dict[str, object]]:
    """Compute all five canonical measures with and without area-wide outage tickets."""
    with_df = apply_outage_mode(dataframe, OUTAGE_MODE_INCLUDE_ALL)
    without_df = apply_outage_mode(dataframe, OUTAGE_MODE_EXCLUDE_OUTAGES)
    return {
        "with_outages": compute_measures_summary(with_df, max_hours=SLA_MAX_HOURS),
        "without_outages": compute_measures_summary(without_df, max_hours=SLA_MAX_HOURS),
    }


def build_report_rows(
    dataframe: pd.DataFrame,
    include_outage_comparison: bool = False,
) -> list[dict[str, object]]:
    """Build category summary rows using canonical definitions from measures.py."""
    rows: list[dict[str, object]] = []
    for category, group in dataframe.groupby("category", sort=False):
        summary = compute_measures_summary(group, max_hours=SLA_MAX_HOURS)
        sla_share = summary["share_closed_within_sla"]
        row: dict[str, object] = {
            "Category": category,
            "Volume": summary["volume"],
            "Median Close (hrs)": summary["median_time_to_close_hours"],
            "P90 Close (hrs)": summary["p90_time_to_close_hours"],
            "Open Backlog": summary["open_backlog"],
            "SLA Share (%)": round(sla_share * 100, 1) if sla_share is not None else None,
        }
        if include_outage_comparison:
            no_outage_group = apply_outage_mode(group, OUTAGE_MODE_EXCLUDE_OUTAGES)
            no_outage_summary = compute_measures_summary(no_outage_group, max_hours=SLA_MAX_HOURS)
            no_outage_sla = no_outage_summary["share_closed_within_sla"]
            row["Volume (Excl. Outage)"] = no_outage_summary["volume"]
            row["Median Close Excl. (hrs)"] = no_outage_summary["median_time_to_close_hours"]
            row["P90 Close Excl. (hrs)"] = no_outage_summary["p90_time_to_close_hours"]
            row["Backlog (Excl. Outage)"] = no_outage_summary["open_backlog"]
            row["SLA Share Excl. (%)"] = (
                round(no_outage_sla * 100, 1) if no_outage_sla is not None else None
            )
        rows.append(row)
    return sorted(rows, key=lambda r: int(r["Volume"]), reverse=True)


def build_category_status_rows(dataframe: pd.DataFrame) -> pd.DataFrame:
    """Chart 1 data: closed vs open ticket counts per category (long format).

    Uses ticket_volume and open_backlog from measures.py, so closed = volume - open.
    """
    records: list[dict[str, object]] = []
    for category, group in dataframe.groupby("category", sort=False):
        volume = ticket_volume(group)
        still_open = open_backlog(group)
        records.append({"Category": category, "Status": "Closed", "Tickets": volume - still_open})
        records.append({"Category": category, "Status": "Open", "Tickets": still_open})
    return pd.DataFrame(records, columns=["Category", "Status", "Tickets"])


def build_median_close_rows(dataframe: pd.DataFrame) -> pd.DataFrame:
    """Chart 2 data: median hours to close per category, closed tickets only.

    Categories with no closed tickets have no median and are left out.
    """
    records: list[dict[str, object]] = []
    for category, group in dataframe.groupby("category", sort=False):
        median_hours = median_time_to_close(group)
        if median_hours is not None:
            records.append({"Category": category, "Median Close (hrs)": median_hours})
    return pd.DataFrame(records, columns=["Category", "Median Close (hrs)"])


def build_open_by_area_rows(dataframe: pd.DataFrame) -> pd.DataFrame:
    """Chart 3 data: open ticket count per area, highest first."""
    records = [
        {"Area": area, "Open Tickets": open_backlog(group)}
        for area, group in dataframe.groupby("area", sort=False)
    ]
    frame = pd.DataFrame(records, columns=["Area", "Open Tickets"])
    return frame.sort_values("Open Tickets", ascending=False).reset_index(drop=True)


def _format_metric_pair(
    with_val: str,
    without_val: str,
    delta_str: str | None = None,
) -> tuple[str, str | None]:
    if delta_str is None:
        return f"{with_val} / {without_val}", "With / Excl. Outages"
    return f"{with_val} / {without_val}", delta_str


def main() -> None:
    import plotly.express as px
    import streamlit as st

    st.set_page_config(page_title="CivicPulse Dashboard", page_icon="📊", layout="wide")

    @st.cache_data
    def cached_load() -> tuple[pd.DataFrame, bool, bool]:
        loaded_df, demo_flag = load_data()
        has_outage_col = bool(loaded_df.attrs.get("has_outage_col", False))
        return loaded_df, demo_flag, has_outage_col

    try:
        df, is_demo, has_outage_col = cached_load()
    except Exception as exc:  # noqa: BLE001 - dashboard shows a readable error, not a traceback
        st.error(f"Could not load dashboard data: {exc}")
        st.stop()
        return

    st.title("CivicPulse: Municipal Service Analytics")
    if is_demo:
        st.warning(
            "Demo mode: showing synthetic sample data because "
            "data/gold/fact_service_requests.parquet does not exist yet. "
            "Run `python pipeline.py` to generate real dashboard data."
        )
    if not has_outage_col:
        st.info(
            "NOC outage log not yet present in gold data; defaulting all tickets to non-outage "
            "(0 excluded) until the January rollout."
        )
    if df.empty:
        st.warning("The dashboard data file contains no rows. Run the pipeline on input data first.")
        st.stop()
        return

    st.sidebar.header("Filters")
    min_date, max_date = df["created_date"].min(), df["created_date"].max()
    date_range = st.sidebar.date_input(
        "Date Range", value=(min_date, max_date), min_value=min_date, max_value=max_date
    )
    all_categories = sorted(df["category"].dropna().unique().tolist())
    selected_categories = st.sidebar.multiselect(
        "Category", options=all_categories, default=all_categories
    )
    all_areas = sorted(df["area"].dropna().unique().tolist())
    selected_areas = st.sidebar.multiselect("Area / Zone", options=all_areas, default=all_areas)
    outage_mode = st.sidebar.radio(
        "Area-Wide Outage View",
        options=list(OUTAGE_MODES),
        index=0,
        help="Compare all five measures with and without NOC outage-window tickets.",
    )

    start_date, end_date = resolve_date_range(date_range, min_date, max_date)

    scoped_df = df[
        (df["created_date"] >= start_date)
        & (df["created_date"] <= end_date)
        & (df["category"].isin(selected_categories))
        & (df["area"].isin(selected_areas))
    ]
    if scoped_df.empty:
        st.warning("No records match the current filter selection. Adjust your filters in the sidebar.")
        st.stop()
        return

    filtered_df = apply_outage_mode(scoped_df, outage_mode)
    if filtered_df.empty:
        st.warning("No records remain after applying the selected outage filter.")
        st.stop()
        return

    dual = compute_dual_measures(scoped_df)
    w = dual["with_outages"]
    wo = dual["without_outages"]

    c1, c2, c3, c4, c5 = st.columns(5)
    if outage_mode == OUTAGE_MODE_SIDE_BY_SIDE:
        vol_delta = int(wo["volume"]) - int(w["volume"])
        backlog_delta = int(wo["open_backlog"]) - int(w["open_backlog"])
        med_delta = (
            f"{float(wo['median_time_to_close_hours']) - float(w['median_time_to_close_hours']):+.1f}h"
            if w["median_time_to_close_hours"] is not None and wo["median_time_to_close_hours"] is not None
            else None
        )
        p90_delta = (
            f"{float(wo['p90_time_to_close_hours']) - float(w['p90_time_to_close_hours']):+.1f}h"
            if w["p90_time_to_close_hours"] is not None and wo["p90_time_to_close_hours"] is not None
            else None
        )
        sla_delta = (
            f"{(float(wo['share_closed_within_sla']) - float(w['share_closed_within_sla'])) * 100:+.1f} pp"
            if w["share_closed_within_sla"] is not None and wo["share_closed_within_sla"] is not None
            else None
        )

        v_val, v_sub = _format_metric_pair(f"{int(w['volume']):,}", f"{int(wo['volume']):,}", f"{vol_delta:+,} excl.")
        m_val, m_sub = _format_metric_pair(
            f"{float(w['median_time_to_close_hours']):.1f}h" if w["median_time_to_close_hours"] is not None else "N/A",
            f"{float(wo['median_time_to_close_hours']):.1f}h" if wo["median_time_to_close_hours"] is not None else "N/A",
            med_delta,
        )
        p_val, p_sub = _format_metric_pair(
            f"{float(w['p90_time_to_close_hours']):.1f}h" if w["p90_time_to_close_hours"] is not None else "N/A",
            f"{float(wo['p90_time_to_close_hours']):.1f}h" if wo["p90_time_to_close_hours"] is not None else "N/A",
            p90_delta,
        )
        b_val, b_sub = _format_metric_pair(
            f"{int(w['open_backlog']):,}",
            f"{int(wo['open_backlog']):,}",
            f"{backlog_delta:+,} excl.",
        )
        s_val, s_sub = _format_metric_pair(
            f"{float(w['share_closed_within_sla']) * 100:.1f}%" if w["share_closed_within_sla"] is not None else "N/A",
            f"{float(wo['share_closed_within_sla']) * 100:.1f}%" if wo["share_closed_within_sla"] is not None else "N/A",
            sla_delta,
        )

        c1.metric("Volume (With / Excl.)", v_val, v_sub)
        c2.metric("Median Close (With / Excl.)", m_val, m_sub)
        c3.metric("P90 Close (With / Excl.)", p_val, p_sub)
        c4.metric("Open Backlog (With / Excl.)", b_val, b_sub)
        c5.metric(f"<= {SLA_MAX_HOURS:.0f}h SLA (With / Excl.)", s_val, s_sub)
    else:
        vol = ticket_volume(filtered_df)
        med_hrs = median_time_to_close(filtered_df)
        p90_hrs = p90_time_to_close(filtered_df)
        backlog = open_backlog(filtered_df)
        sla_share = share_closed_within_sla(filtered_df, max_hours=SLA_MAX_HOURS)

        c1.metric("Volume", f"{vol:,}")
        c2.metric("Median Close", f"{med_hrs:.1f} hrs" if med_hrs is not None else "N/A")
        c3.metric("P90 Close", f"{p90_hrs:.1f} hrs" if p90_hrs is not None else "N/A")
        c4.metric("Open Backlog", f"{backlog:,}")
        c5.metric(
            f"Closed <= {SLA_MAX_HOURS:.0f}h",
            f"{sla_share * 100:.1f}%" if sla_share is not None else "N/A",
        )
    st.divider()

    left_col, right_col = st.columns([1.2, 1])
    with left_col:
        st.subheader("Daily Request Volume Trend")
        daily_trend = (
            filtered_df.groupby("created_date", as_index=False)
            .agg(requests=("request_id", "count"))
            .sort_values("created_date")
        )
        fig = px.line(
            daily_trend,
            x="created_date",
            y="requests",
            markers=True,
            labels={"created_date": "Date", "requests": "Service Requests"},
        )
        fig.update_layout(margin={"l": 10, "r": 10, "t": 10, "b": 10}, height=380)
        st.plotly_chart(fig, width="stretch")
    with right_col:
        st.subheader("Category Summary Report")
        report_df = pd.DataFrame(
            build_report_rows(
                scoped_df if outage_mode == OUTAGE_MODE_SIDE_BY_SIDE else filtered_df,
                include_outage_comparison=(outage_mode == OUTAGE_MODE_SIDE_BY_SIDE),
            )
        )
        if not report_df.empty:
            report_df.insert(0, "Rank", range(1, len(report_df) + 1))
        st.dataframe(report_df, width="stretch", hide_index=True, height=380)

    st.divider()
    st.header("Report Charts")
    chart1_col, chart2_col, chart3_col = st.columns(3)
    chart_layout = {"margin": {"l": 10, "r": 10, "t": 10, "b": 10}, "height": 360}

    with chart1_col:
        st.subheader("Tickets by Category: Closed vs Open")
        status_df = build_category_status_rows(filtered_df)
        fig1 = px.bar(
            status_df,
            x="Category",
            y="Tickets",
            color="Status",
            barmode="stack",
            color_discrete_map={"Closed": "#4C78A8", "Open": "#E45756"},
        )
        fig1.update_layout(**chart_layout)
        st.plotly_chart(fig1, width="stretch")

    with chart2_col:
        st.subheader("Median Hours to Close by Category")
        median_df = build_median_close_rows(filtered_df)
        if median_df.empty:
            st.info("No closed tickets in the current selection.")
        else:
            fig2 = px.bar(
                median_df,
                x="Category",
                y="Median Close (hrs)",
                color_discrete_sequence=["#4C78A8"],
            )
            fig2.add_hline(
                y=SLA_MAX_HOURS,
                line_dash="dash",
                line_color="#E45756",
                annotation_text=f"{SLA_MAX_HOURS:.0f}-hour target",
                annotation_position="top left",
            )
            fig2.update_layout(**chart_layout)
            st.plotly_chart(fig2, width="stretch")
            st.caption("Closed tickets only. Categories with no closed tickets are not shown.")

    with chart3_col:
        st.subheader("Open Tickets by Area")
        area_df = build_open_by_area_rows(filtered_df)
        fig3 = px.bar(
            area_df,
            x="Area",
            y="Open Tickets",
            color_discrete_sequence=["#E45756"],
        )
        fig3.update_layout(**chart_layout)
        st.plotly_chart(fig3, width="stretch")


if __name__ == "__main__":
    main()