# Bharat Election Intelligence — Indian Elections Dashboard (1962–2021)

An interactive, full-stack data visualization web application analyzing **Indian Lok Sabha General & Bye-Election** data from **1962 to 2021** (all **91,669** records) using the **TCPD – Lok Dhaba** dataset.

## Key Features
- **Automated Data Cleaning & SQLite Warehouse** (`pipeline/prepare_data.py`):
  - Processes all **91,669** records spanning 1962–2021 (15 Lok Sabha General Election cycles + bye-elections).
  - Normalizes historical state names, inconsistent gender entries, party classifications (`National` vs `Regional / State`), and affidavit education tiers.
  - Builds a normalized 5-table SQLite database (`data/elections.db`) and exports `data/cleaned/elections_ge_1962_2021.csv`.
- **FastAPI REST Backend & Swagger UI** (`backend/main.py`):
  - Full 5-dimension filtering across endpoints: **Year**, **State**, **Party**, **Gender**, and **Constituency**.
  - Interactive OpenAPI documentation at `/docs` (Swagger UI) and `/redoc`.
- **Modern Light Civic Analytics Dashboard** (`static/`):
  - **Quick Explore Presets** (1962–2021 History, 2019, 2014, 1984, 1977 Janata Wave, Women Candidates) + sticky 5-filter bar + Dark/Light toggle.
  - **Party-wise Seat Share (per year)** — Stacked Bar / Seat Share % toggle.
  - **State-wise Turnout Analysis** — Interactive **India Choropleth Map** paired with a clickable **State Turnout Leaderboard**.
  - **Gender Representation Over Time** — Line Chart comparing Women Candidates % vs Women Winners %.
  - **Top Parties by Vote Share (%)** — Interactive Donut Chart.
  - **Margin of Victory Distribution** — Histogram with Votes / Margin % modes.
  - **Search by Candidate or Constituency** — Live filterable, sortable, paginated data table with General/Bye-Poll badges.
  - **Analytical Scenarios (a–f) Tab** — Live visual answers to all 6 assignment analytical questions across 1962–2021.

## Quick Start (Local)
```bash
pip install -r requirements.txt
python pipeline/prepare_data.py   # Optional if data/elections.db already exists
python run.py
```
Then open:
- **Dashboard**: `http://127.0.0.1:8000/`
- **Swagger UI**: `http://127.0.0.1:8000/docs`

## Running Tests
```bash
python -m unittest discover -s tests -v
```
