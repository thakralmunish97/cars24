#!/usr/bin/env python3
"""Fetch and summarize car cleaner attendance, pulling only dates not already saved."""

from __future__ import annotations

import argparse
import calendar
import csv
import os
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from dotenv import load_dotenv


API_URL = "https://processflows.ai/api/attendance/records/"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
PAGE_SIZE = 500
LOCAL_TIMEZONE = ZoneInfo("Asia/Kolkata")
CAR_CLEANER_METRIC = "NUMBER_OF_CAR_CLEANERS"
CAR_CLEANER_PERCENTAGE_METRIC = "PERCENTAGE_OF_CAR_CLEANERS"
TOTAL_VENDOR = "TOTAL"
UNKNOWN_VENDOR = "UNKNOWN"
# Placeholder vendor values in ProcessFlows that are counted as UNKNOWN.
PLACEHOLDER_VENDORS = {"VENDOR", "N/A", "OTHER"}
HISTORY_MONTHS = 6
L7D_DAYS = 7
# Longest date range asked for in one API request; long ranges time out.
FETCH_CHUNK_DAYS = 31
# Most recent dates re-pulled on every run even if already saved, because
# attendance is still corrected for a while after the day.
REFRESH_DAYS = 28

# Daily distinct car cleaner counts: store ID -> day -> vendor (or TOTAL) -> count.
DayCounts = dict[str, dict[date, dict[str, int]]]


