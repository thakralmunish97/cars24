import base64
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st
from matplotlib.colors import LinearSegmentedColormap


CSV_PATH = Path(__file__).with_name("GSHubs.csv")
ATTENDANCE_CSV_PATH = Path(__file__).with_name("AttendanceMetrics.csv")
ACCENT_BLUE = "#1976D2"
RED_CMAP = LinearSegmentedColormap.from_list(
    "attendance_reds", ["#C62828", "#FDE0DD"]
)


def format_date_header(column: str) -> str:
    parsed_date = date.fromisoformat(column)
    return f"{parsed_date.strftime('%b')} {parsed_date.day}, {parsed_date.strftime('%A')}"


def make_comparison_svg(values: list[float], y_max: float) -> str:
    width, height = 140, 34
    left, right, top, bottom = 5, 135, 4, 29
    mean = sum(values) / len(values) if values else 0
    scale_max = max(y_max, 1)

    def y_position(value: float) -> float:
        return bottom - (float(value) / scale_max) * (bottom - top)

    if len(values) == 1:
        x_positions = [(left + right) / 2]
    else:
        x_positions = [left + i * (right - left) / (len(values) - 1) for i in range(len(values))]
    points = " ".join(
        f"{x:.1f},{y_position(value):.1f}" for x, value in zip(x_positions, values)
    )
    mean_y = y_position(mean)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<title>Mean attendance: {mean:.1f}</title>'
        f'<polyline points="{points}" fill="none" stroke="{ACCENT_BLUE}" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<line x1="{left}" y1="{mean_y:.1f}" x2="{right}" y2="{mean_y:.1f}" '
        'stroke="#555555" stroke-width="1.5" stroke-dasharray="3 3"/>'
        "</svg>"
    )
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def render_attendance_metrics(
    metrics: pd.DataFrame, city_by_hub: dict[str, str]
) -> None:
    required_columns = {"Hub Name", "metric"}
    missing_columns = required_columns.difference(metrics.columns)
    if missing_columns:
        st.error(
            "AttendanceMetrics.csv is missing columns: "
            f"{', '.join(sorted(missing_columns))}"
        )
        return

    metrics = metrics.copy()
    metrics.insert(
        1,
        "City",
        metrics["Hub Name"].map(city_by_hub).fillna("").astype(str).str.strip(),
    )
    city_options = sorted(city for city in metrics["City"].unique() if city)
    selected_cities = st.multiselect(
        "City",
        options=city_options,
        default=[],
        placeholder="All cities",
        help="Select one or more cities to filter the hubs. Clear the selection to show all hubs.",
        key="l7d_city_filter",
    )
    if selected_cities:
        metrics = metrics[metrics["City"].isin(selected_cities)]
    if metrics.empty:
        st.info("No hub metrics match the selected cities.")
        return

    date_columns = [
        column for column in metrics.columns if column not in {"Hub Name", "City", "metric"}
    ]
    date_labels = {column: format_date_header(column) for column in date_columns}
    display_date_columns = [date_labels[column] for column in date_columns]
    display_metrics = metrics[["City", "Hub Name", *date_columns]].copy().rename(
        columns=date_labels
    )
    display_metrics[display_date_columns] = display_metrics[
        display_date_columns
    ].apply(pd.to_numeric, errors="coerce").fillna(0)
    average_column = "L7D Average"
    display_metrics.insert(
        2,
        average_column,
        display_metrics[display_date_columns].mean(axis=1).round(1),
    )
    trend_column = "Trend"
    y_max = max(
        float(display_metrics[display_date_columns].to_numpy().max()), 1.0
    )
    trend_values = display_metrics[display_date_columns].values.tolist()
    display_metrics.insert(3, trend_column, trend_values)
    comparison_column = "Comparison with Average"
    display_metrics.insert(
        4,
        comparison_column,
        [make_comparison_svg(values, y_max) for values in trend_values],
    )

    st.caption(f"{len(display_metrics)} of {len(city_by_hub)} hubs")
    styled_metrics = display_metrics.style.background_gradient(
        cmap=RED_CMAP, axis=1, subset=display_date_columns
    ).format({average_column: "{:.1f}"})
    st.dataframe(
        styled_metrics,
        hide_index=True,
        use_container_width=True,
        column_config={
            trend_column: st.column_config.LineChartColumn(
                "Trend",
                width="small",
                help="Daily attendance from oldest date to newest date.",
                y_min=0,
                y_max=y_max,
                color=ACCENT_BLUE,
            ),
            comparison_column: st.column_config.ImageColumn(
                "Comparison with Average",
                width=160,
                help="Blue line shows daily counts; dotted line shows the 7-day mean.",
            ),
        },
    )


