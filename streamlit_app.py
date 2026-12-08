from pathlib import Path

import pandas as pd
import streamlit as st


CSV_PATH = Path(__file__).with_name("GSHubs.csv")

st.set_page_config(page_title="Cars24 GS Hubs", layout="wide")
st.title("Cars24 GS Hubs")

if not CSV_PATH.exists():
    st.error("GSHubs.csv is missing. Keep it in the same folder as this app.")
    st.stop()

try:
    hubs = pd.read_csv(CSV_PATH)
except Exception as exc:
    st.error(f"Could not read GSHubs.csv: {exc}")
    st.stop()

required_columns = {"Hub Name", "Store ID"}
missing_columns = required_columns.difference(hubs.columns)
if missing_columns:
    st.error(f"GSHubs.csv is missing columns: {', '.join(sorted(missing_columns))}")
    st.stop()

st.caption(f"{len(hubs)} GS hubs")
st.dataframe(hubs, hide_index=True)
