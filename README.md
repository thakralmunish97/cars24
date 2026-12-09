# Cars24 Dashboard

`src/PullStores.py` fetches ProcessFlows store options, keeps records where `type` is `GS`, and writes hub names, store IDs, and the city parsed after the final comma in each hub name to `data/GSHubs.csv`.

`src/PullAttendance.py` fetches attendance records for all store IDs in `data/GSHubs.csv`. It requests 500 records per page and continues paging when the API reports more records. It counts distinct employees with role `Car cleaner` and status `present`, grouped by hub, vendor and India calendar clock-in date, then writes the results to `data/AttendanceMetrics.csv`. Each row has a `L7D` average immediately after `Vendor`, followed by the daily values. Each hub has a `TOTAL` car-cleaner count row and vendor-specific count rows. Vendor rows also have `PERCENTAGE_OF_CAR_CLEANERS` rows, stored as fractions from 0 to 1 and formatted as percentages in the dashboard. An `ALL` hub group contains network-wide totals and vendor shares. Vendor display names are mapped from `data/fixed/Vendors.csv`. The default period is the seven completed India calendar dates from D-7 through D-1.

`streamlit_app.py` displays the hub list in a `Raw` tab, daily car cleaner metrics in a `Day` tab, and per-vendor seven-day average metrics in a `Vendor x Day` tab.

## Setup

1. Install dependencies: `python3 -m pip install -r requirements.txt`.
2. Copy `.env.example` to `.env` and set `PROCESSFLOWS_COOKIE`.
3. Run: `python3 src/PullStores.py`.
4. Fetch attendance: `python3 src/PullAttendance.py`.

To view the dashboard locally, run `streamlit run streamlit_app.py` from the repository root.

To create the hubs CSV from an exported response without calling ProcessFlows, run `python3 src/PullStores.py --source-json /path/to/Response.json`.


The ProcessFlows cookie is a credential. Keep it in `.env` or another secret store and out of GitHub. The `.env` file is ignored by Git.
