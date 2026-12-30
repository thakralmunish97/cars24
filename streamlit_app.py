import base64
import html
from datetime import date, timedelta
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
SHIFTS_CSV_PATH = DATA_DIR / "ScheduledShifts.csv"
ATTRITION_CSV_PATH = DATA_DIR / "Attrition.csv"
HUB_PEOPLE_DIR = DATA_DIR / "HubPeople"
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


def render_daily_line_chart(
    data: pd.DataFrame,
    value_column: str,
    axis_title: str,
    value_format: str,
    extra_tooltips: list[alt.Tooltip] | None = None,
) -> None:
    """Line chart of one daily value (data has Date and value_column), with its average."""
    average = float(data[value_column].mean())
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
            tickCount={"interval": "day", "step": max(1, -(-len(data) // 8))},
            **axis_style,
        ),
    )
    y = alt.Y(
        f"{value_column}:Q",
        title=axis_title,
        scale=alt.Scale(zero=True),
        axis=alt.Axis(tickCount=5, **axis_style),
    )
    tooltip = [
        alt.Tooltip("Date:T", title="Date", format="%a, %d %b %Y"),
        alt.Tooltip(f"{value_column}:Q", title=axis_title, format=value_format),
        *(extra_tooltips or []),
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


def select_date_columns(
    columns: list[str], key_prefix: str, default_start: date | None = None
) -> list[str] | None:
    """Show start and end date filters and return the date columns between them.

    Defaults to the last DEFAULT_DAYS dates, or from default_start on. Returns None when the range is invalid.
    """
    available = sorted(date.fromisoformat(column) for column in columns)
    if not available:
        return []
    first, last = available[0], available[-1]
    default_start = default_start or available[-DEFAULT_DAYS:][0]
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


def count_started_hubs(metrics: pd.DataFrame, date_columns: list[str]) -> pd.Series:
    """Count, per date, the hubs that have started by that date.

    A hub starts on the first date it has any car cleaner, and counts from then
    on, including later days with none. Hubs that never had one never count.
    Pass every available date, not just the selected ones, or start dates shift.
    """
    ordered = sorted(date_columns)
    present = metrics[ordered].apply(pd.to_numeric, errors="coerce").fillna(0) > 0
    return present.cummax(axis=1).sum()


def render_daily_totals(
    metrics: pd.DataFrame,
    city_by_hub: dict[str, str],
    shifts: pd.DataFrame | None,
    store_id_by_hub: dict[str, str],
) -> None:
    """Day tab: scheduled shifts by role, daily car cleaners, and car cleaners per started hub."""
    metrics = filter_hub_totals(metrics, city_by_hub, "day")
    if metrics is None:
        return
    all_date_columns = [column for column in metrics.columns if is_date_column(column)]
    date_columns = select_date_columns(all_date_columns, "day")
    if date_columns is None:
        return
    store_ids = {
        store_id_by_hub[hub] for hub in metrics["Hub Name"] if hub in store_id_by_hub
    }
    render_scheduled_shifts(shifts, store_ids, date_columns)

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
    started_hubs = count_started_hubs(metrics, all_date_columns)[date_columns]
    daily = pd.DataFrame(
        {
            "Date": pd.to_datetime(date_columns),
            "Total": daily_sums.to_numpy(dtype=float),
            "Hubs": started_hubs.to_numpy(dtype=float),
        }
    )
    render_daily_line_chart(daily, "Total", "Car cleaners", ".0f")

    st.subheader("Number of Car Cleaners per Hub")
    # Before any selected hub has started there is nothing to divide by.
    per_hub = daily[daily["Hubs"] > 0].copy()
    if per_hub.empty:
        st.info("None of the selected hubs had started by these dates.")
    else:
        per_hub["PerHub"] = per_hub["Total"] / per_hub["Hubs"]
        render_daily_line_chart(
            per_hub,
            "PerHub",
            "Car cleaners per hub",
            ".2f",
            [
                alt.Tooltip("Total:Q", title="Car cleaners", format=".0f"),
                alt.Tooltip("Hubs:Q", title="Hubs started", format=".0f"),
            ],
        )



HR_ONE_CODE = "HRONE"
# Reference palette categorical slots 1 and 2 (validated as an adjacent pair).
HR_ONE_COLOR = "#257DE0"
OTHERS_COLOR = "#F47230"
TEXT_COLOR = "#31333F"
MUTED_TEXT_COLOR = "#52606D"


def render_vendor_share_chart(daily: pd.DataFrame) -> None:
    """Two-line chart of HR One's daily share of car cleaners versus all others.

    daily has Date, HR One (count), Total (count), HR One Share, Others Share.
    """
    long = daily.melt(
        id_vars=["Date"],
        value_vars=["HR One Share", "Others Share"],
        var_name="Group",
        value_name="Share",
    )
    long["Group"] = long["Group"].str.replace(" Share", "", regex=False)
    group_scale = alt.Scale(
        domain=["HR One", "Others"], range=[HR_ONE_COLOR, OTHERS_COLOR]
    )
    color = alt.Color(
        "Group:N",
        scale=group_scale,
        legend=alt.Legend(
            title=None, orient="top", labelColor=TEXT_COLOR, symbolStrokeWidth=2
        ),
    )
    axis_style = {
        "labelColor": MUTED_TEXT_COLOR,
        "titleColor": MUTED_TEXT_COLOR,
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
            tickCount={"interval": "day", "step": max(1, -(-len(daily) // 8))},
            **axis_style,
        ),
    )
    y = alt.Y(
        "Share:Q",
        title="Share of car cleaners",
        scale=alt.Scale(domain=[0, 1]),
        axis=alt.Axis(format=".0%", tickCount=5, **axis_style),
    )
    lines = alt.Chart(long).mark_line(strokeWidth=2, point=len(daily) == 1).encode(
        x=x, y=y, color=color
    )
    # Direct labels at the last date, in text colour beside each line's end.
    last = long[long["Date"] == long["Date"].max()].copy()
    last["Label"] = last["Group"] + " " + (last["Share"] * 100).round(1).astype(str) + "%"
    end_labels = alt.Chart(last).mark_text(
        align="left", dx=8, fontSize=12, color=TEXT_COLOR
    ).encode(x=x, y=y, text="Label:N")

    hover = alt.selection_point(
        fields=["Date"], nearest=True, on="pointerover", empty=False, clear="pointerout"
    )
    tooltip = [
        alt.Tooltip("Date:T", title="Date", format="%a, %d %b %Y"),
        alt.Tooltip("HR One Share:Q", title="HR One", format=".1%"),
        alt.Tooltip("Others Share:Q", title="Others", format=".1%"),
        alt.Tooltip("HR One:Q", title="HR One cleaners", format=".0f"),
        alt.Tooltip("Total:Q", title="All cleaners", format=".0f"),
    ]
    hit_targets = (
        alt.Chart(daily)
        .mark_rule(strokeWidth=20, opacity=0)
        .encode(x=x, tooltip=tooltip)
        .add_params(hover)
    )
    crosshair = (
        alt.Chart(daily)
        .mark_rule(color="#9AA5B1", strokeWidth=1)
        .encode(x=x)
        .transform_filter(hover)
    )
    hover_points = (
        alt.Chart(long)
        .mark_point(filled=True, size=80, stroke="white", strokeWidth=2, opacity=1)
        .encode(x=x, y=y, color=alt.Color("Group:N", scale=group_scale, legend=None))
        .transform_filter(hover)
    )
    chart = (
        alt.layer(lines, end_labels, crosshair, hit_targets, hover_points)
        .properties(height=320, padding={"left": 5, "top": 5, "bottom": 5, "right": 110})
        .configure_view(strokeWidth=0)
    )
    st.altair_chart(chart, use_container_width=True)


def render_vendor_share(metrics: pd.DataFrame, city_by_hub: dict[str, str]) -> None:
    """Day x Vendor tab: HR One's daily share of car cleaners versus all others."""
    totals = filter_hub_totals(metrics, city_by_hub, "day_vendor")
    if totals is None:
        return
    all_date_columns = [column for column in totals.columns if is_date_column(column)]
    date_columns = select_date_columns(all_date_columns, "day_vendor")
    if date_columns is None:
        return
    st.subheader("Number of Car Cleaners")
    if totals.empty:
        st.info("No hub metrics match the selected filters.")
        return
    if not date_columns:
        st.info("AttendanceMetrics.csv has no dates to show.")
        return

    counts = metrics[
        metrics["metric"].fillna("").astype(str).str.upper() == "NUMBER_OF_CAR_CLEANERS"
    ]
    hr_one = counts[
        (counts["Vendor"].fillna("").astype(str).str.strip().str.upper() == HR_ONE_CODE)
        & counts["Hub Name"].isin(totals["Hub Name"])
    ]

    def daily_sum(frame: pd.DataFrame) -> pd.Series:
        return frame[date_columns].apply(pd.to_numeric, errors="coerce").fillna(0).sum()

    daily = pd.DataFrame(
        {
            "Date": pd.to_datetime(date_columns),
            "HR One": daily_sum(hr_one).to_numpy(),
            "Total": daily_sum(totals).to_numpy(),
        }
    )
    # Others is everyone who is not HR One, so the two shares add up to 100%.
    # Days with no car cleaners at all have no share and are left out.
    daily = daily[daily["Total"] > 0].copy()
    if daily.empty:
        st.info("No car cleaners were present on the selected dates.")
        return
    daily["HR One Share"] = daily["HR One"] / daily["Total"]
    daily["Others Share"] = 1 - daily["HR One Share"]
    render_vendor_share_chart(daily)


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
    count_average = counts.pivot_table(
        index="Hub Name", columns="Vendor", values="Average", aggfunc="sum"
    )
    count_by_vendor = count_average.round(1)
    cleaner_days = counts.pivot_table(
        index="Hub Name", columns="Vendor", values="Days", aggfunc="sum"
    )
    if "TOTAL" in cleaner_days.columns:
        hub_days = cleaner_days.pop("TOTAL")
        percentage_by_vendor = (
            cleaner_days.div(hub_days.where(hub_days > 0), axis=0).fillna(0).round(3)
        )
        total_cleaner_days = float(hub_days.sum())
    else:
        percentage_by_vendor = cleaner_days.iloc[:, 0:0]
        total_cleaner_days = 0.0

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
    # Total row across the hubs shown. Counts add up (the sum of hub daily
    # averages is the average daily total). Percentages are not summed: each
    # is the vendor's share of all cleaner-days across those hubs.
    count_totals = count_average.sum().rename(
        lambda code: "Total" if code == "TOTAL" else vendor_names.get(code, code)
    )
    share_totals = (
        cleaner_days.sum() / total_cleaner_days
        if total_cleaner_days
        else cleaner_days.sum() * 0.0
    ).rename(lambda code: vendor_names.get(code, code))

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
            output_data[("Average Number of Car Cleaners", vendor_name)] = [0.0] * len(hubs)
        else:
            output_data[("Average Number of Car Cleaners", vendor_name)] = (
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
    total_row: dict[tuple[str, str], object] = {
        ("Location", "City"): "",
        ("Location", "Hub Name"): "Total",
    }
    for vendor_name in ["Total", *vendor_names_in_order]:
        total_row[("Average Number of Car Cleaners", vendor_name)] = round(
            float(count_totals.get(vendor_name, 0.0)), 1
        )
    for vendor_name in vendor_names_in_order:
        total_row[("Percentage of Car Cleaners", vendor_name)] = round(
            float(share_totals.get(vendor_name, 0.0)), 3
        )
    output = pd.concat([output, pd.DataFrame([total_row])], ignore_index=True)
    output.columns = pd.MultiIndex.from_tuples(output.columns)
    total_index = output.index[-1]

    def highlight_total(row: pd.Series) -> list[str]:
        style = "background-color: #E3F2FD; color: #0D47A1"
        return [style if row.name == total_index else "" for _ in row]

    st.subheader("Number of Car Cleaners")
    number_columns = [
        column
        for column in output.columns
        if column[0] == "Average Number of Car Cleaners"
    ]
    percentage_columns = [
        column
        for column in output.columns
        if column[0] == "Percentage of Car Cleaners"
    ]
    display_table = output.style.apply(highlight_total, axis=1).format(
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


SHIFT_ROLES = ["CC", "MST", "SG", "HK"]
BLACKOUT_LOOKBACK_DAYS = 7


def render_scheduled_shifts(
    shifts: pd.DataFrame | None, store_ids: set[str], date_columns: list[str]
) -> None:
    """One table per role: daily blackout hubs and scheduled shifts for the given hubs, after their averages."""
    if shifts is None:
        st.info("No ScheduledShifts.csv yet. Run `python3 src/PullShifts.py` to fetch it.")
        return
    missing_columns = {"Store ID", "Role"}.difference(shifts.columns)
    if missing_columns:
        st.error(
            "ScheduledShifts.csv is missing columns: "
            f"{', '.join(sorted(missing_columns))}. "
            "Run `python3 src/PullShifts.py --full-refresh` to rebuild it."
        )
        return
    shift_dates = [column for column in date_columns if column in shifts.columns]
    if not shift_dates:
        st.info("ScheduledShifts.csv has no data for the selected dates.")
        return
    selected = shifts[shifts["Store ID"].astype(str).str.strip().isin(store_ids)]
    roles = selected["Role"].fillna("").astype(str).str.strip().str.upper()
    # Files from before fulfilled shifts were saved have no metric column.
    metric_names = (
        selected["metric"].fillna("").astype(str).str.strip().str.upper()
        if "metric" in selected.columns
        else pd.Series("SCHEDULED_SHIFTS", index=selected.index)
    )
    date_labels = [format_date_header(column) for column in shift_dates]
    # Every saved date, so the look-back can reach before the selected start date.
    all_shift_dates = sorted(column for column in shifts.columns if is_date_column(column))
    for role in SHIFT_ROLES:
        is_scheduled = (roles == role) & (metric_names == "SCHEDULED_SHIFTS")
        role_history = (
            selected.loc[is_scheduled, all_shift_dates]
            .apply(pd.to_numeric, errors="coerce")
            .fillna(0)
        )
        role_shifts = role_history[shift_dates]
        daily_sums = role_shifts.sum()
        is_fulfilled = (roles == role) & (metric_names == "FULFILLED_SHIFTS")

        def by_hub(rows: pd.Series, dates: list[str] = shift_dates) -> pd.DataFrame:
            frame = selected.loc[rows, ["Store ID", *dates]].copy()
            frame["Store ID"] = frame["Store ID"].astype(str).str.strip()
            return (
                frame.set_index("Store ID")[dates]
                .apply(pd.to_numeric, errors="coerce")
                .fillna(0)
                .groupby(level=0)
                .sum()
            )

        name_by_hub = (
            selected.assign(**{"Store ID": selected["Store ID"].astype(str).str.strip()})
            .drop_duplicates("Store ID")
            .set_index("Store ID")["Hub Name"]
            .fillna("")
            .astype(str)
        )
        # A blackout hub fulfilled no shifts of this role that day but had some
        # of this role scheduled or fulfilled in the BLACKOUT_LOOKBACK_DAYS days
        # ending that day. A hub with none in all of those days is not
        # functioning and is not counted. Files saved before fulfilled shifts
        # were kept fall back to scheduled shifts.
        scheduled_history = by_hub(is_scheduled, all_shift_dates)
        fulfilled_history = (
            by_hub(is_fulfilled, all_shift_dates) if is_fulfilled.any() else scheduled_history
        )
        history_ids = scheduled_history.index.union(fulfilled_history.index)
        scheduled_history = scheduled_history.reindex(history_ids, fill_value=0)
        fulfilled_history = fulfilled_history.reindex(history_ids, fill_value=0)
        recently_active = (
            ((scheduled_history > 0) | (fulfilled_history > 0))
            .T.rolling(BLACKOUT_LOOKBACK_DAYS, min_periods=1)
            .max()
            .T.astype(bool)
        )
        is_blackout = ((fulfilled_history == 0) & recently_active)[shift_dates]
        blackout_hubs = is_blackout.sum()
        blackout_names = {
            column: sorted(
                short_hub_name(name_by_hub.get(store_id, store_id))
                for store_id in history_ids[is_blackout[column].to_numpy()]
            )
            for column in shift_dates
        }

        hub_scheduled = by_hub(is_scheduled)
        hub_fulfilled = by_hub(is_fulfilled)
        hub_ids = hub_scheduled.index.union(hub_fulfilled.index)
        hub_scheduled = hub_scheduled.reindex(hub_ids, fill_value=0)
        hub_fulfilled = hub_fulfilled.reindex(hub_ids, fill_value=0)
        fulfilled = hub_fulfilled.sum().reindex(shift_dates, fill_value=0)
        # Present shifts are the denominator for Adherence % and OTIF %, as in
        # ProcessFlows; they leave out walk-ins, which Fulfillment counts.
        present, on_time, otif, tasks_assigned, tasks_completed, ratings_count, rating_sum = (
            by_hub((roles == role) & (metric_names == metric))
            .sum()
            .reindex(shift_dates, fill_value=0)
            .to_numpy(dtype=float)
            for metric in (
                "PRESENT_SHIFTS",
                "ON_TIME_SHIFTS",
                "OTIF_SHIFTS",
                "TASKS_ASSIGNED",
                "TASKS_COMPLETED",
                "RATINGS_COUNT",
                "RATING_SUM",
            )
        )
        # Hubs above 100% fulfillment: more shifts fulfilled than scheduled.
        is_over = hub_fulfilled > hub_scheduled
        over_names = [
            sorted(
                (
                    short_hub_name(name_by_hub.get(store_id, store_id)),
                    f"{hub_fulfilled.at[store_id, column]:.0f} of "
                    f"{hub_scheduled.at[store_id, column]:.0f}",
                )
                for store_id in hub_ids[is_over[column].to_numpy()]
            )
            for column in shift_dates
        ]
        st.subheader(role)
        st.html(
            shift_table_html(
                date_labels,
                blackout_hubs.to_numpy(dtype=float),
                [blackout_names[column] for column in shift_dates],
                daily_sums.to_numpy(dtype=float),
                fulfilled.to_numpy(dtype=float),
                over_names,
                present,
                on_time,
                otif,
                tasks_assigned,
                tasks_completed,
                ratings_count,
                rating_sum,
                role,
            )
        )


def short_hub_name(name: str) -> str:
    """Drop the shared "Cars24 Hub," prefix so hub lists stay short."""
    name = " ".join(name.split())
    prefix = "cars24 hub,"
    return name[len(prefix):].strip() if name.casefold().startswith(prefix) else name


SHIFT_TABLE_CSS = """
<style>
.shift-table-wrap { overflow-x: auto; border: 1px solid rgba(49, 51, 63, 0.1);
    border-radius: 0.5rem; }
.shift-table { border-collapse: collapse; width: 100%; font-size: 14px;
    font-family: "Source Sans Pro", sans-serif; }
.shift-table th, .shift-table td { padding: 8px 10px; white-space: nowrap;
    border-bottom: 1px solid rgba(49, 51, 63, 0.1);
    border-right: 1px solid rgba(49, 51, 63, 0.1); }
.shift-table th:last-child, .shift-table td:last-child { border-right: none; }
.shift-table tr:last-child td { border-bottom: none; }
.shift-table th { font-weight: 400; color: #FFFFFF;
    background: #1976D2; text-align: right; }
.shift-table th:first-child, .shift-table td:first-child { text-align: left; }
.shift-table td { text-align: right; }
.shift-table tr.hub-list { display: none; }
.shift-table tr.blackout-toggle:has(input:checked) ~ tr.blackout-list,
.shift-table tr.over-toggle:has(input:checked) ~ tr.over-list { display: table-row; }
.shift-table tr.hub-list td { vertical-align: top; text-align: left;
    white-space: normal; min-width: 9rem; font-size: 13px; line-height: 1.5;
    background: rgba(240, 242, 246, 0.35); }
.shift-table tr.hub-list ol { margin: 0; padding-left: 1.4em; }
.shift-table tr.hub-list li { margin: 0; }
.shift-table tr.hub-list .hub-count { color: rgba(49, 51, 63, 0.6); }
.shift-table label { cursor: pointer; user-select: none; }
.shift-table label input { display: none; }
.shift-table label::before { content: "\\25B8"; display: inline-block; width: 1em;
    color: #1976D2; }
.shift-table tr:has(input:checked) label::before { content: "\\25BE"; }
</style>
"""


def shift_table_html(
    date_labels: list[str],
    blackout_counts,
    blackout_names: list[list[str]],
    scheduled,
    fulfilled,
    over_names: list[list[tuple[str, str]]],
    present,
    on_time,
    otif,
    tasks_assigned,
    tasks_completed,
    ratings_count,
    rating_sum,
    role: str,
) -> str:
    """HTML table: blackout hubs, scheduled shifts, fulfillment, adherence, OTIF, tasks and audits.

    Number of Blackout Hubs expands to the blackout hubs for each day, and
    Fulfillment % expands to the hubs above 100% fulfillment.

    A plain HTML table, because st.dataframe cannot hide a row behind an
    expand control. The expand control is a hidden checkbox, so it needs no
    JavaScript; it closes again whenever the page reruns.
    """
    average_help = html.escape(
        "Daily average over the selected dates. Blackout hubs are selected hubs "
        f"with no {role} shifts fulfilled that day; hubs with no {role} shifts "
        f"scheduled or fulfilled in the last {BLACKOUT_LOOKBACK_DAYS} days are "
        "not functioning and are left out. "
        "Each % here is the total over the selected dates: fulfilled over "
        "scheduled shifts, on-time or OTIF over present shifts, and tasks "
        "completed over tasks assigned, and tasks audited over tasks completed. "
        "Tasks per present manpower is total tasks assigned over total present "
        "shifts, and Average Rating is over every rating given.",
        quote=True,
    )

    def number_cells(values) -> str:
        average = float(values.mean()) if len(values) else 0.0
        return f"<td>{average:.1f}</td>" + "".join(
            f"<td>{value:.0f}</td>" for value in values
        )

    header = (
        "<tr><th>Scheduled Shifts</th>"
        f'<th title="{average_help}">Average</th>'
        + "".join(f"<th>{html.escape(label)}</th>" for label in date_labels)
        + "</tr>"
    )
    def numbered_list(items: list[str]) -> str:
        if not items:
            return "None"
        return "<ol>" + "".join(f"<li>{item}</li>" for item in items) + "</ol>"

    blackout_row = (
        '<tr class="blackout-toggle"><td>'
        '<label title="Show or hide the blackout hubs for each day">'
        '<input type="checkbox">Number of Blackout Hubs</label></td>'
        + number_cells(blackout_counts)
        + "</tr>"
    )
    list_row = (
        '<tr class="hub-list blackout-list"><td>Blackout Hubs</td><td></td>'
        + "".join(
            "<td>" + numbered_list([html.escape(name) for name in names]) + "</td>"
            for names in blackout_names
        )
        + "</tr>"
    )
    scheduled_row = "<tr><td>Scheduled Shifts</td>" + number_cells(scheduled) + "</tr>"
    fulfillment_row = "<tr><td>Fulfillment</td>" + number_cells(fulfilled) + "</tr>"
    over_row = (
        '<tr class="hub-list over-list"><td>Hubs Above 100% Fulfillment</td><td></td>'
        + "".join(
            "<td>"
            + numbered_list(
                [
                    f"{html.escape(name)} "
                    f'<span class="hub-count">({html.escape(count)})</span>'
                    for name, count in hubs
                ]
            )
            + "</td>"
            for hubs in over_names
        )
        + "</tr>"
    )

    def percentage(numerator: float, denominator: float) -> str:
        return f"{numerator / denominator:.1%}" if denominator else "&ndash;"

    def percentage_cells(numerators, denominators) -> str:
        """Total over the selected dates first, then each day."""
        total = percentage(float(sum(numerators)), float(sum(denominators)))
        return f"<td>{total}</td>" + "".join(
            f"<td>{percentage(float(top), float(bottom))}</td>"
            for top, bottom in zip(numerators, denominators)
        )

    # Fulfillment % is fulfilled shifts over scheduled shifts. The average is
    # over all selected dates together, so busy days weigh more.
    fulfillment_pct_row = (
        '<tr class="over-toggle"><td>'
        '<label title="Fulfilled shifts divided by scheduled shifts. Click to show or '
        'hide the hubs above 100% fulfillment for each day.">'
        '<input type="checkbox">Fulfillment %</label></td>'
        + percentage_cells(fulfilled, scheduled)
        + "</tr>"
    )
    present_help = "of present shifts (walk-ins not included), as in ProcessFlows"
    adherence_rows = (
        '<tr><td title="Shifts that started on time">Adherence</td>'
        + number_cells(on_time)
        + "</tr>"
        f'<tr><td title="On-time shifts as a share {present_help}">Adherence %</td>'
        + percentage_cells(on_time, present)
        + "</tr>"
        '<tr><td title="Shifts that were on time and in full">OTIF</td>'
        + number_cells(otif)
        + "</tr>"
        f'<tr><td title="OTIF shifts as a share {present_help}">OTIF %</td>'
        + percentage_cells(otif, present)
        + "</tr>"
    )
    def ratio_cells(numerators, denominators, decimals: int = 1) -> str:
        """Total over the selected dates first, then each day."""

        def ratio(top: float, bottom: float) -> str:
            return f"{top / bottom:.{decimals}f}" if bottom else "&ndash;"

        total = ratio(float(sum(numerators)), float(sum(denominators)))
        return f"<td>{total}</td>" + "".join(
            f"<td>{ratio(float(top), float(bottom))}</td>"
            for top, bottom in zip(numerators, denominators)
        )

    task_rows = (
        "<tr><td>Tasks Assigned</td>"
        + number_cells(tasks_assigned)
        + "</tr>"
        '<tr><td title="Tasks assigned divided by present shifts (walk-ins not '
        'included)">Tasks Assigned per Present Manpower</td>'
        + ratio_cells(tasks_assigned, present)
        + "</tr>"
        "<tr><td>Tasks Completed</td>"
        + number_cells(tasks_completed)
        + "</tr>"
        '<tr><td title="Tasks completed divided by tasks assigned">Tasks Completed %</td>'
        + percentage_cells(tasks_completed, tasks_assigned)
        + "</tr>"
    )
    # Average Rating weighs each hub by how many ratings it got, so it is the
    # average over every rating given, not an average of hub averages.
    audit_rows = (
        '<tr><td title="Average rating over every audited task">Average Rating</td>'
        + ratio_cells(rating_sum, ratings_count, decimals=2)
        + "</tr>"
        '<tr><td title="Tasks that got a rating">Number of Tasks Audited</td>'
        + number_cells(ratings_count)
        + "</tr>"
        '<tr><td title="Tasks audited divided by tasks completed">Audit %</td>'
        + percentage_cells(ratings_count, tasks_completed)
        + "</tr>"
    )
    return (
        SHIFT_TABLE_CSS
        + '<div class="shift-table-wrap"><table class="shift-table">'
        + header
        + blackout_row
        + list_row
        + scheduled_row
        + fulfillment_row
        + fulfillment_pct_row
        + over_row
        + adherence_rows
        + task_rows
        + audit_rows
        + "</table></div>"
    )


st.set_page_config(page_title="Cars24 Dashboard", layout="wide")
st.title("Cars24 Dashboard")

# Days without a shift before someone counts as having left (as in
# src/PullAttrition.py), so how long after a period its exits are all known.
EXIT_GAP_DAYS = 10
# Weeks and months shown by default in the Week and Month tabs.
DEFAULT_PERIODS = {"Week": 12, "Month": 6}
# New joiner drop-off window shown in each tab.
DROP_OFF_DAYS = {"Week": 10, "Month": 30}
ATTRITION_COUNTS = [
    "Active at Start",
    "Active at End",
    "Left",
    "New Joiners",
    "Left Within 10 Days",
    "Left Within 30 Days",
]


# One fixed colour per role, so filters never repaint a line.
ROLE_COLORS = {"CC": "#257DE0", "MST": "#F47230", "SG": "#00B894", "HK": "#F2A600"}


def settled_flags(
    ends: list[date], drop_off_days: int, data_through: date
) -> tuple[list[bool], list[bool]]:
    """Per period: whether its attrition and its new joiner drop-off are final.

    Exits are only known EXIT_GAP_DAYS after a period's last day, and a joiner
    on that last day needs the drop-off window as well.
    """
    return (
        [data_through >= end + timedelta(days=EXIT_GAP_DAYS) for end in ends],
        [
            data_through >= end + timedelta(days=drop_off_days - 1 + EXIT_GAP_DAYS)
            for end in ends
        ],
    )


def period_label(start: date, end: date, kind: str) -> str:
    if kind == "Month":
        return f"{start:%b %Y}"
    return f"{start:%b} {start.day} – {end:%b} {end.day}"


def attrition_chart_data(
    periods_by_role: dict[str, pd.DataFrame], kind: str, drop_off_days: int, data_through: date
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Attrition and drop-off shares per role and period, leaving out ones not final yet."""
    attrition_rows, drop_rows = [], []
    for role, periods in periods_by_role.items():
        ends = [date.fromisoformat(value) for value in periods["End"]]
        settled, drop_settled = settled_flags(ends, drop_off_days, data_through)
        for (start_text, row), end, known, drop_known in zip(
            periods.iterrows(), ends, settled, drop_settled
        ):
            start = date.fromisoformat(start_text)
            point = {
                "Role": role,
                "Start": start_text,
                "Axis": f"{start:%b %Y}" if kind == "Month" else f"{start:%b} {start.day}",
                "Period": period_label(start, end, kind),
            }
            for rows, is_known, top, bottom in (
                (
                    attrition_rows,
                    known,
                    row["Left"],
                    (row["Active at Start"] + row["Active at End"]) / 2,
                ),
                (
                    drop_rows,
                    drop_known,
                    row[f"Left Within {drop_off_days} Days"],
                    row["New Joiners"],
                ),
            ):
                if is_known and bottom:
                    rows.append({**point, "Share": top / bottom, "Top": top, "Bottom": bottom})
    return pd.DataFrame(attrition_rows), pd.DataFrame(drop_rows)


def render_attrition_chart(
    data: pd.DataFrame, title: str, kind: str, top_label: str, bottom_label: str
) -> None:
    """Line chart of one percentage by week or month, with one line per role."""
    st.markdown(f"**{title}**")
    if data.empty:
        st.info(f"No final {title} for the selected dates yet.")
        return
    axis_style = {
        "labelColor": MUTED_TEXT_COLOR,
        "titleColor": MUTED_TEXT_COLOR,
        "domainColor": "#D0D5DB",
        "tickColor": "#D0D5DB",
        "gridColor": "#EEF0F2",
    }
    order = data.drop_duplicates("Start").sort_values("Start")["Axis"].tolist()
    x = alt.X(
        "Axis:N",
        sort=order,
        title="Week starting" if kind == "Week" else None,
        scale=alt.Scale(type="point", padding=0.3),
        axis=alt.Axis(labelAngle=0, labelOverlap=True, grid=False, **axis_style),
    )
    y = alt.Y(
        "Share:Q",
        title=None,
        scale=alt.Scale(zero=True),
        axis=alt.Axis(format=".0%", tickCount=5, **axis_style),
    )
    color = alt.Color(
        "Role:N",
        scale=alt.Scale(domain=list(ROLE_COLORS), range=list(ROLE_COLORS.values())),
        legend=alt.Legend(
            title=None, orient="top", labelColor=TEXT_COLOR, symbolStrokeWidth=2
        ),
    )
    base = alt.Chart(data).encode(x=x, y=y, color=color)
    lines = base.mark_line(strokeWidth=2, strokeCap="round", strokeJoin="round")
    points = base.mark_point(
        filled=True, size=64, stroke="white", strokeWidth=1.5, opacity=1
    )
    hit_targets = base.mark_point(size=400, opacity=0, filled=True).encode(
        tooltip=[
            alt.Tooltip("Role:N"),
            alt.Tooltip("Period:N", title=kind),
            alt.Tooltip("Share:Q", title=title, format=".1%"),
            alt.Tooltip("Top:Q", title=top_label, format=".0f"),
            alt.Tooltip("Bottom:Q", title=bottom_label, format=".1~f"),
        ]
    )
    st.altair_chart(
        alt.layer(lines, points, hit_targets)
        .properties(height=300)
        .configure_view(strokeWidth=0),
        use_container_width=True,
    )


def month_task_completion(
    shifts: pd.DataFrame | None, store_ids: set[str], months: list[tuple[str, str]]
) -> pd.DataFrame:
    """Car cleaner tasks completed over tasks assigned, per month, for the given hubs.

    Each month is total over total, so busy days and hubs weigh more. Months
    the shift data only partly covers (the current one, or one before its
    six-month window) count the days that it has.
    """
    columns = ["Start", "Axis", "Month", "Share", "Completed", "Assigned", "Days"]
    if shifts is None or not {"Store ID", "Role", "metric"}.issubset(shifts.columns):
        return pd.DataFrame(columns=columns)
    cc = shifts[
        (shifts["Role"].fillna("").astype(str).str.strip().str.upper() == "CC")
        & shifts["Store ID"].astype(str).str.strip().isin(store_ids)
    ]
    metric = cc["metric"].fillna("").astype(str).str.strip().str.upper()
    date_columns = sorted(column for column in shifts.columns if is_date_column(column))
    rows = []
    for start_text, end_text in months:
        days = [column for column in date_columns if start_text <= column <= end_text]
        if not days:
            continue
        assigned, completed = (
            float(
                cc.loc[metric == name, days].apply(pd.to_numeric, errors="coerce").fillna(0).to_numpy().sum()
            )
            for name in ("TASKS_ASSIGNED", "TASKS_COMPLETED")
        )
        if not assigned:
            continue
        start, end = date.fromisoformat(start_text), date.fromisoformat(end_text)
        month_days = (end - start).days + 1
        rows.append(
            {
                "Start": start_text,
                "Axis": f"{start:%b %Y}",
                "Month": f"{start:%B %Y}",
                "Share": completed / assigned,
                "Completed": completed,
                "Assigned": assigned,
                "Days": f"{len(days)} of {month_days}",
            }
        )
    return pd.DataFrame(rows, columns=columns)


def render_task_completion_chart(data: pd.DataFrame) -> None:
    """Line chart of car cleaner tasks completed % by month."""
    title = "Car Cleaner Tasks Completed %"
    st.markdown(f"**{title}**")
    if data.empty:
        st.info("No car cleaner tasks were assigned in the selected months.")
        return
    axis_style = {
        "labelColor": MUTED_TEXT_COLOR,
        "titleColor": MUTED_TEXT_COLOR,
        "domainColor": "#D0D5DB",
        "tickColor": "#D0D5DB",
        "gridColor": "#EEF0F2",
    }
    order = data.sort_values("Start")["Axis"].tolist()
    base = alt.Chart(data).encode(
        x=alt.X(
            "Axis:N",
            sort=order,
            title=None,
            scale=alt.Scale(type="point", padding=0.3),
            axis=alt.Axis(labelAngle=0, labelOverlap=True, grid=False, **axis_style),
        ),
        y=alt.Y(
            "Share:Q",
            title=None,
            scale=alt.Scale(zero=False, padding=12),
            axis=alt.Axis(format=".0%", tickCount=5, **axis_style),
        ),
    )
    lines = base.mark_line(
        color=ROLE_COLORS["CC"], strokeWidth=2, strokeCap="round", strokeJoin="round"
    )
    points = base.mark_point(
        filled=True, size=64, color=ROLE_COLORS["CC"], stroke="white", strokeWidth=1.5, opacity=1
    )
    hit_targets = base.mark_point(size=400, opacity=0, filled=True).encode(
        tooltip=[
            alt.Tooltip("Month:N"),
            alt.Tooltip("Share:Q", title="Tasks completed %", format=".1%"),
            alt.Tooltip("Completed:Q", title="Tasks completed", format=",.0f"),
            alt.Tooltip("Assigned:Q", title="Tasks assigned", format=",.0f"),
            alt.Tooltip("Days:N", title="Days with data"),
        ]
    )
    st.altair_chart(
        alt.layer(lines, points, hit_targets)
        .properties(height=300)
        .configure_view(strokeWidth=0),
        use_container_width=True,
    )


def attrition_table_html(
    periods: pd.DataFrame, kind: str, drop_off_days: int, data_through: date
) -> str:
    """HTML table for one role: attrition and new joiner drop-off for each period.

    A period shows a dash until every exit in it can be known.
    """
    starts = [date.fromisoformat(value) for value in periods.index]
    ends = [date.fromisoformat(value) for value in periods["End"]]
    settled, drop_settled = settled_flags(ends, drop_off_days, data_through)
    finished = [data_through >= end for end in ends]
    start_settled = [
        data_through >= start + timedelta(days=EXIT_GAP_DAYS - 1) for start in starts
    ]
    average_active = (periods["Active at Start"] + periods["Active at End"]) / 2
    drop_column = f"Left Within {drop_off_days} Days"
    pending = '<td title="Not final yet: later shifts can still change this">&ndash;</td>'

    def count_row(label: str, help_text: str, values, known: list[bool]) -> str:
        shown = [value for value, is_known in zip(values, known) if is_known]
        average = f"{sum(shown) / len(shown):.1f}" if shown else "&ndash;"
        return (
            f'<tr><td title="{html.escape(help_text, quote=True)}">{label}</td>'
            f"<td>{average}</td>"
            + "".join(
                f"<td>{value:.0f}</td>" if is_known else pending
                for value, is_known in zip(values, known)
            )
            + "</tr>"
        )

    def share_row(label: str, help_text: str, tops, bottoms, known: list[bool]) -> str:
        def share(top: float, bottom: float) -> str:
            return f"{top / bottom:.1%}" if bottom else "&ndash;"

        total = share(
            sum(top for top, is_known in zip(tops, known) if is_known),
            sum(bottom for bottom, is_known in zip(bottoms, known) if is_known),
        )
        return (
            f'<tr><td title="{html.escape(help_text, quote=True)}"><b>{label}</b></td>'
            f"<td><b>{total}</b></td>"
            + "".join(
                f"<td><b>{share(top, bottom)}</b></td>" if is_known else pending
                for top, bottom, is_known in zip(tops, bottoms, known)
            )
            + "</tr>"
        )

    name = f"{kind}ly"
    labels = [period_label(start, end, kind) for start, end in zip(starts, ends)]
    return (
        SHIFT_TABLE_CSS
        + '<div class="shift-table-wrap"><table class="shift-table">'
        + f"<tr><th>{name}</th>"
        + '<th title="Over the periods that are final. Each % is total over total, '
        'so bigger periods count for more.">Average</th>'
        + "".join(f"<th>{html.escape(label)}</th>" for label in labels)
        + "</tr>"
        + count_row(
            "Active at Start",
            "Active when the period began, including people on a day off",
            periods["Active at Start"],
            start_settled,
        )
        + count_row(
            "Active at End", "Active when the period ended", periods["Active at End"], settled
        )
        + count_row(
            "Left",
            f"Last shift in the period, then none at any hub for {EXIT_GAP_DAYS} days",
            periods["Left"],
            settled,
        )
        + share_row(
            f"{name} Attrition %",
            "Left divided by the average of active at start and active at end",
            periods["Left"],
            average_active,
            settled,
        )
        + count_row(
            "New Joiners",
            "First shift ever in the period; rejoiners and hub or vendor changes not included",
            periods["New Joiners"],
            finished,
        )
        + count_row(
            drop_column,
            f"New joiners of this period whose last shift was in their first {drop_off_days} days",
            periods[drop_column],
            drop_settled,
        )
        + share_row(
            f"{drop_off_days}-Day Drop-Off %",
            f"Left within {drop_off_days} days divided by new joiners, by joining {kind.lower()}",
            periods[drop_column],
            periods["New Joiners"],
            drop_settled,
        )
        + "</table></div>"
    )


def render_attrition(
    attrition: pd.DataFrame, kind: str, shifts: pd.DataFrame | None = None
) -> None:
    """City, Hub and date filters, then a weekly or monthly attrition table for each role.

    On the Month tab, a car cleaner task completion chart follows the trends.
    """
    key_prefix = kind.lower()
    missing_columns = {
        "Hub Name", "City", "Role", "Period", "Start", "End", "Data Through", *ATTRITION_COUNTS
    }.difference(attrition.columns)
    if missing_columns:
        st.error(
            f"Attrition.csv is missing columns: {', '.join(sorted(missing_columns))}. "
            "Run `python3 src/PullAttrition.py` to rebuild it."
        )
        return
    attrition = attrition.assign(City=attrition["City"].fillna("").astype(str).str.strip())
    selected_cities = st.multiselect(
        "City",
        options=sorted(city for city in attrition["City"].unique() if city),
        default=[],
        placeholder="All cities",
        help="Select one or more cities to filter the hubs. Clear the selection to show all hubs.",
        key=f"{key_prefix}_city_filter",
        on_change=clear_dependent_filter,
        args=(f"{key_prefix}_hub_filter",),
    )
    if selected_cities:
        attrition = attrition[attrition["City"].isin(selected_cities)]
    selected_hubs = st.multiselect(
        "Hub",
        options=sorted(attrition["Hub Name"].dropna().astype(str).unique()),
        default=[],
        placeholder="All hubs",
        help="Select one or more hubs. Clear the selection to show all hubs in the selected cities.",
        key=f"{key_prefix}_hub_filter",
    )
    if selected_hubs:
        attrition = attrition[attrition["Hub Name"].isin(selected_hubs)]
    if attrition.empty:
        st.info("No attrition data for the selected hubs.")
        return

    attrition = attrition[attrition["Period"] == kind]
    data_through = date.fromisoformat(str(attrition["Data Through"].iloc[0]))
    starts = sorted(date.fromisoformat(start) for start in attrition["Start"].unique())
    selected_dates = select_date_columns(
        [
            (starts[0] + timedelta(days=offset)).isoformat()
            for offset in range((data_through - starts[0]).days + 1)
        ],
        key_prefix,
        starts[-DEFAULT_PERIODS[kind] :][0],
    )
    if not selected_dates:
        return
    # Keep every week or month the range touches; each one is always shown whole.
    attrition = attrition[
        (attrition["Start"] <= selected_dates[-1]) & (attrition["End"] >= selected_dates[0])
    ]
    st.caption(f"Exit means no-show for {EXIT_GAP_DAYS} days in a row.")
    drop_off_days = DROP_OFF_DAYS[kind]
    periods_by_role = {}
    for role in SHIFT_ROLES:
        st.subheader(role)
        periods = (
            attrition[attrition["Role"] == role]
            .groupby("Start")
            .agg({"End": "first", **{column: "sum" for column in ATTRITION_COUNTS}})
            .sort_index()
        )
        st.html(attrition_table_html(periods, kind, drop_off_days, data_through))
        periods_by_role[role] = periods

    st.subheader("Trends")
    attrition_shares, drop_shares = attrition_chart_data(
        periods_by_role, kind, drop_off_days, data_through
    )
    render_attrition_chart(
        attrition_shares, f"{kind}ly Attrition %", kind, "Left", "Average active"
    )
    render_attrition_chart(
        drop_shares,
        f"{drop_off_days}-Day Drop-Off %",
        kind,
        f"Left within {drop_off_days} days",
        "New joiners",
    )
    if kind == "Month":
        months = (
            attrition[["Start", "End"]].drop_duplicates().sort_values("Start").itertuples(index=False)
        )
        store_ids = set(attrition["Store ID"].dropna().astype(str).str.strip())
        render_task_completion_chart(
            month_task_completion(shifts, store_ids, [(start, end) for start, end in months])
        )


# Points per part of a role's score, out of 100.
PUNCTUALITY_POINTS = 20
TASK_POINTS = 40
RATING_POINTS = 40
# How much each role counts in the Composite Score, relative to the others.
ROLE_WEIGHTS = {"CC": 20, "SG": 10, "HK": 15, "MST": 7.5}
SCORE_PARTS = ["Punctuality", "Tasks", "Rating"]
HUB_PEOPLE_COLUMNS = {
    "Date", "Store ID", "Hub Name", "City", "Role", "Person ID", "Name", "Vendor",
    "Scheduled Shifts", "Fulfilment", "Present Shifts", "Adherence", "OTIF",
    "Tasks Assigned", "Tasks Completed", "Tasks Audited", "Average Rating",
}
PEOPLE_COUNTS = [
    "Scheduled Shifts", "Fulfilment", "Present Shifts", "Adherence", "OTIF",
    "Tasks Assigned", "Tasks Completed", "Tasks Audited",
]


@st.cache_data(show_spinner=False)
def load_person_days(files: tuple[tuple[str, float], ...]) -> pd.DataFrame:
    """Every month's person-level rows. The modified times reload changed files."""
    return pd.concat([pd.read_csv(path) for path, _ in files], ignore_index=True)


def load_people() -> pd.DataFrame | None:
    """Every person-level row, or None after saying why there are none."""
    files = tuple(
        (str(path), path.stat().st_mtime)
        for path in sorted(HUB_PEOPLE_DIR.glob("????-??.csv"))
    )
    if not files:
        st.info("No person-level data yet. Run `python3 src/PullHubPeople.py` to fetch it.")
        return None
    try:
        days = load_person_days(files)
    except Exception as exc:
        st.error(f"Could not load person-level data: {exc}")
        return None
    missing_columns = HUB_PEOPLE_COLUMNS.difference(days.columns)
    if missing_columns:
        st.error(
            f"The HubPeople data is missing columns: {', '.join(sorted(missing_columns))}. "
            "Run `python3 src/PullHubPeople.py` to rebuild it."
        )
        return None
    return days


def select_person_dates(days: pd.DataFrame, key_prefix: str) -> list[str] | None:
    """Start and end date filters, the latest month to date by default."""
    dates = sorted(days["Date"].unique())
    return select_date_columns(
        dates, key_prefix, date.fromisoformat(dates[-1]).replace(day=1)
    )


def score_people(days: pd.DataFrame) -> pd.DataFrame:
    """Totals, points and score for each person in a role at a hub over the given days.

    Blank points are left out of the hub's average, and leave the person's score blank.
    """
    assigned = days["Tasks Assigned"].where(days["Tasks Assigned"] > 0)
    days = days.assign(completion=days["Tasks Completed"] / assigned)
    people = (
        days.groupby(["Role", "Store ID", "Person ID"])
        .agg(
            attended=("Fulfilment", "sum"),
            present=("Present Shifts", "sum"),
            on_time=("Adherence", "sum"),
            assigned=("Tasks Assigned", "sum"),
            completed=("Tasks Completed", "sum"),
            completion=("completion", "mean"),
            rating=("Average Rating", "mean"),
        )
        .reset_index()
    )
    absent = people["attended"] == 0
    no_tasks = people["assigned"] == 0
    # Someone with walk-ins only has no rostered shift to be on time for.
    present = people["present"].where(people["present"] > 0)
    people["punctuality_points"] = (PUNCTUALITY_POINTS * people["on_time"] / present).mask(
        absent, 0
    )
    # Car cleaners average each day's completion; other roles use the total, as for hubs.
    total_completion = people["completed"] / people["assigned"].where(~no_tasks)
    completion = people["completion"].where(people["Role"] == "CC", total_completion)
    # In each chain the last rule applied wins, so the strongest rule comes last.
    people["task_points"] = (
        (completion * TASK_POINTS).mask(no_tasks, TASK_POINTS).mask(absent, 0)
    )
    rating = people["rating"].fillna(0) / 5 * RATING_POINTS
    unrated = (people["completed"] > 0) & people["rating"].isna()
    people["rating_points"] = (
        rating.mask(no_tasks, RATING_POINTS)
        .mask(absent, 0)
        .mask(unrated)
        .mask(people["Role"] == "MST", RATING_POINTS)
    )
    people["score"] = (
        people["punctuality_points"] + people["task_points"] + people["rating_points"]
    )
    return people


def hub_leaderboard(days: pd.DataFrame) -> pd.DataFrame:
    """One row per hub with its role scores, ranked by Composite Score."""
    people = score_people(days)
    board = days.groupby("Store ID")[["Hub Name", "City"]].last()
    for role in ROLE_WEIGHTS:
        hubs = people[people["Role"] == role].groupby("Store ID")
        totals = hubs[["present", "on_time", "assigned", "completed"]].sum()
        punctuality = (
            PUNCTUALITY_POINTS * totals["on_time"] / totals["present"].where(totals["present"] > 0)
        )
        if role == "CC":
            tasks = hubs["task_points"].mean()
        else:
            tasks = (
                TASK_POINTS
                * totals["completed"]
                / totals["assigned"].where(totals["assigned"] > 0)
            )
        rating = hubs["rating_points"].mean()
        for name, part in zip(SCORE_PARTS, (punctuality, tasks, rating)):
            board[f"{role} {name}"] = part
        # A part that can't be calculated leaves the whole score blank.
        board[f"{role} Score"] = punctuality + tasks + rating
    board["Composite Score"] = sum(
        board[f"{role} Score"].fillna(0) * weight for role, weight in ROLE_WEIGHTS.items()
    ) / sum(ROLE_WEIGHTS.values())
    board["Rank"] = board["Composite Score"].rank(ascending=False, method="min").astype(int)
    return board.sort_values(["Rank", "Hub Name"]).reset_index()


# Clicking a role's score shows or hides its three parts beside it.
LEADERBOARD_CSS = (
    """
<style>
.hub-board .text { text-align: left; }
.hub-board .hub { white-space: normal; min-width: 11rem; position: sticky; left: 0;
    background: #fff; }
.hub-board th.hub { background: #f7f8fa; }
.hub-board .part { display: none; background: rgba(240, 242, 246, 0.35); }
.hub-board td.score { font-weight: 600; }
.hub-board.shift-table tr th label::before { content: "\\25B8"; }
.hub-board.shift-table tr th label:has(input:checked)::before { content: "\\25BE"; }
"""
    + "\n".join(
        f".hub-board:has(.toggle-{role} input:checked) .part-{role} {{ display: table-cell; }}"
        for role in ROLE_WEIGHTS
    )
    + "\n</style>\n"
)


def leaderboard_table_html(board: pd.DataFrame) -> str:
    """HTML table of hubs, where each role's score expands to its three parts.

    A plain HTML table, because st.dataframe cannot hide columns behind an
    expand control. It works like the one in shift_table_html.
    """
    part_help = {
        "Punctuality": f"Out of {PUNCTUALITY_POINTS}: on-time shifts over present shifts",
        "Tasks": f"Out of {TASK_POINTS}: tasks completed over tasks assigned",
        "Rating": f"Out of {RATING_POINTS}: average rating over 5",
    }

    def cell(value: float, classes: str = "") -> str:
        text = "&ndash;" if pd.isna(value) else f"{value:.2f}"
        return f'<td class="{classes}">{text}</td>'

    header = (
        '<tr><th>Rank</th><th class="text hub">Hub Name</th><th class="text">City</th>'
        "<th>Composite Score</th>"
    )
    for role in ROLE_WEIGHTS:
        header += (
            f'<th class="toggle-{role}"><label title="Show or hide the punctuality, tasks '
            f'and rating points behind this score"><input type="checkbox">{role} Score'
            "</label></th>"
        )
        for part in SCORE_PARTS:
            note = part_help[part]
            if role == "MST" and part == "Rating":
                note = f"MST always gets the full {RATING_POINTS} points"
            header += f'<th class="part part-{role}" title="{note}">{role} {part}</th>'
    header += "</tr>"

    rows = []
    for _, hub in board.iterrows():
        row = (
            f'<tr><td>{hub["Rank"]}</td>'
            f'<td class="text hub">{html.escape(short_hub_name(hub["Hub Name"]))}</td>'
            f'<td class="text">{html.escape(hub["City"])}</td>'
            + cell(hub["Composite Score"], "score")
        )
        for role in ROLE_WEIGHTS:
            row += cell(hub[f"{role} Score"])
            for part in SCORE_PARTS:
                row += cell(hub[f"{role} {part}"], f"part part-{role}")
        rows.append(row + "</tr>")
    return (
        SHIFT_TABLE_CSS
        + LEADERBOARD_CSS
        + '<div class="shift-table-wrap"><table class="shift-table hub-board">'
        + header
        + "".join(rows)
        + "</table></div>"
    )


def render_hub_leaderboard(days: pd.DataFrame) -> None:
    """City and date range filters, then one row per hub ranked by Composite Score."""
    days = days.assign(City=days["City"].fillna("").astype(str).str.strip())
    selected_cities = st.multiselect(
        "City",
        options=sorted(city for city in days["City"].unique() if city),
        default=[],
        placeholder="All cities",
        help="Ranks stay those among all hubs.",
        key="leaderboard_city_filter",
    )
    selected_dates = select_person_dates(days, "leaderboard")
    if not selected_dates:
        return
    days = days[days["Date"].between(selected_dates[0], selected_dates[-1])]
    board = hub_leaderboard(days)
    if selected_cities:
        board = board[board["City"].isin(selected_cities)]
    if board.empty:
        st.info("No hubs in the selected cities have staff on these dates.")
        return
    st.caption(
        "Scores are for the selected dates, out of 100: "
        "punctuality (20), tasks (40) and rating (40). Click a score's heading to see its "
        "parts. The Composite Score covers CC, SG, HK and MST only. A dash can't be calculated and counts as 0."
    )
    st.html(leaderboard_table_html(board))


ROLE_NAMES = {
    "CC": "CC (Car Cleaner)",
    "HK": "HK (House Keeping)",
    "MST": "MST",
    "SG": "SG (Security Guard)",
}


PERSON_SCORES = ["Score", "Punctuality Points", "Task Points", "Rating Points"]


def people_performance(days: pd.DataFrame) -> pd.DataFrame:
    """One row per person per hub over one role's given days, lowest Average Rating first."""
    days = days.assign(rating_sum=days["Average Rating"] * days["Tasks Audited"])
    people = (
        days.sort_values("Date")
        .groupby(["Store ID", "Person ID"])
        .agg(
            {
                "Name": "last",
                "Hub Name": "last",
                "Vendor": "last",
                **{column: "sum" for column in PEOPLE_COUNTS},
                "rating_sum": "sum",
            }
        )
        .reset_index()
    )

    def share(part: str, whole: str) -> pd.Series:
        return 100 * people[part] / people[whole].where(people[whole] > 0)

    people["Adherence %"] = share("Adherence", "Present Shifts")
    people["OTIF %"] = share("OTIF", "Present Shifts")
    people["Tasks Completion %"] = share("Tasks Completed", "Tasks Assigned")
    # Over every rating given, so days with more audits weigh more.
    people["Average Rating"] = people["rating_sum"] / people["Tasks Audited"].where(
        people["Tasks Audited"] > 0
    )
    points = score_people(days).rename(
        columns={
            "score": "Score",
            "punctuality_points": "Punctuality Points",
            "task_points": "Task Points",
            "rating_points": "Rating Points",
        }
    )
    people = people.merge(
        points[["Store ID", "Person ID", *PERSON_SCORES]], on=["Store ID", "Person ID"]
    )
    people["Hub Name"] = people["Hub Name"].map(short_hub_name)
    return people.sort_values(["Average Rating", "Name"], na_position="last")


def render_people(hubs: pd.DataFrame) -> None:
    """Hub, date range and category filters, then every matching person's performance."""
    days = load_people()
    if days is None:
        return
    selected_hubs = st.multiselect(
        "Hub",
        options=sorted(hubs["Hub Name"]),
        default=[],
        placeholder="All hubs",
        help="Select one or more hubs. Clear the selection to show all hubs in the selected cities.",
        key="raw_hub_filter",
    )
    if selected_hubs:
        hubs = hubs[hubs["Hub Name"].isin(selected_hubs)]
    selected_dates = select_person_dates(days, "raw")
    role = st.selectbox(
        "Category",
        options=list(ROLE_NAMES),
        format_func=ROLE_NAMES.get,
        key="raw_category",
    )
    if not selected_dates:
        return
    people = people_performance(
        days[
            days["Store ID"].isin(hubs["Store ID"])
            & (days["Role"] == role)
            & days["Date"].between(selected_dates[0], selected_dates[-1])
        ]
    )
    st.subheader("People")
    if people.empty:
        st.info(f"No {role} staff at the selected hubs on these dates.")
        return
    st.caption(
        f"{len(people)} {role} staff, lowest rating first and people without a rating last. "
        "Score is out of 100: punctuality (20), tasks (40) and rating (40). None means "
        "a part can't be calculated. Click a column heading to sort by it."
    )
    percent = st.column_config.NumberColumn(format="%.1f%%")
    st.dataframe(
        people[
            [
                "Name", "Hub Name", *PERSON_SCORES, "Average Rating", "Tasks Audited",
                "Tasks Assigned",
                "Tasks Completed", "Tasks Completion %", "Scheduled Shifts", "Fulfilment",
                "Present Shifts", "Adherence", "Adherence %", "OTIF", "OTIF %", "Vendor",
                "Person ID",
            ]
        ],
        column_config={
            "Name": st.column_config.TextColumn(pinned=True),
            **{
                column: st.column_config.NumberColumn(format="%.2f")
                for column in (*PERSON_SCORES, "Average Rating")
            },
            "Fulfilment": st.column_config.NumberColumn(
                help="Shifts attended, including walk-ins"
            ),
            "Present Shifts": st.column_config.NumberColumn(
                help="Rostered shifts attended. Adherence % and OTIF % are out of these."
            ),
            "Adherence %": percent,
            "OTIF %": percent,
            "Tasks Completion %": percent,
            "Person ID": st.column_config.NumberColumn(format="%d"),
        },
        hide_index=True,
        width="stretch",
    )


(
    raw_tab,
    daily_total_tab,
    week_tab,
    month_tab,
    hub_tab,
    day_vendor_tab,
    day_tab,
    vendor_day_tab,
) = st.tabs(["Raw", "Day", "Week", "Month", "Hub", "Day x Vendor", "Hub x Day", "Hub x Vendor"])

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
                    .st-key-day_vendor_city_filter label p,
                    .st-key-day_vendor_hub_filter label p,
                    .st-key-day_vendor_start_date label p,
                    .st-key-day_vendor_end_date label p,
                    .st-key-day_city_filter label p,
                    .st-key-week_city_filter label p,
                    .st-key-month_city_filter label p,
                    .st-key-leaderboard_city_filter label p,
                    .st-key-day_hub_filter label p,
                    .st-key-week_hub_filter label p,
                    .st-key-month_hub_filter label p,
                    .st-key-raw_hub_filter label p,
                    .st-key-raw_category label p,
                    .st-key-day_start_date label p,
                    .st-key-week_start_date label p,
                    .st-key-month_start_date label p,
                    .st-key-raw_start_date label p,
                    .st-key-leaderboard_start_date label p,
                    .st-key-day_end_date label p,
                    .st-key-week_end_date label p,
                    .st-key-month_end_date label p,
                    .st-key-raw_end_date label p,
                    .st-key-leaderboard_end_date label p,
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
                    .st-key-day_vendor_start_date [data-baseweb="input"],
                    .st-key-day_vendor_end_date [data-baseweb="input"],
                    .st-key-day_start_date [data-baseweb="input"],
                    .st-key-week_start_date [data-baseweb="input"],
                    .st-key-month_start_date [data-baseweb="input"],
                    .st-key-raw_start_date [data-baseweb="input"],
                    .st-key-leaderboard_start_date [data-baseweb="input"],
                    .st-key-day_end_date [data-baseweb="input"],
                    .st-key-week_end_date [data-baseweb="input"],
                    .st-key-month_end_date [data-baseweb="input"],
                    .st-key-raw_end_date [data-baseweb="input"],
                    .st-key-leaderboard_end_date [data-baseweb="input"],
                    .st-key-l7d_start_date [data-baseweb="input"],
                    .st-key-l7d_end_date [data-baseweb="input"],
                    .st-key-vendor_day_start_date [data-baseweb="input"],
                    .st-key-vendor_day_end_date [data-baseweb="input"] {
                        border-color: #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="select"] > div,
                    .st-key-day_vendor_city_filter [data-baseweb="select"] > div,
                    .st-key-day_vendor_hub_filter [data-baseweb="select"] > div,
                    .st-key-day_city_filter [data-baseweb="select"] > div,
                    .st-key-week_city_filter [data-baseweb="select"] > div,
                    .st-key-month_city_filter [data-baseweb="select"] > div,
                    .st-key-leaderboard_city_filter [data-baseweb="select"] > div,
                    .st-key-day_hub_filter [data-baseweb="select"] > div,
                    .st-key-week_hub_filter [data-baseweb="select"] > div,
                    .st-key-month_hub_filter [data-baseweb="select"] > div,
                    .st-key-raw_hub_filter [data-baseweb="select"] > div,
                    .st-key-raw_category [data-baseweb="select"] > div,
                    .st-key-l7d_city_filter [data-baseweb="select"] > div,
                    .st-key-l7d_hub_filter [data-baseweb="select"] > div,
                    .st-key-vendor_day_city_filter [data-baseweb="select"] > div,
                    .st-key-vendor_day_hub_filter [data-baseweb="select"] > div {
                        border-color: #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-day_vendor_city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-day_vendor_hub_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-day_city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-week_city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-month_city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-leaderboard_city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-day_hub_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-week_hub_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-month_hub_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-raw_hub_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-raw_category [data-baseweb="select"]:focus-within > div,
                    .st-key-l7d_city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-l7d_hub_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-vendor_day_city_filter [data-baseweb="select"]:focus-within > div,
                    .st-key-vendor_day_hub_filter [data-baseweb="select"]:focus-within > div {
                        border-color: #1976D2 !important;
                        box-shadow: 0 0 0 1px #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="tag"],
                    .st-key-day_vendor_city_filter [data-baseweb="tag"],
                    .st-key-day_vendor_hub_filter [data-baseweb="tag"],
                    .st-key-day_city_filter [data-baseweb="tag"],
                    .st-key-week_city_filter [data-baseweb="tag"],
                    .st-key-month_city_filter [data-baseweb="tag"],
                    .st-key-leaderboard_city_filter [data-baseweb="tag"],
                    .st-key-day_hub_filter [data-baseweb="tag"],
                    .st-key-week_hub_filter [data-baseweb="tag"],
                    .st-key-month_hub_filter [data-baseweb="tag"],
                    .st-key-raw_hub_filter [data-baseweb="tag"],
                    .st-key-raw_category [data-baseweb="tag"],
                    .st-key-l7d_city_filter [data-baseweb="tag"],
                    .st-key-l7d_hub_filter [data-baseweb="tag"],
                    .st-key-vendor_day_city_filter [data-baseweb="tag"],
                    .st-key-vendor_day_hub_filter [data-baseweb="tag"] {
                        background-color: #1976D2 !important;
                    }
                    .st-key-city_filter [data-baseweb="tag"] *,
                    .st-key-day_vendor_city_filter [data-baseweb="tag"] *,
                    .st-key-day_vendor_hub_filter [data-baseweb="tag"] *,
                    .st-key-day_city_filter [data-baseweb="tag"] *,
                    .st-key-week_city_filter [data-baseweb="tag"] *,
                    .st-key-month_city_filter [data-baseweb="tag"] *,
                    .st-key-leaderboard_city_filter [data-baseweb="tag"] *,
                    .st-key-day_hub_filter [data-baseweb="tag"] *,
                    .st-key-week_hub_filter [data-baseweb="tag"] *,
                    .st-key-month_hub_filter [data-baseweb="tag"] *,
                    .st-key-raw_hub_filter [data-baseweb="tag"] *,
                    .st-key-raw_category [data-baseweb="tag"] *,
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
                    on_change=clear_dependent_filter,
                    args=("raw_hub_filter",),
                )
                visible_hubs = (
                    hubs
                    if not selected_cities
                    else hubs[hubs["City"].isin(selected_cities)]
                )
                visible_hubs = visible_hubs[["City", "Hub Name", "Store ID"]]
                render_people(visible_hubs)
                with st.expander(f"GS Hubs ({len(visible_hubs)} of {len(hubs)})"):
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
            daily_hub_ids = pd.read_csv(CSV_PATH, usecols=["Hub Name", "Store ID"], dtype=str)
            daily_shifts = (
                pd.read_csv(SHIFTS_CSV_PATH, dtype={"Store ID": str})
                if SHIFTS_CSV_PATH.exists()
                else None
            )
        except Exception as exc:
            st.error(f"Could not load attendance metrics, hubs or scheduled shifts: {exc}")
        else:
            render_daily_totals(
                daily_metrics,
                daily_city_by_hub,
                daily_shifts,
                dict(
                    zip(
                        daily_hub_ids["Hub Name"],
                        daily_hub_ids["Store ID"].fillna("").str.strip(),
                    )
                ),
            )

with day_vendor_tab:
    if not ATTENDANCE_CSV_PATH.exists():
        st.info("No AttendanceMetrics.csv yet. Run `python3 src/PullAttendance.py` to fetch it.")
    else:
        try:
            share_metrics = pd.read_csv(ATTENDANCE_CSV_PATH)
            share_city_by_hub = load_city_by_hub()
        except Exception as exc:
            st.error(f"Could not load attendance metrics or hub cities: {exc}")
        else:
            render_vendor_share(share_metrics, share_city_by_hub)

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

for attrition_kind, attrition_tab in (("Week", week_tab), ("Month", month_tab)):
    with attrition_tab:
        if not ATTRITION_CSV_PATH.exists():
            st.info("No Attrition.csv yet. Run `python3 src/PullAttrition.py` to fetch it.")
        else:
            try:
                attrition_counts = pd.read_csv(ATTRITION_CSV_PATH, dtype={"Store ID": str})
                attrition_shifts = (
                    pd.read_csv(SHIFTS_CSV_PATH, dtype={"Store ID": str})
                    if attrition_kind == "Month" and SHIFTS_CSV_PATH.exists()
                    else None
                )
            except Exception as exc:
                st.error(f"Could not load attrition or shift data: {exc}")
            else:
                render_attrition(attrition_counts, attrition_kind, attrition_shifts)

with hub_tab:
    person_days = load_people()
    if person_days is not None:
        render_hub_leaderboard(person_days)
