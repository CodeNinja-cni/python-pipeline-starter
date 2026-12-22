"""CivicPulse dashboard (Streamlit).

Run with:  streamlit run new_app.py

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
    return pd.DataFrame(
        {
            "request_id": [f"CP-{10000 + i}" for i in range(n_rows)],
            "created_date": dates,
            "category": rng.choice(categories, size=n_rows, p=[0.26, 0.22, 0.18, 0.16, 0.11, 0.07]),
            "area": rng.choice(areas, size=n_rows),
            "status": statuses,
            "resolution_hours": resolution,
            "is_closed": statuses == "Resolved",
        }
    )


def load_data(gold_path: str | Path = GOLD_DATA_PATH) -> tuple[pd.DataFrame, bool]:
    """Return (dataframe, is_demo). Raises ValueError with a clear message if
    the gold file exists but does not match the dashboard contract."""
    path = Path(gold_path)
    if not path.exists():
        return synthetic_demo_data(), True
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


def build_report_rows(dataframe: pd.DataFrame) -> list[dict[str, object]]:
    """Build category summary rows using canonical definitions from measures.py."""
    rows: list[dict[str, object]] = []
    for category, group in dataframe.groupby("category", sort=False):
        summary = compute_measures_summary(group, max_hours=SLA_MAX_HOURS)
        sla_share = summary["share_closed_within_sla"]
        rows.append(
            {
                "Category": category,
                "Volume": summary["volume"],
                "Median Close (hrs)": summary["median_time_to_close_hours"],
                "P90 Close (hrs)": summary["p90_time_to_close_hours"],
                "Open Backlog": summary["open_backlog"],
                "SLA Share (%)": round(sla_share * 100, 1) if sla_share is not None else None,
            }
        )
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


def main() -> None:
    import plotly.express as px
    import streamlit as st

    st.set_page_config(page_title="CivicPulse Dashboard", page_icon="📊", layout="wide")

    @st.cache_data
    def cached_load() -> tuple[pd.DataFrame, bool]:
        return load_data()

    try:
        df, is_demo = cached_load()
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

    start_date, end_date = resolve_date_range(date_range, min_date, max_date)

    filtered_df = df[
        (df["created_date"] >= start_date)
        & (df["created_date"] <= end_date)
        & (df["category"].isin(selected_categories))
        & (df["area"].isin(selected_areas))
    ]
    if filtered_df.empty:
        st.warning("No records match the current filter selection. Adjust your filters in the sidebar.")
        st.stop()
        return

    vol = ticket_volume(filtered_df)
    med_hrs = median_time_to_close(filtered_df)
    p90_hrs = p90_time_to_close(filtered_df)
    backlog = open_backlog(filtered_df)
    sla_share = share_closed_within_sla(filtered_df, max_hours=SLA_MAX_HOURS)

    c1, c2, c3, c4, c5 = st.columns(5)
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
        report_df = pd.DataFrame(build_report_rows(filtered_df))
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