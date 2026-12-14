"""
FastAPI Backend for Bharat Election Intelligence (Indian General Elections 1962-2021).

Provides REST APIs with 5-dimension filtering (year, state, party, gender, constituency),
interactive Swagger UI (/docs), and serves the dynamic frontend dashboard.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from scipy import stats

from backend.database import BASE_JOIN, build_where_clause, get_db

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
CLEANED_CSV_PATH = BASE_DIR / "data" / "cleaned" / "elections_ge_1962_2021.csv"

MAJOR_LS_YEARS = [1962, 1967, 1971, 1977, 1980, 1984, 1989, 1991, 1996, 1998, 1999, 2004, 2009, 2014, 2019]

app = FastAPI(
    title="Bharat Election Intelligence API",
    description=(
        "REST API serving cleaned TCPD – Lok Dhaba Indian General Election data (1962–2021, 91,669 records) "
        "from SQLite with 5-dimension filtering (Year, State, Party, Gender, Constituency) "
        "and live analytical scenario computations."
    ),
    version="2.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_dashboard() -> FileResponse:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Dashboard frontend not found.")
    return FileResponse(index_path)


@app.get("/api/download-cleaned-csv", tags=["Metadata"])
def download_cleaned_csv() -> FileResponse:
    """Download the cleaned 1962-2021 General Elections CSV dataset (91,669 records)."""
    if not CLEANED_CSV_PATH.exists():
        raise HTTPException(status_code=404, detail="Cleaned CSV not generated yet.")
    return FileResponse(
        CLEANED_CSV_PATH,
        media_type="text/csv",
        filename="elections_ge_1962_2021_cleaned.csv",
    )


@app.get("/api/health", tags=["Metadata"])
def health_check() -> dict[str, Any]:
    with get_db() as conn:
        total_rows = conn.execute("SELECT COUNT(*) FROM results").fetchone()[0]
    return {"status": "ok", "database": "sqlite", "results_rows": total_rows}


@app.get("/api/filters", tags=["Metadata"])
def get_filter_options(
    state: str | None = Query(default=None, description="Optional state filter to cascade constituencies"),
) -> dict[str, Any]:
    """Return available filter values for Year, State, Party, Gender, and Constituency."""
    with get_db() as conn:
        election_rows = conn.execute(
            "SELECT year, has_general_poll, label FROM elections ORDER BY year"
        ).fetchall()
        years = [r["year"] for r in election_rows]
        election_labels = [
            {"year": r["year"], "has_general_poll": bool(r["has_general_poll"]), "label": r["label"]}
            for r in election_rows
        ]
        states = [r[0] for r in conn.execute("SELECT state_name FROM states ORDER BY state_name").fetchall()]
        genders = ["Male", "Female", "Other", "Unknown"]

        parties_rows = conn.execute(
            """
            SELECT p.party_code, p.party_group,
                   SUM(CASE WHEN r.is_winner = 1 THEN 1 ELSE 0 END) AS seats_won,
                   SUM(r.votes) AS total_votes
            FROM results r
            JOIN parties p ON r.party_id = p.party_id
            WHERE r.is_nota = 0
            GROUP BY p.party_id
            ORDER BY seats_won DESC, total_votes DESC
            """
        ).fetchall()
        parties = [
            {
                "party_code": row["party_code"],
                "party_group": row["party_group"],
                "seats_won": row["seats_won"],
            }
            for row in parties_rows
        ]

        if state and state.lower() != "all":
            const_rows = conn.execute(
                """
                SELECT DISTINCT c.constituency_name
                FROM constituencies c
                JOIN states s ON c.state_id = s.state_id
                WHERE s.state_name = ?
                ORDER BY c.constituency_name
                """,
                (state,),
            ).fetchall()
        else:
            const_rows = conn.execute(
                "SELECT DISTINCT constituency_name FROM constituencies ORDER BY constituency_name"
            ).fetchall()
        constituencies = [r[0] for r in const_rows]

    consecutive_pairs = [
        {"from_year": MAJOR_LS_YEARS[i], "to_year": MAJOR_LS_YEARS[i + 1]}
        for i in range(len(MAJOR_LS_YEARS) - 1)
    ]

    return {
        "years": years,
        "election_labels": election_labels,
        "major_years": MAJOR_LS_YEARS,
        "states": states,
        "parties": parties,
        "genders": genders,
        "constituencies": constituencies,
        "consecutive_pairs": consecutive_pairs,
    }


@app.get("/api/overview", tags=["Analytics"])
def get_overview(
    year: str | None = Query(default=None, description="Election year(s), comma-separated"),
    state: str | None = Query(default=None, description="State name(s), comma-separated"),
    party: str | None = Query(default=None, description="Party code(s), comma-separated"),
    gender: str | None = Query(default=None, description="Candidate gender"),
    constituency: str | None = Query(default=None, description="Constituency name or substring"),
    general_only: bool = Query(default=False, description="Restrict to main General Elections (Poll_No=0)"),
) -> dict[str, Any]:
    """Compute top-level KPI metrics under the active 5-dimension filter."""
    where_sql, params = build_where_clause(
        year=year,
        state=state,
        party=party,
        gender=gender,
        constituency=constituency,
        exclude_nota=False,
        general_only=general_only,
    )

    with get_db() as conn:
        kpi = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total_records,
                COUNT(DISTINCT r.year) AS years_count,
                COUNT(DISTINCT CASE WHEN r.poll_no = 0 THEN e.assembly_no END) AS lok_sabha_count,
                COUNT(DISTINCT r.year || '-' || r.poll_no || '-' || r.state_id || '-' || r.constituency_id) AS races_count,
                SUM(CASE WHEN r.is_nota = 0 THEN 1 ELSE 0 END) AS total_candidates,
                SUM(r.is_winner) AS total_seats_won,
                SUM(CASE WHEN r.is_nota = 0 AND r.sex = 'Female' THEN 1 ELSE 0 END) AS women_candidates,
                SUM(CASE WHEN r.is_nota = 0 AND r.sex = 'Female' AND r.is_winner = 1 THEN 1 ELSE 0 END) AS women_winners,
                SUM(CASE WHEN r.poll_no = 0 THEN 1 ELSE 0 END) AS general_records,
                SUM(CASE WHEN r.poll_no > 0 THEN 1 ELSE 0 END) AS bye_records
            {BASE_JOIN}
            {where_sql}
            """,
            params,
        ).fetchone()

        turnout_row = conn.execute(
            f"""
            SELECT
                SUM(sub.valid_votes) AS sum_valid,
                SUM(sub.electors) AS sum_electors
            FROM (
                SELECT DISTINCT r.year, r.poll_no, r.state_id, r.constituency_id, r.valid_votes, r.electors
                {BASE_JOIN}
                {where_sql + (" AND r.electors > 0" if where_sql else "WHERE r.electors > 0")}
            ) sub
            """,
            params,
        ).fetchone()

        cand_where, cand_params = build_where_clause(
            year=year,
            state=state,
            party=party,
            gender=gender,
            constituency=constituency,
            exclude_nota=True,
            general_only=general_only,
        )
        top_party = conn.execute(
            f"""
            SELECT p.party_code,
                   SUM(r.is_winner) AS seats,
                   SUM(r.votes) AS votes
            {BASE_JOIN}
            {cand_where}
            GROUP BY p.party_id
            ORDER BY seats DESC, votes DESC
            LIMIT 1
            """,
            cand_params,
        ).fetchone()

    total_cands = kpi["total_candidates"] or 0
    women_cands = kpi["women_candidates"] or 0
    sum_valid = turnout_row["sum_valid"] or 0
    sum_electors = turnout_row["sum_electors"] or 0
    weighted_turnout = round((sum_valid / sum_electors * 100.0), 2) if sum_electors > 0 else 0.0

    return {
        "total_records": kpi["total_records"] or 0,
        "general_records": kpi["general_records"] or 0,
        "bye_records": kpi["bye_records"] or 0,
        "years_count": kpi["years_count"] or 0,
        "lok_sabha_count": kpi["lok_sabha_count"] or 0,
        "races_count": kpi["races_count"] or 0,
        "total_candidates": total_cands,
        "total_seats_won": kpi["total_seats_won"] or 0,
        "avg_turnout_pct": weighted_turnout,
        "women_candidates": women_cands,
        "women_candidate_pct": round((women_cands / total_cands * 100.0), 2) if total_cands > 0 else 0.0,
        "women_winners": kpi["women_winners"] or 0,
        "leading_party": (
            {
                "party_code": top_party["party_code"],
                "seats": top_party["seats"],
                "votes": top_party["votes"],
            }
            if top_party
            else None
        ),
    }


