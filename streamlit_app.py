import base64
from datetime import date
from html import escape
from pathlib import Path

import altair as alt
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


def render_totals_band(groups: list[tuple[str, list[tuple[str, str]]]]) -> None:
    group_html = []
    for title, cards in groups:
        card_html = "".join(
            "<div class='totals-card'>"
            f"<div class='totals-label'>{escape(label)}</div>"
            f"<div class='totals-value'>{escape(value)}</div>"
            "</div>"
            for label, value in cards
        )
        group_html.append(
            "<section class='totals-group'>"
            f"<div class='totals-title'>{escape(title)}</div>"
            f"<div class='totals-scroll'><div class='totals-track'>{card_html}</div></div>"
            "</section>"
        )

    st.html(
        """
        <style>
        .totals-group { margin: 0 0 0.9rem; }
        .totals-title {
            color: #1565C0;
            font-size: 0.92rem;
            font-weight: 650;
            margin: 0 0 0.4rem;
        }
        .totals-scroll {
            max-width: 100%;
            overflow-x: auto;
            overscroll-behavior-x: contain;
            border: 1px solid rgba(128, 128, 128, 0.3);
            border-radius: 0.55rem;
            scrollbar-gutter: stable;
        }
        .totals-track {
            display: flex;
            flex-wrap: nowrap;
            gap: 0.55rem;
            min-width: max-content;
            padding: 0.55rem;
        }
        .totals-card {
            box-sizing: border-box;
            flex: 0 0 140px;
            min-height: 4.2rem;
            padding: 0.55rem 0.7rem;
            border: 1px solid rgba(25, 118, 210, 0.22);
            border-radius: 0.45rem;
            background: rgba(25, 118, 210, 0.055);
            white-space: nowrap;
        }
        .totals-label {
            overflow: hidden;
            color: #52606D;
            font-size: 0.76rem;
            text-overflow: ellipsis;
        }
        .totals-value {
            margin-top: 0.25rem;
            color: var(--text-color, #262730);
            font-size: 1.15rem;
            font-weight: 650;
            line-height: 1.25;
        }
        </style>
        """
        + "<div class='totals-band'>"
        + "".join(group_html)
        + "</div>"
    )


