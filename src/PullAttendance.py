#!/usr/bin/env python3
"""Fetch and summarize the last seven days of car cleaner attendance."""

from __future__ import annotations

import argparse
import csv
import os
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv


API_URL = "https://processflows.ai/api/attendance/records/"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
PAGE_SIZE = 500
LOCAL_TIMEZONE = ZoneInfo("Asia/Kolkata")
CAR_CLEANER_METRIC = "NUMBER_ OF_CAR_CLEANERS"


def default_date_range() -> tuple[date, date]:
    end_date = datetime.now(LOCAL_TIMEZONE).date() - timedelta(days=1)
    return end_date - timedelta(days=6), end_date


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


def add_cleaner_attendance(
    counts: dict[str, dict[date, set[str]]],
    store_id: str,
    records: list[dict],
    start_date: date,
    end_date: date,
) -> None:
    for record in records:
        role = str(record.get("employee_role") or "").strip().casefold()
        status = str(record.get("attendance_status") or "").strip().casefold()
        if role != "car cleaner" or status != "present":
            continue

        day = attendance_day(record)
        person = employee_key(record)
        if day is None or person is None or not start_date <= day <= end_date:
            continue
        counts.setdefault(store_id, {}).setdefault(day, set()).add(person)


def save_metrics(
    hubs: list[dict[str, str]],
    counts: dict[str, dict[date, set[str]]],
    start_date: date,
    end_date: date,
    output_path: Path,
) -> None:
    days = [start_date + timedelta(days=offset) for offset in range((end_date - start_date).days + 1)]
    columns = ["Hub Name", "metric", *[day.isoformat() for day in days]]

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
            writer = csv.DictWriter(handle, fieldnames=columns)
            writer.writeheader()
            for hub in hubs:
                store_counts = counts.get(hub["Store ID"], {})
                row: dict[str, object] = {
                    "Hub Name": hub["Hub Name"],
                    "metric": CAR_CLEANER_METRIC,
                }
                row.update({day.isoformat(): len(store_counts.get(day, set())) for day in days})
                writer.writerow(row)
        temporary_path.replace(output_path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def main() -> None:
    load_dotenv(PROJECT_ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    default_start, default_end = default_date_range()
    parser.add_argument("--start-date", type=date.fromisoformat, default=default_start)
    parser.add_argument("--end-date", type=date.fromisoformat, default=default_end)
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
    args = parser.parse_args()

    if args.start_date > args.end_date:
        parser.error("--start-date must be on or before --end-date")

    cookie = os.environ.get("PROCESSFLOWS_COOKIE", "").strip()
    if not cookie:
        raise RuntimeError("Set PROCESSFLOWS_COOKIE in .env or the environment.")

    hubs = read_hubs(args.hubs)
    counts: dict[str, dict[date, set[str]]] = {}
    with requests.Session() as session:
        session.headers.update({"Accept": "application/json", "Cookie": cookie})
        for index, hub in enumerate(hubs, start=1):
            records = fetch_store_records(
                session, hub["Store ID"], args.start_date, args.end_date
            )
            add_cleaner_attendance(
                counts, hub["Store ID"], records, args.start_date, args.end_date
            )
            print(f"Processed attendance ({index}/{len(hubs)} hubs)")

    save_metrics(hubs, counts, args.start_date, args.end_date, args.output)
    print(
        f"Saved car cleaner attendance metrics for {len(hubs)} hubs, "
        f"{args.start_date} through {args.end_date}, to {args.output.resolve()}"
    )


if __name__ == "__main__":
    main()