@app.get("/api/charts/party-seat-share", tags=["Charts"])
def chart_party_seat_share(
    year: str | None = Query(default=None),
    state: str | None = Query(default=None),
    party: str | None = Query(default=None),
    gender: str | None = Query(default=None),
    constituency: str | None = Query(default=None),
    top_n: int = Query(default=8, ge=3, le=20),
    general_only: bool = Query(default=True, description="Group by main General Elections unless year is specified"),
) -> dict[str, Any]:
    """Party-wise Seat Share (per year) for Bar / Stacked Bar visualization."""
    where_sql, params = build_where_clause(
        year=year, state=state, party=party, gender=gender, constituency=constituency, general_only=general_only
    )
    winner_clause = f"{where_sql} AND r.is_winner = 1" if where_sql else "WHERE r.is_winner = 1"

    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT r.year, p.party_code, COUNT(*) AS seats
            {BASE_JOIN}
            {winner_clause}
            GROUP BY r.year, p.party_code
            ORDER BY r.year ASC, seats DESC
            """,
            params,
        ).fetchall()

    if not rows:
        return {"years": [], "series": [], "total_seats_by_year": {}}

    years = sorted({r["year"] for r in rows})
    party_totals: dict[str, int] = {}
    matrix: dict[tuple[int, str], int] = {}
    total_by_year: dict[int, int] = {y: 0 for y in years}

    for r in rows:
        yr, pc, seats = r["year"], r["party_code"], r["seats"]
        party_totals[pc] = party_totals.get(pc, 0) + seats
        matrix[(yr, pc)] = seats
        total_by_year[yr] += seats

    sorted_parties = [k for k, _ in sorted(party_totals.items(), key=lambda x: x[1], reverse=True)]
    top_parties = sorted_parties[:top_n]
    has_others = len(sorted_parties) > top_n and not (party and party.lower() != "all")

    series = []
    for pc in top_parties:
        counts = [matrix.get((y, pc), 0) for y in years]
        pcts = [
            round((c / total_by_year[y] * 100.0), 2) if total_by_year[y] > 0 else 0.0
            for y, c in zip(years, counts)
        ]
        series.append({"party": pc, "counts": counts, "percentages": pcts})

    if has_others:
        other_counts = []
        other_pcts = []
        for y in years:
            top_sum = sum(matrix.get((y, pc), 0) for pc in top_parties)
            rem = max(0, total_by_year[y] - top_sum)
            other_counts.append(rem)
            other_pcts.append(round((rem / total_by_year[y] * 100.0), 2) if total_by_year[y] > 0 else 0.0)
        series.append({"party": "Others", "counts": other_counts, "percentages": other_pcts})

    return {
        "years": years,
        "series": series,
        "total_seats_by_year": total_by_year,
    }


@app.get("/api/charts/state-turnout", tags=["Charts"])
def chart_state_turnout(
    year: str | None = Query(default=None),
    state: str | None = Query(default=None),
    party: str | None = Query(default=None),
    gender: str | None = Query(default=None),
    constituency: str | None = Query(default=None),
    general_only: bool = Query(default=False),
) -> dict[str, Any]:
    """State-wise Voter Turnout Analysis mapped to India GeoJSON state names."""
    where_sql, params = build_where_clause(
        year=year, state=state, party=party, gender=gender, constituency=constituency, general_only=general_only
    )
    elector_where = f"{where_sql} AND r.electors > 0" if where_sql else "WHERE r.electors > 0"

    with get_db() as conn:
        state_rows = conn.execute(
            f"""
            SELECT
                sub.state_name,
                sub.geojson_name,
                COUNT(*) AS races_count,
                SUM(sub.valid_votes) AS total_votes_polled,
                SUM(sub.electors) AS total_electors,
                ROUND(SUM(sub.valid_votes) * 100.0 / NULLIF(SUM(sub.electors), 0), 2) AS weighted_turnout_pct,
                ROUND(AVG(sub.turnout_pct), 2) AS mean_turnout_pct
            FROM (
                SELECT DISTINCT
                    r.year, r.poll_no, r.state_id, r.constituency_id,
                    s.state_name, s.geojson_name,
                    r.valid_votes, r.electors, r.turnout_pct
                {BASE_JOIN}
                {elector_where}
            ) sub
            GROUP BY sub.state_name, sub.geojson_name
            ORDER BY weighted_turnout_pct DESC
            """,
            params,
        ).fetchall()

        geo_rows = conn.execute(
            f"""
            SELECT
                sub.geojson_name AS name,
                COUNT(*) AS races_count,
                SUM(sub.valid_votes) AS total_votes_polled,
                SUM(sub.electors) AS total_electors,
                ROUND(SUM(sub.valid_votes) * 100.0 / NULLIF(SUM(sub.electors), 0), 2) AS value,
                ROUND(AVG(sub.turnout_pct), 2) AS mean_turnout_pct
            FROM (
                SELECT DISTINCT
                    r.year, r.poll_no, r.state_id, r.constituency_id,
                    s.geojson_name,
                    r.valid_votes, r.electors, r.turnout_pct
                {BASE_JOIN}
                {elector_where}
            ) sub
            GROUP BY sub.geojson_name
            ORDER BY value DESC
            """,
            params,
        ).fetchall()

    return {
        "map_data": [dict(r) for r in geo_rows],
        "state_ranking": [dict(r) for r in state_rows],
    }


@app.get("/api/charts/gender-trend", tags=["Charts"])
def chart_gender_trend(
    year: str | None = Query(default=None),
    state: str | None = Query(default=None),
    party: str | None = Query(default=None),
    gender: str | None = Query(default=None),
    constituency: str | None = Query(default=None),
    general_only: bool = Query(default=True),
) -> dict[str, Any]:
    """Gender Representation Over Time (candidates & winners share %)."""
    where_sql, params = build_where_clause(
        year=year, state=state, party=party, gender=gender, constituency=constituency, general_only=general_only
    )

    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT
                r.year,
                COUNT(*) AS total_candidates,
                SUM(CASE WHEN r.sex = 'Female' THEN 1 ELSE 0 END) AS female_candidates,
                SUM(CASE WHEN r.sex = 'Male' THEN 1 ELSE 0 END) AS male_candidates,
                SUM(CASE WHEN r.sex = 'Other' THEN 1 ELSE 0 END) AS other_candidates,
                SUM(r.is_winner) AS total_winners,
                SUM(CASE WHEN r.sex = 'Female' AND r.is_winner = 1 THEN 1 ELSE 0 END) AS female_winners,
                SUM(CASE WHEN r.sex = 'Male' AND r.is_winner = 1 THEN 1 ELSE 0 END) AS male_winners
            {BASE_JOIN}
            {where_sql}
            GROUP BY r.year
            ORDER BY r.year ASC
            """,
            params,
        ).fetchall()

    timeline = []
    for r in rows:
        tot_c = r["total_candidates"] or 0
        tot_w = r["total_winners"] or 0
        fem_c = r["female_candidates"] or 0
        fem_w = r["female_winners"] or 0
        timeline.append(
            {
                "year": r["year"],
                "total_candidates": tot_c,
                "female_candidates": fem_c,
                "male_candidates": r["male_candidates"] or 0,
                "other_candidates": r["other_candidates"] or 0,
                "female_candidate_pct": round((fem_c / tot_c * 100.0), 2) if tot_c > 0 else 0.0,
                "female_winners": fem_w,
                "total_winners": tot_w,
                "female_winner_pct": round((fem_w / tot_w * 100.0), 2) if tot_w > 0 else 0.0,
                "female_win_rate": round((fem_w / fem_c * 100.0), 2) if fem_c > 0 else 0.0,
            }
        )

    return {"timeline": timeline}