def render_daily_total_chart(dates: list[str], totals: list[float], average: float) -> None:
    """Line chart of the daily total across the shown hubs, with its average."""
    data = pd.DataFrame(
        {"Date": pd.to_datetime(dates), "Total": totals}
    )
    axis_style = {
        "labelColor": "#52606D",
        "titleColor": "#52606D",
        "domainColor": "#D0D5DB",
        "tickColor": "#D0D5DB",
        "gridColor": "#EEF0F2",
    }
    x = alt.X(
        "Date:T",
        title=None,
        axis=alt.Axis(
            format="%d %b",
            labelAngle=0,
            grid=False,
            # Whole days only, about eight labels at most.
            tickCount={"interval": "day", "step": max(1, -(-len(dates) // 8))},
            **axis_style,
        ),
    )
    y = alt.Y(
        "Total:Q",
        title="Car cleaners",
        scale=alt.Scale(zero=True),
        axis=alt.Axis(tickCount=5, **axis_style),
    )
    tooltip = [
        alt.Tooltip("Date:T", title="Date", format="%a, %d %b %Y"),
        alt.Tooltip("Total:Q", title="Car cleaners", format=".0f"),
    ]
    hover = alt.selection_point(
        fields=["Date"], nearest=True, on="pointerover", empty=False, clear="pointerout"
    )
    line = alt.Chart(data).mark_line(
        color=ACCENT_BLUE, strokeWidth=2, point=len(data) == 1
    ).encode(x=x, y=y)
    hit_targets = (
        alt.Chart(data)
        .mark_point(size=400, opacity=0)
        .encode(x=x, y=y, tooltip=tooltip)
        .add_params(hover)
    )
    hover_point = (
        alt.Chart(data)
        .mark_point(filled=True, size=80, color=ACCENT_BLUE, stroke="white", strokeWidth=2)
        .encode(x=x, y=y, tooltip=tooltip)
        .transform_filter(hover)
    )
    crosshair = (
        alt.Chart(data)
        .mark_rule(color="#9AA5B1", strokeWidth=1)
        .encode(x=x)
        .transform_filter(hover)
    )
    average_rule = alt.Chart(pd.DataFrame({"Average": [average]})).mark_rule(
        color="#555555", strokeDash=[4, 4], strokeWidth=1.5
    ).encode(y="Average:Q")
    average_rule = average_rule.encode(
        tooltip=[alt.Tooltip("Average:Q", title="Average", format=".1f")]
    )
    chart = (
        alt.layer(average_rule, line, crosshair, hit_targets, hover_point)
        .properties(height=280)
        .configure_view(strokeWidth=0)
    )
    st.altair_chart(chart, use_container_width=True)


def clear_dependent_filter(filter_key: str) -> None:
    st.session_state[filter_key] = []


DEFAULT_DAYS = 7


def select_date_columns(columns: list[str], key_prefix: str) -> list[str] | None:
    """Show start and end date filters and return the date columns between them.

    Defaults to the last DEFAULT_DAYS dates. Returns None when the range is invalid.
    """
    available = sorted(date.fromisoformat(column) for column in columns)
    if not available:
        return []
    first, last = available[0], available[-1]
    default_start = available[-DEFAULT_DAYS:][0]
    start_column, end_column = st.columns(2)
    with start_column:
        start_date = st.date_input(
            "Start date",
            value=default_start,
            min_value=first,
            max_value=last,
            format="DD/MM/YYYY",
            help=f"First date to include. Data is available from {first:%d %b %Y}.",
            key=f"{key_prefix}_start_date",
        )
    with end_column:
        end_date = st.date_input(
            "End date",
            value=last,
            min_value=first,
            max_value=last,
            format="DD/MM/YYYY",
            help=f"Last date to include. Data is available up to {last:%d %b %Y}.",
            key=f"{key_prefix}_end_date",
        )
    if start_date > end_date:
        st.error("Start date must be on or before the end date.")
        return None
    return [day.isoformat() for day in available if start_date <= day <= end_date]


def filter_hub_totals(
    metrics: pd.DataFrame, city_by_hub: dict[str, str], key_prefix: str
) -> pd.DataFrame | None:
    """Show City and Hub filters and return the matching hub TOTAL rows.

    Returns None (after showing an error) when the CSV lacks required columns.
    """
    required_columns = {"Hub Name", "metric", "Vendor"}
    missing_columns = required_columns.difference(metrics.columns)
    if missing_columns:
        st.error(
            "AttendanceMetrics.csv is missing columns: "
            f"{', '.join(sorted(missing_columns))}"
        )
        return None

    metrics = metrics[metrics["Vendor"].fillna("").astype(str).str.upper() == "TOTAL"].copy()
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
        key=f"{key_prefix}_city_filter",
        on_change=clear_dependent_filter,
        args=(f"{key_prefix}_hub_filter",),
    )
    if selected_cities:
        metrics = metrics[metrics["City"].isin(selected_cities)]
    hub_options = sorted(metrics["Hub Name"].dropna().astype(str).unique())
    selected_hubs = st.multiselect(
        "Hub",
        options=hub_options,
        default=[],
        placeholder="All hubs",
        help="Select one or more hubs. Clear the selection to show all hubs in the selected cities.",
        key=f"{key_prefix}_hub_filter",
    )
    if selected_hubs:
        metrics = metrics[metrics["Hub Name"].isin(selected_hubs)]
    return metrics


def render_daily_totals(metrics: pd.DataFrame, city_by_hub: dict[str, str]) -> None:
    """Day tab: chart of the daily total across the selected hubs."""
    metrics = filter_hub_totals(metrics, city_by_hub, "day")
    if metrics is None:
        return
    all_date_columns = [column for column in metrics.columns if is_date_column(column)]
    date_columns = select_date_columns(all_date_columns, "day")
    if date_columns is None:
        return
    st.subheader("Number of Car Cleaners")
    if metrics.empty:
        st.info("No hub metrics match the selected filters.")
        return
    if not date_columns:
        st.info("AttendanceMetrics.csv has no dates to show.")
        return
    daily_sums = (
        metrics[date_columns].apply(pd.to_numeric, errors="coerce").fillna(0).sum()
    )
    render_daily_total_chart(
        date_columns,
        [float(value) for value in daily_sums],
        round(float(daily_sums.mean()), 1),
    )


def render_attendance_metrics(
    metrics: pd.DataFrame, city_by_hub: dict[str, str]
) -> None:
    metrics = filter_hub_totals(metrics, city_by_hub, "l7d")
    if metrics is None:
        return
    all_date_columns = [column for column in metrics.columns if is_date_column(column)]
    date_columns = select_date_columns(all_date_columns, "l7d")
    if date_columns is None:
        return
    st.subheader("Number of Car Cleaners")
    if metrics.empty:
        st.info("No hub metrics match the selected cities.")
        return
    if not date_columns:
        st.info("AttendanceMetrics.csv has no dates to show.")
        return
    date_labels = {column: format_date_header(column) for column in date_columns}
    display_date_columns = [date_labels[column] for column in date_columns]
    display_metrics = metrics[["City", "Hub Name", *date_columns]].copy().rename(
        columns=date_labels
    )
    display_metrics[display_date_columns] = display_metrics[
        display_date_columns
    ].apply(pd.to_numeric, errors="coerce").fillna(0)
    average_column = "Average"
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

    # Total row across the hubs shown. The trend column shares one scale
    # (0 to y_max) with the hub rows, so the total's line is rescaled to fit
    # it; like its comparison image, it shows the shape on its own scale.
    daily_sums = display_metrics[display_date_columns].sum()
    total_average = round(float(daily_sums.mean()), 1)
    total_values = [float(value) for value in daily_sums]
    total_scale = y_max / max(max(total_values), 1.0)
    total_row = {
        "City": "",
        "Hub Name": "Total",
        average_column: total_average,
        trend_column: [value * total_scale for value in total_values],
        comparison_column: make_comparison_svg(
            total_values, max(max(total_values), 1.0)
        ),
        **daily_sums.to_dict(),
    }
    display_metrics = pd.concat(
        [display_metrics, pd.DataFrame([total_row])], ignore_index=True
    )
    total_index = display_metrics.index[-1]

    def highlight_total(row: pd.Series) -> list[str]:
        style = "background-color: #E3F2FD; color: #0D47A1"
        return [style if row.name == total_index else "" for _ in row]

    styled_metrics = display_metrics.style.background_gradient(
        cmap=RED_CMAP, axis=1, subset=display_date_columns
    ).apply(
        highlight_total, axis=1, subset=["City", "Hub Name", average_column]
    ).format(
        {
            average_column: "{:.1f}",
            **{column: "{:.0f}" for column in display_date_columns},
        }
    )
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
                help="Blue line shows daily counts; dotted line shows the mean "
                "for the selected dates.",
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

    hubs = hubs.copy()
    hubs["City"] = hubs["City"].fillna("").astype(str).str.strip()
    hubs["Hub Name"] = hubs["Hub Name"].fillna("").astype(str).str.strip()
    city_options = sorted(city for city in hubs["City"].unique() if city)
    selected_cities = st.multiselect(
        "City",
        options=city_options,
        default=[],
        placeholder="All cities",
        help="Select one or more cities to filter the hubs. Clear the selection to show all hubs.",
        key="vendor_day_city_filter",
        on_change=clear_dependent_filter,
        args=("vendor_day_hub_filter",),
    )
    if selected_cities:
        hubs = hubs[hubs["City"].isin(selected_cities)]
    hub_options = sorted(hub for hub in hubs["Hub Name"].unique() if hub)
    selected_hubs = st.multiselect(
        "Hub",
        options=hub_options,
        default=[],
        placeholder="All hubs",
        help="Select one or more hubs within the selected cities. Clear the selection to show all matching hubs.",
        key="vendor_day_hub_filter",
    )
    if selected_hubs:
        hubs = hubs[hubs["Hub Name"].isin(selected_hubs)]
    all_date_columns = [column for column in metrics.columns if is_date_column(column)]
    date_columns = select_date_columns(all_date_columns, "vendor_day")
    if date_columns is None:
        return
    if hubs.empty:
        st.info("No hubs match the selected filters.")
        return
    if not date_columns:
        st.info("AttendanceMetrics.csv has no date columns to average.")
        return
    metrics = metrics[metrics["Hub Name"].isin(hubs["Hub Name"])]

    if "metric" in metrics.columns:
        metric_names = metrics["metric"].fillna("").astype(str).str.upper()
        count_metrics = metrics[metric_names == "NUMBER_OF_CAR_CLEANERS"].copy()
    else:
        count_metrics = metrics.copy()

    # Averages over the selected dates: counts are the daily mean, and a
    # vendor's share is its cleaner-days divided by the hub's total
    # cleaner-days (the same way the pull script computes L7D).
    counts = count_metrics[["Hub Name", "Vendor", *date_columns]].copy()
    counts[date_columns] = counts[date_columns].apply(
        pd.to_numeric, errors="coerce"
    ).fillna(0)
    counts = counts.copy()
    counts["Vendor"] = counts["Vendor"].fillna("").astype(str).str.strip().str.upper()
    counts["Average"] = counts[date_columns].mean(axis=1)
    counts["Days"] = counts[date_columns].sum(axis=1)
    count_by_vendor = counts.pivot_table(
        index="Hub Name", columns="Vendor", values="Average", aggfunc="sum"
    ).round(1)
    cleaner_days = counts.pivot_table(
        index="Hub Name", columns="Vendor", values="Days", aggfunc="sum"
    )
    if "TOTAL" in cleaner_days.columns:
        hub_days = cleaner_days.pop("TOTAL")
        percentage_by_vendor = (
            cleaner_days.div(hub_days.where(hub_days > 0), axis=0).fillna(0).round(3)
        )
    else:
        percentage_by_vendor = cleaner_days.iloc[:, 0:0]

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
                hubs["Hub Name"].map(source_column).fillna(0).round(3).to_numpy()
            )
    output = pd.DataFrame(output_data)
    output.columns = pd.MultiIndex.from_tuples(output.columns)

    st.subheader("Number of Car Cleaners")
    st.caption(
        f"Daily averages for {format_date_header(date_columns[0])} to "
        f"{format_date_header(date_columns[-1])} ({len(date_columns)} days)"
    )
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

    st.markdown("**Column Totals**")
    count_metrics = count_metrics[
        count_metrics["Hub Name"].fillna("").astype(str).str.strip().str.upper()
        != "ALL"
    ].copy()
    count_metrics["Vendor"] = (
        count_metrics["Vendor"].fillna("").astype(str).str.strip().str.upper()
    )
    count_metrics[date_columns] = count_metrics[date_columns].apply(
        pd.to_numeric, errors="coerce"
    ).fillna(0)
    total_by_day = count_metrics[
        count_metrics["Vendor"] == "TOTAL"
    ][date_columns].sum()
    overall_total_average = float(total_by_day.mean()) if date_columns else 0.0

    code_by_display_name = {name: code for code, name in vendor_names.items()}
    cleaner_totals = {"Total": overall_total_average}
    vendor_shares: dict[str, float] = {}
    total_cleaner_days = float(total_by_day.sum())
    for display_name in vendor_names_in_order:
        vendor_code = code_by_display_name.get(display_name, display_name.upper())
        vendor_by_day = count_metrics[
            count_metrics["Vendor"] == vendor_code
        ][date_columns].sum()
        cleaner_totals[display_name] = float(vendor_by_day.mean()) if date_columns else 0.0
        vendor_shares[display_name] = (
            float(vendor_by_day.sum()) / total_cleaner_days
            if total_cleaner_days
            else 0.0
        )

    count_cards = [
        ("Total", f"{cleaner_totals.get('Total', 0.0):.1f}")
    ] + [
        (name, f"{cleaner_totals.get(name, 0.0):.1f}")
        for name in vendor_names_in_order
    ]
    percentage_cards = [
        (name, f"{vendor_shares.get(name, 0.0):.1%}")
        for name in vendor_names_in_order
    ]
    render_totals_band(
        [
            ("Number of Car Cleaners", count_cards),
            ("Percentage of Car Cleaners", percentage_cards),
        ]
    )


st.set_page_config(page_title="Cars24 Dashboard", layout="wide")
st.title("Cars24 Dashboard")

raw_tab, daily_total_tab, day_tab, vendor_day_tab = st.tabs(
    ["Raw", "Day", "Hub x Day", "Hub x Vendor"]
)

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
                    .st-key-day_city_filter label p,
                    .st-key-day_hub_filter label p,
                    .st-key-day_start_date label p,
                    .st-key-day_end_date label p,
                    .st-key-l7d_city_filter label p,
                    .st-key-l7d_hub_filter label p,
                    .st-key-vendor_day_city_filter label p,
                    .st-key-vendor_day_hub_filter label p,
                    .st-key-l7d_start_date label p,
                    .st-key-l7d_end_date label p,
                    .st-key-vendor_day_start_date label p,
                    .st-key-vendor_day_end_date label p {
                        color: #1565C0 !important;
                    }
                    .st-key-day_start_date [data-baseweb="input"],
                    .st-key-day_end_date [data-baseweb="input"],
                    .st-key-l7d_start_date [data-baseweb="input"],
                    .st-key-l7d_end_date [data-baseweb="input"],
                    .st-key-vendor_day_start_date [data-baseweb="input"],
                    .st-key-vendor_day_end_date [data-baseweb="input"] {
                        border-color: #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="select"] > div,
                    .st-key-day_city_filter [data-baseweb="select"] > div,
                    .st-key-day_hub_filter [data-baseweb="select"] > div,
                    .st-key-l7d_city_filter [data-baseweb="select"] > div,
                    .st-key-l7d_hub_filter [data-baseweb="select"] > div,
                    .st-key-vendor_day_city_filter [data-baseweb="select"] > div,
                    .st-key-vendor_day_hub_filter [data-baseweb="select"] > div {
                        border-color: #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-day_city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-day_hub_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-l7d_city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-l7d_hub_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-vendor_day_city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-vendor_day_hub_filter [data-baseweb="select"]:focus-within > div {
                        border-color: #1976D2 !important;
                        box-shadow: 0 0 0 1px #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="tag"],
                    .st-key-day_city_filter [data-baseweb="tag"],
                    .st-key-day_hub_filter [data-baseweb="tag"],
                    .st-key-l7d_city_filter [data-baseweb="tag"],
                    .st-key-l7d_hub_filter [data-baseweb="tag"],
                    .st-key-vendor_day_city_filter [data-baseweb="tag"],
                    .st-key-vendor_day_hub_filter [data-baseweb="tag"] {
                        background-color: #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="tag"] *,
                    .st-key-day_city_filter [data-baseweb="tag"] *,
                    .st-key-day_hub_filter [data-baseweb="tag"] *,
                    .st-key-l7d_city_filter [data-baseweb="tag"] *,
                    .st-key-l7d_hub_filter [data-baseweb="tag"] *,
                    .st-key-vendor_day_city_filter [data-baseweb="tag"] *,
                    .st-key-vendor_day_hub_filter [data-baseweb="tag"] * {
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

def load_city_by_hub() -> dict[str, str]:
    city_hubs = pd.read_csv(CSV_PATH, usecols=["Hub Name", "City"])
    city_hubs["City"] = city_hubs["City"].fillna("").astype(str).str.strip()
    return dict(zip(city_hubs["Hub Name"], city_hubs["City"]))


with daily_total_tab:
    if not ATTENDANCE_CSV_PATH.exists():
        st.info("No AttendanceMetrics.csv yet. Run `python3 src/PullAttendance.py` to fetch it.")
    else:
        try:
            daily_metrics = pd.read_csv(ATTENDANCE_CSV_PATH)
            daily_city_by_hub = load_city_by_hub()
        except Exception as exc:
            st.error(f"Could not load attendance metrics or hub cities: {exc}")
        else:
            render_daily_totals(daily_metrics, daily_city_by_hub)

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

