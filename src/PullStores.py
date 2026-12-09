#!/usr/bin/env python3
"""Fetch Cars24 stores and save only type=GS hub names to a CSV."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path

import requests
from dotenv import load_dotenv


API_URL = "https://processflows.ai/api/manage-employees/options/"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"


def extract_city(hub_name: str) -> str:
    return hub_name.rsplit(",", 1)[-1].strip()


def load_store_payload(source_json: Path | None) -> dict:
    if source_json:
        with source_json.open(encoding="utf-8") as handle:
            payload = json.load(handle)
    else:
        cookie = os.environ.get("PROCESSFLOWS_COOKIE", "").strip()
        if not cookie:
            raise RuntimeError(
                "Set PROCESSFLOWS_COOKIE in .env or the environment, or pass --source-json."
            )
        response = requests.get(
            API_URL,
            headers={"Accept": "application/json", "Cookie": cookie},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()

    if not isinstance(payload, dict):
        raise RuntimeError("The response must be a JSON object.")
    if payload.get("success") is False:
        raise RuntimeError("ProcessFlows returned success=false.")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("stores"), list):
        raise RuntimeError("Response does not contain data.stores.")
    return payload


def get_gs_stores(payload: dict) -> list[dict]:
    stores = [
        {
            "name": store.get("name"),
            "id": store.get("id"),
            "city": extract_city(store["name"]),
        }
        for store in payload["data"]["stores"]
        if isinstance(store, dict)
        and store.get("type") == "GS"
        and isinstance(store.get("name"), str)
        and store.get("id") is not None
    ]
    if not stores:
        raise RuntimeError("No GS hubs were returned; refusing to write an empty CSV.")
    if len({store["name"] for store in stores}) != len(stores):
        raise RuntimeError("Duplicate GS hub names were returned; refusing to write the CSV.")
    return stores


def save_csv(stores: list[dict], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["Hub Name", "Store ID", "City"])
        writer.writerows(
            [[store["name"], store["id"], store["city"]] for store in stores]
        )


def main() -> None:
    load_dotenv(PROJECT_ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-json",
        type=Path,
        help="Use an exported ProcessFlows response JSON instead of calling the API.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DATA_DIR / "GSHubs.csv",
        help="CSV path to write (default: data/GSHubs.csv).",
    )
    args = parser.parse_args()

    payload = load_store_payload(args.source_json)
    stores = get_gs_stores(payload)
    save_csv(stores, args.output)
    print(f"Saved {len(stores)} GS hubs with IDs and cities to {args.output.resolve()}")


if __name__ == "__main__":
    main()