@app.get("/api/charts/top-parties-voteshare", tags=["Charts"])
def chart_top_parties_voteshare(
    year: str | None = Query(default=None),
    state: str | None = Query(default=None),
    party: str | None = Query(default=None),
    gender: str | None = Query(default=None),
    constituency: str | None = Query(default=None),
    top_n: int = Query(default=8, ge=3, le=15),
    general_only: bool = Query(default=False),
) -> dict[str, Any]:
    """Top Parties by Vote Share (%) for Donut Chart."""
    where_sql, params = build_where_clause(
        year=year, state=state, party=party, gender=gender, constituency=constituency, general_only=general_only
    )

    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT p.party_code,
                   p.party_group,
                   SUM(r.votes) AS total_votes,
                   SUM(r.is_winner) AS seats_won
            {BASE_JOIN}
            {where_sql}
            GROUP BY p.party_id
            ORDER BY total_votes DESC
            """,
            params,
        ).fetchall()

    grand_total = sum(r["total_votes"] for r in rows) or 0
    if grand_total == 0:
        return {"slices": [], "total_votes": 0}

    top_rows = rows[:top_n]
    slices = [
        {
            "name": r["party_code"],
            "party_group": r["party_group"],
            "votes": r["total_votes"],
            "seats_won": r["seats_won"],
            "value": round(r["total_votes"] / grand_total * 100.0, 2),
        }
        for r in top_rows
    ]

    rem_votes = sum(r["total_votes"] for r in rows[top_n:])
    rem_seats = sum(r["seats_won"] for r in rows[top_n:])
    if rem_votes > 0:
        slices.append(
            {
                "name": "Others",
                "party_group": "Mixed",
                "votes": rem_votes,
                "seats_won": rem_seats,
                "value": round(rem_votes / grand_total * 100.0, 2),
            }
        )

    return {"slices": slices, "total_votes": grand_total}


@app.get("/api/charts/margin-histogram", tags=["Charts"])
def chart_margin_histogram(
    year: str | None = Query(default=None),
    state: str | None = Query(default=None),
    party: str | None = Query(default=None),
    gender: str | None = Query(default=None),
    constituency: str | None = Query(default=None),
    mode: str = Query(default="votes", pattern="^(votes|pct)$"),
    general_only: bool = Query(default=False),
) -> dict[str, Any]:
    """Margin of Victory Distribution (Histogram bins over winning margins)."""
    where_sql, params = build_where_clause(
        year=year, state=state, party=party, gender=gender, constituency=constituency, general_only=general_only
    )
    winner_sql = f"{where_sql} AND r.is_winner = 1" if where_sql else "WHERE r.is_winner = 1"

    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT DISTINCT r.year, r.poll_no, r.state_id, r.constituency_id, r.margin, r.margin_pct
            {BASE_JOIN}
            {winner_sql}
            """,
            params,
        ).fetchall()

    if not rows:
        return {"bins": [], "summary": {}}

    if mode == "pct":
        values = np.array([float(r["margin_pct"]) for r in rows], dtype=float)
        edges = [0, 1, 2, 5, 10, 15, 20, 30, 40, 101]
        labels = ["0–1%", "1–2%", "2–5%", "5–10%", "10–15%", "15–20%", "20–30%", "30–40%", "40%+"]
    else:
        values = np.array([float(r["margin"]) for r in rows], dtype=float)
        edges = [0, 5000, 15000, 30000, 50000, 100000, 150000, 250000, 400000, 10_000_000]
        labels = ["0–5k", "5k–15k", "15k–30k", "30k–50k", "50k–100k", "100k–150k", "150k–250k", "250k–400k", "400k+"]

    counts, _ = np.histogram(values, bins=edges)
    total = int(len(values))
    bins = [
        {
            "label": lbl,
            "count": int(cnt),
            "pct": round(float(cnt) / total * 100.0, 2) if total > 0 else 0.0,
        }
        for lbl, cnt in zip(labels, counts)
    ]

    return {
        "mode": mode,
        "bins": bins,
        "summary": {
            "total_races": total,
            "median": round(float(np.median(values)), 2),
            "mean": round(float(np.mean(values)), 2),
            "min": round(float(np.min(values)), 2),
            "max": round(float(np.max(values)), 2),
        },
    }


