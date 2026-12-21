#!/usr/bin/env python3
"""Fetch every person's daily shift and task counts at each GS hub from the ProcessFlows roster, pulling dates not already saved and re-pulling the last 28 days."""

from __future__ import annotations

import argparse
import csv
import os
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from PullAttendance import HISTORY_MONTHS, date_runs, default_date_range
from PullShifts import API_URL, DATA_DIR, PROJECT_ROOT, REFRESH_DAYS, ROLES, STORE_TYPE_ID


# Saved counts and the roster response field each one comes from. A field
# missing from a day's cell is read from the cell's "_raw" counts instead.
COUNTS = {
    "Scheduled Shifts": "sch_shifts",
    "Fulfilment": "fulfilled",
    # Rostered shifts attended (no walk-ins): what Adherence % and OTIF % divide by.
    "Present Shifts": "present",
    "Adherence": "on_time",
    "OTIF": "otif",
    "Tasks Assigned": "tasks_assigned",
    "Tasks Completed": "tasks_completed",
    # Audited tasks: how many ratings the Average Rating is over.
    "Tasks Audited": "ratings_count",
}
# Saved percentages: (count, count it is divided by). Blank when dividing by 0.
PERCENTAGES = {
    "Adherence %": ("Adherence", "Present Shifts"),
    "OTIF %": ("OTIF", "Present Shifts"),
    "Tasks Completion %": ("Tasks Completed", "Tasks Assigned"),
}
DETAILS = ["Hub Name", "City", "Name", "Vendor"]
COLUMNS = [
    "Date",
    "Store ID",
    "Hub Name",
    "City",
    "Role",
    "Person ID",
    "Name",
    "Vendor",
    "Scheduled Shifts",
    "Fulfilment",
    "Present Shifts",
    "Adherence",
    "Adherence %",
    "OTIF",
    "OTIF %",
    "Tasks Assigned",
    "Tasks Completed",
    "Tasks Completion %",
    "Average Rating",
    "Tasks Audited",
]
# People make responses large, so each request covers few days.
FETCH_DAYS = 7
FETCH_WORKERS = 4
FETCH_ATTEMPTS = 3

# (role, day) -> (store ID, person ID) -> details and counts.
Rows = dict[tuple[str, date], dict[tuple[str, str], dict[str, object]]]


def clean(value: object) -> str:
    return " ".join(str(value or "").split())


def cell_counts(cell: dict) -> dict[str, int | None]:
    """A day's counts, with None for those the API left out.

    Some double-shift days of a person come without their "_raw" counts.
    """
    raw = cell.get("_raw")
    return {
        column: int(cell.get(field, (raw or {}).get(field)) or 0)
        if field in cell or raw is not None
        else None
        for column, field in COUNTS.items()
    }


def fill_missing_counts(
    people: list[dict[str, object]], hub_counts: dict[str, int | None], label: str
) -> None:
    """Work out counts the API left out, and check the people add up to the hub.

    If one person at the hub lacks a count, it is the hub's count less everyone
    else's. If several do, how it splits is unknown and it stays None.
    """
    for column, hub_count in hub_counts.items():
        missing = [person for person in people if person[column] is None]
        rest = (hub_count or 0) - sum(person[column] or 0 for person in people)
        if len(missing) == 1 and rest >= 0:
            missing[0][column] = rest
        elif rest < 0 or (rest and not missing):
            raise RuntimeError(
                f"{column} of the people at {label} does not add up to the hub's "
                f"{hub_count} (difference {rest})."
            )


