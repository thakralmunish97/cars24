#!/usr/bin/env python3
"""Count joiners, exits and active staff per hub and role, by month and by week, from ProcessFlows attendance records.

ProcessFlows has no joining or exit dates, so both are worked out from shifts:
someone has left when they have no shift at any hub for EXIT_GAP_DAYS days in a
row, and their exit date is their last shift. Every run recalculates everything.

Counts go to data/Attrition.csv. The people behind them, with names and emails,
go to data/AttritionPeople.csv.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import tempfile
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from PullAttendance import (
    API_URL,
    DATA_DIR,
    PAGE_SIZE,
    PROJECT_ROOT,
    attendance_day,
    default_date_range,
    subtract_months,
)

# Days in a row without a shift after which someone counts as having left.
EXIT_GAP_DAYS = 10
# A new joiner dropped off if their exit date is one of their first N days,
# counting their first shift as day 1.
DROP_OFF_DAYS = {"Left Within 10 Days": 10, "Left Within 30 Days": 30}
# Months shown, including the current one.
REPORT_MONTHS = 6
# Attendance read before the first month shown, to tell rejoiners from new joiners.
LOOKBACK_MONTHS = 6
# Attendance role -> dashboard role.
ROLES = {"car cleaner": "CC", "mst": "MST", "security guard": "SG", "house keeping": "HK"}
WORKED_STATUSES = {"present", "regularized", "half_day"}
# A new account with the same name, role and hub that starts this close to
# another account's last shift is the same person, usually after a vendor change.
RELINK_OVERLAP_DAYS = 3
FETCH_DAYS = 4
FETCH_WORKERS = 5
COLUMNS = [
    "Store ID",
    "Hub Name",
    "City",
    "Role",
    "Period",
    "Start",
    "End",
    "Active at Start",
    "Active at End",
    "Left",
    "New Joiners",
    *DROP_OFF_DAYS,
    "Data Through",
]
PEOPLE_COLUMNS = [
    "Name",
    "Email",
    "Role",
    "Vendor",
    "First Hub",
    "Last Hub",
    "First Shift",
    "Last Shift",
    "Exit Date",
    "Joined As",
]


@dataclass
class Person:
    name: str
    role: str
    email: str = ""
    vendor: str = ""
    # Day worked -> hub name.
    hubs: dict[date, str] = field(default_factory=dict)


@dataclass
class Stint:
    """One unbroken spell of work; left is False while it may still continue."""

    first: date
    last: date
    left: bool


def clean(text: object) -> str:
    return " ".join(str(text or "").split()).casefold()


def name_key(name: str) -> str:
    """Name with word order, repeated words and punctuation ignored."""
    return " ".join(sorted(set(re.sub(r"[^\w\s]", " ", name).split())))


def fetch_records(session: requests.Session, start: date, end: date) -> list[dict]:
    """Every attendance record at every store in the range."""
    records: dict[object, dict] = {}
    page = 1
    while True:
        response = session.get(
            API_URL,
            params={
                "page": page,
                "page_size": PAGE_SIZE,
                "sort_by": "-clock_in_time",
                "store_id": "",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
            },
            timeout=120,
        )
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError(
                f"Attendance API returned non-JSON data for {start} to {end}. "
                "The PROCESSFLOWS_COOKIE in .env may have expired."
            ) from exc
        page_records = payload.get("records") if isinstance(payload, dict) else None
        total = payload.get("total") if isinstance(payload, dict) else None
        if not isinstance(page_records, list) or not isinstance(total, int):
            raise RuntimeError(f"Unexpected attendance response for {start} to {end}.")
        records.update((record.get("id"), record) for record in page_records)
        if not page_records or len(records) >= total:
            break
        page += 1
    # Missing records would look like people leaving, so do not carry on.
    if len(records) < total:
        raise RuntimeError(
            f"Got {len(records)} of {total} attendance records for {start} to {end}."
        )
    return list(records.values())


def fetch_people(session: requests.Session, start: date, end: date) -> list[Person]:
    """One Person per account, with every day worked and where."""
    chunks = []
    chunk_start = start
    while chunk_start <= end:
        chunk_end = min(chunk_start + timedelta(days=FETCH_DAYS - 1), end)
        chunks.append((chunk_start, chunk_end))
        chunk_start = chunk_end + timedelta(days=1)

    accounts: dict[str, Person] = {}
    with ThreadPoolExecutor(FETCH_WORKERS) as executor:
        batches = executor.map(lambda chunk: fetch_records(session, *chunk), chunks)
        for index, records in enumerate(batches, start=1):
            for record in records:
                role = ROLES.get(clean(record.get("employee_role")))
                email = clean(record.get("employee_email"))
                day = attendance_day(record)
                if (
                    not role
                    or not email
                    or day is None
                    or not start <= day <= end
                    or clean(record.get("attendance_status")) not in WORKED_STATUSES
                ):
                    continue
                person = accounts.setdefault(
                    email,
                    Person(
                        clean(record.get("employee_name")),
                        role,
                        email,
                        " ".join(str(record.get("vendor_name") or "").split()),
                    ),
                )
                person.hubs[day] = clean(record.get("store_name"))
            if index % 20 == 0 or index == len(chunks):
                print(f"Read attendance through {chunks[index - 1][1]} ({index}/{len(chunks)})")
    return list(accounts.values())


def link_accounts(accounts: list[Person]) -> tuple[list[Person], int]:
    """Join accounts that are the same person; return the people and the links made."""
    people: list[Person] = []
    links = 0
    by_name: dict[tuple[str, str], list[Person]] = defaultdict(list)
    for account in sorted(accounts, key=lambda account: min(account.hubs)):
        first = min(account.hubs)
        candidates = by_name[(name_key(account.name), account.role)]
        matches = []
        for person in candidates:
            last = max(person.hubs)
            gap = (first - last).days
            if (
                -RELINK_OVERLAP_DAYS <= gap <= EXIT_GAP_DAYS
                and first > min(person.hubs)
                and person.hubs[last] == account.hubs[first]
            ):
                matches.append((abs(gap), len(matches), person))
        if matches:
            person = min(matches)[2]
            person.hubs.update(account.hubs)
            # Show the latest account's details, keeping every email.
            person.email = f"{person.email}; {account.email}"
            person.vendor = account.vendor
            links += 1
        else:
            candidates.append(account)
            people.append(account)
    return people, links


def stints(days: list[date], data_end: date) -> list[Stint]:
    """Split sorted days worked wherever EXIT_GAP_DAYS or more pass without a shift."""
    found = [Stint(days[0], days[0], True)]
    for day in days[1:]:
        if (day - found[-1].last).days > EXIT_GAP_DAYS:
            found.append(Stint(day, day, True))
        else:
            found[-1].last = day
    found[-1].left = (data_end - found[-1].last).days >= EXIT_GAP_DAYS
    return found


def periods(first_month: date, data_end: date) -> list[tuple[str, date, date]]:
    """Every month and every Monday-to-Sunday week that has data from first_month on."""
    result = []
    start = first_month
    while start <= data_end:
        following = (start + timedelta(days=32)).replace(day=1)
        result.append(("Month", start, following - timedelta(days=1)))
        start = following
    start = first_month + timedelta(days=-first_month.weekday() % 7)
    while start <= data_end:
        result.append(("Week", start, start + timedelta(days=6)))
        start += timedelta(days=7)
    return result


def count(
    people: list[Person], all_periods: list[tuple[str, date, date]], data_end: date
) -> dict[tuple[str, str, date, str], dict[str, int]]:
    """Counts by (hub, role, period start, period type).

    Someone is counted at the hub of their latest shift: active staff at their
    hub on that date, exits at their last hub and new joiners at their first.
    """
    counts: dict[tuple[str, str, date, str], dict[str, int]] = defaultdict(
        lambda: defaultdict(int)
    )
    for person in people:
        days = sorted(person.hubs)
        spells = stints(days, data_end)

        def hub_if_active(day: date) -> str | None:
            """Hub at the end of the day, or None if not employed then."""
            for spell in spells:
                if spell.first <= day and (day < spell.last or not spell.left):
                    return person.hubs[days[bisect_right(days, day) - 1]]
            return None

        joined = spells[0]
        for kind, start, end in all_periods:
            for column, day in (
                ("Active at Start", start - timedelta(days=1)),
                ("Active at End", end),
            ):
                hub = hub_if_active(day)
                if hub is not None:
                    counts[(hub, person.role, start, kind)][column] += 1
            for spell in spells:
                if spell.left and start <= spell.last <= end:
                    counts[(person.hubs[spell.last], person.role, start, kind)]["Left"] += 1
            if start <= joined.first <= end:
                bucket = counts[(person.hubs[joined.first], person.role, start, kind)]
                bucket["New Joiners"] += 1
                for column, limit in DROP_OFF_DAYS.items():
                    if joined.left and (joined.last - joined.first).days < limit:
                        bucket[column] += 1
    return counts


def read_hub_details(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        hubs = [row for row in csv.DictReader(handle) if clean(row.get("Hub Name"))]
    if not hubs:
        raise RuntimeError(f"No hubs were found in {path}.")
    return hubs


def people_rows(
    people: list[Person], hub_names: dict[str, str], first_month: date, data_end: date
) -> list[dict[str, object]]:
    """One row per spell of work that overlaps the report and touches a GS hub."""
    rows: list[dict[str, object]] = []
    for person in people:
        for index, spell in enumerate(stints(sorted(person.hubs), data_end)):
            first_hub, last_hub = person.hubs[spell.first], person.hubs[spell.last]
            if (spell.left and spell.last < first_month) or not (
                first_hub in hub_names or last_hub in hub_names
            ):
                continue
            rows.append(
                {
                    "Name": person.name.title(),
                    "Email": person.email,
                    "Role": person.role,
                    "Vendor": person.vendor,
                    "First Hub": hub_names.get(first_hub, first_hub.title()),
                    "Last Hub": hub_names.get(last_hub, last_hub.title()),
                    "First Shift": spell.first.isoformat(),
                    "Last Shift": spell.last.isoformat(),
                    "Exit Date": spell.last.isoformat() if spell.left else "",
                    "Joined As": "Rejoiner" if index else "New joiner",
                }
            )
    return sorted(rows, key=lambda row: (row["Last Shift"], row["Name"]), reverse=True)


def save(rows: list[dict[str, object]], path: Path, columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", newline="", encoding="utf-8-sig", dir=path.parent, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        temporary_path.replace(path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def main() -> None:
    load_dotenv(PROJECT_ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=default_date_range()[1],
        help="Last date of attendance to use (default: yesterday in India time).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DATA_DIR / "Attrition.csv",
        help="Output CSV path (default: data/Attrition.csv).",
    )
    parser.add_argument(
        "--people-output",
        type=Path,
        default=DATA_DIR / "AttritionPeople.csv",
        help="Per-person CSV with names and emails (default: data/AttritionPeople.csv).",
    )
    args = parser.parse_args()

    hubs = read_hub_details(DATA_DIR / "GSHubs.csv")
    first_month = subtract_months(args.end_date.replace(day=1), REPORT_MONTHS - 1)
    history_start = subtract_months(first_month, LOOKBACK_MONTHS)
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
        session.mount(
            "https://", HTTPAdapter(max_retries=retries, pool_maxsize=FETCH_WORKERS)
        )
        accounts = fetch_people(session, history_start, args.end_date)
    if not accounts:
        raise RuntimeError("No attendance records were found.")

    people, links = link_accounts(accounts)
    print(f"{len(accounts)} accounts, {links} linked to an earlier account of the same person")
    all_periods = periods(first_month, args.end_date)
    counts = count(people, all_periods, args.end_date)
    rows: list[dict[str, object]] = []
    for hub in sorted(hubs, key=lambda hub: clean(hub["Hub Name"])):
        for role in ROLES.values():
            for kind, start, end in all_periods:
                bucket = counts.get((clean(hub["Hub Name"]), role, start, kind), {})
                row: dict[str, object] = {column: bucket.get(column, 0) for column in COLUMNS}
                row.update(
                    {
                        "Store ID": hub["Store ID"],
                        "Hub Name": hub["Hub Name"],
                        "City": hub["City"],
                        "Role": role,
                        "Period": kind,
                        "Start": start.isoformat(),
                        "End": end.isoformat(),
                        "Data Through": args.end_date.isoformat(),
                    }
                )
                rows.append(row)
    save(rows, args.output, COLUMNS)
    names = {clean(hub["Hub Name"]): hub["Hub Name"] for hub in hubs}
    save(
        people_rows(people, names, first_month, args.end_date),
        args.people_output,
        PEOPLE_COLUMNS,
    )
    print(f"Saved attrition counts for {len(hubs)} hubs to {args.output.resolve()}")


if __name__ == "__main__":
    main()
