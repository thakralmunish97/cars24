# Cars24 Dashboard

`src/PullStores.py` fetches ProcessFlows store options, keeps records where `type` is `GS`, and writes hub names, store IDs, and the city parsed after the final comma in each hub name to `data/GSHubs.csv`.

`src/PullAttendance.py` fetches attendance records for all store IDs in `data/GSHubs.csv`. It requests 500 records per page and continues paging when the API reports more records. It counts distinct employees with role `Car cleaner` and status `present`, grouped by hub, vendor and India calendar clock-in date, then writes the results to `data/AttendanceMetrics.csv`. Each row has a `L7D` average immediately after `Vendor`, followed by the daily values. Each hub has a `TOTAL` car-cleaner count row and vendor-specific count rows. Vendor rows also have `PERCENTAGE_OF_CAR_CLEANERS` rows, stored as fractions from 0 to 1 and formatted as percentages in the dashboard. Vendor display names are mapped from `data/fixed/Vendors.csv`. The default period is the last six months of completed India calendar dates, ending at D-1; `L7D` always covers the final seven dates.

Runs are incremental. The script reads the counts already saved in `data/AttendanceMetrics.csv` and only calls the API for dates (per hub) that are missing from it, typically just D-1. Dates older than the six-month window are dropped, and percentages and `L7D` are recomputed from the saved counts. A hub that is new to `data/GSHubs.csv` gets its full history pulled. Use `--refresh-days N` to re-pull the most recent N dates anyway (for example, after late attendance corrections), or `--full-refresh` to ignore the saved CSV and pull everything again.

Requests cover at most 31 dates each and are retried on timeouts and server errors. Progress is saved after every hub, with dates not yet pulled left blank, so if a long run (such as the first six-month backfill) stops partway, running the script again continues from where it stopped. The dashboard's `Day` tab shows the last seven dates.

`src/PullShifts.py` fetches daily scheduled (`sch_shifts`), fulfilled (`fulfilled`), present (`present`), on-time (`on_time`) and OTIF (`otif`) shifts and tasks assigned (`tasks_assigned`) and completed (`tasks_completed`) for every GS hub from the ProcessFlows roster trendline API, separately for the CC, MST, SG and HK roles (ProcessFlows role IDs 9, 23, 10 and 8), and writes one row per hub, role and metric (`SCHEDULED_SHIFTS`, `FULFILLED_SHIFTS`, `PRESENT_SHIFTS`, `ON_TIME_SHIFTS`, `OTIF_SHIFTS`, `TASKS_ASSIGNED` or `TASKS_COMPLETED`): store ID, hub name, city, role, metric, an `L7D` average, then daily counts to `data/ScheduledShifts.csv`. It covers the same six-month window ending at D-1, requests at most 31 dates at a time, and, like the attendance script, only pulls dates that are not saved yet. It accepts the same `--refresh-days N` and `--full-refresh` options.

`streamlit_app.py` displays the hub list in a `Raw` tab, daily car cleaner metrics in a `Day` tab, and per-vendor seven-day average metrics in a `Vendor x Day` tab. Above its charts, the `Day` tab has one scheduled shifts table each for CC, MST, SG and HK. Each has a `Number of Blackout Hubs` row (selected hubs with no shifts of that role scheduled that day, leaving out hubs with none of that role on all of the last seven days, that day included, since those are not functioning). Clicking `Number of Blackout Hubs` opens a hidden `Blackout Hubs` row below it that lists those hubs for each day. A `Scheduled Shifts` row gives daily scheduled shifts for the selected hubs, a `Fulfillment` row the fulfilled shifts, and a `Fulfillment %` row fulfilled over scheduled shifts (its average is total fulfilled over total scheduled for the selected dates). Clicking `Fulfillment %` opens a hidden `Hubs Above 100% Fulfillment` row below it that lists, for each day, the hubs with more shifts fulfilled than scheduled. Below that, `Adherence` and `OTIF` rows give on-time and on-time-in-full shifts, and `Adherence %` and `OTIF %` divide them by present shifts (walk-ins not included), as ProcessFlows does; each % average is over the selected dates together. Last come `Tasks Assigned`, `Tasks Assigned per Present Manpower` (tasks assigned over present shifts), `Tasks Completed` and `Tasks Completed %` (tasks completed over tasks assigned), whose averages are also over the selected dates together. Both hub lists are numbered, with an `Average` column for the selected dates before the daily values.

## Setup

1. Install dependencies: `python3 -m pip install -r requirements.txt`.
2. Copy `.env.example` to `.env` and set `PROCESSFLOWS_COOKIE`.
3. Run: `python3 src/PullStores.py`.
4. Fetch attendance: `python3 src/PullAttendance.py`.
5. Fetch scheduled shifts: `python3 src/PullShifts.py`.

To view the dashboard locally, run `streamlit run streamlit_app.py` from the repository root.

To create the hubs CSV from an exported response without calling ProcessFlows, run `python3 src/PullStores.py --source-json /path/to/Response.json`.


The ProcessFlows cookie is a credential. Keep it in `.env` or another secret store and out of GitHub. The `.env` file is ignored by Git.
