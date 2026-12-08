# GS hubs CSV export

`PullStores.py` fetches the ProcessFlows store options, keeps records where `type` is `GS`, and writes hub names and store IDs to columns A and B of `GSHubs.csv`.

`streamlit_app.py` displays the CSV as an interactive table.

## Setup

1. Install dependencies: `python3 -m pip install -r requirements.txt`.
2. Copy `.env.example` to `.env` and set `PROCESSFLOWS_COOKIE`.
3. Run: `python3 PullStores.py`.

To view the current CSV locally in Streamlit, run `streamlit run streamlit_app.py`.

To create the CSV from an exported response without calling ProcessFlows, run `python3 PullStores.py --source-json /path/to/Response.json`.

The ProcessFlows cookie is a credential. Keep it in `.env` or another secret store and out of GitHub. The `.env` file is ignored by Git.
