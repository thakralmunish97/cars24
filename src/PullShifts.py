#!/usr/bin/env python3
"""Fetch daily shift and task counts (scheduled, fulfilled, present, on time, OTIF, tasks assigned and completed, ratings) per hub and role from the ProcessFlows roster, pulling dates not already saved and re-pulling the last 28 days."""

from __future__ import annotations

import argparse
import csv
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from PullAttendance import (
    HISTORY_MONTHS,
    L7D_DAYS,
    date_runs,
    default_date_range,
)


API_URL = "https://processflows.ai/roster/api/trendline/data/"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
# ProcessFlows store type 1 is GS.
STORE_TYPE_ID = 1
# Saved metrics and the roster response field each one comes from. A field
# missing from a day's cell is read from the cell's "_raw" counts instead.
METRICS = {
    "SCHEDULED_SHIFTS": "sch_shifts",
    "FULFILLED_SHIFTS": "fulfilled",
    "PRESENT_SHIFTS": "present",
    "ON_TIME_SHIFTS": "on_time",
    "OTIF_SHIFTS": "otif",
    "TASKS_ASSIGNED": "tasks_assigned",
    "TASKS_COMPLETED": "tasks_completed",
    "RATINGS_COUNT": "ratings_count",
    # Sum of the ratings given: the cell's avg_rating times its ratings_count,
    # so averages can be combined across hubs and days weighted by count.
    "RATING_SUM": "avg_rating",
}
# Most recent dates re-pulled on every run even if already saved, because
# audits (ratings) and corrections are recorded after the day itself.
REFRESH_DAYS = 28
# Longer requests can pass the 100 seconds ProcessFlows allows (error 524).
FETCH_DAYS = 7
# Roles shown in the dashboard and their ProcessFlows role IDs, in display order.
ROLES = {"CC": 9, "MST": 23, "SG": 10, "HK": 8}
KEY_COLUMNS = ["Store ID", "Hub Name", "City", "Role", "metric"]

# Hub details by store ID: Hub Name and City.
Hubs = dict[str, dict[str, str]]
# One metric for one role: store ID -> day -> count (a float for RATING_SUM).
Counts = dict[str, dict[date, float]]
# Every saved series: (role, metric) -> counts.
Series = dict[tuple[str, str], Counts]


def number(value: float) -> float:
    """A whole number as an int, anything else rounded to 2 decimals."""
    value = round(float(value), 2)
    return int(value) if value.is_integer() else value


def empty_series() -> Series:
    return {(role, metric): {} for role in ROLES for metric in METRICS}


def fetch_shifts(
    session: requests.Session, role_id: int, start_date: date, end_date: date
) -> tuple[Hubs, dict[str, Counts]]:
    """Return every GS hub's shift counts for one role, per metric, on each date in the range."""
    # On a range's first day the API also counts tasks finished after midnight on
    # the previous night's shifts, so ask for one more day before and ignore it.
    params = {
        "start_date": (start_date - timedelta(days=1)).isoformat(),
        "end_date": end_date.isoformat(),
        "store_type_ids": STORE_TYPE_ID,
        "role_ids": role_id,
        "dimensions": "hub",
    }
    response = session.get(API_URL, params=params, timeout=180)
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError(
            f"Roster API returned non-JSON data for {start_date} to {end_date}. "
            "The PROCESSFLOWS_COOKIE in .env may have expired."
        ) from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        raise RuntimeError(f"Unexpected roster response for {start_date} to {end_date}.")

    hubs: Hubs = {}
    counts: dict[str, Counts] = {metric: {} for metric in METRICS}
    for group in groups:
        if not isinstance(group, dict) or group.get("type") != "hub":
            continue
        store_id = str(group.get("hub_id") or "").strip()
        if not store_id:
            continue
        hubs[store_id] = {
            "Hub Name": " ".join(str(group.get("hub_name") or "").split()),
            "City": str(group.get("city") or "").strip(),
        }
        for column, cell in (group.get("cells") or {}).items():
            try:
                day = date.fromisoformat(column)
            except ValueError:
                continue
            if not start_date <= day <= end_date or not isinstance(cell, dict):
                continue
            raw = cell.get("_raw") if isinstance(cell.get("_raw"), dict) else {}
            for metric, field in METRICS.items():
                value = cell.get(field, raw.get(field))
                if metric == "RATING_SUM":
                    rated = raw.get("ratings_count", cell.get("ratings_count"))
                    value = (
                        round(value * rated, 2)
                        if isinstance(value, (int, float)) and isinstance(rated, (int, float))
                        else 0
                    )
                if isinstance(value, (int, float)):
                    counts[metric].setdefault(store_id, {})[day] = number(value)
    return hubs, counts