def subtract_months(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 - months
    year, month = divmod(month_index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def default_date_range() -> tuple[date, date]:
    """Return the last HISTORY_MONTHS months of completed India calendar dates."""
    end_date = datetime.now(LOCAL_TIMEZONE).date() - timedelta(days=1)
    return subtract_months(end_date, HISTORY_MONTHS) + timedelta(days=1), end_date


def date_runs(days: set[date], max_days: int) -> list[tuple[date, date]]:
    """Group dates into contiguous (start, end) ranges of at most max_days."""
    runs: list[tuple[date, date]] = []
    for day in sorted(days):
        if (
            runs
            and day == runs[-1][1] + timedelta(days=1)
            and (day - runs[-1][0]).days < max_days
        ):
            runs[-1] = (runs[-1][0], day)
        else:
            runs.append((day, day))
    return runs


def read_hubs(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"Hub Name", "Store ID"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise RuntimeError("GSHubs.csv must contain Hub Name and Store ID columns.")

        hubs: list[dict[str, str]] = []
        seen_store_ids: set[str] = set()
        for row in reader:
            name = (row.get("Hub Name") or "").strip()
            store_id = (row.get("Store ID") or "").strip()
            if not name or not store_id or store_id in seen_store_ids:
                continue
            hubs.append({"Hub Name": name, "Store ID": store_id})
            seen_store_ids.add(store_id)

    if not hubs:
        raise RuntimeError(f"No valid hubs with store IDs were found in {path}.")
    return hubs


def fetch_store_records(
    session: requests.Session,
    store_id: str,
    start_date: date,
    end_date: date,
) -> list[dict]:
    page = 1
    records: list[dict] = []
    seen_ids: set[str] = set()

    while True:
        params = {
            "page": page,
            "page_size": PAGE_SIZE,
            "sort_by": "-clock_in_time",
            "employee_id": "",
            "workflow_id": "",
            "store_id": store_id,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "is_manual": "",
            "employee_source": "",
            "record_kind": "",
        }
        response = session.get(API_URL, params=params, timeout=60)
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError(
                f"Attendance API returned non-JSON data for store {store_id}, page {page}."
            ) from exc

        if not isinstance(payload, dict):
            raise RuntimeError(f"Unexpected response for store {store_id}, page {page}.")
        page_records = payload.get("records")
        if not isinstance(page_records, list):
            raise RuntimeError(
                f"Response has no records list for store {store_id}, page {page}."
            )

        total = payload.get("total")
        reported_page_size = payload.get("page_size")
        for record in page_records:
            if not isinstance(record, dict):
                continue
            record_id = record.get("id")
            if record_id is not None and str(record_id) in seen_ids:
                continue
            if record_id is not None:
                seen_ids.add(str(record_id))
            records.append(record)

        if isinstance(total, int) and len(records) >= total:
            break
        effective_page_size = (
            reported_page_size
            if isinstance(reported_page_size, int) and reported_page_size > 0
            else PAGE_SIZE
        )
        if not page_records or len(page_records) < effective_page_size:
            break
        page += 1

    if isinstance(total, int) and len(records) < total:
        print(
            f"Warning: store {store_id}, {start_date} to {end_date}: the API "
            f"reported {total} records but {len(records)} were received."
        )
    return records


def attendance_day(record: dict) -> date | None:
    timestamp = record.get("clock_in_time")
    if not timestamp:
        return None
    try:
        parsed = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(LOCAL_TIMEZONE).date()


def employee_key(record: dict) -> str | None:
    employee_id = record.get("employee_id")
    if employee_id not in (None, ""):
        return f"id:{employee_id}"
    email = str(record.get("employee_email") or "").strip().casefold()
    if email:
        return f"email:{email}"
    name = " ".join(str(record.get("employee_name") or "").split()).casefold()
    if name:
        return f"name:{name}"
    record_id = record.get("id")
    return f"record:{record_id}" if record_id not in (None, "") else None


def vendor_name(record: dict) -> str | None:
    """Return a normalized vendor name when the API includes one."""
    employee = record.get("employee")
    candidates = [
        record.get("vendor_name"),
        record.get("employee_vendor_name"),
        record.get("employee_source"),
        record.get("vendor"),
        employee.get("vendor_name") if isinstance(employee, dict) else None,
        employee.get("vendor") if isinstance(employee, dict) else None,
    ]
    for candidate in candidates:
        if isinstance(candidate, dict):
            candidate = candidate.get("name")
        value = "_".join(str(candidate or "").split()).upper()
        if value:
            return UNKNOWN_VENDOR if value in PLACEHOLDER_VENDORS else value
    return None


def count_cleaners(
    records: list[dict], start_date: date, end_date: date
) -> dict[date, dict[str, int]]:
    """Count distinct present car cleaners per day, in total and per vendor."""
    people: dict[date, dict[str, set[str]]] = {}
    for record in records:
        role = str(record.get("employee_role") or "").strip().casefold()
        status = str(record.get("attendance_status") or "").strip().casefold()
        if role != "car cleaner" or status != "present":
            continue

        day = attendance_day(record)
        person = employee_key(record)
        if day is None or person is None or not start_date <= day <= end_date:
            continue
        day_people = people.setdefault(day, {})
        day_people.setdefault(TOTAL_VENDOR, set()).add(person)
        vendor = vendor_name(record)
        if vendor and vendor != TOTAL_VENDOR:
            day_people.setdefault(vendor, set()).add(person)

    return {
        day: {vendor: len(persons) for vendor, persons in vendors.items()}
        for day, vendors in people.items()
    }


def load_saved_counts(
    path: Path, hubs: list[dict[str, str]]
) -> tuple[DayCounts, dict[str, set[date]]]:
    """Read counts already in the metrics CSV.

    Returns the counts and, per store ID, the dates the CSV already covers. Only
    count rows are read; percentages and L7D are recomputed when saving.
    """
    counts: DayCounts = {}
    saved_days: dict[str, set[date]] = {}
    if not path.exists():
        return counts, saved_days

    store_ids_by_name: dict[str, list[str]] = {}
    for hub in hubs:
        store_ids_by_name.setdefault(hub["Hub Name"], []).append(hub["Store ID"])

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        date_columns: dict[str, date] = {}
        for column in reader.fieldnames or []:
            try:
                date_columns[column] = date.fromisoformat(column)
            except ValueError:
                continue
        if not {"Hub Name", "metric", "Vendor"}.issubset(reader.fieldnames or []):
            print(f"{path} has an unexpected layout; ignoring it and pulling everything.")
            return {}, {}

        for row in reader:
            if row.get("metric") != CAR_CLEANER_METRIC:
                continue
            store_ids = store_ids_by_name.get((row.get("Hub Name") or "").strip(), [])
            # A hub name shared by several store IDs cannot be matched safely.
            if len(store_ids) != 1:
                continue
            store_id = store_ids[0]
            vendor = (row.get("Vendor") or "").strip()
            if not vendor:
                continue
            if vendor in PLACEHOLDER_VENDORS:
                vendor = UNKNOWN_VENDOR
            day_values: dict[date, int] = {}
            try:
                for column, day in date_columns.items():
                    value = (row.get(column) or "").strip()
                    if value:
                        day_values[day] = int(float(value))
            except ValueError:
                continue
            store_counts = counts.setdefault(store_id, {})
            for day, value in day_values.items():
                if value:
                    # Older files may hold several placeholder rows now folded
                    # into UNKNOWN; add them together.
                    day_vendors = store_counts.setdefault(day, {})
                    day_vendors[vendor] = day_vendors.get(vendor, 0) + value
            if vendor == TOTAL_VENDOR:
                saved_days[store_id] = set(day_values)

    # Vendor values without a TOTAL row are not trustworthy; drop those stores.
    for store_id in set(counts) - set(saved_days):
        del counts[store_id]
    return counts, saved_days


def save_metrics(
    hubs: list[dict[str, str]],
    counts: DayCounts,
    covered: dict[str, set[date]],
    start_date: date,
    end_date: date,
    output_path: Path,
) -> None:
    """Write the metrics CSV.

    Dates a hub has not been pulled for yet are left blank, so the next run
    knows to pull them (this lets an interrupted backfill resume).
    """
    days = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    l7d_days = days[-L7D_DAYS:]
    columns = ["Hub Name", "metric", "Vendor", "L7D", *(day.isoformat() for day in days)]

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
            for hub in hubs:
                store_counts = counts.get(hub["Store ID"], {})
                store_covered = covered.get(hub["Store ID"], set())

                def value(day: date, vendor: str) -> int:
                    return store_counts.get(day, {}).get(vendor, 0)

                vendors = sorted(
                    {
                        vendor
                        for day in days
                        for vendor in store_counts.get(day, {})
                        if vendor != TOTAL_VENDOR
                    }
                )
                for vendor in [TOTAL_VENDOR, *vendors]:
                    row: dict[str, object] = {
                        "Hub Name": hub["Hub Name"],
                        "metric": CAR_CLEANER_METRIC,
                        "Vendor": vendor,
                        "L7D": round(
                            sum(value(day, vendor) for day in l7d_days)
                            / max(len(l7d_days), 1),
                            1,
                        ),
                    }
                    row.update(
                        {
                            day.isoformat(): value(day, vendor)
                            if day in store_covered
                            else ""
                            for day in days
                        }
                    )
                    writer.writerow(row)
                    if vendor == TOTAL_VENDOR:
                        continue

                    l7d_vendor_total = sum(value(day, vendor) for day in l7d_days)
                    l7d_hub_total = sum(value(day, TOTAL_VENDOR) for day in l7d_days)
                    percentage_row: dict[str, object] = {
                        "Hub Name": hub["Hub Name"],
                        "metric": CAR_CLEANER_PERCENTAGE_METRIC,
                        "Vendor": vendor,
                        "L7D": round(l7d_vendor_total / l7d_hub_total, 3)
                        if l7d_hub_total
                        else 0.0,
                    }
                    percentage_row.update(
                        {
                            day.isoformat(): round(
                                value(day, vendor) / value(day, TOTAL_VENDOR), 3
                            )
                            if value(day, TOTAL_VENDOR)
                            else 0.0
                            if day in store_covered
                            else ""
                            for day in days
                        }
                    )
                    writer.writerow(percentage_row)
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
        "--hubs",
        type=Path,
        default=DATA_DIR / "GSHubs.csv",
        help="Hub names and store IDs CSV (default: data/GSHubs.csv).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DATA_DIR / "AttendanceMetrics.csv",
        help="Output CSV path (default: data/AttendanceMetrics.csv).",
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

    hubs = read_hubs(args.hubs)
    if args.full_refresh:
        counts: DayCounts = {}
        saved_days: dict[str, set[date]] = {}
    else:
        counts, saved_days = load_saved_counts(args.output, hubs)
    covered = {store_id: set(days) for store_id, days in saved_days.items()}

    def save() -> None:
        save_metrics(
            hubs, counts, covered, args.start_date, args.end_date, args.output
        )

    window = {
        args.start_date + timedelta(days=offset)
        for offset in range((args.end_date - args.start_date).days + 1)
    }
    refresh = set(sorted(window)[-args.refresh_days :]) if args.refresh_days else set()
    needed = {
        hub["Store ID"]: (window - saved_days.get(hub["Store ID"], set())) | refresh
        for hub in hubs
    }

    if any(needed.values()):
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
            for index, hub in enumerate(hubs, start=1):
                store_id = hub["Store ID"]
                if not needed[store_id]:
                    print(f"Up to date ({index}/{len(hubs)} hubs): {hub['Hub Name']}")
                    continue
                store_counts = counts.setdefault(store_id, {})
                store_covered = covered.setdefault(store_id, set())
                try:
                    for run_start, run_end in date_runs(
                        needed[store_id], FETCH_CHUNK_DAYS
                    ):
                        # Pad by a day on each side so clock-ins near midnight
                        # India time are not lost if the API filters by UTC
                        # date; count_cleaners keeps only run_start..run_end.
                        records = fetch_store_records(
                            session,
                            store_id,
                            run_start - timedelta(days=1),
                            run_end + timedelta(days=1),
                        )
                        fresh = count_cleaners(records, run_start, run_end)
                        day = run_start
                        while day <= run_end:
                            if day in fresh:
                                store_counts[day] = fresh[day]
                            else:
                                store_counts.pop(day, None)
                            store_covered.add(day)
                            day += timedelta(days=1)
                except Exception:
                    save()
                    print(
                        f"Stopped at {hub['Hub Name']}. Progress so far is saved to "
                        f"{args.output}; run the script again to continue."
                    )
                    raise
                save()
                print(
                    f"Pulled {len(needed[store_id])} date(s) "
                    f"({index}/{len(hubs)} hubs): {hub['Hub Name']}"
                )
    else:
        print("Every hub already has all dates in the range; nothing to pull.")

    save()
    print(
        f"Saved car cleaner attendance metrics for {len(hubs)} hubs, "
        f"{args.start_date} through {args.end_date}, to {args.output.resolve()}"
    )


if __name__ == "__main__":
    main()
