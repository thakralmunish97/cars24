# Cars24 Dashboard

`PullStores.py` fetches ProcessFlows store options, keeps records where `type` is `GS`, and writes hub names, store IDs, and the city parsed after the final comma in each hub name to `GSHubs.csv`.

`PullAttendance.py` fetches attendance records for all store IDs in `GSHubs.csv`. It requests 500 records per page and continues paging when the API reports more records. It counts distinct employees with role `Car cleaner` and status `present`, grouped by their India calendar clock-in date, then writes one row per hub to `AttendanceMetrics.csv`. The default period is the seven completed India calendar dates from D-7 through D-1. The CSV contains the hub name, the `NUMBER_ OF_CAR_CLEANERS` metric name, and one column per date.

`streamlit_app.py` displays the hub list in a `Raw` tab and L7D car cleaner metrics in a separate tab, each with a multi-select city filter.

## Setup

1. Install dependencies: `python3 -m pip install -r requirements.txt`.
2. Copy `.env.example` to `.env` and set `PROCESSFLOWS_COOKIE`.
3. Run: `python3 PullStores.py`.
4. Fetch attendance: `python3 PullAttendance.py`.

To view the dashboard locally, run `streamlit run streamlit_app.py`.

To create the CSV from an exported response without calling ProcessFlows, run `python3 PullStores.py --source-json /path/to/Response.json`.

The ProcessFlows cookie is a credential. Keep it in `.env` or another secret store and out of GitHub. The `.env` file is ignored by Git.
