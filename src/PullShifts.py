#!/usr/bin/env python3
"""Fetch daily scheduled shifts per hub from the ProcessFlows roster, pulling only dates not already saved."""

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
    FETCH_CHUNK_DAYS,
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
METRIC = "SCHEDULED_SHIFTS"
KEY_COLUMNS = ["Store ID", "Hub Name", "City", "metric"]

# Hub details by store ID: Hub Name and City.
Hubs = dict[str, dict[str, str]]
# Scheduled shifts: store ID -> day -> count.
Shifts = dict[str, dict[date, int]]


def fetch_shifts(
    session: requests.Session, start_date: date, end_date: date
) -> tuple[Hubs, Shifts]:
    """Return every GS hub's scheduled shifts for each date in the range."""
    params = {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "store_type_ids": STORE_TYPE_ID,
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
    shifts: Shifts = {}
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
        days = shifts.setdefault(store_id, {})
        for column, cell in (group.get("cells") or {}).items():
            try:
                day = date.fromisoformat(column)
            except ValueError:
                continue
            value = cell.get("sch_shifts") if isinstance(cell, dict) else None
            if start_date <= day <= end_date and isinstance(value, (int, float)):
                days[day] = int(value)
    return hubs, shifts


def load_saved(path: Path) -> tuple[Hubs, Shifts, set[date]]:
    """Read the saved CSV: hub details, shift counts and the dates it covers.

    A date counts as covered when any hub has a value for it; dates not pulled
    yet are left blank for every hub.
    """
    hubs: Hubs = {}
    shifts: Shifts = {}
    covered: set[date] = set()
    if not path.exists():
        return hubs, shifts, covered

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not set(KEY_COLUMNS).issubset(reader.fieldnames or []):
            print(f"{path} has an unexpected layout; ignoring it and pulling everything.")
            return {}, {}, set()
        date_columns: dict[str, date] = {}
        for column in reader.fieldnames or []:
            try:
                date_columns[column] = date.fromisoformat(column)
            except ValueError:
                continue
        for row in reader:
            store_id = (row.get("Store ID") or "").strip()
            if not store_id or row.get("metric") != METRIC:
                continue
            hubs[store_id] = {
                "Hub Name": (row.get("Hub Name") or "").strip(),
                "City": (row.get("City") or "").strip(),
            }
            days = shifts.setdefault(store_id, {})
            for column, day in date_columns.items():
                value = (row.get(column) or "").strip()
                if not value:
                    continue
                try:
                    days[day] = int(float(value))
                except ValueError:
                    continue
                covered.add(day)
    return hubs, shifts, covered


def save(
    hubs: Hubs,
    shifts: Shifts,
    covered: set[date],
    start_date: date,
    end_date: date,
    output_path: Path,
) -> None:
    """Write one row per hub: details, L7D average, then daily scheduled shifts.

    A hub missing from a pulled date had no shifts scheduled and gets 0; dates
    not pulled yet are left blank so the next run pulls them.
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
                hub_shifts = shifts.get(store_id, {})
                row: dict[str, object] = {
                    "Store ID": store_id,
                    "Hub Name": hubs[store_id]["Hub Name"],
                    "City": hubs[store_id]["City"],
                    "metric": METRIC,
                    "L7D": round(
                        sum(hub_shifts.get(day, 0) for day in l7d_days)
                        / max(len(l7d_days), 1),
                        1,
                    ),
                }
                row.update(
                    {
                        day.isoformat(): hub_shifts.get(day, 0) if day in covered else ""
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
        default=0,
        help="Also re-pull this many most recent dates even if already saved "
        "(default: 0).",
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
        shifts: Shifts = {}
        covered: set[date] = set()
    else:
        hubs, shifts, covered = load_saved(args.output)

    window = {
        args.start_date + timedelta(days=offset)
        for offset in range((args.end_date - args.start_date).days + 1)
    }
    covered &= window
    refresh = set(sorted(window)[-args.refresh_days :]) if args.refresh_days else set()
    needed = (window - covered) | refresh

    def write() -> None:
        save(hubs, shifts, covered, args.start_date, args.end_date, args.output)

    if needed:
        cookie = os.environ.get("PROCESSFLOWS_COOKIE", "").strip()
        if not cookie:
            raise RuntimeError("Set PROCESSFLOWS_COOKIE in .env or the environment.")
        with requests.Session() as session:
            session.headers.update({"Accept": "application/json", "Cookie": cookie})
            retries = Retry(
                total=4,
                backoff_factor=5,
                status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods=("GET",),
            )
            session.mount("https://", HTTPAdapter(max_retries=retries))
            runs = date_runs(needed, FETCH_CHUNK_DAYS)
            for index, (run_start, run_end) in enumerate(runs, start=1):
                try:
                    fresh_hubs, fresh_shifts = fetch_shifts(session, run_start, run_end)
                except Exception:
                    write()
                    print(
                        f"Stopped at {run_start} to {run_end}. Progress so far is "
                        f"saved to {args.output}; run the script again to continue."
                    )
                    raise
                hubs.update(fresh_hubs)
                day = run_start
                while day <= run_end:
                    # Replace the whole date, so hubs no longer scheduled drop to 0.
                    for hub_shifts in shifts.values():
                        hub_shifts.pop(day, None)
                    covered.add(day)
                    day += timedelta(days=1)
                for store_id, days in fresh_shifts.items():
                    shifts.setdefault(store_id, {}).update(days)
                write()
                print(f"Pulled {run_start} to {run_end} ({index}/{len(runs)} requests)")
    else:
        print("Every date in the range is already saved; nothing to pull.")

    write()
    print(
        f"Saved scheduled shifts for {len(hubs)} hubs, "
        f"{args.start_date} through {args.end_date}, to {args.output.resolve()}"
    )


if __name__ == "__main__":
    main()
