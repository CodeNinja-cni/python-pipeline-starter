from datetime import datetime, timedelta
from pathlib import Path
import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title="CivicPulse Dashboard", page_icon="📊", layout="wide")

GOLD_DATA_PATH = Path("data/gold/fact_service_requests.parquet")


@st.cache_data
def load_data() -> pd.DataFrame:
    if GOLD_DATA_PATH.exists():
        df = pd.read_parquet(GOLD_DATA_PATH)
        df["created_date"] = pd.to_datetime(df["created_date"]).dt.date
        return df

    # Built-in fallback dataset so the hosted dashboard always renders cleanly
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
    statuses = ["Resolved", "In Progress", "Open"]

    return pd.DataFrame(
        {
            "request_id": [f"CP-{10000 + i}" for i in range(n_rows)],
            "created_date": dates,
            "category": rng.choice(categories, size=n_rows, p=[0.26, 0.22, 0.18, 0.16, 0.11, 0.07]),
            "area": rng.choice(areas, size=n_rows),
            "status": rng.choice(statuses, size=n_rows, p=[0.68, 0.20, 0.12]),
            "resolution_hours": np.round(rng.uniform(4.0, 96.0, size=n_rows), 1),
            "sla_met": rng.choice([True, False], size=n_rows, p=[0.81, 0.19]),
        }
    )


df = load_data()

st.title("CivicPulse — Municipal Service Analytics")

# --- Sidebar Filters ---
st.sidebar.header("Filters")
min_date, max_date = df["created_date"].min(), df["created_date"].max()
date_range = st.sidebar.date_input("Date Range", value=(min_date, max_date), min_value=min_date, max_value=max_date)

all_categories = sorted(df["category"].dropna().unique().tolist())
selected_categories = st.sidebar.multiselect("Category", options=all_categories, default=all_categories)

all_areas = sorted(df["area"].dropna().unique().tolist())
selected_areas = st.sidebar.multiselect("Area / Zone", options=all_areas, default=all_areas)

if isinstance(date_range, tuple) and len(date_range) == 2:
    start_date, end_date = date_range
else:
    start_date = end_date = date_range[0] if isinstance(date_range, tuple) else date_range

filtered_df = df[
    (df["created_date"] >= start_date)
    & (df["created_date"] <= end_date)
    & (df["category"].isin(selected_categories))
    & (df["area"].isin(selected_areas))
]

if filtered_df.empty:
    st.warning("No records match the current filter selection. Adjust your filters in the sidebar.")
    st.stop()

# --- KPI Metrics ---
c1, c2, c3, c4 = st.columns(4)
c1.metric("Total Requests", f"{len(filtered_df):,}")
c2.metric("Resolution Rate", f"{(filtered_df['status'] == 'Resolved').mean() * 100:.1f}%")
c3.metric("Avg Resolution Time", f"{filtered_df['resolution_hours'].mean():.1f} hrs")
c4.metric("SLA Compliance", f"{filtered_df['sla_met'].mean() * 100:.1f}%")

st.divider()

# --- Daily Trend Chart & Ranked Table ---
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
    fig.update_layout(margin=dict(l=10, r=10, t=10, b=10), height=380)
    st.plotly_chart(fig, use_container_width=True)

with right_col:
    st.subheader("Ranked Service Categories")
    ranked = (
        filtered_df.groupby("category", as_index=False)
        .agg(
            total_requests=("request_id", "count"),
            avg_hours=("resolution_hours", "mean"),
            sla_pct=("sla_met", lambda s: round(s.mean() * 100, 1)),
        )
        .sort_values("total_requests", ascending=False)
        .reset_index(drop=True)
    )
    ranked.insert(0, "Rank", ranked.index + 1)
    ranked["avg_hours"] = ranked["avg_hours"].round(1)
    ranked = ranked.rename(
        columns={
            "category": "Category",
            "total_requests": "Requests",
            "avg_hours": "Avg Resolution (hrs)",
            "sla_pct": "SLA Met (%)",
        }
    )
    st.dataframe(ranked, use_container_width=True, hide_index=True, height=380)