def fetch_people(cookie: str, role: str, start_date: date, end_date: date) -> Rows:
    """Return one role's people at every GS hub on each date in the range.

    People with nothing scheduled, attended or assigned on a day are left out.
    Raises if the people at a hub do not add up to the hub's own counts.
    """
    # On a range's first day the API also counts tasks finished after midnight on
    # the previous night's shifts, so ask for one more day before and ignore it.
    params = {
        "start_date": (start_date - timedelta(days=1)).isoformat(),
        "end_date": end_date.isoformat(),
        "store_type_ids": STORE_TYPE_ID,
        "role_ids": ROLES[role],
        "dimensions": "hub,person",
    }
    with requests.Session() as session:
        session.headers.update({"Accept": "application/json", "Cookie": cookie})
        retries = Retry(
            total=4,
            backoff_factor=5,
            status_forcelist=(429, 500, 502, 503, 504, 524),
            allowed_methods=("GET",),
        )
        session.mount("https://", HTTPAdapter(max_retries=retries))
        # The adapter does not retry a connection lost partway through a response.
        for attempt in range(1, FETCH_ATTEMPTS + 1):
            try:
                response = session.get(API_URL, params=params, timeout=180)
                break
            except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError):
                if attempt == FETCH_ATTEMPTS:
                    raise
                time.sleep(5 * attempt)
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError(
            f"Roster API returned non-JSON data for {role}, {start_date} to {end_date}. "
            "The PROCESSFLOWS_COOKIE in .env may have expired."
        ) from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        raise RuntimeError(f"Unexpected roster response for {role}, {start_date} to {end_date}.")

    days = {
        (start_date + timedelta(days=offset)).isoformat(): start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    }
    rows: Rows = {(role, day): {} for day in days.values()}
    for hub in groups:
        if hub.get("type") != "hub" or not hub.get("hub_id"):
            continue
        store_id = str(hub["hub_id"])
        people: dict[str, list[dict[str, object]]] = {column: [] for column in days}
        for person in hub.get("children") or []:
            # On person rows the API puts the person's ID and name in the hub fields.
            for column, cell in (person.get("cells") or {}).items():
                if column not in days:
                    continue
                people[column].append(
                    {
                        "Person ID": str(person.get("hub_id") or ""),
                        "Hub Name": clean(hub.get("hub_name")),
                        "City": clean(hub.get("city")),
                        "Name": clean(person.get("hub_name")),
                        "Vendor": clean(person.get("vendor_name"))
                        or clean(person.get("source_label")),
                        **cell_counts(cell),
                        "Average Rating": cell.get("avg_rating"),
                    }
                )
        for column, day in days.items():
            label = f"{clean(hub.get('hub_name'))} ({role}, {column})"
            hub_cell = (hub.get("cells") or {}).get(column) or {"_raw": {}}
            fill_missing_counts(people[column], cell_counts(hub_cell), label)
            for person in people[column]:
                person_id = person.pop("Person ID")
                if any(person[count] is None for count in COUNTS):
                    print(f"Left blank: counts not given for {person['Name']} at {label}")
                elif not any(person[count] for count in COUNTS):
                    continue
                rows[(role, day)][(store_id, person_id)] = person
    return rows


def load_saved(folder: Path) -> Rows:
    """Read every saved monthly CSV."""
    rows: Rows = {}
    for path in sorted(folder.glob("????-??.csv")):
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != COLUMNS:
                print(f"{path} has an unexpected layout; ignoring it and pulling its dates.")
                continue
            for row in reader:
                key = (row["Role"], date.fromisoformat(row["Date"]))
                rows.setdefault(key, {})[(row["Store ID"], row["Person ID"])] = {
                    **{column: row[column] for column in DETAILS},
                    **{column: int(row[column]) if row[column] else None for column in COUNTS},
                    "Average Rating": float(row["Average Rating"])
                    if row["Average Rating"]
                    else None,
                }
    return rows