st.set_page_config(page_title="Cars24 Dashboard", layout="wide")
st.title("Cars24 Dashboard")

raw_tab, attendance_tab = st.tabs(["Raw", "L7D"])

with raw_tab:
    if not CSV_PATH.exists():
        st.error("GSHubs.csv is missing. Keep it in the same folder as this app.")
    else:
        try:
            hubs = pd.read_csv(CSV_PATH)
        except Exception as exc:
            st.error(f"Could not read GSHubs.csv: {exc}")
        else:
            required_columns = {"Hub Name", "Store ID", "City"}
            missing_columns = required_columns.difference(hubs.columns)
            if missing_columns:
                st.error(f"GSHubs.csv is missing columns: {', '.join(sorted(missing_columns))}")
            else:
                hubs["City"] = hubs["City"].fillna("").astype(str).str.strip()
                city_options = sorted(city for city in hubs["City"].unique() if city)
                st.html(
                    """
                    <style>
                    .st-key-city_filter label p,
                    .st-key-l7d_city_filter label p {
                        color: #1565C0 !important;
                    }
                    .st-key-city_filter [data-baseweb="select"] > div,
                    .st-key-l7d_city_filter [data-baseweb="select"] > div {
                        border-color: #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-l7d_city_filter [data-baseweb="select"]:focus-within > div {
                        border-color: #1976D2 !important;
                        box-shadow: 0 0 0 1px #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="tag"],
                    .st-key-l7d_city_filter [data-baseweb="tag"] {
                        background-color: #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="tag"] *,
                    .st-key-l7d_city_filter [data-baseweb="tag"] * {
                        color: #FFFFFF !important;
                    }
                    </style>
                    """
                )
                selected_cities = st.multiselect(
                    "City",
                    options=city_options,
                    default=[],
                    placeholder="All cities",
                    help="Select one or more cities to filter the hubs. Clear the selection to show all hubs.",
                    key="city_filter",
                )
                visible_hubs = (
                    hubs
                    if not selected_cities
                    else hubs[hubs["City"].isin(selected_cities)]
                )
                visible_hubs = visible_hubs[["City", "Hub Name", "Store ID"]]
                st.subheader("GS Hubs")
                st.caption(f"{len(visible_hubs)} of {len(hubs)} GS hubs")
                st.dataframe(visible_hubs, hide_index=True, use_container_width=True)

with attendance_tab:
    st.subheader("Number of Car Cleaners")
    st.caption(
        "Last 7 days · distinct car cleaners with a present attendance record, grouped by "
        "India calendar date of clock-in."
    )
    if not ATTENDANCE_CSV_PATH.exists():
        st.info("No AttendanceMetrics.csv yet. Run `python3 PullAttendance.py` to fetch it.")
    else:
        try:
            metrics = pd.read_csv(ATTENDANCE_CSV_PATH)
            city_hubs = pd.read_csv(CSV_PATH, usecols=["Hub Name", "City"])
        except Exception as exc:
            st.error(f"Could not load attendance metrics or hub cities: {exc}")
        else:
            city_hubs["City"] = city_hubs["City"].fillna("").astype(str).str.strip()
            city_by_hub = dict(zip(city_hubs["Hub Name"], city_hubs["City"]))
            render_attendance_metrics(metrics, city_by_hub)