@app.get("/api/search", tags=["Search"])
def search_results(
    year: str | None = Query(default=None),
    state: str | None = Query(default=None),
    party: str | None = Query(default=None),
    gender: str | None = Query(default=None),
    constituency: str | None = Query(default=None),
    q: str | None = Query(default=None, description="Search candidate name or constituency name"),
    winners_only: bool = Query(default=False),
    general_only: bool = Query(default=False),
    sort_by: str = Query(default="year", pattern="^(year|votes|vote_share_pct|margin|turnout_pct|position)$"),
    sort_dir: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=5, le=100),
) -> dict[str, Any]:
    """Search and paginate candidate/constituency results across all 5 filters."""
    where_sql, params = build_where_clause(
        year=year,
        state=state,
        party=party,
        gender=gender,
        constituency=constituency,
        exclude_nota=True,
        general_only=general_only,
    )

    extra_clauses: list[str] = []
    extra_params: list[Any] = []
    if winners_only:
        extra_clauses.append("r.is_winner = 1")
    if q and q.strip():
        q_like = f"%{q.strip()}%"
        extra_clauses.append("(LOWER(r.candidate_name) LIKE LOWER(?) OR LOWER(c.constituency_name) LIKE LOWER(?))")
        extra_params.extend([q_like, q_like])

    full_where = where_sql
    if extra_clauses:
        joiner = " AND " if full_where else "WHERE "
        full_where = f"{full_where}{joiner}{' AND '.join(extra_clauses)}"
    all_params = params + extra_params

    sort_col_map = {
        "year": "r.year",
        "votes": "r.votes",
        "vote_share_pct": "r.vote_share_pct",
        "margin": "r.margin",
        "turnout_pct": "r.turnout_pct",
        "position": "r.position",
    }
    order_col = sort_col_map.get(sort_by, "r.year")
    order_dir = "ASC" if sort_dir.lower() == "asc" else "DESC"
    offset = (page - 1) * page_size

    with get_db() as conn:
        total_count = conn.execute(
            f"SELECT COUNT(*) {BASE_JOIN} {full_where}",
            all_params,
        ).fetchone()[0]

        rows = conn.execute(
            f"""
            SELECT
                r.year,
                r.poll_no,
                r.is_bye_election,
                s.state_name,
                c.constituency_name,
                c.constituency_type,
                r.candidate_name,
                p.party_code,
                r.party_group,
                r.sex,
                r.position,
                r.is_winner,
                r.votes,
                r.vote_share_pct,
                r.turnout_pct,
                r.margin,
                r.margin_pct,
                r.education
            {BASE_JOIN}
            {full_where}
            ORDER BY {order_col} {order_dir}, r.votes DESC
            LIMIT ? OFFSET ?
            """,
            all_params + [page_size, offset],
        ).fetchall()

    total_pages = max(1, (total_count + page_size - 1) // page_size)
    return {
        "page": page,
        "page_size": page_size,
        "total_count": total_count,
        "total_pages": total_pages,
        "results": [dict(r) for r in rows],
    }


@app.get("/api/insights", tags=["Analytical Scenarios"])
def get_analytical_insights(
    from_year: int = Query(default=2014, description="Base election year for seat swing"),
    to_year: int = Query(default=2019, description="Target election year for seat swing"),
) -> dict[str, Any]:
    """
    Answer all 6 Assignment Analytical Scenarios directly from the full 1962-2021 SQLite database:
    a) Highest voter turnout state in the latest general election (2019)
    b) Party that gained or lost the most seats between two consecutive elections
    c) Percentage of women candidates across all elections (1962-2021)
    d) Constituencies with the narrowest victory margins (1962-2021)
    e) Vote share of national vs regional parties over time (1962-2019 General Elections)
    f) Correlation between education level and winning chances of candidates
    """
    with get_db() as conn:
        latest_ge_year = conn.execute(
            "SELECT MAX(year) FROM elections WHERE has_general_poll = 1"
        ).fetchone()[0]

        turnout_latest = conn.execute(
            """
            SELECT
                sub.state_name,
                COUNT(*) AS constituencies,
                SUM(sub.valid_votes) AS total_votes_polled,
                SUM(sub.electors) AS total_electors,
                ROUND(SUM(sub.valid_votes) * 100.0 / NULLIF(SUM(sub.electors), 0), 2) AS weighted_turnout_pct,
                ROUND(AVG(sub.turnout_pct), 2) AS mean_turnout_pct
            FROM (
                SELECT DISTINCT r.state_id, r.constituency_id, s.state_name, r.valid_votes, r.electors, r.turnout_pct
                FROM results r
                JOIN states s ON r.state_id = s.state_id
                WHERE r.year = ? AND r.poll_no = 0 AND r.electors > 0
            ) sub
            GROUP BY sub.state_name
            ORDER BY weighted_turnout_pct DESC
            """,
            (latest_ge_year,),
        ).fetchall()
        top_turnout_list = [dict(r) for r in turnout_latest]

        def compute_swing(y1: int, y2: int) -> list[dict[str, Any]]:
            swing_rows = conn.execute(
                """
                SELECT
                    p.party_code,
                    SUM(CASE WHEN r.year = ? AND r.poll_no = 0 AND r.is_winner = 1 THEN 1 ELSE 0 END) AS seats_from,
                    SUM(CASE WHEN r.year = ? AND r.poll_no = 0 AND r.is_winner = 1 THEN 1 ELSE 0 END) AS seats_to
                FROM results r
                JOIN parties p ON r.party_id = p.party_id
                WHERE r.year IN (?, ?) AND r.poll_no = 0 AND r.is_nota = 0
                GROUP BY p.party_code
                HAVING seats_from > 0 OR seats_to > 0
                """,
                (y1, y2, y1, y2),
            ).fetchall()
            return [
                {
                    "party_code": sr["party_code"],
                    "seats_from": sr["seats_from"],
                    "seats_to": sr["seats_to"],
                    "seat_change": sr["seats_to"] - sr["seats_from"],
                }
                for sr in swing_rows
            ]

        pair_swings = compute_swing(from_year, to_year)
        top_gainers = sorted(pair_swings, key=lambda x: x["seat_change"], reverse=True)[:8]
        top_losers = sorted(pair_swings, key=lambda x: x["seat_change"])[:8]

        all_time_max_gain: dict[str, Any] = {"seat_change": -9999}
        all_time_max_loss: dict[str, Any] = {"seat_change": 9999}
        for i in range(len(MAJOR_LS_YEARS) - 1):
            y1, y2 = MAJOR_LS_YEARS[i], MAJOR_LS_YEARS[i + 1]
            sw = compute_swing(y1, y2)
            if sw:
                best = max(sw, key=lambda x: x["seat_change"])
                worst = min(sw, key=lambda x: x["seat_change"])
                if best["seat_change"] > all_time_max_gain["seat_change"]:
                    all_time_max_gain = {**best, "from_year": y1, "to_year": y2}
                if worst["seat_change"] < all_time_max_loss["seat_change"]:
                    all_time_max_loss = {**worst, "from_year": y1, "to_year": y2}

        women_overall = conn.execute(
            """
            SELECT
                COUNT(*) AS total_candidates,
                SUM(CASE WHEN sex = 'Female' THEN 1 ELSE 0 END) AS women_candidates,
                SUM(is_winner) AS total_winners,
                SUM(CASE WHEN sex = 'Female' AND is_winner = 1 THEN 1 ELSE 0 END) AS women_winners,
                SUM(CASE WHEN sex = 'Male' THEN 1 ELSE 0 END) AS male_candidates,
                SUM(CASE WHEN sex = 'Male' AND is_winner = 1 THEN 1 ELSE 0 END) AS male_winners
            FROM results
            WHERE is_nota = 0
            """
        ).fetchone()

        women_by_year = conn.execute(
            """
            SELECT
                year,
                COUNT(*) AS total_candidates,
                SUM(CASE WHEN sex = 'Female' THEN 1 ELSE 0 END) AS women_candidates,
                ROUND(SUM(CASE WHEN sex = 'Female' THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS women_pct,
                SUM(CASE WHEN sex = 'Female' AND is_winner = 1 THEN 1 ELSE 0 END) AS women_winners,
                ROUND(SUM(CASE WHEN sex = 'Female' AND is_winner = 1 THEN 1 ELSE 0 END) * 100.0 / NULLIF(SUM(is_winner), 0), 2) AS women_winner_pct
            FROM results
            WHERE is_nota = 0 AND poll_no = 0
            GROUP BY year
            ORDER BY year
            """
        ).fetchall()

        narrow_rows = conn.execute(
            """
            SELECT
                w.year,
                w.is_bye_election,
                s.state_name,
                c.constituency_name,
                w.candidate_name AS winner_name,
                pw.party_code AS winner_party,
                w.votes AS winner_votes,
                r2.candidate_name AS runner_up_name,
                pr.party_code AS runner_up_party,
                r2.votes AS runner_up_votes,
                w.margin,
                w.margin_pct
            FROM results w
            JOIN states s ON w.state_id = s.state_id
            JOIN constituencies c ON w.constituency_id = c.constituency_id
            JOIN parties pw ON w.party_id = pw.party_id
            LEFT JOIN results r2
                ON r2.election_id = w.election_id
                AND r2.poll_no = w.poll_no
                AND r2.state_id = w.state_id
                AND r2.constituency_id = w.constituency_id
                AND r2.position = 2
            LEFT JOIN parties pr ON r2.party_id = pr.party_id
            WHERE w.is_winner = 1 AND w.votes > 0 AND w.margin >= 0 AND r2.votes IS NOT NULL
            ORDER BY w.margin ASC, w.margin_pct ASC
            LIMIT 15
            """
        ).fetchall()

        nat_reg_rows = conn.execute(
            """
            SELECT
                r.year,
                r.party_group,
                SUM(r.votes) AS group_votes,
                SUM(r.is_winner) AS group_seats
            FROM results r
            WHERE r.is_nota = 0 AND r.poll_no = 0
            GROUP BY r.year, r.party_group
            ORDER BY r.year
            """
        ).fetchall()

        edu_rows = conn.execute(
            """
            SELECT
                education,
                education_order,
                COUNT(*) AS candidates,
                SUM(is_winner) AS winners,
                ROUND(SUM(is_winner) * 100.0 / COUNT(*), 2) AS win_rate_pct,
                ROUND(AVG(vote_share_pct), 2) AS avg_vote_share_pct,
                ROUND(SUM(CASE WHEN deposit_lost = 0 THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS deposit_saved_pct
            FROM results
            WHERE is_nota = 0 AND education_order >= 1
            GROUP BY education, education_order
            ORDER BY education_order ASC
            """
        ).fetchall()

        corr_rows = conn.execute(
            """
            SELECT education_order, is_winner, vote_share_pct
            FROM results
            WHERE is_nota = 0 AND education_order >= 1
            """
        ).fetchall()

    years_e = sorted({r["year"] for r in nat_reg_rows})
    totals_e: dict[int, int] = {y: 0 for y in years_e}
    by_yr_grp: dict[tuple[int, str], tuple[int, int]] = {}
    for r in nat_reg_rows:
        totals_e[r["year"]] += r["group_votes"]
        by_yr_grp[(r["year"], r["party_group"])] = (r["group_votes"], r["group_seats"])

    groups_e = ["National Party", "Regional / State Party", "Local / Unrecognised Party", "Independent"]
    nat_reg_series = []
    for grp in groups_e:
        vote_shares = []
        seat_counts = []
        for y in years_e:
            gv, gs = by_yr_grp.get((y, grp), (0, 0))
            vote_shares.append(round(gv / totals_e[y] * 100.0, 2) if totals_e[y] > 0 else 0.0)
            seat_counts.append(gs)
        nat_reg_series.append({"group": grp, "vote_share_pct": vote_shares, "seats": seat_counts})

    edu_ord = np.array([r["education_order"] for r in corr_rows], dtype=float)
    win_arr = np.array([r["is_winner"] for r in corr_rows], dtype=float)
    vs_arr = np.array([r["vote_share_pct"] for r in corr_rows], dtype=float)
    spearman_win = stats.spearmanr(edu_ord, win_arr)
    spearman_vs = stats.spearmanr(edu_ord, vs_arr)

    tot_c = women_overall["total_candidates"] or 1
    tot_w = women_overall["total_winners"] or 1
    w_c = women_overall["women_candidates"] or 0
    w_w = women_overall["women_winners"] or 0
    m_c = women_overall["male_candidates"] or 1
    m_w = women_overall["male_winners"] or 0

    return {
        "scenario_a_highest_turnout": {
            "latest_year": latest_ge_year,
            "top_state": top_turnout_list[0] if top_turnout_list else None,
            "top_10_states": top_turnout_list[:10],
        },
        "scenario_b_seat_swings": {
            "from_year": from_year,
            "to_year": to_year,
            "top_gainers": top_gainers,
            "top_losers": top_losers,
            "all_time_max_gain": all_time_max_gain,
            "all_time_max_loss": all_time_max_loss,
        },
        "scenario_c_women_participation": {
            "total_candidates": tot_c,
            "women_candidates": w_c,
            "women_candidate_pct": round(w_c / tot_c * 100.0, 2),
            "women_winners": w_w,
            "women_winner_pct": round(w_w / tot_w * 100.0, 2),
            "women_win_rate_pct": round(w_w / w_c * 100.0, 2) if w_c > 0 else 0.0,
            "male_win_rate_pct": round(m_w / m_c * 100.0, 2),
            "by_year": [dict(r) for r in women_by_year],
        },
        "scenario_d_narrowest_margins": [dict(r) for r in narrow_rows],
        "scenario_e_national_vs_regional": {
            "years": years_e,
            "series": nat_reg_series,
        },
        "scenario_f_education_correlation": {
            "tiers": [dict(r) for r in edu_rows],
            "sample_size": len(corr_rows),
            "spearman_corr_win": round(float(spearman_win.statistic), 4),
            "spearman_pvalue_win": float(spearman_win.pvalue),
            "spearman_corr_voteshare": round(float(spearman_vs.statistic), 4),
            "spearman_pvalue_voteshare": float(spearman_vs.pvalue),
        },
    }
