from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st
from matplotlib.colors import LinearSegmentedColormap


CSV_PATH = Path(__file__).with_name("GSHubs.csv")
ATTENDANCE_CSV_PATH = Path(__file__).with_name("AttendanceMetrics.csv")
RED_CMAP = LinearSegmentedColormap.from_list(
    "attendance_reds", ["#C62828", "#FDE0DD"]
)


def format_date_header(column: str) -> str:
    parsed_date = date.fromisoformat(column)
    return f"{parsed_date.strftime('%b')} {parsed_date.day}, {parsed_date.strftime('%A')}"


st.set_page_config(page_title="Cars24 Dashboard", layout="wide")
st.title("Cars24 Dashboard")

hub_tab, attendance_tab = st.tabs(["Hubs", "L7D"])

with hub_tab:
    if not CSV_PATH.exists():
        st.error("GSHubs.csv is missing. Keep it in the same folder as this app.")
    else:
        try:
            hubs = pd.read_csv(CSV_PATH)
        except Exception as exc:
            st.error(f"Could not read GSHubs.csv: {exc}")
        else:
            required_columns = {"Hub Name", "Store ID"}
            missing_columns = required_columns.difference(hubs.columns)
            if missing_columns:
                st.error(f"GSHubs.csv is missing columns: {', '.join(sorted(missing_columns))}")
            else:
                st.caption(f"{len(hubs)} GS hubs")
                st.dataframe(hubs, hide_index=True, use_container_width=True)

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
        except Exception as exc:
            st.error(f"Could not read AttendanceMetrics.csv: {exc}")
        else:
            required_columns = {"Hub Name", "metric"}
            missing_columns = required_columns.difference(metrics.columns)
            if missing_columns:
                st.error(
                    "AttendanceMetrics.csv is missing columns: "
                    f"{', '.join(sorted(missing_columns))}"
                )
            else:
                date_columns = [
                    column
                    for column in metrics.columns
                    if column not in {"Hub Name", "metric"}
                ]
                date_labels = {
                    column: format_date_header(column) for column in date_columns
                }
                display_date_columns = [date_labels[column] for column in date_columns]
                display_metrics = metrics[["Hub Name", *date_columns]].copy().rename(
                    columns=date_labels
                )
                display_metrics[display_date_columns] = display_metrics[
                    display_date_columns
                ].apply(
                    pd.to_numeric, errors="coerce"
                ).fillna(0)
                average_column = "L7D Average"
                display_metrics.insert(
                    1,
                    average_column,
                    display_metrics[display_date_columns].mean(axis=1).round(1),
                )
                trend_column = "Trend"
                display_metrics.insert(
                    2,
                    trend_column,
                    display_metrics[display_date_columns].values.tolist(),
                )
                st.caption(f"{len(display_metrics)} hubs")
                y_max = max(
                    float(display_metrics[display_date_columns].to_numpy().max()), 1.0
                )
                styled_metrics = (
                    display_metrics.style.background_gradient(
                        cmap=RED_CMAP, axis=1, subset=display_date_columns
                    ).format({average_column: "{:.1f}"})
                )
                st.dataframe(
                    styled_metrics,
                    hide_index=True,
                    use_container_width=True,
                    column_config={
                        trend_column: st.column_config.LineChartColumn(
                            "Trend",
                            width="small",
                            help="Attendance from oldest date to most recent date.",
                            y_min=0,
                            y_max=y_max,
                            color="#C62828",
                        )
                    },
                )