def load_saved(path: Path) -> tuple[Hubs, Series, dict[str, set[date]]]:
    """Read the saved CSV: hub details, every series, and per role the dates covered.

    A date counts as covered for a role when every metric of that role has a
    value for it in some hub; dates not pulled yet are left blank for every hub.
    """
    hubs: Hubs = {}
    series = empty_series()
    filled: dict[tuple[str, str], set[date]] = {key: set() for key in series}
    covered: dict[str, set[date]] = {role: set() for role in ROLES}
    if not path.exists():
        return hubs, series, covered

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not set(KEY_COLUMNS).issubset(reader.fieldnames or []):
            print(f"{path} has an unexpected layout; ignoring it and pulling everything.")
            return {}, empty_series(), {role: set() for role in ROLES}
        date_columns: dict[str, date] = {}
        for column in reader.fieldnames or []:
            try:
                date_columns[column] = date.fromisoformat(column)
            except ValueError:
                continue
        for row in reader:
            store_id = (row.get("Store ID") or "").strip()
            key = ((row.get("Role") or "").strip(), (row.get("metric") or "").strip())
            if not store_id or key not in series:
                continue
            hubs[store_id] = {
                "Hub Name": (row.get("Hub Name") or "").strip(),
                "City": (row.get("City") or "").strip(),
            }
            days = series[key].setdefault(store_id, {})
            for column, day in date_columns.items():
                value = (row.get(column) or "").strip()
                if not value:
                    continue
                try:
                    days[day] = number(value)
                except ValueError:
                    continue
                filled[key].add(day)
    for role in ROLES:
        covered[role] = set.intersection(*(filled[(role, metric)] for metric in METRICS))
    return hubs, series, covered


