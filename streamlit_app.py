from pathlib import Path

import pandas as pd
import streamlit as st


CSV_PATH = Path(__file__).with_name("GSHubs.csv")
ATTENDANCE_CSV_PATH = Path(__file__).with_name("AttendanceMetrics.csv")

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
    st.subheader("Car cleaner attendance · last 7 days")
    st.caption(
        "Counts are distinct car cleaners with a present attendance record, grouped by "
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
                st.caption(f"{len(metrics)} hubs · metric: {metrics['metric'].iloc[0] if not metrics.empty else '—'}")
                st.dataframe(metrics, hide_index=True, use_container_width=True)

