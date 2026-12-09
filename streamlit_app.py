import base64
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st
from matplotlib.colors import LinearSegmentedColormap


PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
CSV_PATH = DATA_DIR / "GSHubs.csv"
ATTENDANCE_CSV_PATH = DATA_DIR / "AttendanceMetrics.csv"
VENDORS_CSV_PATH = DATA_DIR / "fixed" / "Vendors.csv"
ACCENT_BLUE = "#1976D2"
RED_CMAP = LinearSegmentedColormap.from_list(
    "attendance_reds", ["#C62828", "#FDE0DD"]
)


def format_date_header(column: str) -> str:
    parsed_date = date.fromisoformat(column)
    return f"{parsed_date.strftime('%b')} {parsed_date.day}, {parsed_date.strftime('%A')}"


def is_date_column(column: str) -> bool:
    try:
        date.fromisoformat(str(column))
    except ValueError:
        return False
    return True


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
    required_columns = {"Hub Name", "metric", "Vendor"}
    missing_columns = required_columns.difference(metrics.columns)
    if missing_columns:
        st.error(
            "AttendanceMetrics.csv is missing columns: "
            f"{', '.join(sorted(missing_columns))}"
        )
        return

    metrics = metrics[metrics["Vendor"].fillna("").astype(str).str.upper() == "TOTAL"].copy()
    all_hub_mask = metrics["Hub Name"].fillna("").astype(str).str.strip().str.upper() == "ALL"
    all_hub_metrics = metrics[all_hub_mask].copy()
    metrics = metrics[~all_hub_mask].copy()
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
    st.subheader("Number of Car Cleaners")
    if selected_cities:
        metrics = metrics[metrics["City"].isin(selected_cities)]
    if metrics.empty:
        st.info("No hub metrics match the selected cities.")
        return

    date_columns = [column for column in metrics.columns if is_date_column(column)]
    date_labels = {column: format_date_header(column) for column in date_columns}
    display_date_columns = [date_labels[column] for column in date_columns]
    display_metrics = metrics[["City", "Hub Name", *date_columns]].copy().rename(
        columns=date_labels
    )
    display_metrics[display_date_columns] = display_metrics[
        display_date_columns
    ].apply(pd.to_numeric, errors="coerce").fillna(0)
    average_column = "L7D Average"
    if "L7D" in metrics.columns:
        l7d_values = pd.to_numeric(metrics["L7D"], errors="coerce").fillna(0).round(1)
    else:
        l7d_values = display_metrics[display_date_columns].mean(axis=1).round(1)
    display_metrics.insert(
        2,
        average_column,
        l7d_values,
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
    if selected_cities or all_hub_metrics.empty:
        total_dates = display_metrics[display_date_columns].sum()
        total_average = display_metrics[average_column].sum().round(1)
    else:
        all_hub_row = all_hub_metrics.iloc[0]
        total_dates = pd.Series(
            {
                date_labels[column]: pd.to_numeric(
                    pd.Series([all_hub_row[column]]), errors="coerce"
                ).fillna(0).iloc[0]
                for column in date_columns
            }
        )
        total_average = (
            round(float(all_hub_row["L7D"]), 1)
            if "L7D" in all_hub_metrics.columns
            else round(float(total_dates.mean()), 1)
        )
    total_row: dict[str, object] = {
        "City": "TOTAL",
        "Hub Name": "",
        average_column: total_average,
        trend_column: None,
        comparison_column: None,
    }
    total_row.update(
        {
            column: total_dates[column]
            for column in display_date_columns
        }
    )
    display_metrics = pd.concat(
        [display_metrics, pd.DataFrame([total_row])], ignore_index=True
    )

    st.caption(f"{len(display_metrics) - 1} of {len(city_by_hub)} hubs")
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


def render_vendor_day(
    metrics: pd.DataFrame, hubs: pd.DataFrame, vendors: pd.DataFrame
) -> None:
    required_metrics = {"Hub Name", "Vendor"}
    missing_metrics = required_metrics.difference(metrics.columns)
    if missing_metrics:
        st.error(
            "AttendanceMetrics.csv is missing columns: "
            f"{', '.join(sorted(missing_metrics))}"
        )
        return
    if not {"Hub Name", "City"}.issubset(hubs.columns):
        st.error("GSHubs.csv must contain Hub Name and City columns.")
        return
    if not {"Vendor Code", "Vendor Name"}.issubset(vendors.columns):
        st.error("Vendors.csv must contain Vendor Code and Vendor Name columns.")
        return
    all_hub_mask = (
        metrics["Hub Name"].fillna("").astype(str).str.strip().str.upper() == "ALL"
    )
    all_hub_metrics = metrics[all_hub_mask].copy()
    metrics = metrics[~all_hub_mask].copy()
    if "metric" in metrics.columns:
        metric_names = metrics["metric"].fillna("").astype(str).str.upper()
        count_metrics = metrics[metric_names == "NUMBER_OF_CAR_CLEANERS"].copy()
        percentage_metrics = metrics[
            metric_names == "PERCENTAGE_OF_CAR_CLEANERS"
        ].copy()
        all_metric_names = all_hub_metrics["metric"].fillna("").astype(str).str.upper()
        all_count_metrics = all_hub_metrics[
            all_metric_names == "NUMBER_OF_CAR_CLEANERS"
        ].copy()
        all_percentage_metrics = all_hub_metrics[
            all_metric_names == "PERCENTAGE_OF_CAR_CLEANERS"
        ].copy()
    else:
        count_metrics = metrics.copy()
        percentage_metrics = metrics.iloc[0:0].copy()
        all_count_metrics = all_hub_metrics.copy()
        all_percentage_metrics = all_hub_metrics.iloc[0:0].copy()

    date_columns = sorted(
        [
            column
            for column in metrics.columns
            if column not in {"Hub Name", "metric", "Vendor"}
            and pd.notna(pd.to_datetime(column, format="%Y-%m-%d", errors="coerce"))
        ]
    )[-7:]
    if not date_columns:
        st.info("AttendanceMetrics.csv has no date columns to average.")
        return

    def average_by_vendor(frame: pd.DataFrame) -> pd.DataFrame:
        averages = frame[["Hub Name", "Vendor", *date_columns]].copy()
        averages[date_columns] = averages[date_columns].apply(
            pd.to_numeric, errors="coerce"
        ).fillna(0)
        averages["Vendor"] = (
            averages["Vendor"].fillna("").astype(str).str.strip().str.upper()
        )
        if "L7D" in frame.columns:
            averages["L7D Average"] = pd.to_numeric(
                frame["L7D"], errors="coerce"
            ).fillna(0).round(1).to_numpy()
        else:
            averages["L7D Average"] = averages[date_columns].mean(axis=1).round(1)
        return averages.pivot_table(
            index="Hub Name", columns="Vendor", values="L7D Average", aggfunc="first"
        )

    count_by_vendor = average_by_vendor(count_metrics)
    percentage_by_vendor = average_by_vendor(percentage_metrics)

    vendor_names = {
        str(row["Vendor Code"]).strip().upper(): str(row["Vendor Name"]).strip()
        for _, row in vendors.iterrows()
    }
    count_by_vendor = count_by_vendor.rename(
        columns=lambda code: "Total" if code == "TOTAL" else vendor_names.get(code, code)
    )
    percentage_by_vendor = percentage_by_vendor.rename(
        columns=lambda code: vendor_names.get(code, code)
    )

    fixed_order = ["HR One", "SSS"]
    remaining_names = sorted(
        (
            set(vendor_names.values())
            | {
                column
                for column in count_by_vendor.columns
                if column not in {"Total", *fixed_order}
            }
            | {
                column
                for column in percentage_by_vendor.columns
                if column not in fixed_order
            }
        )
        - set(fixed_order)
    )
    vendor_names_in_order = [*fixed_order, *remaining_names]
    output_data: dict[tuple[str, str], object] = {
        ("Location", "City"): hubs["City"].to_numpy(),
        ("Location", "Hub Name"): hubs["Hub Name"].to_numpy(),
    }
    for vendor_name in ["Total", *vendor_names_in_order]:
        source_column = count_by_vendor.get(vendor_name)
        if source_column is None:
            output_data[("Number of Car Cleaners", vendor_name)] = [0.0] * len(hubs)
        else:
            output_data[("Number of Car Cleaners", vendor_name)] = (
                hubs["Hub Name"].map(source_column).fillna(0).round(1).to_numpy()
            )
    for vendor_name in vendor_names_in_order:
        source_column = percentage_by_vendor.get(vendor_name)
        if source_column is None:
            output_data[("Percentage of Car Cleaners", vendor_name)] = [0.0] * len(hubs)
        else:
            output_data[("Percentage of Car Cleaners", vendor_name)] = (
                hubs["Hub Name"].map(source_column).fillna(0).round(1).to_numpy()
            )
    output = pd.DataFrame(output_data)
    output.columns = pd.MultiIndex.from_tuples(output.columns)

    total_row: dict[tuple[str, str], object] = {
        ("Location", "City"): "TOTAL",
        ("Location", "Hub Name"): "",
    }
    number_columns = [
        column
        for column in output.columns
        if column[0] == "Number of Car Cleaners"
    ]
    percentage_columns = [
        column
        for column in output.columns
        if column[0] == "Percentage of Car Cleaners"
    ]
    all_count_metrics["Vendor"] = (
        all_count_metrics["Vendor"].fillna("").astype(str).str.upper()
    )
    all_percentage_metrics["Vendor"] = (
        all_percentage_metrics["Vendor"].fillna("").astype(str).str.upper()
    )
    for column in number_columns:
        vendor_code = next(
            (code for code, name in vendor_names.items() if name == column[1]),
            "TOTAL" if column[1] == "Total" else column[1].upper(),
        )
        all_rows = all_count_metrics[all_count_metrics["Vendor"] == vendor_code]
        if not all_rows.empty and "L7D" in all_rows.columns:
            total_row[column] = pd.to_numeric(
                all_rows.iloc[0]["L7D"], errors="coerce"
            )
        else:
            total_row[column] = (
                pd.to_numeric(output[column], errors="coerce").sum().round(1)
            )

    total_counts_by_date = count_metrics[
        count_metrics["Vendor"].fillna("").astype(str).str.upper() == "TOTAL"
    ][date_columns].apply(pd.to_numeric, errors="coerce").fillna(0).sum()
    for column in percentage_columns:
        vendor_code = next(
            (
                code
                for code, name in vendor_names.items()
                if name == column[1]
            ),
            column[1].upper(),
        )
        all_rows = all_percentage_metrics[
            all_percentage_metrics["Vendor"] == vendor_code
        ]
        if not all_rows.empty and "L7D" in all_rows.columns:
            total_row[column] = pd.to_numeric(
                all_rows.iloc[0]["L7D"], errors="coerce"
            )
        else:
            vendor_counts_by_date = count_metrics[
                count_metrics["Vendor"].fillna("").astype(str).str.upper()
                == vendor_code
            ][date_columns].apply(pd.to_numeric, errors="coerce").fillna(0).sum()
            daily_shares = vendor_counts_by_date.div(
                total_counts_by_date.replace(0, float("nan"))
            ).dropna()
            total_row[column] = (
                round(float(daily_shares.mean()), 3) if not daily_shares.empty else 0.0
            )
    total_output = pd.DataFrame(
        [[total_row.get(column, 0) for column in output.columns]],
        columns=output.columns,
    )
    output = pd.concat([output, total_output], ignore_index=True)

    st.subheader("Number of Car Cleaners")
    display_table = output.style.format(
        {
            **{column: "{:.1f}" for column in number_columns},
            **{column: "{:.1%}" for column in percentage_columns},
        }
    )
    st.dataframe(
        display_table,
        hide_index=True,
        use_container_width=True,
    )


st.set_page_config(page_title="Cars24 Dashboard", layout="wide")
st.title("Cars24 Dashboard")

raw_tab, day_tab, vendor_day_tab = st.tabs(["Raw", "Day", "Vendor x Day"])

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

with day_tab:
    if not ATTENDANCE_CSV_PATH.exists():
        st.info("No AttendanceMetrics.csv yet. Run `python3 src/PullAttendance.py` to fetch it.")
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

with vendor_day_tab:
    if not ATTENDANCE_CSV_PATH.exists():
        st.info("No AttendanceMetrics.csv yet. Run `python3 src/PullAttendance.py` to fetch it.")
    elif not CSV_PATH.exists():
        st.error("GSHubs.csv is missing. Run `python3 src/PullStores.py` to create it.")
    elif not VENDORS_CSV_PATH.exists():
        st.error("Vendor mappings are missing from data/fixed/Vendors.csv.")
    else:
        try:
            vendor_day_metrics = pd.read_csv(ATTENDANCE_CSV_PATH)
            vendor_day_hubs = pd.read_csv(CSV_PATH, usecols=["Hub Name", "City"])
            vendor_lookup = pd.read_csv(VENDORS_CSV_PATH)
        except Exception as exc:
            st.error(f"Could not load vendor attendance data: {exc}")
        else:
            vendor_day_hubs["City"] = (
                vendor_day_hubs["City"].fillna("").astype(str).str.strip()
            )
            render_vendor_day(vendor_day_metrics, vendor_day_hubs, vendor_lookup)

