#!/usr/bin/env python3
"""Score every GS hub month-to-date from the Trident Leaderboard workbook and save data/HubLeaderboard.csv."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"

# Points per part of a role's score, out of 100.
PUNCTUALITY_POINTS = 20
TASK_POINTS = 40
RATING_POINTS = 40
# Minutes of work that count as one full shift.
SHIFT_MINUTES = 480
# Car cleaners with only these sub-personas are scored on shifts and minutes.
STUDIO_PERSONAS = {"cc_studio", "cc_delivery"}
# Score column -> role, matched case-insensitively.
ROLE_SCORES = {
    "CC Score": "car cleaner",
    "SG Score": "security guard",
    "HK Score": "house keeping",
    "MST Score": "mst",
}
# Scores the workbook already works out per hub, as fractions, in "YM + HH ".
WORKBOOK_SCORES = {
    "YM Score": "YM Score",
    "HH Score": "HH Score",
    "Delivery Adherence": "% Delivery Adherence",
}
WEIGHTS = {
    "CC Score": 0.20,
    "SG Score": 0.10,
    "HK Score": 0.15,
    "MST Score": 0.075,
    "YM Score": 0.15,
    "HH Score": 0.15,
    "Delivery Adherence": 0.175,
}
CC_PARTS = ["CC Punctuality", "CC Tasks", "CC Rating"]
COLUMNS = [
    "Rank", "Store ID", "Hub Name", "City", *CC_PARTS, *WEIGHTS, "Composite Score",
    "Start", "End",
]


def text_key(values: pd.Series) -> pd.Series:
    """Text to match on: case and spacing differ between tabs."""
    return values.fillna("").astype(str).str.split().str.join(" ").str.casefold()


def numbers(values: pd.Series) -> pd.Series:
    return pd.to_numeric(values, errors="coerce")


def dates(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values, errors="coerce").dt.normalize()


def read_workbook(path: Path) -> dict[str, pd.DataFrame]:
    """Read only the columns the scores need.

    All Users also holds ID and bank details, so its other columns are not kept.
    """
    tabs = {
        "Scheduled Shifts Raw": [
            "date", "employee_id", "store_id", "city", "is_present", "is_on_time",
        ],
        "Tasks RAW": ["store", "emp_id", "Assigned", "Completed", "Avg Rating", "date"],
        "Task-Level-Raw": ["Function", "emp_id", "Store", "Status", "Date", "Bonus Minutes"],
        "All Users": ["id", "role", "personas", "employee_type", "is_active"],
        "Stores-Mapping": ["Hub ID", "Hub"],
    }
    with pd.ExcelFile(path) as workbook:
        frames = {
            tab: workbook.parse(tab, usecols=columns) for tab, columns in tabs.items()
        }
        # Its header is the fourth row, under grouped headings.
        frames["YM + HH "] = workbook.parse(
            "YM + HH ", header=3, usecols=["Store", *WORKBOOK_SCORES.values()]
        )
    return frames


def cleaner_completion(
    staff: pd.DataFrame, shifts: pd.DataFrame, tasks: pd.DataFrame
) -> pd.Series:
    """Completion (1 = 100%) of each car cleaner at each hub, blank if it can't be worked out."""
    keys = ["employee", "store_id"]
    tasks = tasks.assign(
        bonus=tasks["Function"].fillna("").astype(str).str.contains("bonus", case=False),
        done=text_key(tasks["Status"]).eq("completed"),
        minutes=numbers(tasks["Bonus Minutes"]).fillna(0),
    )
    tasks["done_minutes"] = tasks["minutes"].where(tasks["done"], 0)
    tasks["bonus_minutes"] = tasks["done_minutes"].where(tasks["bonus"], 0)
    tasks["regular"] = ~tasks["bonus"]
    tasks["regular_done"] = tasks["regular"] & tasks["done"]

    # Deep and dry cleaners: average over days with non-Bonus tasks.
    daily = tasks.groupby([*keys, "day"])[["regular", "regular_done", "bonus_minutes"]].sum()
    daily = daily[daily["regular"] > 0]
    share = daily["regular_done"] / daily["regular"] + daily["bonus_minutes"] / SHIFT_MINUTES
    by_tasks = share.groupby(level=keys).mean()

    # Studio and delivery cleaners: days present plus minutes worked, per shift attended.
    present_days = (
        shifts[shifts["is_present"] > 0].drop_duplicates([*keys, "day"]).groupby(keys).size()
    )
    worked = tasks.groupby(keys)["done_minutes"].sum() / SHIFT_MINUTES
    index = pd.MultiIndex.from_frame(staff[keys])
    attended = pd.Series(staff["attended"].to_numpy(), index=index)
    by_shifts = (
        present_days.reindex(index).fillna(0) + worked.reindex(index).fillna(0)
    ) / attended.where(attended > 0)

    studio = staff["personas"].map(
        lambda personas: bool(personas) and set(personas) <= STUDIO_PERSONAS
    )
    return pd.Series(
        by_shifts.to_numpy(), index=staff.index
    ).where(studio, pd.Series(by_tasks.reindex(index).to_numpy(), index=staff.index))