def save_month(folder: Path, month: str, rows: Rows) -> None:
    """Write one month's CSV: a row per date, hub, role and person."""
    records = []
    for (role, day), people in rows.items():
        if f"{day:%Y-%m}" != month:
            continue
        for (store_id, person_id), person in people.items():
            record = {
                "Date": day.isoformat(),
                "Store ID": store_id,
                "Role": role,
                "Person ID": person_id,
                **person,
            }
            for column, (part, whole) in PERCENTAGES.items():
                record[column] = (
                    round(100 * person[part] / person[whole], 2)
                    if person[whole] and person[part] is not None
                    else ""
                )
            records.append(record)
    if not records:
        return
    role_order = list(ROLES)
    records.sort(
        key=lambda record: (
            record["Date"],
            int(record["Store ID"]),
            role_order.index(record["Role"]),
            int(record["Person ID"] or 0),
        )
    )

    folder.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", newline="", encoding="utf-8-sig", dir=folder, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
        temporary_path.chmod(0o644)
        temporary_path.replace(folder / f"{month}.csv")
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
        help=f"First date to pull (default: {HISTORY_MONTHS} months before yesterday).",
    )
    parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=default_end,
        help="Last date to pull (default: yesterday in India time).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DATA_DIR / "HubPeople",
        help="Folder for the monthly CSVs (default: data/HubPeople).",
    )
    parser.add_argument(
        "--refresh-days",
        type=int,
        default=REFRESH_DAYS,
        help="Also re-pull this many most recent dates even if already saved "
        f"(default: {REFRESH_DAYS}; 0 pulls only missing dates).",
    )
    args = parser.parse_args()
    if args.start_date > args.end_date:
        parser.error("--start-date must be on or before --end-date")
    if args.refresh_days < 0:
        parser.error("--refresh-days must not be negative")

    window = [
        args.start_date + timedelta(days=offset)
        for offset in range((args.end_date - args.start_date).days + 1)
    ]
    refresh = set(window[-args.refresh_days :]) if args.refresh_days else set()
    rows = load_saved(args.output)
    # Newest dates first, so a run that stops early still leaves recent data.
    requests_needed = sorted(
        (
            (role, start, end)
            for role in ROLES
            for start, end in date_runs(
                {day for day in window if day in refresh or not rows.get((role, day))},
                FETCH_DAYS,
            )
        ),
        key=lambda request: request[1],
        reverse=True,
    )
    if not requests_needed:
        print("Every role has every date in the range saved; nothing to pull.")
        return
    cookie = os.environ.get("PROCESSFLOWS_COOKIE", "").strip()
    if not cookie:
        raise RuntimeError("Set PROCESSFLOWS_COOKIE in .env or the environment.")

    # A month is written once its last request is in, or when the run stops.
    waiting: dict[str, int] = defaultdict(int)
    for _, start, end in requests_needed:
        for month in {f"{start:%Y-%m}", f"{end:%Y-%m}"}:
            waiting[month] += 1
    pool = ThreadPoolExecutor(max_workers=FETCH_WORKERS)
    try:
        futures = {
            pool.submit(fetch_people, cookie, *request): request for request in requests_needed
        }
        for index, future in enumerate(as_completed(futures), start=1):
            role, start, end = futures[future]
            # Replaces whole dates, so people no longer on them are dropped.
            rows.update(future.result())
            print(f"{role}: pulled {start} to {end} ({index}/{len(futures)} requests)", flush=True)
            for month in {f"{start:%Y-%m}", f"{end:%Y-%m}"}:
                waiting[month] -= 1
                if not waiting[month]:
                    save_month(args.output, month, rows)
                    del waiting[month]
    except BaseException:
        pool.shutdown(wait=False, cancel_futures=True)
        for month in waiting:
            save_month(args.output, month, rows)
        print(f"Stopped early. Progress is saved to {args.output}; run the script again to continue.")
        raise
    pool.shutdown()

    saved = [person for key, people in rows.items() if key[1] in set(window) for person in people]
    print(
        f"Saved {len(saved):,} person-days for {len({person for _, person in saved}):,} people, "
        f"{args.start_date} through {args.end_date}, to {args.output.resolve()}"
    )


if __name__ == "__main__":
    main()