def save(
    hubs: Hubs,
    series: Series,
    covered: dict[str, set[date]],
    start_date: date,
    end_date: date,
    output_path: Path,
) -> None:
    """Write one row per hub, role and metric: details, L7D average, then daily counts.

    Every hub gets a row for every role and metric. A hub missing from a
    pulled date had no such shifts and gets 0; dates not pulled yet are left
    blank so the next run pulls them.
    """
    days = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    l7d_days = days[-L7D_DAYS:]
    columns = [*KEY_COLUMNS, "L7D", *(day.isoformat() for day in days)]
    ordered = sorted(hubs, key=lambda store_id: hubs[store_id]["Hub Name"].casefold())

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            newline="",
            encoding="utf-8-sig",
            dir=output_path.parent,
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
            writer.writeheader()
            for store_id in ordered:
                for role in ROLES:
                    role_covered = covered[role]
                    for metric in METRICS:
                        hub_counts = series[(role, metric)].get(store_id, {})
                        row: dict[str, object] = {
                            "Store ID": store_id,
                            "Hub Name": hubs[store_id]["Hub Name"],
                            "City": hubs[store_id]["City"],
                            "Role": role,
                            "metric": metric,
                            "L7D": round(
                                sum(hub_counts.get(day, 0) for day in l7d_days)
                                / max(len(l7d_days), 1),
                                1,
                            ),
                        }
                        row.update(
                            {
                                day.isoformat(): hub_counts.get(day, 0)
                                if day in role_covered
                                else ""
                                for day in days
                            }
                        )
                        writer.writerow(row)
        temporary_path.replace(output_path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def main() -> None:
    load_dotenv(PROJECT_ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    default_start, default_end = default_date_range()
    parser.add_argument(
        "--start-date",
        type=date.fromisoformat,
        default=default_start,
        help=f"First date to keep (default: {HISTORY_MONTHS} months before --end-date).",
    )
    parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=default_end,
        help="Last date to keep (default: yesterday in India time).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DATA_DIR / "ScheduledShifts.csv",
        help="Output CSV path (default: data/ScheduledShifts.csv).",
    )
    parser.add_argument(
        "--refresh-days",
        type=int,
        default=REFRESH_DAYS,
        help="Also re-pull this many most recent dates even if already saved "
        f"(default: {REFRESH_DAYS}; 0 pulls only missing dates).",
    )
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help="Ignore the saved CSV and pull every date in the range again.",
    )
    args = parser.parse_args()

    if args.start_date > args.end_date:
        parser.error("--start-date must be on or before --end-date")
    if args.refresh_days < 0:
        parser.error("--refresh-days must not be negative")

    if args.full_refresh:
        hubs: Hubs = {}
        series = empty_series()
        covered: dict[str, set[date]] = {role: set() for role in ROLES}
    else:
        hubs, series, covered = load_saved(args.output)

    window = {
        args.start_date + timedelta(days=offset)
        for offset in range((args.end_date - args.start_date).days + 1)
    }
    refresh = set(sorted(window)[-args.refresh_days :]) if args.refresh_days else set()
    needed: dict[str, set[date]] = {}
    for role in ROLES:
        covered[role] &= window
        needed[role] = (window - covered[role]) | refresh

    def write() -> None:
        save(hubs, series, covered, args.start_date, args.end_date, args.output)

    if any(needed.values()):
        cookie = os.environ.get("PROCESSFLOWS_COOKIE", "").strip()
        if not cookie:
            raise RuntimeError("Set PROCESSFLOWS_COOKIE in .env or the environment.")
        with requests.Session() as session:
            session.headers.update({"Accept": "application/json", "Cookie": cookie})
            retries = Retry(
                total=4,
                backoff_factor=5,
                status_forcelist=(429, 500, 502, 503, 504, 524),
                allowed_methods=("GET",),
            )
            session.mount("https://", HTTPAdapter(max_retries=retries))
            for role, role_id in ROLES.items():
                if not needed[role]:
                    print(f"{role}: up to date")
                    continue
                runs = date_runs(needed[role], FETCH_DAYS)
                for index, (run_start, run_end) in enumerate(runs, start=1):
                    try:
                        fresh_hubs, fresh_counts = fetch_shifts(
                            session, role_id, run_start, run_end
                        )
                    except Exception:
                        write()
                        print(
                            f"Stopped at {role}, {run_start} to {run_end}. Progress so "
                            f"far is saved to {args.output}; run the script again to "
                            "continue."
                        )
                        raise
                    hubs.update(fresh_hubs)
                    run_days = [
                        run_start + timedelta(days=offset)
                        for offset in range((run_end - run_start).days + 1)
                    ]
                    for metric in METRICS:
                        counts = series[(role, metric)]
                        # Replace whole dates, so hubs no longer scheduled drop to 0.
                        for hub_counts in counts.values():
                            for day in run_days:
                                hub_counts.pop(day, None)
                        for store_id, days in fresh_counts[metric].items():
                            counts.setdefault(store_id, {}).update(days)
                    covered[role].update(run_days)
                    write()
                    print(
                        f"{role}: pulled {run_start} to {run_end} "
                        f"({index}/{len(runs)} requests)"
                    )
    else:
        print("Every role has every date in the range saved; nothing to pull.")

    write()
    print(
        f"Saved shift counts for {len(hubs)} hubs and roles "
        f"{', '.join(ROLES)}, {args.start_date} through {args.end_date}, "
        f"to {args.output.resolve()}"
    )


if __name__ == "__main__":
    main()