def employee_points(person: pd.Series) -> tuple[float | None, float | None]:
    """Task and rating points; the first matching rule wins. None is left out of averages."""
    absent = person["active"] and person["attended"] == 0
    no_tasks = person["assigned"] == 0
    completion = 0 if no_tasks else person["completion"]
    rated = pd.notna(person["rating"])

    if absent or not person["personas"]:
        tasks = 0.0
    elif no_tasks:
        tasks = float(TASK_POINTS)
    else:
        tasks = completion * TASK_POINTS if pd.notna(completion) else None

    if pd.notna(completion) and completion > 0 and not rated:
        rating = None
    elif absent or not person["personas"]:
        rating = 0.0
    elif no_tasks:
        rating = float(RATING_POINTS)
    else:
        rating = person["rating"] / 5 * RATING_POINTS if rated else 0.0
    return tasks, rating


def build_staff(frames: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One row per employee per hub with their points, and the month's shifts."""
    shifts = frames["Scheduled Shifts Raw"].copy()
    shifts["day"] = dates(shifts["date"])
    shifts["employee"] = numbers(shifts["employee_id"])
    shifts["store_id"] = numbers(shifts["store_id"])
    for column in ("is_present", "is_on_time"):
        shifts[column] = numbers(shifts[column]).fillna(0)
    shifts = shifts.dropna(subset=["day", "employee", "store_id"])
    if shifts.empty:
        raise RuntimeError("Scheduled Shifts Raw has no usable rows.")
    # Month-to-date: the month of the latest shift, up to that day.
    end = shifts["day"].max()
    start = end.replace(day=1)
    shifts = shifts[shifts["day"] >= start]

    stores = frames["Stores-Mapping"].dropna(subset=["Hub ID", "Hub"])
    stores = stores.assign(store_id=numbers(stores["Hub ID"]), key=text_key(stores["Hub"]))
    store_ids = stores.drop_duplicates("key").set_index("key")["store_id"]

    def this_month(frame: pd.DataFrame, store: str, day: str) -> pd.DataFrame:
        frame = frame.assign(
            day=dates(frame[day]),
            employee=numbers(frame["emp_id"]),
            store_id=text_key(frame[store]).map(store_ids),
        ).dropna(subset=["day", "employee", "store_id"])
        return frame[frame["day"].between(start, end)]

    daily = this_month(frames["Tasks RAW"], "store", "date")
    daily = daily.assign(
        assigned=numbers(daily["Assigned"]).fillna(0),
        completed=numbers(daily["Completed"]).fillna(0),
        rating=numbers(daily["Avg Rating"]),
    )
    task_rows = this_month(frames["Task-Level-Raw"], "Store", "Date")

    keys = ["employee", "store_id"]
    staff = (
        shifts.groupby(keys)
        .agg(attended=("is_present", "sum"), on_time=("is_on_time", "sum"))
        .join(
            daily.groupby(keys).agg(
                assigned=("assigned", "sum"),
                completed=("completed", "sum"),
                rating=("rating", "mean"),
            )
        )
        .reset_index()
    )
    staff[["assigned", "completed"]] = staff[["assigned", "completed"]].fillna(0)
    staff["rating"] = staff["rating"].where(~(staff["rating"] > 5), staff["rating"] / 2)

    users = frames["All Users"].assign(employee=numbers(frames["All Users"]["id"]))
    users = users.dropna(subset=["employee"]).drop_duplicates("employee").set_index("employee")
    people = users.reindex(staff["employee"]).reset_index(drop=True)
    staff["role"] = text_key(people["role"])
    staff["permanent"] = text_key(people["employee_type"]).eq("permanent")
    staff["active"] = text_key(people["is_active"]).isin({"yes", "true", "1", "1.0"})
    staff["personas"] = text_key(people["personas"]).map(
        lambda value: tuple(part.strip() for part in value.split(",") if part.strip(" -"))
    )

    staff["completion"] = staff["completed"] / staff["assigned"].where(staff["assigned"] > 0)
    cleaner = staff["role"].eq(ROLE_SCORES["CC Score"])
    staff.loc[cleaner, "completion"] = cleaner_completion(staff[cleaner], shifts, task_rows)
    points = [employee_points(person) for _, person in staff.iterrows()]
    staff["task_points"] = pd.Series([tasks for tasks, _ in points], dtype=float)
    staff["rating_points"] = pd.Series([rating for _, rating in points], dtype=float)
    return staff, shifts


def role_parts(staff: pd.DataFrame, role: str) -> list[float]:
    """Punctuality, task and rating points of one role at one hub; blank if not calculable."""
    blank = float("nan")
    if staff.empty:
        return [blank, blank, blank]
    attended = staff["attended"].sum()
    # Staff who are not permanent count as on time whenever they attend.
    on_time = staff["on_time"].where(staff["permanent"], staff["attended"]).sum()
    punctuality = PUNCTUALITY_POINTS * on_time / attended if attended else blank
    if role == ROLE_SCORES["CC Score"]:
        tasks = staff["task_points"].mean()
    else:
        assigned = staff["assigned"].sum()
        tasks = TASK_POINTS * staff["completed"].sum() / assigned if assigned else blank
    if role == ROLE_SCORES["MST Score"]:
        rating = float(RATING_POINTS)
    else:
        rating = staff["rating_points"].mean()
    return [punctuality, tasks, rating]


def score_hubs(frames: dict[str, pd.DataFrame], hubs: pd.DataFrame) -> pd.DataFrame:
    """One row per GS hub with shifts this month, ranked by Composite Score."""
    staff, shifts = build_staff(frames)
    ready = frames["YM + HH "].assign(key=text_key(frames["YM + HH "]["Store"]))
    ready = ready[ready["key"] != ""].drop_duplicates("key").set_index("key")

    rows = []
    for hub in hubs[hubs["Store ID"].isin(shifts["store_id"])].itertuples(index=False):
        _, hub_name, city = hub
        store_id = hub[0]
        hub_staff = staff[staff["store_id"] == store_id]
        row = {"Store ID": store_id, "Hub Name": hub_name, "City": city}
        for score, role in ROLE_SCORES.items():
            parts = role_parts(hub_staff[hub_staff["role"] == role], role)
            # A blank part makes the whole score blank.
            row[score] = sum(parts)
            if score == "CC Score":
                row.update(zip(CC_PARTS, parts))
        key = " ".join(hub_name.split()).casefold()
        for score, column in WORKBOOK_SCORES.items():
            value = ready[column].get(key, float("nan"))
            row[score] = pd.to_numeric(value, errors="coerce") * 100
        rows.append(row)

    board = pd.DataFrame(rows)
    board["Composite Score"] = sum(
        board[score].fillna(0) * weight for score, weight in WEIGHTS.items()
    )
    board["Rank"] = board["Composite Score"].rank(ascending=False, method="min").astype(int)
    board["Start"] = shifts["day"].min().replace(day=1).date().isoformat()
    board["End"] = shifts["day"].max().date().isoformat()
    return board.sort_values(["Rank", "Hub Name"])[COLUMNS]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "workbook",
        type=Path,
        help="The Trident Leaderboard sheet downloaded as Excel (File > Download > .xlsx). "
        "Keep it out of the repository: it holds employee ID and bank details.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DATA_DIR / "HubLeaderboard.csv",
        help="Output CSV path (default: data/HubLeaderboard.csv).",
    )
    args = parser.parse_args()

    hubs = pd.read_csv(DATA_DIR / "GSHubs.csv")[["Store ID", "Hub Name", "City"]]
    board = score_hubs(read_workbook(args.workbook), hubs)
    board.round(4).to_csv(args.output, index=False, encoding="utf-8-sig", lineterminator="\n")
    print(
        f"Scored {len(board)} hubs, {board['Start'].iloc[0]} through {board['End'].iloc[0]}, "
        f"to {args.output.resolve()}"
    )


if __name__ == "__main__":
    main()
